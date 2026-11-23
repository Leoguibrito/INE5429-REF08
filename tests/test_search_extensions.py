"""Birth-name retrieval and offline diagnostic contracts on PostgreSQL 17."""
from collections import Counter
from copy import deepcopy
import json
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session
from minicic.adversarial import make_queries, STRATA, transpose_first
from minicic.data import generate_dataset, load_dataset, canonical_hash
from minicic.diagnostics import diagnose
from minicic.normalization import normalize_name
from tests.test_family_api import family_db

@pytest.fixture(scope='module')
def challenge():return make_queries(generate_dataset(10000))


def test_adversarial_sets_frozen_disjoint_and_cover_all_types(challenge):
    assert challenge==make_queries(generate_dataset(10000))
    assert Counter(c['stratum'] for c in challenge['positives'])==dict.fromkeys(STRATA,20)
    assert len({c['target'] for c in challenge['positives']})==160
    assert len(challenge['negatives'])==60
    names={p['nome_normalizado'] for p in generate_dataset(10000)['pessoas']}
    assert all(normalize_name(c['term']) not in names for c in challenge['negatives'])
    assert all(len(c['original'])<=12 for c in challenge['positives'] if c['stratum']=='nomes_curtos')

@pytest.mark.parametrize('position,expected',[('inicio','bacdef silva'),('meio','abdcef silva'),('fim','abcdfe silva')])
def test_transpositions_at_different_positions(position,expected):
    assert transpose_first('abcdef silva',position)==expected


@pytest.mark.integration
@pytest.mark.parametrize('mode',['exata','aproximada'])
def test_adoptee_found_by_birth_name_preserves_identity(client,headers,family_db,mode):
    person=next(p for p in family_db['pessoas'] if p['nome']!=p['nome_nascimento'])
    params={'termo':person['nome_nascimento'],'modo':mode,'campo_nome':'nascimento','limit':50}
    response=client.get('/api/v1/busca',params=params,headers=headers)
    assert response.status_code==200
    found=next(i for i in response.json()['items'] if i['pessoa_id']==person['id'])
    assert found['nome']==person['nome']
    assert found['correspondencias'][0]['campo']=='nascimento'
    assert found['correspondencias'][0]['nome']==person['nome_nascimento']
    if mode=='exata':assert 'similaridade' not in found and 'similaridade' not in found['correspondencias'][0]
    else:assert found['similaridade']==found['correspondencias'][0]['similaridade']==1.0
    if mode=='exata':
        old=client.get('/api/v1/busca',params={'termo':person['nome_nascimento']},headers=headers)
        assert person['id'] not in [i['pessoa_id'] for i in old.json()['items']]


@pytest.mark.integration
@pytest.mark.parametrize('mode',['exata','aproximada'])
def test_all_name_search_deduplicates_before_pagination(client,headers,mode):
    params={'termo':'José da Silva','modo':mode,'campo_nome':'todos','limit':1}
    items=[]
    for offset in range(3):
        r=client.get('/api/v1/busca',params={**params,'offset':offset},headers=headers)
        assert r.status_code==200;items+=r.json()['items']
    ids=[p['pessoa_id'] for p in items]
    assert ids[:2]==['SYN-PESSOA-000001','SYN-PESSOA-000002']
    assert len(ids)==len(set(ids))
    full=client.get('/api/v1/busca',params={**params,'limit':20},headers=headers).json()['items']
    assert items==full[:3]
    if mode=='exata':assert len(items)==2
    for p in items:
        assert [m['campo'] for m in p['correspondencias']]==['atual','nascimento']


@pytest.mark.integration
def test_legacy_default_response_unchanged_and_birth_name_backfilled(client,headers,engine):
    default=client.get('/api/v1/busca',params={'termo':'José da Silva'},headers=headers).json()
    assert all(set(i)=={'pessoa_id','nome','ato_ids'} for i in default['items'])
    explicit=client.get('/api/v1/busca',params={'termo':'  JOSE  DA SILVA ','campo_nome':'nascimento'},headers=headers)
    assert explicit.status_code==200 and len(explicit.json()['items'])==2
    with engine.connect() as c:
        assert c.scalar(text('SELECT count(*) FROM pessoas WHERE nome_nascimento_normalizado IS NULL'))==0
        indexes=set(c.scalars(text("SELECT indexname FROM pg_indexes WHERE tablename='pessoas'")))
        assert {'ix_pessoas_nome_nascimento_normalizado','ix_pessoas_nome_nascimento_trgm'}<=indexes


