"""Independent family policies, offline mortality and instance compatibility."""
from copy import deepcopy
from datetime import date
import json
import random
import pytest
from minicic.data import generate_dataset, canonical_hash, build_manifest, validate_dataset
from minicic.demography import evaluate_mortality, life_table, sample_lifetime, source_manifest
from minicic.family import FamilyRules, anniversary, age_on, population_statistics
from minicic.population import resolve_population

@pytest.fixture(scope='module')
def family():return generate_dataset()

@pytest.mark.parametrize('size,expected',[(1000,'1928a50971a2b3ef0f8201631325c26e928be0c4deea17420843a7f30acc8974'),(10000,'6f76d86cf07b23e631cf70d7aeef36d13cadb076b190c5197dcd46e2460e000b')])
def test_legacy_hash_unchanged(size,expected):
    assert canonical_hash(generate_dataset(size,profile='legado-v1'))==expected

@pytest.mark.parametrize('size',[1000,10000])
def test_family_three_generations_reproducible(size):
    hashes=[canonical_hash(generate_dataset(size)) for _ in range(3)]
    assert len(set(hashes))==1

@pytest.mark.parametrize('seed',[0,1,42,43,404])
def test_different_seeds_respect_invariants(seed):
    d=generate_dataset(seed=seed);validate_dataset(d)
    assert len(d['pessoas'])==1000
    assert population_statistics(d)['adopted_people']>0


def test_family_default_model_and_surnames(family):
    stats=population_statistics(family)
    assert stats['generation_counts']=={'0':400,'1':350,'2':250}
    assert stats['adopted_people']==3
    assert {'casamento','uniao_estavel'}<=set(stats['act_counts'])
    assert len({f['filho_id'] for f in family['filiacoes'] if f['natureza']=='adotiva'})==3
    assert sum(e['tipo']=='adocao_registrada' for e in family['eventos'])==3
    adopted={f['filho_id'] for f in family['filiacoes'] if f['natureza']=='adotiva'}
    assert any(p['nome']!=p['nome_nascimento'] for p in family['pessoas'] if p['id'] in adopted)

@pytest.mark.parametrize('change',[
    lambda d:d['filiacoes'][0].update(responsavel_id=d['filiacoes'][0]['filho_id']),
    lambda d:d['filiacoes'][0].update(data_inicio='2099-01-01'),
    lambda d:d['filiacoes'][0].update(data_inicio='1800-01-01'),
    lambda d:d['filiacoes'][0].update(responsavel_id='SYN-PESSOA-999999'),
    lambda d:d['pessoas'][500].update(nome_nascimento='Incoerente XYZ'),
    lambda d:d['filiacoes'][0].update(papel='invalido'),
    lambda d:d['eventos'].append(dict(d['eventos'][-1],id='SYN-EVENTO-999999')),
])
def test_invalid_domain_rejected(family,change):
    d=deepcopy(family);change(d)
    with pytest.raises(ValueError):validate_dataset(d)

@pytest.mark.parametrize('rules',[{'mother_min_age':46,'mother_max_age':45},{'sibling_spacing_days':0},{'children_weights':[1,1,1]},{'adoption_fraction':-1},{'marriage_fraction':float('nan')}])
def test_invalid_rules_rejected(rules):
    with pytest.raises(ValueError):FamilyRules(**rules)


def test_unsatisfiable_configuration_is_bounded():
    with pytest.raises(ValueError,match='não produziu'):
        generate_dataset(rules={'adoption_fraction':0})


def test_calendar_boundaries():
    assert anniversary(date(2000,2,29),18)==date(2018,2,28)
    assert age_on(date(2000,3,1),date(2018,2,28))==17
    assert age_on(date(2000,3,1),date(2018,3,1))==18


def test_neonatal_same_day_death_is_allowed():
    # Tiny founder-only sample isolates neonatal chronology from parent rules.
    d=generate_dataset(size=1)
    birth=next(a for a in d['atos'] if a['tipo']=='nascimento')['data_registro']
    death=next(a for a in d['atos'] if a['tipo']=='obito')
    death['data_registro']=birth
    next(e for e in d['eventos'] if e['ato_id']==death['id'])['data_evento']=birth
    validate_dataset(d)


def test_offline_source_and_independent_mortality():
    result=evaluate_mortality()
    assert result['passed'],result
    assert len(life_table()[0]['rows'])==91
    assert source_manifest()['source_sha256']=='46271f7a0b3529a817cd912e4a2f86e9e6acca89b18746c9049fa9da1244dd36'


