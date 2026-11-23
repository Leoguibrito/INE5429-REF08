#!/usr/bin/env python3
"""Offline synthetic diagnosis. Requires an explicit PostgreSQL URL in the environment."""
import argparse
import json
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from minicic.diagnostics import diagnose


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--queries',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--threshold',type=float,default=.55)
    p.add_argument('--campo-nome',choices=['atual','nascimento','todos'],default='atual')
    a=p.parse_args()
    if not .05<=a.threshold<=1:raise ValueError('Limiar inválido.')
    if a.output.exists():raise FileExistsError('Saída preenchida; escolha outro caminho.')
    engine=create_engine(os.environ['DATABASE_URL'],hide_parameters=True)
    if engine.dialect.name!='postgresql':raise ValueError('Diagnóstico requer PostgreSQL.')
    queries=json.loads(a.queries.read_text());records=[]
    try:
        with Session(engine) as session:
            for case in queries['positives']+queries.get('negatives',[]):
                if case.get('target') and not case['target'].startswith('SYN-PESSOA-'):raise ValueError('Somente identificadores sintéticos.')
                records.append({**diagnose(session,case['term'],case.get('target'),threshold=a.threshold,field=a.campo_nome),'stratum':case['stratum']})
    finally:engine.dispose()
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n')
    print('Diagnósticos sintéticos:',len(records))

if __name__=='__main__':
    try:main()
    except Exception:raise SystemExit('Diagnóstico incompleto; confira configuração e dados sintéticos. Detalhes internos omitidos.')