@pytest.mark.integration
@pytest.mark.parametrize('field',['invalido','Nome',''])
def test_unknown_name_field_is_sanitized_422(client,headers,field):
    r=client.get('/api/v1/busca',params={'termo':'sentinela_entrada_privada','campo_nome':field},headers=headers)
    assert r.status_code==422 and 'sentinela' not in r.text


@pytest.mark.integration
def test_birth_search_authentication_and_authorization(client,headers,auditor_headers):
    params={'termo':'José da Silva','campo_nome':'todos'}
    assert client.get('/api/v1/busca',params=params).status_code==401
    assert client.get('/api/v1/busca',params=params,headers=auditor_headers).status_code==403


@pytest.mark.integration
def test_diagnosis_below_threshold_and_missing_target(engine):
    with Session(engine) as session:
        below=diagnose(session,'zxqv zzqqv','SYN-PESSOA-000001')
        assert below['diagnosis']=='abaixo_do_limiar' and below['rank'] is None and below['target_score']==0
        missing=diagnose(session,'José da Silva','SYN-PESSOA-999999')
        assert missing['diagnosis']=='alvo_ausente_da_base'
        negative=diagnose(session,'José da Silva')
        assert negative['rank'] is None and negative['diagnosis']=='negativa_sem_alvo'


@pytest.mark.integration
def test_diagnosis_score_ties_and_deterministic_rank(engine):
    with Session(engine) as session:
        one=diagnose(session,'José da Silva','SYN-PESSOA-000001',field='todos')
        two=diagnose(session,'José da Silva','SYN-PESSOA-000002',field='todos')
        assert one['rank']==1 and two['rank']==2
        assert one['has_target_tie'] and one['target_ties']==2
        assert one['top_score_ties']==2 and one['top_two_margin']==0
        assert one['candidate_count']==2


@pytest.mark.integration
@pytest.mark.parametrize('count,target,expected',[(7,7,'fora_top5'),(22,22,'fora_top20')])
def test_diagnosis_ranking_misses_and_tie_distinct_from_threshold(engine,count,target,expected):
    # Controlled homonyms isolate rank loss from filtering; rollback preserves corpus.
    with engine.connect() as c:
        transaction=c.begin()
        try:
            c.execute(text("UPDATE pessoas SET nome_normalizado='ana silva' WHERE id IN (SELECT id FROM pessoas ORDER BY id LIMIT :n)"),{'n':count})
            with Session(bind=c) as session:
                r=diagnose(session,'ana silva',f'SYN-PESSOA-{target:06d}')
                assert r['rank']==target and r['target_score']==1 and r['eligible']
                assert r['diagnosis']==expected and r['target_ties']==count
        finally:transaction.rollback()


@pytest.mark.integration
def test_diagnostic_real_threshold_inclusive(engine):
    with Session(engine) as session:
        score=session.scalar(text("SELECT similarity('jose da silva','jose da silv')"))
        at=diagnose(session,'jose da silv','SYN-PESSOA-000001',threshold=score)
        above=diagnose(session,'jose da silv','SYN-PESSOA-000001',threshold=score+.00001)
        assert at['eligible'] and not above['eligible']


@pytest.mark.integration
def test_derived_name_index_divergence_rejected(engine,dataset):
    with engine.begin() as c:c.execute(text("UPDATE pessoas SET nome_nascimento_normalizado='corrompido' WHERE id='SYN-PESSOA-000001'"))
    try:
        with pytest.raises(ValueError,match='Índice derivado'):load_dataset(engine,dataset)
    finally:
        with engine.begin() as c:c.execute(text("UPDATE pessoas SET nome_nascimento_normalizado=nome_normalizado WHERE id='SYN-PESSOA-000001'"))


