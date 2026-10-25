#!/usr/bin/env python3
"""Check traceability, HTTP quota, preserved files and sanitize public evidence."""
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import httpx
OUT = ROOT/'evidencias/parcial3'


def main():
    tests=ET.parse(OUT/'pytest.xml').getroot().find('testsuite')
    assert int(tests.attrib['failures'])==int(tests.attrib['errors'])==int(tests.attrib['skipped'])==0
    demo=json.loads((OUT/'demo.json').read_text())
    assert demo['sucesso']
    exercised=set()
    with httpx.Client(base_url='http://127.0.0.1:8001',trust_env=False,timeout=10) as client:
        schema=client.get('/openapi.json').json()
        for req in demo['requests']:
            path=req['caminho']
            if path.startswith('/api/v1/atos/SYN-'):
                path='/api/v1/atos/{ato_id}'+('/eventos' if path.endswith('/eventos') else '')
            exercised.add(('get',path))
        documented={(method,path) for path,ops in schema['paths'].items() for method in ops if method in ['get','post','put','delete','patch']}
        assert documented<=exercised
        tokens=json.loads((ROOT/'.secrets/a/credentials.json').read_text())
        # Fresh A process after demo restoration: quota starts empty.
        responses=[client.get('/api/v1/atos',params={'limit':1},headers={'Authorization':'Bearer '+tokens['consulta']}) for _ in range(61)]
        assert [r.status_code for r in responses]==[200]*60+[429]
        quota={'statuses':[r.status_code for r in responses], 'retry_after':int(responses[-1].headers['Retry-After']),
               'request_id':responses[-1].headers['X-Request-ID']}
        (OUT/'rate-http.json').write_text(json.dumps(quota,indent=2)+'\n')
    quality=json.loads((OUT/'quality.json').read_text())
    queries=json.loads((OUT/'queries.json').read_text())
    from minicic.normalization import normalize_name
    from scripts.experiments import digest
    frozen=json.loads((OUT/'freeze.json').read_text())
    assert frozen['query_sha256']==digest(queries)
    assert frozen['normalizer_sha256']==hashlib.sha256((ROOT/'minicic/normalization.py').read_bytes()).hexdigest()
    assert frozen['requirements_sha256']==hashlib.sha256((ROOT/'requirements.lock').read_bytes()).hexdigest()
    assert {c['target'] for c in queries['development']}.isdisjoint(c['target'] for c in queries['holdout'])
    # Scan all evidence bytes for each actual token/password, without displaying values.
    secret_values=[]
    for file in (ROOT/'.secrets').glob('*/credentials.json'):
        secret_values.extend(json.loads(file.read_text()).values())
    for file in (ROOT/'.secrets').glob('*/instance.env'):
        for line in file.read_text().splitlines():
            if line.startswith(('POSTGRES_PASSWORD=','MINICIC_READER_PASSWORD=')):
                secret_values.append(line.split('=',1)[1])
    files=[p for p in OUT.rglob('*') if p.is_file()]
    for p in files:
        data=p.read_bytes()
        assert not any(secret.encode() in data for secret in secret_values if len(secret)>=20), 'Secret detected; content omitted'
    original=json.loads((OUT/'preservacao-inicial.json').read_text())
    assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in original.items())
    telemetry=json.loads((OUT/'telemetry.json').read_text())
    assert telemetry['valid_export']
    record={'tests_passed':int(tests.attrib['tests']),'operations_exercised':len(documented),
        'operation_coverage':1.0,'operations':[f'{m.upper()} {p}' for m,p in sorted(documented)],
        'rate_http':{'accepted':60,'refused':1,'status':429},'secrets_scan':'passed',
        'frozen_inputs_unchanged':True,'previous_evidence_preserved':True,
        'telemetry_export_valid':True,'holdout_recall_at_5':quality['holdout']['Recall@5']}
    (OUT/'acceptance.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
    hashes={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.name!='artifact-hashes.json'}
    (OUT/'artifact-hashes.json').write_text(json.dumps(hashes,indent=2)+'\n')
    print(json.dumps(record,ensure_ascii=False))

if __name__=='__main__':
    main()
