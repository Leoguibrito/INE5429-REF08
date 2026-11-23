"""Instance population selection: new defaults never overwrite existing data."""
from dataclasses import asdict
from datetime import date
import json
from pathlib import Path
from minicic.family import FamilyRules, rules_from

PROFILES=('legado-v1','familiar-v2')


def resolve_population(state: Path, *, profile=None, size=None, seed=None,
                       reference_date=None, rules=None, allow_change=False):
    path=state/'population.json';manifest_path=state/'manifest.json'
    previous=None
    if path.exists():previous=json.loads(path.read_text())
    elif manifest_path.exists():
        m=json.loads(manifest_path.read_text())
        previous={'profile':m.get('profile','legado-v1'),'size':m['size'],'seed':m['seed'],
                  'reference_date':m['reference_date'],'rules':m.get('rules',{})}
    result=dict(previous or {'profile':'familiar-v2','size':1000,'seed':42,'reference_date':'2026-01-01','rules':{}})
    if profile is not None and profile != result['profile'] and rules is None:
        result['rules']={}
    for key,value in [('profile',profile),('size',size),('seed',seed),('reference_date',reference_date),('rules',rules)]:
        if value is not None:result[key]=value.isoformat() if isinstance(value,date) else value
    if result['profile'] not in PROFILES:raise ValueError('Perfil desconhecido.')
    if type(result['size']) is not int or result['size']<1 or type(result['seed']) is not int:raise ValueError('Tamanho ou semente inválidos.')
    parsed=date.fromisoformat(result['reference_date'])
    if result['profile']=='familiar-v2':
        if not 120<=parsed.year<=9800:raise ValueError('Ano familiar inválido.')
        result['rules']=asdict(rules_from(result['rules']))
    else:
        if result['rules']:raise ValueError('Legado não recebe regras familiares.')
        result['rules']={}
    # Normalize JSON list/tuple representations before comparing persisted settings.
    result=json.loads(json.dumps(result))
    if previous and not allow_change:
        old=resolve_defaults(previous)
        if result!=old:raise ValueError('População da instância é diferente. Use nova instância ou reset confirmado.')
    return result


def resolve_defaults(config):
    value=dict(config)
    if value['profile']=='familiar-v2':value['rules']=asdict(rules_from(value.get('rules')))
    return json.loads(json.dumps(value))


def generation_kwargs(config):
    return {'size':config['size'],'seed':config['seed'],'reference_date':date.fromisoformat(config['reference_date']),
            'profile':config['profile'],'rules':config['rules'] or None}


def validation_kwargs(config):
    return {'reference_date':date.fromisoformat(config['reference_date']),'rules':config['rules'] or None}


def manifest_kwargs(config):
    return {'seed':config['seed'],**validation_kwargs(config)}


def population_arguments(config):
    return ['--profile',config['profile'],'--size',str(config['size']),'--seed',str(config['seed']),
            '--reference-date',config['reference_date'],'--rules-json',json.dumps(config['rules'],sort_keys=True)]
