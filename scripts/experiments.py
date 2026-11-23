#!/usr/bin/env python3
"""Reproduce Partial 3 with real local PostgreSQL/API; outputs contain no credentials.

Full run: .venv/bin/python scripts/experiments.py
Takes about eight minutes plus setup. Uses instances a:8001, b:8002, avaliacao:8003.
Never writes Partial 2. Destructive resets require explicit --confirm in runtime CLI;
this runner explicitly authorizes ONLY its named development instance a.
"""
from __future__ import annotations
import asyncio
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import httpx
import psutil
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from bootstrap import read_env
from minicic.data import TABLE_COLUMNS, build_manifest, canonical_hash, generate_dataset
from minicic.legacy_data import generate_dataset
from minicic.normalization import normalize_name

OUT = ROOT / 'evidencias/parcial3'


def save(name, content):
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2, default=str) + '\n')


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def command(args, label):
    result = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True)
    # Managed commands only print sanitized summaries; never print env or SQL.
    (OUT / (label + '.txt')).write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError('Comando falhou: ' + label)


def runtime(action, instance, port, size=1000, threshold=.30, label=None):
    args = ['scripts/local_runtime.py', action, '--instance', instance, '--port', str(port),
            '--size', str(size), '--profile', 'legado-v1', '--threshold', str(threshold)]
    if action == 'reset':
        args += ['--confirm', instance]
    command(args, label or (action + '-' + instance))


def admin_url(instance):
    raw = read_env(ROOT / '.secrets' / instance / 'instance.env')['ADMIN_DATABASE_URL']
    return make_url(raw).set(host=None, port=None, query={'host': str(ROOT / 'runtime' / instance), 'port': '55517'}).render_as_string(hide_password=False)


def credentials(instance):
    return json.loads((ROOT / '.secrets' / instance / 'credentials.json').read_text())


def auth(tokens, actor='consulta'):
    return {'Authorization': 'Bearer ' + tokens[actor]}


def snapshot(instance):
    engine = create_engine(admin_url(instance), hide_parameters=True)
    try:
        with engine.connect() as connection:
            data = {name: [{key: value.isoformat() if hasattr(value, 'isoformat') else value
                           for key, value in row.items()} for row in connection.execute(text('SELECT '+', '.join(sorted(TABLE_COLUMNS[name]))+' FROM ' + name)).mappings()]
                    for name in TABLE_COLUMNS}
        return {'counts': {name: len(rows) for name, rows in data.items()}, 'canonical_sha256': canonical_hash(data)}
    finally:
        engine.dispose()


def sets(dataset):
    # Disjoint target IDs, five equally sized strata, seeds fixed before tuning.
    rng = random.Random(308)
    remaining = list(dataset['pessoas'][20:])
    rng.shuffle(remaining)
    output = {}
    for split in ('development', 'holdout'):
        cases = []
        for kind in ['acentos', 'espacos', 'insercao', 'remocao_substituicao', 'transposicao']:
            for i in range(20):
                index = next(j for j, p in enumerate(remaining) if kind != 'acentos' or any(ord(c) > 127 for c in p['nome']))
                person = remaining.pop(index)
                normalized = normalize_name(person['nome'])
                if kind == 'acentos':
                    term = normalized
                elif kind == 'espacos':
                    term = '  ' + '   '.join(person['nome'].split()) + '  '
                elif kind == 'insercao':
                    term = normalized[:2] + 'x' + normalized[2:]
                elif kind == 'remocao_substituicao':
                    term = normalized[:2] + ('' if i % 2 == 0 else 'x') + normalized[3:]
                else:
                    pos = next(j for j in range(len(normalized)-1) if normalized[j] != normalized[j+1] and ' ' not in normalized[j:j+2])
                    term = normalized[:pos] + normalized[pos+1] + normalized[pos] + normalized[pos+2:]
                cases.append({'target': person['id'], 'term': term, 'stratum': kind,
                              'normalization_only': normalize_name(term) == normalized})
        output[split] = cases
    output['negatives'] = ['zzzxqv zzzxqv ' + str(i) for i in range(20)]
    return output