def test_open_interval_does_not_force_death_at_90():
    class Fixed:
        def random(self):return 0.999
    assert sample_lifetime(Fixed())>90


def test_instance_new_default_and_existing_legacy(tmp_path):
    assert resolve_population(tmp_path)['profile']=='familiar-v2'
    (tmp_path/'manifest.json').write_text(json.dumps({'size':1000,'seed':42,'reference_date':'2026-01-01'}))
    assert resolve_population(tmp_path)['profile']=='legado-v1'
    with pytest.raises(ValueError,match='reset confirmado'):resolve_population(tmp_path,profile='familiar-v2')
    assert resolve_population(tmp_path,profile='familiar-v2',allow_change=True)['profile']=='familiar-v2'


def test_instance_config_frozen_and_explicit_reset(tmp_path):
    config=resolve_population(tmp_path)
    (tmp_path/'population.json').write_text(json.dumps(config))
    assert resolve_population(tmp_path)==config
    with pytest.raises(ValueError):resolve_population(tmp_path,seed=43)
    assert resolve_population(tmp_path,seed=43,allow_change=True)['seed']==43
    assert resolve_population(tmp_path,profile='legado-v1',allow_change=True)['rules']=={}


def minimal_family(mother='1980-01-01',father='1975-01-01',child='2020-01-01',*,adoption=None):
    from minicic.normalization import normalize_name
    ids=['SYN-PESSOA-000001','SYN-PESSOA-000002','SYN-PESSOA-000003']
    names=['Rita Lima','Caio Souza','Eva Lima Souza']
    dates=[mother,father,child]
    data={'pessoas':[{'id':i,'nome':n,'nome_nascimento':('Eva Origem' if adoption and i==ids[2] else n),'nome_normalizado':normalize_name(n),'data_nascimento':b} for i,n,b in zip(ids,names,dates)],'serventias':[{'id':'SYN-SERVENTIA-000001','nome':'Serventia Fictícia'}],'atos':[],'participacoes':[],'eventos':[],'filiacoes':[]}
    for k,(i,b) in enumerate(zip(ids,dates),1):
        aid=f'SYN-ATO-{k:06d}'
        data['atos'].append({'id':aid,'tipo':'nascimento','data_registro':b,'serventia_id':'SYN-SERVENTIA-000001'})
        data['participacoes'].append({'ato_id':aid,'pessoa_id':i,'papel':'registrado'})
        data['eventos'].append({'id':f'SYN-EVENTO-{k:06d}','ato_id':aid,'tipo':'registro_criado','data_evento':b,'descricao':'Registro sintético.'})
    nature='adotiva' if adoption else 'biologica'
    roles=['adotante1','adotante2'] if adoption else ['genitora','genitor']
    for pid,role in zip(ids[:2],roles):
        data['filiacoes'].append({'filho_id':ids[2],'responsavel_id':pid,'natureza':nature,'papel':role,'data_inicio':adoption or child,'ato_id':'SYN-ATO-000003'})
        if not adoption:data['participacoes'].append({'ato_id':'SYN-ATO-000003','pessoa_id':pid,'papel':role})
    if adoption:data['eventos'].append({'id':'SYN-EVENTO-000004','ato_id':'SYN-ATO-000003','tipo':'adocao_registrada','data_evento':adoption,'descricao':'Adoção sintética.'})
    return data

@pytest.mark.parametrize('mother,father,valid',[
    ('2002-01-01','2002-01-01',True),('2002-01-02','2002-01-01',False),
    ('1975-01-01','1955-01-01',True),('1974-01-01','1955-01-01',False),
    ('1980-01-01','1954-01-01',False),('1980-01-01','2002-01-02',False)])
def test_biological_age_boundaries(mother,father,valid):
    d=minimal_family(mother,father)
    if valid:validate_dataset(d)
    else:
        with pytest.raises(ValueError,match='biológico'):validate_dataset(d)

@pytest.mark.parametrize('day,valid',[('2020-01-30',False),('2020-01-31',True),('2025-01-01',True)])
def test_adoption_minimum_days(day,valid):
    d=minimal_family(adoption=day)
    if valid:validate_dataset(d)
    else:
        with pytest.raises(ValueError):validate_dataset(d)

