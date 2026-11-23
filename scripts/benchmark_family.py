#!/usr/bin/env python3
"""HTTP benchmark of an isolated native familiar-v2 instance; no historical results."""
import argparse
import asyncio
from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import httpx
import psutil
from minicic.data import generate_dataset, canonical_hash


def percentile(values, fraction):
    if not values:return None
    values=sorted(values);position=(len(values)-1)*fraction
    low=math.floor(position);high=math.ceil(position)
    return values[low]+(values[high]-values[low])*(position-low)


def summarize(raw,windows,resources):
    result={'rounds':windows,'by_round':{},'status_counts':dict(Counter(str(r['status']) for r in raw)),
        'resources':{},'goals':{'p95_exata_ms':500,'p95_aproximada_ms':1000}}
    for window in windows:
        if window['phase']=='warmup':continue
        by_mode={}
        for mode in ['exata','aproximada']:
            rows=[r for r in raw if r['phase']==window['phase'] and r['mode']==mode]
            elapsed=[r['elapsed_ms'] for r in rows if r['status']==200]
            by_mode[mode]={'requests':len(rows),'success':len(elapsed),'p50_ms':percentile(elapsed,.5),
                'p95_ms':percentile(elapsed,.95),'status_counts':dict(Counter(str(r['status']) for r in rows)),
                'successful_rps':len(elapsed)/window['seconds']}
        result['by_round'][window['phase']]=by_mode
    for group in ['api','postgresql']:
        cpu=[];pss=[];rss=[]
        for row in resources:
            records=[p for p in row['processes'] if p['group']==group]
            for key,dest in [('cpu_percent',cpu),('pss_bytes',pss),('rss_bytes',rss)]:
                if records and all(r[key] is not None for r in records):dest.append(sum(r[key] for r in records))
        result['resources'][group]={'peak_cpu_percent':max(cpu) if cpu else None,
            'mean_cpu_percent':sum(cpu)/len(cpu) if cpu else None,'peak_pss_bytes':max(pss) if pss else None,
            'peak_sum_rss_bytes':max(rss) if rss else None,'complete_cpu_samples':len(cpu),'complete_pss_samples':len(pss)}
    result['latency_goals_met']=all(v['p95_ms'] is not None and v['p95_ms']<=(500 if mode=='exata' else 1000)
        for modes in result['by_round'].values() for mode,v in modes.items())
    result['all_http_200']=bool(raw) and all(r['status']==200 for r in raw)
    return result


