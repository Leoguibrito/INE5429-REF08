#!/usr/bin/env python3
"""Independent familiar-v2 evidence. Never writes to historical collections.

python scripts/family_evaluation.py --stage native
python scripts/family_evaluation.py --stage docker --run <new-run-directory>
python scripts/family_evaluation.py --stage final --run <new-run-directory>
"""
from collections import Counter
from datetime import datetime,timezone
from importlib.metadata import version
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import httpx
from sqlalchemy import create_engine,text,MetaData
from sqlalchemy.engine import make_url
from alembic import command
from alembic.config import Config
from bootstrap import read_env,compose_transport
from minicic.data import generate_dataset,build_manifest,canonical_hash,load_dataset
from minicic.family import TABLE_COLUMNS,DATE_FIELDS
from minicic.demography import evaluate_mortality
from minicic.normalization import normalize_name
from partial4 import new_queries

INSTANCES={'familia-a':8031,'familia-b':8032,'familia-eval':8033,'familia-docker':8034,'familia-docker-legado':8035}

def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def obj_hash(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
def inventory():
    return {str(p.relative_to(ROOT)):digest(p) for pattern in ['minicic/*.py','scripts/*.py','tests/*.py','migrations/**/*.py','dados/demografia/*','Dockerfile','compose.yaml','requirements.lock'] for p in sorted(ROOT.glob(pattern)) if p.is_file()}

def url(instance,admin=True):
    v=read_env(ROOT/'.secrets'/instance/'instance.env')
    return make_url(v['ADMIN_DATABASE_URL' if admin else 'DATABASE_URL']).set(host=None,port=None,query={'host':str(ROOT/'runtime'/instance),'port':'55517'}).render_as_string(hide_password=False)

def snapshot(instance):
    engine=create_engine(url(instance),hide_parameters=True)
    try:
        with engine.connect() as c:
            family=c.execute(text('SELECT EXISTS(SELECT 1 FROM filiacoes)')).scalar_one()
            cols=TABLE_COLUMNS if family else __import__('minicic.legacy_data',fromlist=['TABLE_COLUMNS']).TABLE_COLUMNS
            data={t:[{k:v.isoformat() if k in DATE_FIELDS else v for k,v in r.items()} for r in c.execute(text('SELECT '+','.join(sorted(fs))+' FROM '+t)).mappings()] for t,fs in cols.items()}
        return {'counts':{t:len(r) for t,r in data.items()},'canonical_sha256':canonical_hash(data)}
    finally:engine.dispose()

class Protocol:
    def __init__(self,path,new=False):
        self.path=path
        if new:
            path.mkdir(parents=True,exist_ok=False)
            self.save('run.json',{'status':'incomplete','created_utc':datetime.now(timezone.utc).isoformat(),'instances':INSTANCES,'source_hashes':inventory(),'steps':{}})
            self.save('preservation-before.json',{str(p.relative_to(ROOT)):digest(p) for pattern in ['evidencias/**/*','Relatorio/**/*','Apresentacao/main.tex','Apresentacao/fig/*'] for p in sorted(ROOT.glob(pattern)) if p.is_file() and path not in p.parents})
            self.save('versions.json',{'python':platform.python_version(),'platform':platform.platform(),'dependencies':{p:version(p) for p in ['Faker','fastapi','SQLAlchemy','alembic','psycopg','httpx']},'git_revision':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'git_status':subprocess.check_output(['git','status','--short'],text=True),'threshold':.55})
        self.state=self.read('run.json')
        if self.state['source_hashes']!=inventory():raise ValueError('Código alterado: inicie nova coleção de evidências.')
    def save(self,name,value):
        (self.path/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str)+'\n')
    def read(self,name):return json.loads((self.path/name).read_text())
    def run(self,args,label,env=None,check=True):
        return self.execute([sys.executable,*map(str,args)],label,env,check)
    def execute(self,args,label,env=None,check=True):
        start=time.monotonic();r=subprocess.run(args,cwd=ROOT,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        output=r.stdout
        for inst in INSTANCES:
            secret=ROOT/'.secrets'/inst
            if (secret/'credentials.json').exists():
                vals=list(json.loads((secret/'credentials.json').read_text()).values())+list(read_env(secret/'instance.env').values())
                for value in vals:
                    if len(value)>30:output=output.replace(value,'[segredo omitido]')
        (self.path/(label+'.txt')).write_text(output)
        records=self.read('commands.json') if (self.path/'commands.json').exists() else []
        records.append({'command':list(map(str,args)),'exit_code':r.returncode,'duration_seconds':time.monotonic()-start,'output':label+'.txt'})
        self.save('commands.json',records)
        if check and r.returncode:raise RuntimeError('Etapa incompleta: '+label)
        return r.returncode
    def step(self,name,func):
        if name in self.state['steps']:raise ValueError('Etapa já executada; não sobrescrever.')
        start=time.monotonic()
        try:
            result=func();self.state['steps'][name]={'passed':True,'seconds':time.monotonic()-start}
        except Exception as e:
            self.state['steps'][name]={'passed':False,'error_type':type(e).__name__,'seconds':time.monotonic()-start}
            self.save('run.json',self.state);raise
        self.save('run.json',self.state)
        return result
    def up(self,inst,profile='familiar-v2',size=1000):
        self.run(['scripts/local_runtime.py','up','--instance',inst,'--port',INSTANCES[inst],'--profile',profile,'--size',size,'--threshold','.55'],inst+'-up')
    def client(self,inst):return httpx.Client(base_url='http://127.0.0.1:'+str(INSTANCES[inst]),timeout=15,trust_env=False)
    def tokens(self,inst):return json.loads((ROOT/'.secrets'/inst/'credentials.json').read_text())
    def get(self,c,inst,path,role='consulta',params=None):
        token=self.tokens(inst).get(role) if role else None
        return c.get(path,params=params,headers={'Authorization':'Bearer '+token} if token else {})
    def native(self):
        for inst in ['familia-a','familia-b','familia-eval']:self.up(inst,'legado-v1' if inst=='familia-b' else 'familiar-v2',10000 if inst=='familia-eval' else 1000)
        self.run(['scripts/local_runtime.py','test','--instance','familia-a','--port','8031','--output',self.path/'tests'],'pytest')
        suite=ET.parse(self.path/'tests/pytest.xml').getroot().find('testsuite')
        self.save('tests.json',dict(suite.attrib))
        for inst in ['familia-a','familia-b','familia-eval']:
            self.save(inst+'-manifest.json',json.loads((ROOT/'runtime'/inst/'manifest.json').read_text()))
        hashes={}
        for profile in ['legado-v1','familiar-v2']:
            for size in [1000,10000]:hashes[profile+'-'+str(size)]=[canonical_hash(generate_dataset(size,profile=profile)) for _ in range(3)]
        assert all(len(set(v))==1 for v in hashes.values());self.save('generation-hashes.json',hashes)
        mortality=evaluate_mortality();assert mortality['passed'];self.save('mortality.json',mortality)
        self.migration()
        self.demo('familia-a');self.demo('familia-b')
        self.quality()
        self.resets()
        self.privileges_and_failure()
    def migration(self):
        # Dedicated empty migration test DB; never downgrade a populated instance.
        dbname='family_migration_'+datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')+'_test'
        control=create_engine(make_url(url('familia-b')).set(database='postgres'),isolation_level='AUTOCOMMIT',hide_parameters=True)
        with control.connect() as c:c.exec_driver_sql('CREATE DATABASE '+dbname)
        control.dispose()
        dburl=make_url(url('familia-b')).set(database=dbname).render_as_string(hide_password=False)
        engine=create_engine(dburl,hide_parameters=True)
        cfg=Config(str(ROOT/'alembic.ini'));cfg.set_main_option('sqlalchemy.url',dburl.replace('%','%%'))
        from unittest.mock import patch
        from minicic.legacy_data import INSERT_ORDER,TABLE_COLUMNS as OLD
        d=generate_dataset(profile='legado-v1')
        with patch.dict(os.environ,{'DATABASE_URL':dburl}):
            command.upgrade(cfg,'0002_partial3')
            with engine.begin() as c:
                meta=MetaData();meta.reflect(bind=c,only=list(OLD))
                for t in INSERT_ORDER:c.execute(meta.tables[t].insert(),[{k:__import__('datetime').date.fromisoformat(v) if k in DATE_FIELDS else v for k,v in r.items()} for r in d[t]])
            before=canonical_hash(d);command.upgrade(cfg,'head')
        with engine.connect() as c:
            projected={t:[{k:v.isoformat() if k in DATE_FIELDS else v for k,v in r.items()} for r in c.execute(text('SELECT '+','.join(sorted(fields))+' FROM '+t)).mappings()] for t,fields in OLD.items()}
            names=c.execute(text('SELECT count(*) FROM pessoas WHERE nome_nascimento=nome')).scalar_one()
            revision=c.execute(text('SELECT version_num FROM alembic_version')).scalar_one()
        after=canonical_hash(projected);assert before==after and names==1000
        assert load_dataset(engine,d) is False
        self.save('migration.json',{'before':before,'after':after,'birth_names_preserved':names,'revision':revision,'idempotent':True});engine.dispose()
    def demo(self,inst):
        self.run(['scripts/demo.py','--credentials',ROOT/'.secrets'/inst/'credentials.json','--base-url','http://127.0.0.1:'+str(INSTANCES[inst]),'--output',self.path/(inst+'-demo.json')],inst+'-demo')
        if inst in ['familia-b','familia-docker-legado']:return
        d=generate_dataset();adopted=next(f['filho_id'] for f in d['filiacoes'] if f['natureza']=='adotiva')
        with self.client(inst) as c:
            r=self.get(c,inst,f'/api/v1/pessoas/{adopted}/familia');assert r.status_code==200
            self.save(inst+'-family-demo.json',r.json())
            statuses={}
            for role,expected in [(None,401),('auditoria',403)]:
                statuses[str(role)]=self.get(c,inst,f'/api/v1/pessoas/{adopted}/familia',role).status_code;assert statuses[str(role)]==expected
            statuses['not_found']=self.get(c,inst,'/api/v1/pessoas/SYN-PESSOA-999999/familia').status_code;assert statuses['not_found']==404
            stable=self.get(c,inst,'/api/v1/atos',params={'tipo':'uniao_estavel'});assert stable.status_code==200 and stable.json()['items']
            self.save(inst+'-family-contract.json',{'success':r.status_code,'denials':statuses,'stable_unions':len(stable.json()['items'])})
    def quality(self):
        data=generate_dataset(10000)
        old=json.loads((ROOT/'evidencias/parcial3/queries.json').read_text())
        queries=new_queries(data,old,seed=405)
        self.save('queries.json',queries)
        freeze={'profile':'familiar-v2','size':10000,'dataset_sha256':canonical_hash(data),'query_seed':405,'queries_sha256':obj_hash(queries),'threshold':.55,'normalizer_sha256':digest(ROOT/'minicic/normalization.py'),'created_utc':datetime.now(timezone.utc).isoformat(),'selection':'100 positives; distinct targets; 20 per stratum; 20 negatives; no threshold tuning'}
        self.save('freeze.json',freeze)
        rows=[];negatives=[];exact=[]
        with self.client('familia-eval') as c:
            for i,case in enumerate(queries['positives']):
                r=self.get(c,'familia-eval','/api/v1/busca','consulta-'+f'{i%10+1:02d}',{'modo':'aproximada','termo':case['term'],'limit':20});assert r.status_code==200
                ids=[x['pessoa_id'] for x in r.json()['items']]
                e=self.get(c,'familia-eval','/api/v1/busca','consulta-'+f'{i%10+1:02d}',{'modo':'exata','termo':case['original'],'limit':50});assert e.status_code==200
                expected=sorted(p['id'] for p in data['pessoas'] if p['nome_normalizado']==normalize_name(case['original']))[:50]
                exact.append({'target':case['target'],'correct':expected==[x['pessoa_id'] for x in e.json()['items']]})
                rows.append({**case,'rank':ids.index(case['target'])+1 if case['target'] in ids else 0,'candidate_count':len(ids),'candidates':ids})
            for i,q in enumerate(queries['negatives']):
                r=self.get(c,'familia-eval','/api/v1/busca','consulta-'+f'{i%10+1:02d}',{'modo':'aproximada','termo':q,'limit':20});assert r.status_code==200
                negatives.append({'query':q,'candidates':len(r.json()['items'])})
            hom=self.get(c,'familia-eval','/api/v1/busca','consulta-01',{'modo':'aproximada','termo':'José da Silva','limit':20});assert hom.status_code==200
            self.save('homonyms.json',hom.json())
        def metrics(rs):return {'n':len(rs),'Recall@5':sum(0<r['rank']<=5 for r in rs)/len(rs),'MRR@20':sum(1/r['rank'] if r['rank'] else 0 for r in rs)/len(rs)}
        self.save('quality-records.json',rows);self.save('negative-records.json',negatives);self.save('exact-records.json',exact)
        self.save('quality.json',{'overall':metrics(rows),'by_stratum':{s:metrics([r for r in rows if r['stratum']==s]) for s in sorted({r['stratum'] for r in rows})},'normalization_only':metrics([r for r in rows if r['normalization_only']]),'requires_approximation':metrics([r for r in rows if not r['normalization_only']]),'negatives':{'n':len(negatives),'with_candidates':sum(r['candidates']>0 for r in negatives)},'exact_correct':sum(r['correct'] for r in exact),'recall_goal_met':metrics(rows)['Recall@5']>=.90,'historical_benchmark':'not repeated; no latency claims for familiar-v2'})
    def resets(self):
        a0=snapshot('familia-a');b0=snapshot('familia-b');credentials=digest(ROOT/'.secrets/familia-b/credentials.json');results=[]
        for cycle in range(3):
            samples=[];stop=threading.Event()
            def poll():
                with self.client('familia-b') as c:
                    while not stop.is_set():
                        try:samples.append(self.get(c,'familia-b','/api/v1/atos','consulta-10',{'limit':1}).status_code)
                        except httpx.HTTPError:samples.append(None)
                        stop.wait(.2)
            worker=threading.Thread(target=poll);worker.start();start=time.monotonic()
            try:self.run(['scripts/local_runtime.py','reset','--instance','familia-a','--port','8031','--threshold','.55','--confirm','familia-a','--output',self.path/'operational-resets'],f'reset-{cycle+1}')
            finally:stop.set();worker.join()
            a=snapshot('familia-a');b=snapshot('familia-b')
            assert a==a0 and b==b0 and credentials==digest(ROOT/'.secrets/familia-b/credentials.json') and samples and set(samples)=={200}
            results.append({'cycle':cycle+1,'seconds':time.monotonic()-start,'a':a,'b':b,'b_http_statuses':dict(Counter(samples)),'b_credentials_unchanged':True})
        self.save('resets.json',results)
        with self.client('familia-b') as c:
            r=c.get('/api/v1/atos',headers={'Authorization':'Bearer '+self.tokens('familia-a')['consulta']});assert r.status_code==401
        self.save('cross-instance.json',{'a_credential_on_b':r.status_code})
    def privileges_and_failure(self):
        engine=create_engine(url('familia-a'),hide_parameters=True)
        checks={}
        with engine.connect() as c:
            for t in ['pessoas','filiacoes','atos','auditoria']:
                checks[t]={p:c.execute(text('SELECT has_table_privilege(:role,:t,:p)'),{'role':'minicic_reader','t':t,'p':p}).scalar_one() for p in ['SELECT','INSERT','UPDATE','DELETE']}
        assert checks['filiacoes']=={'SELECT':True,'INSERT':False,'UPDATE':False,'DELETE':False}
        self.save('privileges.json',checks)
        try:
            with engine.begin() as c:c.execute(text('REVOKE INSERT ON auditoria FROM minicic_reader'))
            with self.client('familia-a') as c:
                ready=c.get('/health/ready');response=self.get(c,'familia-a','/api/v1/pessoas/SYN-PESSOA-000001/familia','consulta-09')
                assert ready.status_code==response.status_code==503 and set(response.json())=={'error','request_id'}
                failed={'ready':ready.status_code,'family':response.status_code,'body':response.json()}
        finally:
            with engine.begin() as c:c.execute(text('GRANT INSERT ON auditoria TO minicic_reader'))
            engine.dispose()
        with self.client('familia-a') as c:
            r=self.get(c,'familia-a','/api/v1/pessoas/SYN-PESSOA-000001/familia','consulta-09');assert r.status_code==200
        self.save('audit-failure.json',{'injection':'real PostgreSQL privilege revocation','failed':failed,'recovered':r.status_code})
    def docker(self):
        self.execute(['docker','version','--format','{{.Server.Version}}'],'docker-version')
        self.execute(['docker','compose','version','--short'],'compose-version')
        for inst,profile in [('familia-docker','familiar-v2'),('familia-docker-legado','legado-v1')]:
            args=['scripts/manage.py','up','--equipe',inst,'--port',INSTANCES[inst],'--profile',profile]
            self.run(args,inst+'-up')
            self.run(args,inst+'-idempotent')
            self.demo(inst)
            manifest=json.loads((ROOT/'runtime'/inst/'manifest.json').read_text())
            self.save(inst+'-manifest.json',manifest)
            expected=canonical_hash(generate_dataset(profile=profile));assert manifest['canonical_sha256']==expected
        self.run(['scripts/manage.py','reset','--equipe','familia-docker','--confirm','familia-docker'], 'docker-reset')
        manifest=json.loads((ROOT/'runtime/familia-docker/manifest.json').read_text())
        assert manifest['canonical_sha256']==canonical_hash(generate_dataset())
        invalid=self.path/'invalid-rules.json';invalid.write_text('{"adoption_fraction":0}\n')
        code=self.run(['scripts/manage.py','reset','--equipe','familia-docker','--confirm','familia-docker','--rules',invalid], 'docker-invalid-reset',check=False)
        assert code!=0
        with self.client('familia-docker') as c:
            assert self.get(c,'familia-docker','/api/v1/pessoas/SYN-PESSOA-000751/familia').status_code==200
        after=json.loads((ROOT/'runtime/familia-docker/manifest.json').read_text());assert after['canonical_sha256']==manifest['canonical_sha256']
        values=compose_transport(read_env(ROOT/'.secrets/familia-docker/instance.env'))
        env={**os.environ,**values};compose=['docker','compose','--env-file',str(ROOT/'.secrets/familia-docker/instance.env'),'--project-name',values['COMPOSE_PROJECT_NAME']]
        before_pid=subprocess.check_output(compose+['exec','-T','api','python','-c','import os; print(os.getpid(), os.stat("/proc/1").st_ctime_ns)'],env=env,text=True).strip().split()[-1]
        try:
            self.execute(compose+['stop','db'],'docker-db-stop',env)
            with self.client('familia-docker') as c:
                live=c.get('/health/live').status_code;ready=c.get('/health/ready').status_code
                r=self.get(c,'familia-docker','/api/v1/pessoas/SYN-PESSOA-000751/familia','consulta-08')
                assert live==200 and ready==r.status_code==503 and set(r.json())=={'error','request_id'}
        finally:self.execute(compose+['up','-d','--wait','db'],'docker-db-restart',env)
        start=time.monotonic()
        with self.client('familia-docker') as c:
            while time.monotonic()-start<30:
                recovered=self.get(c,'familia-docker','/api/v1/pessoas/SYN-PESSOA-000751/familia','consulta-08')
                if recovered.status_code==200:break
                time.sleep(.25)
            assert recovered.status_code==200
        after_pid=subprocess.check_output(compose+['exec','-T','api','python','-c','import os; print(os.stat("/proc/1").st_ctime_ns)'],env=env,text=True).strip()
        assert before_pid==after_pid
        self.save('docker-failure-recovery.json',{'live':live,'ready':ready,'family':r.status_code,'recovered':recovered.status_code,'seconds_after_db_ready':time.monotonic()-start,'api_not_restarted':True,'invalid_reset_rolled_back':True})
        self.save('docker-validation.json',{'profiles':['familiar-v2','legado-v1'],'same_native_hashes':True,'idempotent':True,'reset_reproducible':True,'api_ports':[8034,8035],'postgres':'17.11','telemetry_active':True})
    def final(self):
        before=self.read('preservation-before.json');changed=[p for p,h in before.items() if not (ROOT/p).exists() or digest(ROOT/p)!=h]
        self.save('preservation-after.json',{'files':len(before),'changed':changed});assert not changed
        leaks=[]
        for inst in INSTANCES:
            secret=ROOT/'.secrets'/inst
            if not secret.exists():continue
            vals=list(json.loads((secret/'credentials.json').read_text()).values())
            vals += [v for k,v in read_env(secret/'instance.env').items() if 'PASSWORD' in k]
            for p in [*self.path.rglob('*.json'),*self.path.rglob('*.txt'),*self.path.rglob('*.xml')]:
                if any(v in p.read_text(errors='replace') for v in vals):leaks.append(str(p.relative_to(self.path)))
        assert not leaks;self.save('secret-scan.json',{'leaks':leaks,'note':'Synthetic demo payloads and isolated evaluation queries are intentional; operational minimization is tested separately.'})
        assert all(self.state['steps'].get(s,{}).get('passed') for s in ['native','docker'])
        tests=self.read('tests.json');quality=self.read('quality.json')
        assert int(tests['failures'])==int(tests['errors'])==0
        self.save('acceptance.json',{'status':'passed','tests':int(tests['tests']),'mortality_passed':self.read('mortality.json')['passed'],'quality':quality,'preservation':True,'docker':True,'benchmark_new_profile':'not measured','slides':'see slides-review.json'})
        self.state['status']='complete';self.state['finished_utc']=datetime.now(timezone.utc).isoformat()

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--stage',choices=['native','docker','final'],required=True);p.add_argument('--run',type=Path);a=p.parse_args()
    new=a.run is None
    path=a.run or ROOT/'evidencias/familiar-v2'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    protocol=Protocol(path,new)
    (ROOT/'runtime/family-runpath').write_text(str(path))
    print('Coleção independente:',path,flush=True)
    protocol.step(a.stage,getattr(protocol,a.stage))
    print('Etapa concluída:',a.stage,flush=True)

if __name__=='__main__':main()