@pytest.mark.parametrize('mother,child,day,valid',[
    ('2002-01-01','2020-01-01','2020-01-31',True),
    ('2002-01-02','2020-01-01','2020-01-31',False),
    ('1980-01-01','2000-01-01','2017-12-31',True),
    ('1980-01-01','2000-01-01','2018-01-01',False)])
def test_adoption_age_gap_and_eighteenth_birthday(mother,child,day,valid):
    d=minimal_family(mother=mother,child=child,adoption=day)
    if valid:validate_dataset(d)
    else:
        with pytest.raises(ValueError):validate_dataset(d)


def add_union(d,day,a='SYN-PESSOA-000001',b='SYN-PESSOA-000002'):
    aid='SYN-ATO-999998'
    d['atos'].append({'id':aid,'tipo':'uniao_estavel','data_registro':day,'serventia_id':'SYN-SERVENTIA-000001'})
    d['participacoes'] += [{'ato_id':aid,'pessoa_id':p,'papel':'companheiro'} for p in [a,b]]
    d['eventos'].append({'id':'SYN-EVENTO-999998','ato_id':aid,'tipo':'registro_criado','data_evento':day,'descricao':'União sintética.'})

@pytest.mark.parametrize('year,valid',[(1957,False),(1958,True),(2015,True),(2016,False)])
def test_union_minimum_and_maximum_age(year,valid):
    d=minimal_family(mother='1940-01-01',father='1940-01-01',child='1975-01-01')
    add_union(d,f'{year}-01-01')
    if valid:validate_dataset(d)
    else:
        with pytest.raises(ValueError,match='Idade de união'):validate_dataset(d)

@pytest.mark.parametrize('father,valid',[('1965-01-01',True),('1964-12-31',False)])
def test_partner_gap_boundary(father,valid):
    d=minimal_family(father=father);add_union(d,'2000-01-01')
    if valid:validate_dataset(d)
    else:
        with pytest.raises(ValueError,match='Diferença etária'):validate_dataset(d)


def add_sibling(d,birthday):
    pid='SYN-PESSOA-000004';aid='SYN-ATO-000004'
    original=d['pessoas'][2]
    d['pessoas'].append(dict(original,id=pid,data_nascimento=birthday))
    d['atos'].append(dict(d['atos'][2],id=aid,data_registro=birthday))
    d['eventos'].append(dict(d['eventos'][2],id='SYN-EVENTO-000004',ato_id=aid,data_evento=birthday))
    d['participacoes'] += [dict(p,ato_id=aid,pessoa_id=pid if p['papel']=='registrado' else p['pessoa_id']) for p in list(d['participacoes']) if p['ato_id']=='SYN-ATO-000003']
    d['filiacoes'] += [dict(f,filho_id=pid,ato_id=aid,data_inicio=birthday) for f in list(d['filiacoes'])]

@pytest.mark.parametrize('days,valid',[(299,False),(300,True)])
def test_sibling_spacing_boundary(days,valid):
    from datetime import timedelta
    d=minimal_family();add_sibling(d,(date(2020,1,1)+timedelta(days=days)).isoformat())
    if valid:validate_dataset(d)
    else:
        with pytest.raises(ValueError,match='Intervalo entre irmãos'):validate_dataset(d)


def test_known_siblings_cannot_form_union():
    d=minimal_family(mother='1940-01-01',father='1935-01-01',child='1970-01-01')
    add_sibling(d,'1972-01-01')
    add_union(d,'1995-01-01','SYN-PESSOA-000003','SYN-PESSOA-000004')
    with pytest.raises(ValueError,match='parentes conhecidos'):validate_dataset(d)

@pytest.mark.parametrize('death,valid',[('2020-01-01',False),('2020-01-02',True)])
def test_biological_link_requires_living_parent(death,valid):
    d=minimal_family()
    d['atos'].append({'id':'SYN-ATO-000004','tipo':'obito','data_registro':death,'serventia_id':'SYN-SERVENTIA-000001'})
    d['participacoes'].append({'ato_id':'SYN-ATO-000004','pessoa_id':'SYN-PESSOA-000001','papel':'falecido'})
    d['eventos'].append({'id':'SYN-EVENTO-000004','ato_id':'SYN-ATO-000004','tipo':'registro_criado','data_evento':death,'descricao':'Óbito sintético.'})
    if valid:validate_dataset(d)
    else:
        with pytest.raises(ValueError,match='vida dos participantes'):validate_dataset(d)
