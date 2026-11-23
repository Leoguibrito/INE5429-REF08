"""Versioned synthetic populations and transactional PostgreSQL loading."""
from __future__ import annotations
import argparse
from collections import Counter
from contextlib import nullcontext
from datetime import date
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
from typing import Any
from minicic import legacy_data
from minicic.family import (TABLE_COLUMNS as FAMILY_COLUMNS, TABLE_KEYS as FAMILY_KEYS,
                            DATE_FIELDS, canonical_family, generate_family, validate_family,
                            rules_from, population_statistics)
from minicic.demography import source_manifest
from minicic.normalization import normalize_name

DEFAULT_REFERENCE_DATE=legacy_data.DEFAULT_REFERENCE_DATE
GENERATOR_VERSION='2.0.0'
PROFILES=('legado-v1','familiar-v2')
# Historical executors explicitly project these original columns.
TABLE_COLUMNS=legacy_data.TABLE_COLUMNS
TABLE_KEYS=legacy_data.TABLE_KEYS
INSERT_ORDER=(*legacy_data.INSERT_ORDER,'filiacoes')
Dataset=dict[str,list[dict[str,Any]]]


def profile_of(dataset):
    return 'familiar-v2' if 'filiacoes' in dataset else 'legado-v1'


def generate_dataset(size=1000,seed=42,reference_date=DEFAULT_REFERENCE_DATE,*,profile='familiar-v2',rules=None):
    if profile=='legado-v1':
        if rules:raise ValueError('Regras familiares não se aplicam ao legado.')
        return legacy_data.generate_dataset(size,seed,reference_date)
    if profile!='familiar-v2':raise ValueError('Perfil desconhecido.')
    return generate_family(size,seed,reference_date,rules)


def validate_dataset(dataset,*,reference_date=DEFAULT_REFERENCE_DATE,rules=None):
    if not isinstance(dataset,dict):raise ValueError('Base deve ser um objeto.')
    if profile_of(dataset)=='legado-v1':return legacy_data.validate_dataset(dataset)
    return validate_family(dataset,reference_date,rules)


def canonical_hash(dataset,*,reference_date=DEFAULT_REFERENCE_DATE,rules=None):
    validate_dataset(dataset,reference_date=reference_date,rules=rules)
    if profile_of(dataset)=='legado-v1':return legacy_data.canonical_hash(dataset)
    content=json.dumps(canonical_family(dataset),ensure_ascii=False,sort_keys=True,separators=(',',':'))
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


def build_manifest(dataset,*,seed=42,reference_date=DEFAULT_REFERENCE_DATE,rules=None):
    if profile_of(dataset)=='legado-v1':
        return legacy_data.build_manifest(dataset,seed=seed,reference_date=reference_date)
    from dataclasses import asdict
    cfg=rules_from(rules)
    digest=canonical_hash(dataset,reference_date=reference_date,rules=cfg)
    stats=population_statistics(dataset);stats['generation_target_fractions']=list(cfg.generation_targets)
    return {'generator_version':GENERATOR_VERSION,'profile':'familiar-v2','python_version':platform.python_version(),
            'faker_version':version('Faker'),'locale':'pt_BR','seed':seed,'size':len(dataset['pessoas']),
            'reference_date':reference_date.isoformat(),'rules':asdict(cfg),'demography':source_manifest(),
            'counts':{name:len(rows) for name,rows in sorted(dataset.items())},
            'act_counts':dict(sorted(Counter(row['tipo'] for row in dataset['atos']).items())),
            'statistics':stats,'canonical_sha256':digest,
            'canonical_format':'UTF-8 JSON; sorted tables, fields, keys; ISO dates; no operational data'}


