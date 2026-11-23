"""Transactional Compose population reset; called only after its API is stopped."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
from sqlalchemy import create_engine, text
from minicic.data import generate_dataset, load_dataset, build_manifest
from minicic.population import resolve_population, generation_kwargs, validation_kwargs, manifest_kwargs


def reset_population(engine, config):
    # Generate inside the transaction: invalid populations also roll back deletion.
    with engine.begin() as connection:
        connection.execute(text('LOCK TABLE auditoria, filiacoes, eventos, participacoes, atos, serventias, pessoas IN ACCESS EXCLUSIVE MODE'))
        connection.execute(text('TRUNCATE auditoria, filiacoes, eventos, participacoes, atos, serventias, pessoas'))
        dataset=generate_dataset(**generation_kwargs(config))
        load_dataset(connection,dataset,**validation_kwargs(config))
    return build_manifest(dataset,**manifest_kwargs(config))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state',type=Path,required=True);p.add_argument('--confirm',required=True)
    p.add_argument('--profile',required=True);p.add_argument('--size',type=int,required=True)
    p.add_argument('--seed',type=int,required=True);p.add_argument('--reference-date',required=True)
    p.add_argument('--rules-json',required=True);a=p.parse_args()
    if a.confirm!=os.environ.get('MINICIC_INSTANCE'):raise ValueError('Instância incorreta.')
    config=resolve_population(a.state,profile=a.profile,size=a.size,seed=a.seed,
        reference_date=a.reference_date,rules=json.loads(a.rules_json),allow_change=True)
    engine=create_engine(os.environ['DATABASE_URL'],hide_parameters=True)
    try:
        archive=a.state/'resets'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        archive.mkdir(parents=True)
        with engine.connect() as c:
            rows=c.execute(text('SELECT * FROM auditoria ORDER BY horario,id')).mappings()
            (archive/'audit.json').write_text(json.dumps([dict(r) for r in rows],default=str,indent=2)+'\n')
        if (a.state/'telemetry').exists():shutil.copytree(a.state/'telemetry',archive/'telemetry')
        manifest=reset_population(engine,config)
        (a.state/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        (a.state/'population.json').write_text(json.dumps(config,indent=2)+'\n')
        print(json.dumps({'reset':True,'canonical_sha256':manifest['canonical_sha256']}))
    finally:engine.dispose()

if __name__=='__main__':
    try:main()
    except Exception:raise SystemExit('Reset incompleto; transação revertida se não confirmada. Detalhes internos omitidos.')
