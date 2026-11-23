#!/usr/bin/env python3
"""Consolidation protocol. Real PostgreSQL, isolated instances, immutable run directory.

make partial4 PYTHON=.venv/bin/python
Resume: ... scripts/partial4.py --resume <run-id> (same code/configuration only).
Only <prefix>a/b/eval/falha are operated on; default p4, ports 8011..8014.
"""
from __future__ import annotations
import argparse
import asyncio
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
import csv
import fcntl
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from uuid import uuid4
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))
import httpx
import psutil
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from bootstrap import compose_transport, read_env
from experiments import metrics, percentile, snapshot
from minicic.data import build_manifest, canonical_hash, generate_dataset, load_dataset
from minicic.legacy_data import generate_dataset
from minicic.normalization import normalize_name

THRESHOLD = .55


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def object_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def code_inventory():
    paths = [*ROOT.glob('minicic/*.py'), *ROOT.glob('scripts/*.py'), *ROOT.glob('tests/*.py'),
             *ROOT.glob('migrations/**/*.py'), ROOT/'requirements.lock', ROOT/'requirements.in', ROOT/'Makefile', ROOT/'compose.yaml']
    return {str(p.relative_to(ROOT)):file_hash(p) for p in sorted(paths)}


def historical_inventory():
    paths = [*ROOT.glob('evidencias/parcial2/**/*'), *ROOT.glob('evidencias/parcial3/**/*'),
             *ROOT.glob('Relatorio/*'), ROOT/'PLANO_IMPLEMENTACAO_REF08.md']
    return {str(p.relative_to(ROOT)):file_hash(p) for p in sorted(paths) if p.is_file() and 'parcial4' not in p.name.lower()}


def new_queries(dataset, old_queries, seed=404):
    excluded = {c['target'] for group in ['development', 'holdout'] for c in old_queries[group]}
    remaining = [p for p in dataset['pessoas'][20:] if p['id'] not in excluded]
    random.Random(seed).shuffle(remaining)
    cases = []
    for kind in ['acentos', 'espacos', 'insercao', 'remocao_substituicao', 'transposicao']:
        for i in range(20):
            index = next(j for j,p in enumerate(remaining) if kind!='acentos' or any(ord(c)>127 for c in p['nome']))
            person = remaining.pop(index)
            name = person['nome_normalizado']
            if kind=='acentos': term=name
            elif kind=='espacos': term='  '+'   '.join(person['nome'].split())+'  '
            elif kind=='insercao': term=name[:2]+'x'+name[2:]
            elif kind=='remocao_substituicao': term=name[:2]+('' if i%2==0 else 'x')+name[3:]
            else:
                pos = next(j for j in range(len(name)-1) if name[j]!=name[j+1] and ' ' not in name[j:j+2])
                term=name[:pos]+name[pos+1]+name[pos]+name[pos+2:]
            cases.append({'target':person['id'], 'term':term, 'original':person['nome'],
                          'stratum':kind, 'normalization_only':normalize_name(term)==name})
    return {'seed':seed,'positives':cases,'negatives':['qqqzxv qqqzxv '+str(i) for i in range(20)]}


def readiness_response(client, instance):
    response = client.get('/health/ready')
    return response.status_code==200 and response.headers.get('X-MiniCIC-Instance')==instance