def test_benchmark_reports_missing_resources_and_failures_as_missing():
    from scripts.benchmark_family import summarize
    windows=[{'phase':'round1','seconds':120}]
    raw=[{'phase':'round1','mode':'exata','status':200,'elapsed_ms':12},
         {'phase':'round1','mode':'aproximada','status':None,'elapsed_ms':15000}]
    result=summarize(raw,windows,[])
    assert result['by_round']['round1']['aproximada']['p95_ms'] is None
    assert result['resources']['api']['peak_cpu_percent'] is None
    assert result['resources']['postgresql']['peak_pss_bytes'] is None
    assert not result['all_http_200'] and not result['latency_goals_met']


@pytest.mark.integration
def test_birth_search_fails_closed_and_minimizes_operational_output(database_url,auth_file,engine,headers,tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from minicic.main import create_app
    from minicic.config import Settings
    from minicic import audit
    app=create_app(Settings(database_url,auth_file,telemetry_dir=tmp_path))
    marker='MARCADOR_PRIVADO_NOME_NASCIMENTO'
    with TestClient(app) as c:
        response=c.get('/api/v1/busca',params={'termo':marker,'campo_nome':'todos'},headers=headers)
        assert response.status_code==200
        def fail(*args,**kwargs):raise RuntimeError('segredo_interno')
        with monkeypatch.context() as m:
            m.setattr(audit,'persist',fail)
            denied=c.get('/api/v1/busca',params={'termo':'José da Silva','campo_nome':'nascimento'},headers=headers)
            assert denied.status_code==503 and set(denied.json())=={'error','request_id'}
    output=''.join(p.read_text() for p in tmp_path.glob('*.jsonl'))
    assert marker not in output and headers['Authorization'].split()[1] not in output
    assert 'José da Silva' not in output and 'segredo_interno' not in output
    assert 'db.statement' not in output and 'url.query' not in output


@pytest.mark.integration
def test_diagnostic_exact_and_birth_field_share_api_semantics(engine,family_db):
    person=next(p for p in family_db['pessoas'] if p['nome']!=p['nome_nascimento'])
    with Session(engine) as session:
        original=diagnose(session,person['nome_nascimento'],person['id'],field='atual',mode='exata')
        assert original['diagnosis']=='sem_correspondencia_exata'
        historical=diagnose(session,person['nome_nascimento'],person['id'],field='todos',mode='aproximada')
        assert historical['target_scores']['nascimento']==1 and historical['eligible']
        assert historical['rank']<=5 and historical['target_score']==max(historical['target_scores'].values())


def test_interrupted_benchmark_keeps_observed_http_and_resource_records(tmp_path,monkeypatch):
    import asyncio
    import os
    from scripts import benchmark_family as bench
    state=tmp_path/'runtime/cancel';(state/'pgdata').mkdir(parents=True)
    (state/'api.pid').write_text(str(os.getpid()));(state/'pgdata/postmaster.pid').write_text(str(os.getpid()))
    secret=tmp_path/'.secrets/cancel';secret.mkdir(parents=True)
    (secret/'credentials.json').write_text(json.dumps({f'consulta-{i:02d}':'unit-only-token' for i in range(1,11)}))
    output=tmp_path/'evidence';output.mkdir()
    class FakeHTTP:
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def get(self,*args,**kwargs):
            from types import SimpleNamespace
            return SimpleNamespace(status_code=200)
    monkeypatch.setattr(bench,'ROOT',tmp_path)
    monkeypatch.setattr(bench.httpx,'AsyncClient',lambda **kwargs:FakeHTTP())
    async def interrupt():
        task=asyncio.create_task(bench.workload('cancel',1234,output,[{'original':'Ana Silva','term':'naa silva'}]))
        await asyncio.sleep(.1);task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
    asyncio.run(interrupt())
    raw=json.loads((output/'http-raw.json').read_text())
    assert raw and raw[0]['status']==200
    assert json.loads((output/'resources.json').read_text())['samples']
    assert not (output/'benchmark.json').exists()