def load_dataset(engine,dataset,*,reference_date=DEFAULT_REFERENCE_DATE,rules=None):
    from sqlalchemy import MetaData,select,text
    validate_dataset(dataset,reference_date=reference_date,rules=rules)
    if engine.dialect.name!='postgresql':raise ValueError('A carga requer PostgreSQL; não existe fallback SQLite.')
    columns=FAMILY_COLUMNS if profile_of(dataset)=='familiar-v2' else TABLE_COLUMNS
    expected=canonical_hash(dataset,reference_date=reference_date,rules=rules)
    with (engine.begin() if hasattr(engine,'connect') else nullcontext(engine)) as conn:
        meta=MetaData();meta.reflect(bind=conn,only=list(FAMILY_COLUMNS))
        conn.execute(text('LOCK TABLE pessoas, serventias, atos, participacoes, eventos, filiacoes IN SHARE ROW EXCLUSIVE MODE'))
        if 'filiacoes' not in dataset and conn.execute(text('SELECT EXISTS(SELECT 1 FROM filiacoes)')).scalar_one():
            raise ValueError('Base familiar não pode ser carregada como legado.')
        existing={}
        for name,fields in columns.items():
            table=meta.tables[name]
            existing[name]=[{k:v.isoformat() if k in DATE_FIELDS and isinstance(v,date) else v for k,v in row.items()}
                            for row in conn.execute(select(*(table.c[f] for f in sorted(fields)))).mappings()]
        if any(existing.values()):
            try:matches=canonical_hash(existing,reference_date=reference_date,rules=rules)==expected
            except ValueError as exc:raise ValueError('Base existente incompleta ou inválida; carga cancelada.') from exc
            if not matches:raise ValueError('Base existente diverge da população solicitada; use nova instância ou reset confirmado.')
            normalized=conn.execute(text('SELECT nome, nome_nascimento, nome_nascimento_normalizado FROM pessoas')).mappings()
            if any(row['nome_nascimento_normalizado'] != normalize_name(row['nome_nascimento'] or row['nome']) for row in normalized):
                raise ValueError('Índice derivado de nomes de nascimento diverge do domínio.')
            return False
        for name in INSERT_ORDER:
            if dataset.get(name):
                rows=[{f:date.fromisoformat(v) if f in DATE_FIELDS else v for f,v in row.items()} for row in dataset[name]]
                if name=='pessoas':
                    for row in rows:row['nome_nascimento_normalizado']=normalize_name(row.get('nome_nascimento') or row['nome'])
                conn.execute(meta.tables[name].insert(),rows)
    return True


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    for name in ['generate','load']:
        p=sub.add_parser(name);p.add_argument('--size',type=int,default=1000);p.add_argument('--seed',type=int,default=42)
        p.add_argument('--reference-date',type=date.fromisoformat,default=DEFAULT_REFERENCE_DATE)
        p.add_argument('--profile',choices=PROFILES,default='familiar-v2');p.add_argument('--rules',type=Path)
        p.add_argument('--manifest',type=Path,required=name=='load')
        if name=='generate':p.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(argv)
    try:
        rules=json.loads(args.rules.read_text()) if args.rules else None
        data=generate_dataset(args.size,args.seed,args.reference_date,profile=args.profile,rules=rules)
        manifest=build_manifest(data,seed=args.seed,reference_date=args.reference_date,rules=rules)
        if args.command=='generate':
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
            path=args.manifest or args.output.with_suffix('.manifest.json')
        else:
            from sqlalchemy import create_engine
            engine=create_engine(os.environ['DATABASE_URL'],hide_parameters=True)
            try:loaded=load_dataset(engine,data,reference_date=args.reference_date,rules=rules)
            finally:engine.dispose()
            print(json.dumps({'loaded':loaded,'canonical_sha256':manifest['canonical_sha256']}))
            path=args.manifest
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        return 0
    except (ValueError,TypeError,OSError,KeyError):
        parser.exit(1,'População inválida ou configuração incompleta; nenhum segredo foi exibido.\n')

if __name__=='__main__':raise SystemExit(main())