def metrics(records):
    n = len(records)
    return {'n': n, 'Recall@5': sum(0 < x['rank'] <= 5 for x in records) / n,
            'MRR@20': sum(1 / x['rank'] if 0 < x['rank'] <= 20 else 0 for x in records) / n}


def rank_case(connection, case, threshold):
    connection.execute(text("SELECT set_config('pg_trgm.similarity_threshold', :t, true)"), {'t': str(threshold)})
    ids = connection.execute(text('''SELECT id FROM pessoas WHERE nome_normalizado % :q
        AND similarity(nome_normalizado, :q) >= CAST(:t AS real)
        ORDER BY similarity(nome_normalizado, :q) DESC, id LIMIT 20'''),
        {'q': normalize_name(case['term']), 't': threshold}).scalars().all()
    return {'target': case['target'], 'stratum': case['stratum'],
            'rank': ids.index(case['target']) + 1 if case['target'] in ids else 0}


def quality(dataset):
    queries = sets(dataset)
    save('queries.json', queries)
    engine = create_engine(admin_url('avaliacao'), hide_parameters=True)
    grid = []
    with engine.connect() as connection:
        for i in range(1, 21):
            with connection.begin():
                rows = [rank_case(connection, c, i/20) for c in queries['development']]
                grid.append({'threshold': i/20, **metrics(rows)})
        eligible = [x for x in grid if x['Recall@5'] >= .90]
        selected = max(eligible, key=lambda x: x['threshold']) if eligible else max(grid, key=lambda x: (x['Recall@5'], x['MRR@20'], x['threshold']))
        versions = {'postgresql': connection.execute(text('SHOW server_version')).scalar_one(),
                    'pg_trgm': connection.execute(text("SELECT extversion FROM pg_extension WHERE extname='pg_trgm'")).scalar_one()}
    freeze = {'selected_threshold': selected['threshold'], 'development_target_met': bool(eligible),
              'query_sha256': digest(queries), 'dataset_sha256': canonical_hash(dataset),
              'normalizer_sha256': hashlib.sha256((ROOT / 'minicic/normalization.py').read_bytes()).hexdigest(),
              'requirements_sha256': hashlib.sha256((ROOT / 'requirements.lock').read_bytes()).hexdigest(),
              'versions': versions, 'frozen_at_utc': datetime.now(timezone.utc).isoformat()}
    save('development-grid.json', grid)
    save('freeze.json', freeze)  # Written before any holdout request is issued.
    engine.dispose()
    runtime('up', 'avaliacao', 8003, 10000, selected['threshold'], 'apply-frozen-threshold')
    tokens = credentials('avaliacao')
    actors = [f'consulta-{i:02d}' for i in range(1, 11)]
    records, exact = [], []
    expected = defaultdict(list)
    for p in dataset['pessoas']:
        expected[normalize_name(p['nome'])].append(p['id'])
    with httpx.Client(base_url='http://127.0.0.1:8003', trust_env=False, timeout=10) as client:
        for i, case in enumerate(queries['holdout']):
            r = client.get('/api/v1/busca', params={'termo': case['term'], 'modo': 'aproximada', 'limit': 20}, headers=auth(tokens, actors[i%10]))
            r.raise_for_status()
            ids = [x['pessoa_id'] for x in r.json()['items']]
            records.append({**case, 'rank': ids.index(case['target']) + 1 if case['target'] in ids else 0})
        for i, case in enumerate(queries['holdout']):
            name = dataset['pessoas'][int(case['target'].split('-')[-1])-1]['nome']
            r = client.get('/api/v1/busca', params={'termo': name, 'modo': 'exata', 'limit': 50}, headers=auth(tokens, actors[i%10]))
            r.raise_for_status()
            exact.append({'target': case['target'], 'correct': [x['pessoa_id'] for x in r.json()['items']] == sorted(expected[normalize_name(name)])[:50]})
        negatives = []
        for i, term in enumerate(queries['negatives']):
            r = client.get('/api/v1/busca', params={'termo': term, 'modo': 'aproximada'}, headers=auth(tokens, actors[i%10]))
            r.raise_for_status()
            negatives.append({'query_index': i, 'candidates': len(r.json()['items']), 'scores': [x['similaridade'] for x in r.json()['items']]})
        homonyms = client.get('/api/v1/busca', params={'termo': 'Jose da Silva', 'modo': 'aproximada'}, headers=auth(tokens, actors[0])).json()['items']
    result = {'holdout': metrics(records), 'by_stratum': {k: metrics([x for x in records if x['stratum']==k]) for k in sorted({x['stratum'] for x in records})},
              'exact': {'n': len(exact), 'correct': sum(x['correct'] for x in exact)},
              'negatives': {'n': len(negatives), 'with_candidates': sum(x['candidates']>0 for x in negatives)},
              'homonym_ids': [x['pessoa_id'] for x in homonyms if x['nome'] == 'José da Silva']}
    save('quality.json', result)
    save('quality-raw.json', {'positives': records, 'negatives': negatives, 'exact': exact})
    return freeze


