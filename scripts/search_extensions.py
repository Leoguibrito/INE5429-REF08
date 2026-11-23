#!/usr/bin/env python3
"""Reproducible adversarial retrieval, birth-name search and family performance.

make extensions PYTHON=.venv/bin/python
Stages may be run separately with --stage prepare|quality|benchmark|docker|final
and --run <directory>. Populated evidence is never overwritten.
"""
import argparse
from collections import Counter
import csv
from datetime import datetime,timezone,date
import fcntl
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import httpx
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine,text,MetaData
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from bootstrap import read_env
from benchmark_family import run as benchmark
from minicic.adversarial import make_queries
from minicic.data import generate_dataset,canonical_hash,load_dataset
from minicic.diagnostics import diagnose
from minicic.normalization import normalize_name
from minicic.family import TABLE_COLUMNS,DATE_FIELDS

INSTANCES={'ext-dev':8041,'ext-bench':8042,'ext-docker':8043,'ext-legacy':8044}


def file_hash(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def obj_hash(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def sources():
    paths=[*ROOT.glob('minicic/*.py'),*ROOT.glob('migrations/**/*.py'),*ROOT.glob('tests/*.py'),
        *(ROOT/'scripts'/s for s in ['search_extensions.py','benchmark_family.py','diagnose_search.py','local_runtime.py','initialize.py','manage.py']),ROOT/'requirements.lock',ROOT/'compose.yaml',ROOT/'Dockerfile']
    return {str(p.relative_to(ROOT)):file_hash(p) for p in sorted(paths)}
def admin_url(inst,database='minicic'):
    v=read_env(ROOT/'.secrets'/inst/'instance.env')
    return make_url(v['ADMIN_DATABASE_URL']).set(host=None,port=None,database=database,query={'host':str(ROOT/'runtime'/inst),'port':'55517'}).render_as_string(hide_password=False)

def retrieval_metrics(rows):
    if not rows:return {'n':0,'Recall@5':None,'MRR@20':None}
    return {'n':len(rows),'Recall@5':sum(r['rank'] is not None and r['rank']<=5 for r in rows)/len(rows),
        'MRR@20':sum(1/r['rank'] if r['rank'] is not None and r['rank']<=20 else 0 for r in rows)/len(rows)}


class Protocol:
    def __init__(self,path,new):
        self.path=path
        if new:
            path.mkdir(parents=True,exist_ok=False)
            baseline=ROOT/'runtime/extensoes-baseline/preservation.json'
            # On other workspaces, inventory all pre-existing deliveries at run creation.
            previous=json.loads(baseline.read_text()) if baseline.exists() else {
                str(p.relative_to(ROOT)):file_hash(p) for pattern in ['evidencias/**/*','Relatorio/**/*','Apresentacao/**/*','dados/**/*'] for p in ROOT.glob(pattern) if p.is_file() and path not in p.parents}
            self.save('preservation-before.json',previous)
            self.save('run.json',{'status':'incomplete','created_utc':datetime.now(timezone.utc).isoformat(),
                'sources':sources(),'instances':INSTANCES,'steps':{}})
        self.state=self.read('run.json')
        if self.state['status']=='complete':raise ValueError('Coleção concluída é imutável.')
        if self.state['sources']!=sources():raise ValueError('Código/entradas alterados; inicie nova coleção.')
    def save(self,name,value):
        p=self.path/name;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str)+'\n')
    def read(self,name):return json.loads((self.path/name).read_text())
    def execute(self,args,label,env=None,check=True):
        start=time.monotonic();r=subprocess.run(list(map(str,args)),cwd=ROOT,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        raw=r.stdout
        for inst in INSTANCES:
            p=ROOT/'.secrets'/inst
            if (p/'credentials.json').exists():
                sensitive=list(json.loads((p/'credentials.json').read_text()).values())
                sensitive += [v for k,v in read_env(p/'instance.env').items() if 'PASSWORD' in k]
                for token in sensitive:raw=raw.replace(token,'[segredo omitido]')
        (self.path/(label+'.txt')).write_text(raw)
        cmds=self.read('commands.json') if (self.path/'commands.json').exists() else []
        cmds.append({'command':list(map(str,args)),'exit_code':r.returncode,'seconds':time.monotonic()-start,'output':label+'.txt'})
        self.save('commands.json',cmds)
        if check and r.returncode:raise RuntimeError('Etapa incompleta: '+label)
        return r.returncode
    def py(self,args,label,**kwargs):return self.execute([sys.executable,*args],label,**kwargs)
    def local(self,action,instance,size=1000,profile='familiar-v2',extra=()):
        self.py(['scripts/local_runtime.py',action,'--instance',instance,'--port',str(INSTANCES[instance]),
            '--size',str(size),'--profile',profile,'--threshold','.55',*extra],instance+'-'+action)
    def tokens(self,inst):return json.loads((ROOT/'.secrets'/inst/'credentials.json').read_text())
    def get(self,client,inst,params,role='consulta'):
        headers={'Authorization':'Bearer '+self.tokens(inst)[role]} if role else {}
        return client.get('/api/v1/busca',params=params,headers=headers)
    def client(self,inst):return httpx.Client(base_url=f'http://127.0.0.1:{INSTANCES[inst]}',timeout=15,trust_env=False)
    def step(self,name):
        if name in self.state['steps']:raise ValueError('Etapa preenchida; não será sobrescrita.')
        started=time.monotonic()
        try:
            getattr(self,name)();self.state['steps'][name]={'passed':True,'seconds':time.monotonic()-started}
        except BaseException as e:
            self.state['steps'][name]={'passed':False,'error_type':type(e).__name__,'seconds':time.monotonic()-started}
            self.save('run.json',self.state);raise
        self.save('run.json',self.state)
    def prepare(self):
        self.local('up','ext-dev');self.local('up','ext-bench',10000);self.local('up','ext-legacy',profile='legado-v1')
        self.local('test','ext-dev',extra=['--output',str(self.path/'tests')])
        suite=ET.parse(self.path/'tests/pytest.xml').getroot().find('testsuite')
        tests={k:int(suite.attrib[k]) for k in ['tests','failures','errors','skipped']}
        self.save('tests.json',tests)
        assert not any(tests[k] for k in ['failures','errors','skipped'])
        for profile in ['legado-v1','familiar-v2']:self.migration(profile)
        configs={}
        for inst in ['ext-dev','ext-bench','ext-legacy']:
            state=ROOT/'runtime'/inst
            self.save(inst+'-manifest.json',json.loads((state/'manifest.json').read_text()))
            configs[inst]=json.loads((state/'population.json').read_text())
        engine=create_engine(admin_url('ext-bench'),hide_parameters=True)
        with engine.connect() as c:pg=c.scalar(text('SHOW server_version'))
        engine.dispose()
        self.save('environment.json',{'git_revision':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
            'local_changes':subprocess.check_output(['git','status','--short'],cwd=ROOT,text=True),'python':platform.python_version(),
            'platform':platform.platform(),'postgresql':pg,'dependencies':{p:version(p) for p in ['fastapi','Faker','SQLAlchemy','psycopg','httpx','psutil']},'population':configs})
    def migration(self,profile):
        db='ext_migration_'+profile.split('-')[0]+'_'+datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')+'_test'
        control=create_engine(admin_url('ext-dev','postgres'),isolation_level='AUTOCOMMIT',hide_parameters=True)
        with control.connect() as c:c.exec_driver_sql('CREATE DATABASE '+db)
        control.dispose();url=admin_url('ext-dev',db)
        cfg=Config(str(ROOT/'alembic.ini'));cfg.set_main_option('sqlalchemy.url',url.replace('%','%%'))
        from unittest.mock import patch
        from minicic.legacy_data import INSERT_ORDER,TABLE_COLUMNS as OLD
        data=generate_dataset(profile=profile);columns=TABLE_COLUMNS if profile=='familiar-v2' else OLD
        engine=create_engine(url,hide_parameters=True)
        with patch.dict(os.environ,{'DATABASE_URL':url}):
            command.upgrade(cfg,'0003_family')
            with engine.begin() as c:
                meta=MetaData();meta.reflect(bind=c,only=list(columns))
                for table in [*INSERT_ORDER,'filiacoes']:
                    if data.get(table):c.execute(meta.tables[table].insert(),[{k:date.fromisoformat(v) if k in DATE_FIELDS else v for k,v in r.items()} for r in data[table]])
            command.upgrade(cfg,'head')
        with engine.connect() as c:
            actual={table:[{k:v.isoformat() if k in DATE_FIELDS else v for k,v in r.items()} for r in c.execute(text('SELECT '+','.join(sorted(fields))+' FROM '+table)).mappings()] for table,fields in columns.items()}
            rows=c.execute(text('SELECT nome,nome_nascimento,nome_nascimento_normalizado FROM pessoas')).mappings().all()
            assert all(r['nome_nascimento_normalizado']==normalize_name(r['nome_nascimento'] or r['nome']) for r in rows)
        assert canonical_hash(actual)==canonical_hash(data)
        assert load_dataset(engine,data) is False
        self.save('migration-'+profile+'.json',{'canonical_hash_preserved':canonical_hash(actual),'rows':len(rows),'idempotent':True,'normalized_birth_names_valid':True})
        engine.dispose()
    def quality(self):
        data=generate_dataset(10000);queries=make_queries(data)
        self.save('queries.json',queries)
        baseline=json.loads((ROOT/'evidencias/familiar-v2/20261117T145853231740Z/queries.json').read_text())
        self.save('benchmark-sequence.json',baseline['positives'])
        self.save('freeze.json',{'created_utc':datetime.now(timezone.utc).isoformat(),'profile':'familiar-v2','size':10000,
            'dataset_sha256':canonical_hash(data),'queries_sha256':obj_hash(queries),'benchmark_sequence_sha256':obj_hash(baseline['positives']),
            'threshold':.55,'campo_nome':'atual','seed':2206,'normalizer_sha256':file_hash(ROOT/'minicic/normalization.py'),
            'configuration':'No fitting to these results; diagnostics use known targets only offline.'})
        engine=create_engine(admin_url('ext-bench'),hide_parameters=True);positives=[];negatives=[]
        with self.client('ext-bench') as client,Session(engine) as session:
            for i,case in enumerate(queries['positives']+queries['negatives']):
                diagnostic=diagnose(session,case['term'],case['target'])
                response=self.get(client,'ext-bench',{'termo':case['term'],'modo':'aproximada','limit':20},f'consulta-{i%10+1:02d}')
                assert response.status_code==200
                assert [p['pessoa_id'] for p in response.json()['items']]==[p['pessoa_id'] for p in diagnostic['top20']]
                row={**case,**diagnostic,'http_status':response.status_code}
                (positives if case['target'] else negatives).append(row)
        engine.dispose()
        self.save('positive-diagnostics.json',positives);self.save('negative-diagnostics.json',negatives)
        result={'overall':retrieval_metrics(positives),'by_stratum':{s:retrieval_metrics([r for r in positives if r['stratum']==s]) for s in sorted({r['stratum'] for r in positives})},
            'diagnoses':dict(Counter(r['diagnosis'] for r in positives)),'positives_with_target_ties':sum(r['has_target_tie'] for r in positives),
            'negatives':{'n':len(negatives),'with_candidates':sum(r['candidate_count']>0 for r in negatives),'by_stratum':{s:{'n':len([r for r in negatives if r['stratum']==s]),'with_candidates':sum(r['candidate_count']>0 for r in negatives if r['stratum']==s)} for s in sorted({r['stratum'] for r in negatives})}},
            'scope':'Retrieval only. Hard negatives have no exact corpus name. A returned candidate is not an identity decision.'}
        self.save('quality.json',result)
        columns=['stratum','target','term','original','diagnosis','rank','target_score','target_ties','candidate_count','top_score_ties','top_two_margin']
        with (self.path/'diagnostics.csv').open('w') as f:
            writer=csv.DictWriter(f,fieldnames=columns,extrasaction='ignore');writer.writeheader();writer.writerows(positives+negatives)
        self.birth_demo('ext-dev',data=generate_dataset())
        for inst in ['ext-dev','ext-legacy']:
            self.py(['scripts/demo.py','--base-url',f'http://127.0.0.1:{INSTANCES[inst]}','--credentials',str(ROOT/'.secrets'/inst/'credentials.json'),'--output',str(self.path/(inst+'-demo.json'))],inst+'-demo')
        self.security()
    def birth_demo(self,inst,data):
        records=[]
        with self.client(inst) as client:
            for person in [p for p in data['pessoas'] if p['nome']!=p['nome_nascimento']]:
                for mode in ['exata','aproximada']:
                    for field in ['atual','nascimento','todos']:
                        response=self.get(client,inst,{'termo':person['nome_nascimento'],'modo':mode,'campo_nome':field,'limit':50})
                        assert response.status_code==200
                        hits=[r for r in response.json()['items'] if r['pessoa_id']==person['id']]
                        if field!='atual':
                            assert len(hits)==1 and hits[0]['nome']==person['nome']
                            assert any(m['campo']=='nascimento' and m['nome']==person['nome_nascimento'] for m in hits[0]['correspondencias'])
                        elif mode=='exata':assert not hits
                        records.append({'target':person['id'],'mode':mode,'campo_nome':field,'status':response.status_code,'target_matches':hits})
            ready=client.get('/health/ready');assert ready.headers['X-MiniCIC-Instance']==inst
        self.save(inst+'-birth-name-demo.json',records)
    def security(self):
        inst='ext-dev';params={'termo':'José da Silva','campo_nome':'todos'}
        engine=create_engine(admin_url(inst),hide_parameters=True)
        with self.client(inst) as client:
            statuses={'401':self.get(client,inst,params,None).status_code,'403':self.get(client,inst,params,'auditoria').status_code,
                '422':self.get(client,inst,{**params,'campo_nome':'invalido'}).status_code}
            try:
                with engine.begin() as c:c.execute(text('REVOKE INSERT ON auditoria FROM minicic_reader'))
                r=self.get(client,inst,params);assert r.status_code==503 and set(r.json())=={'error','request_id'}
                statuses['503']=r.status_code
            finally:
                with engine.begin() as c:c.execute(text('GRANT INSERT ON auditoria TO minicic_reader'))
            recovered=self.get(client,inst,params);assert recovered.status_code==200
            for _ in range(60):assert self.get(client,inst,params,'consulta-09').status_code==200
            r=self.get(client,inst,params,'consulta-09');assert r.status_code==429
            statuses['429']=r.status_code
            assert all(int(k)==v for k,v in statuses.items())
            self.save('security.json',{'statuses':statuses,'recovered':200,'retry_after':int(r.headers['Retry-After']),'injection':'real INSERT revocation; restored in finally'})
        engine.dispose()
    def benchmark(self):
        assert self.state['steps'].get('quality',{}).get('passed')
        freeze=self.read('freeze.json');assert obj_hash(self.read('queries.json'))==freeze['queries_sha256']
        benchmark('ext-bench',8042,self.path/'benchmark',self.read('benchmark-sequence.json'))
    def docker(self):
        inst='ext-docker';env={**os.environ,'MINICIC_THRESHOLD':'.55'}
        try:
            self.execute(['docker','version','--format','{{.Server.Version}}'],'docker-engine',env=env)
            self.execute(['docker','info','--format','{{json .SecurityOptions}}'],'docker-security-options',env=env)
            args=['scripts/manage.py','up','--equipe',inst,'--port','8043','--profile','familiar-v2']
            self.py(args,'docker-up',env=env);self.py(args,'docker-idempotent',env=env)
            self.birth_demo(inst,generate_dataset())
            manifest=json.loads((ROOT/'runtime'/inst/'manifest.json').read_text());assert manifest['canonical_sha256']==canonical_hash(generate_dataset())
            self.save('docker.json',{'birth_name_exact_and_approximate':True,'deduplicated':True,'idempotent':True,'canonical_hash':manifest['canonical_sha256']})
        finally:self.py(['scripts/manage.py','down','--equipe',inst],'docker-down',env=env,check=False)
    def final(self):
        assert all(self.state['steps'].get(s,{}).get('passed') for s in ['prepare','quality','benchmark','docker'])
        assert self.state['sources']==sources()
        preserved=self.read('preservation-before.json');changed=[p for p,h in preserved.items() if not (ROOT/p).exists() or file_hash(ROOT/p)!=h]
        self.save('preservation-after.json',{'files':len(preserved),'changed':changed});assert not changed
        benchmark_result=self.read('benchmark/benchmark.json');telemetry=self.read('benchmark/telemetry-validation.json')
        assert telemetry['valid'] and telemetry['http_raw_count']==1950
        assert benchmark_result['all_http_200']
        tests=self.read('tests.json');assert not any(tests[k] for k in ['failures','errors','skipped'])
        secrets=[]
        for inst in INSTANCES:
            root=ROOT/'.secrets'/inst
            if root.exists():
                secrets+=list(json.loads((root/'credentials.json').read_text()).values())
                secrets+=[v for k,v in read_env(root/'instance.env').items() if 'PASSWORD' in k]
        leaks=[]
        for p in self.path.rglob('*'):
            if p.is_file() and p.suffix in ['.json','.jsonl','.txt','.csv','.xml']:
                raw=p.read_text(errors='replace')
                if any(token in raw for token in secrets):leaks.append(str(p.relative_to(self.path)))
        assert not leaks;self.save('secret-scan.json',{'leaks':leaks})
        self.save('acceptance.json',{'status':'passed','requirements':{
            'adversarial_sets':{'positives':len(self.read('queries.json')['positives']),'negatives':len(self.read('queries.json')['negatives']),'evidence':'queries.json, freeze.json, quality.json'},
            'per_query_diagnosis':{'evidence':'positive-diagnostics.json, negative-diagnostics.json, diagnostics.csv','http_agreement':True},
            'family_benchmark':{'evidence':'benchmark/','http_requests':1950,'telemetry_valid':True,'latency_goals_met':benchmark_result['latency_goals_met']},
            'birth_name_search':{'evidence':'ext-dev-birth-name-demo.json, ext-docker-birth-name-demo.json, migration-*.json, security.json','same_ids':True}},
            'tests':tests,'preservation':True,'scope':'Local synthetic experimental environment; no identity or population-representativeness claim.'})
        self.state['status']='complete';self.state['finished_utc']=datetime.now(timezone.utc).isoformat()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--stage',choices=['all','prepare','quality','benchmark','docker','final'],default='all');p.add_argument('--run',type=Path);a=p.parse_args()
    lock=ROOT/'runtime/search-extensions.lock';lock.parent.mkdir(exist_ok=True)
    with lock.open('w') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        path=(a.run.resolve() if a.run else ROOT/'evidencias/extensoes-busca'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
        protocol=Protocol(path,new=a.run is None)
        (ROOT/'runtime/search-runpath').write_text(str(path))
        print('Coleção independente:',path,flush=True)
        for stage in (['prepare','quality','benchmark','docker','final'] if a.stage=='all' else [a.stage]):
            protocol.step(stage);print('Etapa concluída:',stage,flush=True)

if __name__=='__main__':main()