class Protocol:
    def __init__(self, output, prefix='p4', port_base=8011, resume=False):
        if not re.fullmatch('[a-z][a-z0-9-]{0,10}',prefix) or not 1024<=port_base<=65532:
            raise ValueError('Prefixo ou portas inválidos.')
        self.output=Path(output)
        self.instances={k:prefix+s for k,s in [('a','a'),('b','b'),('eval','eval'),('fault','falha')]}
        self.ports={k:port_base+i for i,k in enumerate(self.instances)}
        self.config={'instances':self.instances,'ports':self.ports,'threshold':THRESHOLD,
                     'dataset_seed':42,'new_query_seed':404,'profile_people':10000,
                     'rate_per_second':5,'warmup_seconds':30,'round_seconds':120,'rounds':3}
        current=code_inventory()
        if resume:
            self.state=self.read('run.json')
            if self.state['config']!=self.config or self.state['source_hashes']!=current:
                raise ValueError('Retomada recusada: código ou configuração divergente; inicie nova execução.')
            if self.state['status']=='complete':
                raise ValueError('Execução concluída é imutável; use uma nova execução.')
        else:
            self.output.mkdir(parents=True,exist_ok=False)
            self.state={'run_id':self.output.name,'created_at_utc':datetime.now(timezone.utc).isoformat(),
                        'status':'incomplete','config':self.config,'source_hashes':current,'steps':{}}
            self.save('preservation-before.json',historical_inventory())
            self.save('user-readme-before.json',{'sha256':file_hash(ROOT/'README.md'),
                 'uncommitted_diff':subprocess.check_output(['git','diff','--','README.md'],cwd=ROOT,text=True)})
        self.save('run.json',self.state)
        self.records=[]
        self.counter=max([int(p.name.split('-')[0]) for p in (self.output/'commands').glob('*.txt')] or [0])

    def save(self,name,value):
        path=self.output/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str)+'\n')

    def read(self,name):
        return json.loads((self.output/name).read_text())

    def command(self,args,label):
        started=time.perf_counter()
        result=subprocess.run([sys.executable,*map(str,args)],cwd=ROOT,capture_output=True,text=True)
        # Managed CLIs print only sanitized summaries, never environment variables.
        path=self.output/'commands';path.mkdir(exist_ok=True)
        self.counter+=1
        (path/f'{self.counter:03d}-{label}.txt').write_text(result.stdout+result.stderr)
        with (self.output/'commands.jsonl').open('a') as stream:
            stream.write(json.dumps({'args':list(map(str,args)),'label':label,'return_code':result.returncode,
                                    'seconds':time.perf_counter()-started})+'\n')
        if result.returncode:
            raise RuntimeError('Comando falhou: '+label+'; detalhes sanitizados no diretório da execução.')

    def runtime(self,action,key,size=None,threshold=THRESHOLD):
        size=size or (10000 if key=='eval' else 1000)
        args=['scripts/local_runtime.py',action,'--instance',self.instances[key],'--port',self.ports[key],
              '--size',size,'--profile','legado-v1','--threshold',threshold,'--output',self.output]
        if action=='reset':args+=['--confirm',self.instances[key]]
        self.command(args,action+'-'+key)

    def values(self,key):
        return read_env(ROOT/'.secrets'/self.instances[key]/'instance.env')

    def url(self,key,role='ADMIN_DATABASE_URL'):
        return make_url(self.values(key)[role]).set(host=None,port=None,
            query={'host':str(ROOT/'runtime'/self.instances[key]),'port':'55517'}).render_as_string(hide_password=False)

    def engine(self,key,reader=False):
        return create_engine(self.url(key,'DATABASE_URL' if reader else 'ADMIN_DATABASE_URL'),hide_parameters=True,pool_pre_ping=True)

    def tokens(self,key):
        return json.loads((ROOT/'.secrets'/self.instances[key]/'credentials.json').read_text())

    def headers(self,key,actor='consulta'):
        return {'Authorization':'Bearer '+self.tokens(key)[actor]}

    def client(self,key):
        return httpx.Client(base_url=f'http://127.0.0.1:{self.ports[key]}',trust_env=False,timeout=10)

    def request(self,client,key,path,expected,*,actor='consulta',params=None,label=None):
        headers=self.headers(key,actor) if actor else {}
        response=client.get(path,params=params,headers=headers)
        body=response.json()
        route=path
        if '/atos/SYN-' in route:route='/api/v1/atos/{ato_id}'+('/eventos' if route.endswith('/eventos') else '')
        if '/pessoas/SYN-' in route:route='/api/v1/pessoas/{pessoa_id}/familia'
        self.records.append({'case':label or path,'operation':'GET '+route,'status':response.status_code,
            'expected':expected,'instance':response.headers.get('X-MiniCIC-Instance'),
            'request_id':response.headers.get('X-Request-ID'),
            'error':body.get('error') if isinstance(body,dict) else None})
        if response.status_code!=expected or response.headers.get('X-MiniCIC-Instance')!=self.instances[key]:
            raise RuntimeError('Contrato HTTP divergente: '+(label or route))
        if expected>=400 and (set(body)!={'error','request_id'} or 'SYN-' in response.text):
            raise RuntimeError('Resposta de erro não minimizada.')
        return response

    def step(self,name,fn):
        if self.state['steps'].get(name,{}).get('status')=='complete':
            print('Retomada: etapa já concluída:',name,flush=True);return
        start=time.perf_counter()
        self.state['steps'][name]={'status':'running'};self.save('run.json',self.state)
        print('Iniciando:',name,flush=True)
        try:
            fn()
        except BaseException as exc:
            self.state['steps'][name]={'status':'failed','seconds':time.perf_counter()-start,'error_class':type(exc).__name__}
            self.save('run.json',self.state)
            raise
        self.state['steps'][name]={'status':'complete','seconds':time.perf_counter()-start}
        self.save('run.json',self.state)
        print('Concluído:',name,flush=True)

    def setup(self):
        environment={'time_utc':datetime.now(timezone.utc).isoformat(),'platform':platform.platform(),
            'python':platform.python_version(),'logical_cpus':psutil.cpu_count(),'physical_cpus':psutil.cpu_count(logical=False),
            'memory_bytes':psutil.virtual_memory().total,'cpu_model':next((line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),'unavailable'),
            'versions':{p:version(p) for p in ['fastapi','SQLAlchemy','psycopg','Faker','httpx','opentelemetry-sdk','psutil']},
            'revision':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
            'git_status':subprocess.check_output(['git','status','--short'],cwd=ROOT,text=True),
            'docker_runtime':'not validated; daemon permission unavailable'}
        self.save('environment.json',environment)
        for key in self.instances:
            self.runtime('up',key)
        engine=self.engine('eval')
        try:
            with engine.connect() as connection:
                environment['postgresql']=connection.execute(text('SHOW server_version')).scalar_one()
                environment['pg_trgm']=connection.execute(text("SELECT extversion FROM pg_extension WHERE extname='pg_trgm'")).scalar_one()
                environment['postgres_listen_addresses']=connection.execute(text('SHOW listen_addresses')).scalar_one()
        finally:engine.dispose()
        environment['host_load_average']=psutil.getloadavg()
        self.save('environment.json',environment)
        self.save('manifest-10000.json',build_manifest(generate_dataset(size=10000)))
        env=compose_transport(self.values('a'))
        result=subprocess.run(['docker','compose','--env-file',str(ROOT/'.secrets'/self.instances['a']/'instance.env'),
            '--project-name',env['COMPOSE_PROJECT_NAME'],'config','--quiet'],cwd=ROOT,env={**os.environ,**env},capture_output=True)
        self.save('docker.json',{'configuration_valid':result.returncode==0,'execution':'not performed'})
        if result.returncode:raise RuntimeError('Configuração Compose inválida.')

    def tests(self):
        self.runtime('test','a')
        suite=ET.parse(self.output/'pytest.xml').getroot().find('testsuite')
        result={k:int(suite.attrib[k]) for k in ['tests','failures','errors','skipped']}
        self.save('tests.json',result)
        if result['failures'] or result['errors'] or result['skipped']:raise RuntimeError('Suíte incompleta ou com falhas.')

    def failures(self):
        key='fault';before=snapshot(self.instances[key]);engine=self.engine(key)
        pidfile=ROOT/'runtime'/self.instances[key]/'api.pid'
        pid=pidfile.read_text();timings={}
        with self.client(key) as client:
            try:
                self.request(client,key,'/health/ready',200,actor=None)
                self.runtime('db-down',key)
                self.request(client,key,'/health/live',200,actor=None,label='process_alive_without_database')
                self.request(client,key,'/health/ready',503,actor=None,label='ready_without_database')
                self.request(client,key,'/api/v1/atos',401,actor=None,label='unauthenticated_stays_refused_during_outage')
                for path in ['/api/v1/atos','/api/v1/atos/SYN-ATO-000001','/api/v1/atos/SYN-ATO-000001/eventos','/api/v1/busca','/api/v1/auditoria','/api/v1/pessoas/SYN-PESSOA-000001/familia']:
                    self.request(client,key,path,503,actor='auditoria' if path.endswith('auditoria') else 'consulta',
                                 params={'termo':'José da Silva'} if path.endswith('busca') else None,label='database_down')
            finally:
                self.runtime('db-up',key)
            start=time.perf_counter()
            while not readiness_response(client,self.instances[key]):
                if time.perf_counter()-start>30:raise RuntimeError('Recuperação excedeu 30 segundos.')
                time.sleep(.25)
            self.request(client,key,'/api/v1/atos',200,label='recovered_without_api_restart')
            timings['database_recovery_seconds']=time.perf_counter()-start
            if pidfile.read_text()!=pid:raise RuntimeError('API reiniciou durante recuperação do banco.')
            try:
                with engine.begin() as connection:connection.execute(text('REVOKE INSERT ON auditoria FROM minicic_reader'))
                self.request(client,key,'/health/live',200,actor=None)
                self.request(client,key,'/health/ready',503,actor=None,label='audit_insert_revoked')
                for path in ['/api/v1/atos','/api/v1/atos/SYN-ATO-000001','/api/v1/atos/SYN-ATO-000001/eventos','/api/v1/busca','/api/v1/auditoria','/api/v1/pessoas/SYN-PESSOA-000001/familia']:
                    self.request(client,key,path,503,actor='auditoria' if path.endswith('auditoria') else 'consulta',
                                 params={'termo':'José da Silva'} if path.endswith('busca') else None,label='audit_failure_blocks_data')
            finally:
                with engine.begin() as connection:connection.execute(text('GRANT INSERT ON auditoria TO minicic_reader'))
            self.request(client,key,'/health/ready',200,actor=None,label='audit_permission_restored')
            self.request(client,key,'/api/v1/atos',200,label='consultation_after_permission_restore')
        from copy import deepcopy
        dataset=generate_dataset();broken=deepcopy(dataset);broken['pessoas'][0]['nome_normalizado']='invalid'
        rolled_back=False
        try:
            with engine.begin() as connection:
                connection.execute(text('TRUNCATE filiacoes, eventos, participacoes, atos, serventias, pessoas'))
                load_dataset(connection,broken)
        except ValueError:rolled_back=True
        engine.dispose()
        after=snapshot(self.instances[key])
        if not rolled_back or before!=after:raise RuntimeError('Rollback não preservou domínio.')
        self.save('failures.json',{'database_stop':'real pg_ctl fast stop','audit_failure':'real privilege revocation',
            'api_pid_unchanged':pidfile.read_text()==pid,'timings':timings,'domain_before':before,'domain_after':after,
            'invalid_reset_rolled_back':rolled_back,'exporter_failure':'controlled injection in pytest; test_failed_telemetry_export_does_not_block_data',
            'records':self.records})

    def startup_checks(self):
        import local_runtime as runtime_module
        rejected=False
        try:runtime_module.ensure_port_free(self.ports['a'])
        except RuntimeError:rejected=True
        if not rejected:raise RuntimeError('Porta ocupada não foi rejeitada.')
        key='fault';pidfile=ROOT/'runtime'/self.instances[key]/'api.pid'
        before=pidfile.read_text()
        try:
            self.runtime('up',key,threshold=.30)
            changed=pidfile.read_text()!=before
        finally:self.runtime('up',key)
        auth=ROOT/'.secrets'/self.instances[key]/'auth.json';original=auth.read_bytes();before=pidfile.read_text()
        try:
            auth.write_bytes(original+b'\n')
            self.runtime('up',key)
            auth_restarted=pidfile.read_text()!=before
        finally:
            auth.write_bytes(original)
            self.runtime('up',key)
        if not changed or not auth_restarted:raise RuntimeError('Reinício por configuração/credenciais não ocorreu.')
        with self.client(key) as client:
            self.request(client,key,'/health/ready',200,actor=None,label='instance_identity_after_restart')
        self.save('startup.json',{'occupied_port_rejected':rejected,'config_change_restarted_api':changed,
            'auth_file_change_restarted_api':auth_restarted,'auth_file_restored':file_hash(auth)==hashlib.sha256(original).hexdigest(),
            'source_fingerprint':'verified by test_startup_fingerprint_detects_code_and_credential_changes',
            'instance_header':self.instances[key]})

    def privileges(self):
        from sqlalchemy.exc import DBAPIError
        engine=self.engine('a',reader=True);results={}
        probes={'domain_read':'SELECT count(*) FROM pessoas','audit_read':'SELECT count(*) FROM auditoria',
            'domain_update':'UPDATE pessoas SET nome=nome WHERE false',
            'audit_update':'UPDATE auditoria SET status=status WHERE false','audit_delete':'DELETE FROM auditoria WHERE false',
            'audit_insert':'INSERT INTO auditoria SELECT * FROM auditoria WHERE false'}
        try:
            for label,statement in probes.items():
                try:
                    with engine.connect() as connection:connection.execute(text(statement))
                    results[label]='allowed'
                except DBAPIError:results[label]='denied'
            with engine.connect() as connection:
                flags=connection.execute(text('SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication FROM pg_roles WHERE rolname=current_user')).mappings().one()
                results['elevated_role_flags']=dict(flags)
        finally:engine.dispose()
        expected={'domain_read':'allowed','audit_read':'allowed','domain_update':'denied','audit_update':'denied','audit_delete':'denied','audit_insert':'allowed'}
        if any(results[k]!=v for k,v in expected.items()) or any(flags.values()):raise RuntimeError('Privilégio excessivo ou ausente na API.')
        self.save('privileges.json',results)

    def contracts(self):
        self.records=[]
        key='a'
        # Independent role dedicated to quota test; no assumption about previous actors.
        self.runtime('down',key);self.runtime('up',key)
        routes=[('/api/v1/atos',None),('/api/v1/atos/SYN-ATO-000001',None),
                ('/api/v1/atos/SYN-ATO-000001/eventos',None),('/api/v1/busca',{'termo':'José da Silva'}),('/api/v1/auditoria',None),('/api/v1/pessoas/SYN-PESSOA-000001/familia',None)]
        with self.client(key) as client:
            for path,params in routes:
                auditor=path.endswith('auditoria')
                actor='auditoria' if auditor else 'consulta'
                self.request(client,key,path,200,actor=actor,params=params)
                self.request(client,key,path,401,actor=None,params=params)
                self.request(client,key,path,403,actor='consulta' if auditor else 'auditoria',params=params)
                if path not in ['/api/v1/atos/SYN-ATO-000001','/api/v1/pessoas/SYN-PESSOA-000001/familia']:
                    self.request(client,key,path,422,actor=actor,params={**(params or {}),'limit':51})
            for path in ['/api/v1/atos/SYN-ATO-999999','/api/v1/atos/SYN-ATO-999999/eventos','/api/v1/pessoas/SYN-PESSOA-999999/familia']:
                self.request(client,key,path,404)
            marker='MARCADOR_PRIVADO_PARCIAL_QUATRO'
            self.request(client,key,'/api/v1/busca',200,params={'termo':marker},label='minimization_marker')
            response=self.request(client,key,'/api/v1/busca',200,params={'termo':"x' OR '1'='1"},label='parameterized_injection_probe')
            if response.json()['items']:raise RuntimeError('Consulta de injeção retornou domínio.')
        # Restart this run's API so quota evidence does not depend on prior requests.
        self.runtime('down',key);self.runtime('up',key)
        with self.client(key) as client:
            quota=[]
            for _ in range(60):
                quota.append(self.request(client,key,'/api/v1/atos',200,actor='consulta-10',params={'limit':1},label='quota_accepted').status_code)
                self.request(client,key,'/api/v1/auditoria',200,actor='auditoria',params={'limit':1},label='audit_quota_accepted')
            refused=[]
            for path,params in routes:
                actor='auditoria' if path.endswith('auditoria') else 'consulta-10'
                r=self.request(client,key,path,429,actor=actor,params=params,label='shared_quota_refusal')
                refused.append({'operation':path,'retry_after':int(r.headers['Retry-After'])})
            retry=max(row['retry_after'] for row in refused);start=time.perf_counter()
            time.sleep(retry+.1)
            self.request(client,key,'/api/v1/atos',200,actor='consulta-10',label='quota_recovered')
            self.request(client,key,'/api/v1/auditoria',200,actor='auditoria',label='audit_quota_recovered')
            self.save('quota.json',{'accepted_consulta':len(quota),'accepted_auditoria':60,'refused':refused,
                'retry_after':retry,'actual_wait_seconds':time.perf_counter()-start,'recovery':200})
            schema=client.get('/openapi.json').json()
        documented={'GET '+path for path,ops in schema['paths'].items() if 'get' in ops}
        all_records=self.records+self.read('failures.json')['records']
        matrix={op:sorted({row['status'] for row in all_records if row['operation']==op}) for op in sorted(documented)}
        for op in documented:
            expected={200} if op.endswith('/health/live') else ({200,503} if op.endswith('/health/ready') else {200,401,403,429,503})
            if not expected<=set(matrix[op]):raise RuntimeError('Cobertura de operação incompleta: '+op)
        self.save('contracts.json',{'operation_count':len(documented),'coverage':1.0,'matrix':matrix,
            'not_applicable':{'GET /health/live':'Process-only probe; database failures do not change its response',
                              '404':'Individual act, event and family operations address potentially absent resources'},'records':all_records})
        self.command(['scripts/demo.py','--base-url',f'http://127.0.0.1:{self.ports[key]}','--credentials',ROOT/'.secrets'/self.instances[key]/'credentials.json','--output',self.output/'demo.json'],'demo')

    def quality(self):
        dataset=generate_dataset(size=10000);old=json.loads((ROOT/'evidencias/parcial3/queries.json').read_text())
        queries=new_queries(dataset,old)
        frozen={'threshold':THRESHOLD,'normalizer_sha256':file_hash(ROOT/'minicic/normalization.py'),
            'api_sha256':file_hash(ROOT/'minicic/api.py'),'dataset_sha256':canonical_hash(dataset),
            'requirements_sha256':file_hash(ROOT/'requirements.lock'),'queries_sha256':object_hash(queries),
            'previous_queries_sha256':object_hash(old),'seed':404,'before_evaluation_utc':datetime.now(timezone.utc).isoformat()}
        self.save('queries.json',queries);self.save('freeze.json',frozen)
        tokens=self.tokens('eval');actors=[f'consulta-{i:02d}' for i in range(1,11)]
        names={p['id']:p['nome'] for p in dataset['pessoas']}
        expected=defaultdict(list)
        for p in dataset['pessoas']:expected[p['nome_normalizado']].append(p['id'])
        outputs={};counter=0
        with self.client('eval') as client:
            for group,cases in [('regression-development',old['development']),('regression-holdout',old['holdout']),('new-holdout',queries['positives'])]:
                records=[]
                for case in cases:
                    response=client.get('/api/v1/busca',params={'termo':case['term'],'modo':'aproximada','limit':20},
                        headers={'Authorization':'Bearer '+tokens[actors[counter%10]]});counter+=1
                    response.raise_for_status();ids=[x['pessoa_id'] for x in response.json()['items']]
                    records.append({'target':case['target'],'stratum':case['stratum'],'rank':ids.index(case['target'])+1 if case['target'] in ids else 0})
                outputs[group]={'metrics':metrics(records),'by_stratum':{kind:metrics([r for r in records if r['stratum']==kind]) for kind in sorted({r['stratum'] for r in records})},'raw':records}
            exact=[]
            for case in queries['positives']:
                response=client.get('/api/v1/busca',params={'termo':names[case['target']],'modo':'exata','limit':50},
                    headers={'Authorization':'Bearer '+tokens[actors[counter%10]]});counter+=1;response.raise_for_status()
                exact.append({'target':case['target'],'correct':[p['pessoa_id'] for p in response.json()['items']]==sorted(expected[normalize_name(names[case['target']])])[:50]})
            negatives=[]
            for term in queries['negatives']:
                response=client.get('/api/v1/busca',params={'termo':term,'modo':'aproximada'},
                    headers={'Authorization':'Bearer '+tokens[actors[counter%10]]});counter+=1;response.raise_for_status()
                negatives.append({'candidates':len(response.json()['items'])})
        result={group:{k:v for k,v in data.items() if k!='raw'} for group,data in outputs.items()}
        result['exact']={'n':len(exact),'correct':sum(r['correct'] for r in exact)}
        result['negative']={'n':len(negatives),'with_candidates':sum(r['candidates']>0 for r in negatives)}
        self.save('quality.json',result);self.save('quality-raw.json',{'groups':outputs,'exact':exact,'negatives':negatives})
        if file_hash(ROOT/'minicic/normalization.py')!=frozen['normalizer_sha256']:raise RuntimeError('Normalizador alterado durante avaliação.')

    async def benchmark(self):
        key='eval';self.runtime('down',key)
        telemetry=ROOT/'runtime'/self.instances[key]/'telemetry'
        if telemetry.exists():telemetry.rename(telemetry.with_name('telemetry-before-benchmark-'+self.output.name+'-'+uuid4().hex[:6]))
        self.runtime('up',key)
        state=ROOT/'runtime'/self.instances[key]
        api=psutil.Process(int((state/'api.pid').read_text()));pg=psutil.Process(int((state/'pgdata/postmaster.pid').read_text().splitlines()[0]))
        resources=[];raw=[];cached={};running=True
        async def monitor():
            while running:
                row={'time_ns':time.time_ns(),'processes':[]}
                for group,root in [('api',api),('postgresql',pg)]:
                    for process in [root,*root.children(recursive=True)]:
                        try:
                            first=process.pid not in cached
                            if first:cached[process.pid]=process
                            process=cached[process.pid]
                            try:pss=getattr(process.memory_full_info(),'pss',None)
                            except psutil.AccessDenied:pss=None
                            row['processes'].append({'group':group,'pid':process.pid,'cpu_percent':None if first else process.cpu_percent(),
                                'rss_bytes':process.memory_info().rss,'pss_bytes':pss})
                            if first:process.cpu_percent()
                        except (psutil.NoSuchProcess,psutil.AccessDenied):
                            row['processes'].append({'group':group,'pid':process.pid,'cpu_percent':None,'rss_bytes':None,'pss_bytes':None})
                row['host_load_average']=psutil.getloadavg()
                row['host_available_memory_bytes']=psutil.virtual_memory().available
                resources.append(row);await asyncio.sleep(1)
        task=asyncio.create_task(monitor());tokens=self.tokens(key);actors=[f'consulta-{i:02d}' for i in range(1,11)]
        sequence=self.read('queries.json')['positives'];rounds=[]
        async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{self.ports[key]}',trust_env=False,timeout=10) as client:
            async def request(i,phase,scheduled):
                mode='exata' if i%2==0 else 'aproximada';case=sequence[(i//2)%100]
                term=case['original'] if mode=='exata' else case['term']
                start=time.perf_counter();started=time.time_ns()
                try:
                    response=await client.get('/api/v1/busca',params={'modo':mode,'termo':term,'limit':20},
                        headers={'Authorization':'Bearer '+tokens[actors[i%10]]})
                    status=response.status_code
                except httpx.HTTPError:status=0
                raw.append({'phase':phase,'index':i,'mode':mode,'query_index':(i//2)%100,'status':status,'started_ns':started,
                    'finished_ns':time.time_ns(),'elapsed_ms':(time.perf_counter()-start)*1000,'scheduling_delay_ms':(start-scheduled)*1000})
            try:
                for phase,n in [('warmup',150),('round1',600),('round2',600),('round3',600)]:
                    start=time.perf_counter();begin=time.time_ns();tasks=[]
                    for i in range(n):
                        scheduled=start+i/5;await asyncio.sleep(max(0,scheduled-time.perf_counter()))
                        tasks.append(asyncio.create_task(request(i,phase,scheduled)))
                    await asyncio.gather(*tasks);await asyncio.sleep(max(0,start+n/5-time.perf_counter()))
                    seconds=time.perf_counter()-start
                    rounds.append({'phase':phase,'start_ns':begin,'end_ns':time.time_ns(),'seconds':seconds,'requests':n,'rps':n/seconds})
                    print('Benchmark concluído:',phase,flush=True)
            finally:
                running=False;await task
        summary={'rounds':rounds,'by_round':{},'status_counts':dict(Counter(r['status'] for r in raw)),'resources':{},
                 'workload':'100 distinct exact targets; corresponding perturbed names for approximate; same sequence each round'}
        for phase in ['round1','round2','round3']:
            summary['by_round'][phase]={}
            for mode in ['exata','aproximada']:
                rows=[r for r in raw if r['phase']==phase and r['mode']==mode];times=[r['elapsed_ms'] for r in rows if r['status']==200]
                summary['by_round'][phase][mode]={'requests':len(rows),'success':len(times),
                    'p50_ms':percentile(times,.5) if times else None,'p95_ms':percentile(times,.95) if times else None}
        for group in ['api','postgresql']:
            pss=[];cpu=[]
            for sample in resources:
                processes=[p for p in sample['processes'] if p['group']==group]
                if processes and all(p['pss_bytes'] is not None for p in processes):pss.append(sum(p['pss_bytes'] for p in processes))
                if processes and all(p['cpu_percent'] is not None for p in processes):cpu.append(sum(p['cpu_percent'] for p in processes))
            summary['resources'][group]={'peak_pss_bytes':max(pss) if pss else None,'peak_cpu_percent':max(cpu) if cpu else None}
        self.save('benchmark.json',summary);self.save('benchmark-raw.json',raw)
        self.save('resources.json',{'interval_seconds':1,'cpu_unit':'percent of one CPU; first sample per PID null',
            'memory':'PSS aggregate only when all samples available; RSS per process; missing is null','samples':resources})
        self.runtime('down',key)
        shutil.copytree(telemetry,self.output/'telemetry')
        export=json.loads((telemetry/'export-status.json').read_text())
        if export['queue_drops'] or export['export_failures']:raise RuntimeError('Exportação de benchmark incompleta; repetir em nova execução.')
        points=[json.loads(line) for path in telemetry.glob('metrics.jsonl*') for line in path.read_text().splitlines()]
        windows={}
        for window in rounds[1:]:
            bounds=[]
            for boundary in ['start_ns','end_ns']:
                latest={}
                for point in points:
                    if point['name']=='http.requests' and point['attributes'].get('http.route')=='GET /api/v1/busca' and point['time_ns']<=window[boundary]:
                        status=point['attributes']['http.response.status_code']
                        if status not in latest or latest[status]['time_ns']<point['time_ns']:latest[status]=point
                bounds.append(sum(r['value'] for r in latest.values()))
            windows[window['phase']]={'counter_difference':bounds[1]-bounds[0],'alignment':'periodic five-second export; HTTP is exact reference'}
        self.save('telemetry.json',{'export':export,'windows':windows,'valid':True})

    def isolation(self):
        before=snapshot(self.instances['b']);auth_hash=file_hash(ROOT/'.secrets'/self.instances['b']/'auth.json')
        keep=threading.Event();failures=[];responses=[]
        def monitor():
            with self.client('b') as client:
                while not keep.is_set():
                    try:
                        r=client.get('/api/v1/atos',params={'limit':1},headers=self.headers('b','consulta-09'))
                        responses.append(r.status_code)
                        if r.status_code!=200:failures.append(r.status_code)
                    except httpx.HTTPError:failures.append(0)
                    keep.wait(.4)
        thread=threading.Thread(target=monitor);thread.start();cycles=[]
        try:
            for cycle in range(3):
                start=time.perf_counter();self.runtime('reset','a')
                row={'cycle':cycle+1,'seconds':time.perf_counter()-start,'a':snapshot(self.instances['a']),
                     'b':snapshot(self.instances['b']),'b_credentials_unchanged':file_hash(ROOT/'.secrets'/self.instances['b']/'auth.json')==auth_hash}
                cycles.append(row)
        finally:keep.set();thread.join(timeout=15)
        with self.client('a') as a,self.client('b') as b:
            cross=[a.get('/api/v1/atos',headers=self.headers('b')).status_code,b.get('/api/v1/atos',headers=self.headers('a')).status_code]
        expected=canonical_hash(generate_dataset())
        if failures or not responses or cross!=[401,401] or any(row['a']['canonical_sha256']!=expected or row['b']!=before or not row['b_credentials_unchanged'] for row in cycles):
            raise RuntimeError('Isolamento ou reset falhou.')
        self.save('isolation.json',{'cycles':cycles,'b_responses_during_reset':responses,'b_failures':failures,'cross_statuses':cross})

    def cleanup(self):
        errors=[]
        for key in self.instances:
            engine=self.engine(key) if (ROOT/'.secrets'/self.instances[key]/'instance.env').is_file() else None
            if engine:
                try:
                    with engine.connect() as connection:
                        rows=connection.execute(text('SELECT * FROM auditoria ORDER BY horario,id')).mappings().all()
                        self.save('audit/'+key+'.json',[dict(row) for row in rows])
                except Exception:
                    # May be unavailable after an interrupted benchmark; cleanup still proceeds.
                    pass
                finally:engine.dispose()
        for key in self.instances:
            try:self.runtime('down',key)
            except Exception:errors.append(key)
        self.save('cleanup.json',{'stopped_instances':list(self.instances.values()),'errors':errors})
        return not errors

    def finalize(self):
        if code_inventory()!=self.state['source_hashes']:
            raise RuntimeError('Código mudou durante a execução; evidência não consolidada.')
        before=self.read('preservation-before.json')
        preserved={p:(ROOT/p).is_file() and file_hash(ROOT/p)==digest for p,digest in before.items()}
        self.save('preservation-after.json',{'all_preserved':all(preserved.values()),'files':preserved})
        if not all(preserved.values()):raise RuntimeError('Arquivos históricos alterados.')
        frozen=self.read('freeze.json');queries=self.read('queries.json')
        if frozen['queries_sha256']!=object_hash(queries) or frozen['normalizer_sha256']!=file_hash(ROOT/'minicic/normalization.py') or frozen['api_sha256']!=file_hash(ROOT/'minicic/api.py') or frozen['requirements_sha256']!=file_hash(ROOT/'requirements.lock'):
            raise RuntimeError('Congelamento divergente.')
        secrets=[]
        for file in (ROOT/'.secrets').glob('*/credentials.json'):secrets.extend(json.loads(file.read_text()).values())
        for file in (ROOT/'.secrets').glob('*/instance.env'):
            secrets.extend(line.split('=',1)[1] for line in file.read_text().splitlines() if line.startswith(('POSTGRES_PASSWORD=','MINICIC_READER_PASSWORD=')))
        for file in self.output.rglob('*'):
            if file.is_file() and any(secret.encode() in file.read_bytes() for secret in secrets if len(secret)>=20):raise RuntimeError('Segredo detectado; saída pública rejeitada.')
        marker=b'MARCADOR_PRIVADO_PARCIAL_QUATRO'
        operation_files=[*(ROOT/'runtime'/self.instances['a']/'telemetry').glob('*.jsonl*'),*self.output.glob('telemetry/*.jsonl*'),*self.output.glob('resets/**/*.json*'),*self.output.glob('audit/*.json')]
        operation_files += [ROOT/'runtime'/instance/name for instance in self.instances.values() for name in ['api.log','postgres.log']]
        if any(marker in p.read_bytes() for p in operation_files if p.is_file()):raise RuntimeError('Termo encontrado em registro operacional.')
        quality=self.read('quality.json');benchmark=self.read('benchmark.json')
        goals={'exact_correct':quality['exact']['correct']==quality['exact']['n'],
            'recall_at_5':quality['new-holdout']['metrics']['Recall@5']>=.90,
            'p95_exact':all(row['exata']['p95_ms'] is not None and row['exata']['p95_ms']<=500 for row in benchmark['by_round'].values()),
            'p95_approximate':all(row['aproximada']['p95_ms'] is not None and row['aproximada']['p95_ms']<=1000 for row in benchmark['by_round'].values())}
        goals['benchmark_http_success']=all(int(code)==200 for code in benchmark['status_counts'])
        self.save('acceptance.json',{'tests':self.read('tests.json'),'goals':goals,'all_goals_met':all(goals.values()),
            'functional_acceptance':all(int(code)==200 for code in benchmark['status_counts']),'operation_coverage':self.read('contracts.json')['coverage'],
            'history_preserved':True,'secrets_scan':'passed','telemetry_valid':self.read('telemetry.json')['valid'],
            'physical_failures_and_recovery':'passed','startup_and_role_checks':'passed','cleanup':self.read('cleanup.json')})
        for source,key in [('benchmark-raw.json',None),('quality-raw.json','exact')]:
            rows=self.read(source);rows=rows[key] if key else rows
            with (self.output/source.replace('.json','.csv')).open('w',newline='') as stream:
                writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
        with (self.output/'resources.csv').open('w',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=['time_ns','group','pid','cpu_percent','rss_bytes','pss_bytes']);writer.writeheader()
            for sample in self.read('resources.json')['samples']:
                for process in sample['processes']:writer.writerow({'time_ns':sample['time_ns'],**process})
        with (self.output/'quality-new.csv').open('w',newline='') as stream:
            rows=self.read('quality-raw.json')['groups']['new-holdout']['raw']
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)

    def execute(self):
        try:
            if getattr(self,'resuming',False):
                for key in self.instances:self.runtime('up',key)
            for name,fn in [('setup',self.setup),('tests',self.tests),('failures',self.failures),('startup',self.startup_checks),('privileges',self.privileges),('contracts',self.contracts),('quality',self.quality),
                            ('benchmark',lambda:asyncio.run(self.benchmark())),('isolation',self.isolation)]:
                # Resuming after cleanup requires services again, but not re-running measured stages.
                self.step(name,fn)
        except BaseException as exc:
            self.state['status']='incomplete';self.state['error_class']=type(exc).__name__
            self.save('run.json',self.state);raise
        finally:
            clean=self.cleanup()
        if not clean:raise RuntimeError('Limpeza incompleta.')
        self.finalize()
        self.state['status']='complete';self.state['completed_at_utc']=datetime.now(timezone.utc).isoformat();self.save('run.json',self.state)
        files=[p for p in self.output.rglob('*') if p.is_file() and p.name!='artifact-hashes.json']
        self.save('artifact-hashes.json',{str(p.relative_to(self.output)):file_hash(p) for p in files})
        print('Execução concluída:',self.output.relative_to(ROOT),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-root',type=Path,default=ROOT/'evidencias/parcial4')
    group=parser.add_mutually_exclusive_group();group.add_argument('--run-id');group.add_argument('--resume')
    parser.add_argument('--prefix',default='p4');parser.add_argument('--port-base',type=int,default=8011)
    args=parser.parse_args();run_id=args.resume or args.run_id or datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-')+uuid4().hex[:6]
    if not re.fullmatch('[A-Za-z0-9_-]{1,64}',run_id):raise SystemExit('Identificador de execução inválido.')
    (ROOT/'runtime').mkdir(exist_ok=True)
    with (ROOT/'runtime/partial4.lock').open('w') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit('Outra execução está em andamento.')
        protocol=Protocol(args.output_root/run_id,args.prefix,args.port_base,resume=bool(args.resume))
        protocol.resuming=bool(args.resume)
        try:protocol.execute()
        except Exception as exc:
            print('Execução incompleta:',type(exc).__name__,'; consulte run.json e commands/.',file=sys.stderr)
            raise SystemExit(1)

if __name__=='__main__':main()