async def workload(instance,port,output,sequence):
    state=ROOT/'runtime'/instance
    api=psutil.Process(int((state/'api.pid').read_text()))
    postgres=psutil.Process(int((state/'pgdata/postmaster.pid').read_text().splitlines()[0]))
    cache={};resources=[];raw=[];running=True
    credentials=json.loads((ROOT/'.secrets'/instance/'credentials.json').read_text())
    actors=[f'consulta-{i:02d}' for i in range(1,11)]
    async def monitor():
        deadline=time.monotonic()
        while running:
            sample={'time_ns':time.time_ns(),'processes':[]}
            for group,root in [('api',api),('postgresql',postgres)]:
                try:processes=[root,*root.children(recursive=True)]
                except psutil.Error:processes=[root]
                for process in processes:
                    values={'group':group,'pid':process.pid,'cpu_percent':None,'rss_bytes':None,'pss_bytes':None}
                    try:
                        key=(process.pid,process.create_time());fresh=key not in cache
                        if fresh:cache[key]=process
                        p=cache[key];value=p.cpu_percent();values['cpu_percent']=None if fresh else value
                        values['rss_bytes']=p.memory_info().rss
                        try:values['pss_bytes']=getattr(p.memory_full_info(),'pss',None)
                        except psutil.Error:pass
                    except psutil.Error:pass
                    sample['processes'].append(values)
            sample['host_available_memory_bytes']=psutil.virtual_memory().available
            resources.append(sample);deadline+=1
            await asyncio.sleep(max(0,deadline-time.monotonic()))
    task=asyncio.create_task(monitor());windows=[]
    try:
        async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',timeout=15,trust_env=False) as client:
            async def request(i,phase,scheduled):
                mode='exata' if i%2==0 else 'aproximada';case=sequence[(i//2)%len(sequence)]
                term=case['original'] if mode=='exata' else case['term']
                start=time.perf_counter();started=time.time_ns();error=None
                try:
                    response=await client.get('/api/v1/busca',params={'modo':mode,'termo':term,'limit':20},
                        headers={'Authorization':'Bearer '+credentials[actors[i%10]]})
                    status=response.status_code
                except httpx.HTTPError as exc:status=None;error=type(exc).__name__
                raw.append({'phase':phase,'index':i,'mode':mode,'query_index':(i//2)%len(sequence),
                    'actor_index':i%10,'campo_nome':'atual','status':status,'transport_error':error,
                    'start_ns':started,'end_ns':time.time_ns(),'elapsed_ms':(time.perf_counter()-start)*1000,
                    'scheduling_delay_ms':(start-scheduled)*1000})
            for phase,seconds in [('warmup',30),('round1',120),('round2',120),('round3',120)]:
                start=time.perf_counter();begin=time.time_ns();tasks=[];n=seconds*5
                for i in range(n):
                    when=start+i/5;await asyncio.sleep(max(0,when-time.perf_counter()))
                    tasks.append(asyncio.create_task(request(i,phase,when)))
                await asyncio.gather(*tasks);await asyncio.sleep(max(0,start+seconds-time.perf_counter()))
                elapsed=time.perf_counter()-start
                windows.append({'phase':phase,'seconds':elapsed,'start_ns':begin,'end_ns':time.time_ns(),
                    'requests':n,'effective_rps':n/elapsed})
                (output/'progress.json').write_text(json.dumps({'completed':windows,'finished':False},indent=2)+'\n')
                print('Benchmark:',phase,'concluído',flush=True)
    finally:
        running=False
        try:
            await task
        except asyncio.CancelledError:
            pass
        (output/'http-raw.json').write_text(json.dumps(raw,indent=2)+'\n')
        (output/'resources.json').write_text(json.dumps({'interval_seconds':1,
            'method':'Per-PID CPU % of one logical core; first/unavailable sample null; PSS sums only complete groups; summed RSS double-counts shared memory.',
            'samples':resources},indent=2)+'\n')
    result=summarize(raw,windows,resources)
    result['configuration']={'people':10000,'profile':'familiar-v2','threshold':.55,'rps':5,
        'actors':10,'warmup_seconds':30,'round_seconds':120,'rounds':3,'telemetry':True,
        'campo_nome':'atual','name_history_cost':'birth/all-name latency not measured by this benchmark'}
    (output/'benchmark.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


def run(instance,port,output,sequence):
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    import local_runtime as runtime
    commands=[]
    def local(action):
        args=[sys.executable,str(ROOT/'scripts/local_runtime.py'),action,'--instance',instance,'--port',str(port),
            '--profile','familiar-v2','--size','10000','--threshold','.55']
        result=subprocess.run(args,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        # Runtime emits sanitized summaries, no DSNs or literal credentials.
        (output/(action+'.txt')).write_text(result.stdout)
        commands.append({'command':['python',*args[1:]],'exit_code':result.returncode})
        if result.returncode:raise RuntimeError('Benchmark: execução local incompleta.')
    state=ROOT/'runtime'/instance
    (output/'sequence.json').write_text(json.dumps(sequence,ensure_ascii=False,indent=2)+'\n')
    (output/'hardware.json').write_text(json.dumps({'platform':platform.platform(),'python':platform.python_version(),
        'cpu_logical':psutil.cpu_count(),'cpu_physical':psutil.cpu_count(logical=False),'memory_bytes':psutil.virtual_memory().total,
        'cpu_model':next((line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),None)},indent=2)+'\n')
    result=None
    try:
        local('down')
        telemetry=state/'telemetry'
        if telemetry.exists():telemetry.rename(telemetry.with_name('telemetry-before-'+output.parent.name+'-'+output.name))
        local('up')
        manifest=json.loads((state/'manifest.json').read_text())
        assert manifest['canonical_sha256']==canonical_hash(generate_dataset(10000))
        (output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        result=asyncio.run(workload(instance,port,output,sequence))
    finally:
        local('down')
        (output/'commands.json').write_text(json.dumps(commands,indent=2)+'\n')
        if (state/'telemetry').exists():shutil.copytree(state/'telemetry',output/'telemetry')
    status=json.loads((output/'telemetry/export-status.json').read_text())
    metric_points=[json.loads(line) for f in (output/'telemetry').glob('metrics.jsonl*') for line in f.read_text().splitlines()]
    latest={}
    for point in metric_points:
        if point['name']=='http.requests' and point['attributes'].get('http.route')=='GET /api/v1/busca':
            key=str(point['attributes']['http.response.status_code'])
            if key not in latest or point['time_ns']>latest[key]['time_ns']:latest[key]=point
    total=sum(p['value'] for p in latest.values())
    complete=not status['queue_drops'] and not status['export_failures'] and total==1950
    (output/'telemetry-validation.json').write_text(json.dumps({'export':status,'http_counter':total,
        'http_raw_count':len(json.loads((output/'http-raw.json').read_text())),'valid':complete},indent=2)+'\n')
    if not complete:raise RuntimeError('Medição incompleta: perda ou divergência de telemetria; repetir em nova coleção.')
    if not result['all_http_200']:raise RuntimeError('Benchmark contém falhas/recusas; consulte os registros.')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--instance',default='ext-bench');p.add_argument('--port',type=int,default=8042)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--queries',type=Path,required=True);a=p.parse_args()
    sequence=json.loads(a.queries.read_text())['positives']
    run(a.instance,a.port,a.output,sequence)
