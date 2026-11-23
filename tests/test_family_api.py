"""Family API integrated with real PostgreSQL, auditing and shared limiting."""
from copy import deepcopy
import pytest
from sqlalchemy import text
from minicic import audit
from minicic.data import generate_dataset,load_dataset,canonical_hash
from minicic.family import TABLE_COLUMNS,DATE_FIELDS

pytestmark=pytest.mark.integration

@pytest.fixture
def family_db(engine,dataset):
    family=generate_dataset()
    with engine.begin() as c:c.execute(text('TRUNCATE filiacoes,eventos,participacoes,atos,serventias,pessoas'))
    assert load_dataset(engine,family)
    try:yield family
    finally:
        with engine.begin() as c:c.execute(text('TRUNCATE filiacoes,eventos,participacoes,atos,serventias,pessoas'))
        load_dataset(engine,dataset)


def test_family_ancestry_and_adoption(client,headers,engine,family_db):
    child=next(f['filho_id'] for f in family_db['filiacoes'] if f['natureza']=='adotiva')
    response=client.get(f'/api/v1/pessoas/{child}/familia',headers=headers)
    assert response.status_code==200
    body=response.json();assert body['pessoa_id']==child and body['profundidade']==2
    assert len({p['pessoa_id'] for p in body['pessoas']})==len(body['pessoas'])<=21
    own=[f for f in body['vinculos'] if f['filho_id']==child]
    assert len(own)==4 and {f['natureza'] for f in own}=={'biologica','adotiva'}
    assert any(f['filho_id'] in {p['responsavel_id'] for p in own} for f in body['vinculos'])
    with engine.connect() as c:
        row=c.execute(text('SELECT operacao,status FROM auditoria WHERE request_id=:r'),{'r':response.headers['X-Request-ID']}).one()
        assert row==('GET /api/v1/pessoas/{pessoa_id}/familia',200)

@pytest.mark.parametrize('role,status',[('none',401),('invalid',401),('auditoria',403),('consulta',200)])
def test_family_access(client,headers,auditor_headers,role,status):
    h={'none':{},'invalid':{'Authorization':'Bearer invalid'},'auditoria':auditor_headers,'consulta':headers}[role]
    assert client.get('/api/v1/pessoas/SYN-PESSOA-000001/familia',headers=h).status_code==status


def test_legacy_family_response_without_links(client,headers):
    body=client.get('/api/v1/pessoas/SYN-PESSOA-000001/familia',headers=headers).json()
    assert body['vinculos']==[] and len(body['pessoas'])==1
    assert body['pessoas'][0]['nome_nascimento']=='José da Silva'
    assert client.get('/api/v1/pessoas/SYN-PESSOA-999999/familia',headers=headers).status_code==404


def test_family_shares_rate_window(client,headers):
    for _ in range(59):assert client.get('/api/v1/atos',params={'limit':1},headers=headers).status_code==200
    assert client.get('/api/v1/pessoas/SYN-PESSOA-000001/familia',headers=headers).status_code==200
    response=client.get('/api/v1/pessoas/SYN-PESSOA-000001/familia',headers=headers)
    assert response.status_code==429 and int(response.headers['Retry-After'])>0


def test_family_no_data_if_audit_fails(client,headers,monkeypatch):
    def fail(*a,**kw):raise RuntimeError('hidden-private-error')
    with monkeypatch.context() as m:
        m.setattr(audit,'persist',fail)
        response=client.get('/api/v1/pessoas/SYN-PESSOA-000001/familia',headers=headers)
        assert response.status_code==503 and set(response.json())=={'error','request_id'}
        assert 'SYN-' not in response.text and 'hidden-private' not in response.text
    assert client.get('/api/v1/pessoas/SYN-PESSOA-000001/familia',headers=headers).status_code==200


def test_stable_union_filter(client,headers,family_db):
    response=client.get('/api/v1/atos',params={'tipo':'uniao_estavel'},headers=headers)
    assert response.status_code==200 and response.json()['items']
    assert all(a['tipo']=='uniao_estavel' for a in response.json()['items'])


def test_family_load_idempotent_and_invalid_reset_rollback(engine,family_db):
    assert load_dataset(engine,family_db) is False
    invalid=deepcopy(family_db);invalid['filiacoes'][0]['responsavel_id']='SYN-PESSOA-999999'
    with pytest.raises(ValueError):
        with engine.begin() as c:
            c.execute(text('TRUNCATE filiacoes,eventos,participacoes,atos,serventias,pessoas'))
            load_dataset(c,invalid)
    with engine.connect() as c:
        actual={t:[{k:v.isoformat() if k in DATE_FIELDS else v for k,v in r.items()} for r in c.execute(text('SELECT '+','.join(sorted(cols))+' FROM '+t)).mappings()] for t,cols in TABLE_COLUMNS.items()}
    assert canonical_hash(actual)==canonical_hash(family_db)


def test_ready_checks_family_structure(client,engine):
    with engine.begin() as c:c.exec_driver_sql('ALTER TABLE filiacoes RENAME COLUMN natureza TO temporarily_missing')
    try:assert client.get('/health/ready').status_code==503
    finally:
        with engine.begin() as c:c.exec_driver_sql('ALTER TABLE filiacoes RENAME COLUMN temporarily_missing TO natureza')
    assert client.get('/health/ready').status_code==200