def percentile(values, p):
    values = sorted(values)
    position = (len(values)-1)*p
    lo = int(position)
    return values[lo] + (values[min(lo+1, len(values)-1)]-values[lo])*(position-lo)


async def benchmark(threshold):
    # Restart flushes prior experiment spans/counters and clears limiter windows.
    runtime('down', 'avaliacao', 8003, 10000, threshold, 'before-benchmark-down')
    runtime('up', 'avaliacao', 8003, 10000, threshold, 'benchmark-up')
    tokens = credentials('avaliacao')
    actors = [f'consulta-{i:02d}' for i in range(1, 11)]
    state = ROOT / 'runtime/avaliacao'
    api = psutil.Process(int((state / 'api.pid').read_text()))
    pg = psutil.Process(int((state / 'pgdata/postmaster.pid').read_text().splitlines()[0]))
    resources, raw = [], []
    processes = {}
    running = True
    async def monitor():
        while running:
            sample = {'time_ns': time.time_ns(), 'processes': []}
            for group, root in [('api', api), ('postgresql', pg)]:
                for process in [root, *root.children(recursive=True)]:
                    try:
                        if process.pid not in processes:
                            processes[process.pid] = process
                        process = processes[process.pid]
                        memory = process.memory_full_info()
                        sample['processes'].append({'group': group, 'pid': process.pid, 'cpu_percent': process.cpu_percent(),
                            'rss_bytes': memory.rss, 'pss_bytes': getattr(memory, 'pss', None)})
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
            resources.append(sample)
            await asyncio.sleep(1)
    monitor_task = asyncio.create_task(monitor())
    sequence = json.loads((OUT / 'queries.json').read_text())['holdout']
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8003', timeout=10, trust_env=False) as client:
        async def one(index, phase, scheduled):
            mode = 'exata' if index%2 == 0 else 'aproximada'
            case = sequence[(index//2)%len(sequence)]
            term = case['term'] if mode == 'aproximada' else 'José da Silva'
            start = time.perf_counter()
            try:
                response = await client.get('/api/v1/busca', params={'termo': term, 'modo': mode}, headers=auth(tokens, actors[index%10]))
                status = response.status_code
            except httpx.HTTPError:
                status = 0
            raw.append({'phase': phase, 'index': index, 'mode': mode, 'status': status, 'finished_ns': time.time_ns(),
                        'elapsed_ms': (time.perf_counter()-start)*1000, 'scheduling_delay_ms': (start-scheduled)*1000})
        rounds = []
        for phase, n in [('warmup', 150), ('round1', 600), ('round2', 600), ('round3', 600)]:
            start = time.perf_counter()
            begin_ns = time.time_ns()
            tasks = []
            for i in range(n):
                scheduled = start + i/5
                await asyncio.sleep(max(0, scheduled-time.perf_counter()))
                tasks.append(asyncio.create_task(one(i, phase, scheduled)))
            await asyncio.gather(*tasks)
            await asyncio.sleep(max(0, start+n/5-time.perf_counter()))
            duration = time.perf_counter()-start
            rounds.append({'phase': phase, 'start_ns': begin_ns, 'end_ns': time.time_ns(), 'seconds': duration,
                           'requests': n, 'achieved_rps': n/duration})
            print('Benchmark:', phase, 'concluído.', flush=True)
    running = False
    await monitor_task
    save('benchmark-raw.json', raw)
    save('resources.json', {'interval_seconds': 1, 'cpu_unit': '% de um núcleo; primeira amostra por PID não utilizada no resumo',
                            'memory': 'RSS por processo; soma de PSS para evitar dupla contagem de memória compartilhada', 'samples': resources})
    result = {'rounds': rounds, 'by_round': {}, 'status_counts': dict(Counter(x['status'] for x in raw)), 'telemetry_enabled': True}
    for phase in ['round1','round2','round3']:
        result['by_round'][phase] = {}
        for mode in ['exata','aproximada']:
            rows = [x for x in raw if x['phase']==phase and x['mode']==mode]
            times = [x['elapsed_ms'] for x in rows if x['status']==200]
            result['by_round'][phase][mode] = {'requests': len(rows), 'success': len(times),
                'p50_ms': percentile(times,.5) if times else None, 'p95_ms': percentile(times,.95) if times else None}
    result['resource_peak'] = {group: {'pss_bytes': max(sum(p['pss_bytes'] or 0 for p in s['processes'] if p['group']==group) for s in resources),
        'cpu_percent': max(sum(p['cpu_percent'] for p in s['processes'] if p['group']==group) for s in resources[1:])} for group in ['api','postgresql']}
    save('benchmark.json', result)
    runtime('down', 'avaliacao', 8003, 10000, threshold, 'benchmark-down')
    telemetry = state / 'telemetry'
    export = json.loads((telemetry / 'export-status.json').read_text())
    # Cumulative counter snapshots: use differences over each window, never sum snapshots.
    lines = [json.loads(line) for path in sorted(telemetry.glob('metrics.jsonl*')) for line in path.read_text().splitlines()]
    windows = {}
    for phase in ['round1','round2','round3']:
        window = next(x for x in rounds if x['phase']==phase)
        counters = {}
        for boundary in ['start_ns','end_ns']:
            latest = {}
            for row in lines:
                if row['name']=='http.requests' and row['attributes'].get('http.route')=='GET /api/v1/busca' and row['time_ns']<=window[boundary]:
                    key = str(row['attributes']['http.response.status_code'])
                    if key not in latest or latest[key]['time_ns']<row['time_ns']: latest[key]=row
            counters[boundary] = sum(x['value'] for x in latest.values())
        windows[phase] = {'counter_difference': counters['end_ns']-counters['start_ns'],
                          'note': 'Janela SDK de 5 s: fronteiras aproximadas; contagem HTTP é a referência exata.'}
    save('telemetry.json', {'export_status': export, 'benchmark_windows': windows,
                           'valid_export': export['export_failures']==0 and export['queue_drops']==0})
    # Keep representative complete traces and metrics, not hundreds of thousands of repetitive lines.
    traces = [json.loads(line) for p in sorted(telemetry.glob('traces.jsonl*')) for line in p.read_text().splitlines()]
    trace_id = next(x['trace_id'] for x in traces if x['attributes'].get('http.route')=='GET /api/v1/busca')
    save('trace-example.json', [x for x in traces if x['trace_id']==trace_id])
    save('metric-examples.json', lines[-20:])


def isolation():
    runtime('up','a',8001)
    runtime('up','b',8002)
    b_before = snapshot('b')
    b_credentials = hashlib.sha256((ROOT / '.secrets/b/auth.json').read_bytes()).hexdigest()
    rows = []
    for i in range(3):
        runtime('reset','a',8001,label=f'reset-a-{i+1}')
        row = {'cycle':i+1,'a':snapshot('a'),'b':snapshot('b')}
        row['b_preserved'] = row['b']==b_before and hashlib.sha256((ROOT / '.secrets/b/auth.json').read_bytes()).hexdigest()==b_credentials
        rows.append(row)
    with httpx.Client(trust_env=False) as client:
        cross = [client.get('http://127.0.0.1:8001/api/v1/atos',headers=auth(credentials('b'))).status_code,
                 client.get('http://127.0.0.1:8002/api/v1/atos',headers=auth(credentials('a'))).status_code]
    assert all(x['b_preserved'] for x in rows) and len({x['a']['canonical_sha256'] for x in rows})==1 and cross==[401,401]
    save('isolation.json',{'cycles':rows,'cross_credentials_status':cross,'b_before':b_before})
    command(['scripts/demo.py','--credentials','.secrets/a/credentials.json','--output','evidencias/parcial3/demo.json'],'demo-command')
    runtime('down','a',8001,label='flush-demo-a')
    runtime('up','a',8001,label='restore-demo-a')


def privileges():
    from sqlalchemy.exc import DBAPIError
    u = make_url(admin_url('a'))
    values = read_env(ROOT / '.secrets/a/instance.env')
    reader = make_url(values['DATABASE_URL']).set(host=None,port=None,query=dict(u.query))
    engine = create_engine(reader,hide_parameters=True)
    result={}
    probes = {'domain_select': 'SELECT count(*) FROM pessoas', 'domain_update': "UPDATE pessoas SET nome=nome WHERE false",
              'audit_update': 'UPDATE auditoria SET status=status WHERE false', 'audit_delete': 'DELETE FROM auditoria WHERE false',
              'audit_select':'SELECT count(*) FROM auditoria'}
    for key,statement in probes.items():
        try:
            with engine.connect() as connection:
                connection.execute(text(statement))
                result[key]='allowed'
        except DBAPIError:
            result[key]='denied'
    engine.dispose()
    assert result=={'domain_select':'allowed','domain_update':'denied','audit_update':'denied','audit_delete':'denied','audit_select':'allowed'}
    save('privileges.json',result)



def export_tables():
    import csv
    for source, destination, key in [
        ('benchmark-raw.json', 'benchmark.csv', None),
        ('quality-raw.json', 'quality.csv', 'positives'),
        ('development-grid.json', 'development-grid.csv', None)]:
        rows = json.loads((OUT/source).read_text())
        if key:
            rows = rows[key]
        with (OUT/destination).open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    with (OUT/'resources.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['time_ns','group','pid','cpu_percent','rss_bytes','pss_bytes'])
        writer.writeheader()
        for sample in json.loads((OUT/'resources.json').read_text())['samples']:
            for process in sample['processes']:
                writer.writerow({'time_ns':sample['time_ns'], **process})

def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', choices=['all', 'finish'], default='all',
                        help='finish resumes isolation/tests after a completed benchmark without re-tuning')
    args = parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    if args.stage == 'all':
        save('environment.json',{'executed_at_utc':datetime.now(timezone.utc).isoformat(), 'platform':platform.platform(),
            'python':platform.python_version(),'cpu':platform.processor(),'logical_cpus':psutil.cpu_count(),
            'physical_cpus':psutil.cpu_count(logical=False),'memory_bytes':psutil.virtual_memory().total,
            'versions':{p:version(p) for p in ['fastapi','SQLAlchemy','psycopg','Faker','httpx','opentelemetry-sdk','psutil']},
            'source_revision':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
            'working_tree':'modified; implementation not committed by this task', 'docker_validation':'pending daemon permission',
            'commands':['local_runtime.py up/test/reset/down --instance <nome> --port <porta>', 'experiments.py (this runner)', 'demo.py --output evidencias/parcial3/demo.json']})
        dataset=generate_dataset(size=10000)
        save('manifest-10000.json',build_manifest(dataset))
        runtime('up','avaliacao',8003,10000)
        freeze=quality(dataset)
        asyncio.run(benchmark(freeze['selected_threshold']))
    else:
        frozen = json.loads((OUT/'freeze.json').read_text())
        assert frozen['query_sha256'] == digest(json.loads((OUT/'queries.json').read_text()))
        assert frozen['dataset_sha256'] == canonical_hash(generate_dataset(size=10000))
        assert json.loads((OUT/'telemetry.json').read_text())['valid_export']
        assert (OUT/'benchmark.json').is_file()
    isolation()
    privileges()
    runtime('test','a',8001,label='test-command')
    original=json.loads((OUT/'preservacao-inicial.json').read_text())
    preserved={p:Path(ROOT/p).is_file() and hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in original.items()}
    save('preservacao-final.json',{'all_preserved':all(preserved.values()),'files':preserved})
    assert all(preserved.values())
    export_tables()
    print('Experimentos concluídos; resultados em evidencias/parcial3.',flush=True)

if __name__=='__main__':
    main()
