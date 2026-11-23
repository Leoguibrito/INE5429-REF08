"""Consolidation contracts: identity, startup fingerprints, evidence and sampling."""
import hashlib
import json
from pathlib import Path
import socket
import sys

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import local_runtime as runtime
from partial4 import Protocol, new_queries, object_hash
from minicic.config import Settings
from minicic.data import generate_dataset
from minicic.legacy_data import generate_dataset


@pytest.mark.parametrize('instance',['../a','A','x\r\nBad: value','x'*33])
def test_invalid_instance_cannot_be_returned_as_header(instance):
    with pytest.raises(ValueError):Settings('postgresql+psycopg://unused', 'unused',instance=instance)


def test_new_queries_disjoint_and_deterministic(dataset):
    old=json.loads(Path('evidencias/parcial3/queries.json').read_text())
    # 10k corpus is required because some old targets exceed the development profile.
    data=generate_dataset(size=10000)
    first=new_queries(data,old)
    assert first==new_queries(data,old)
    assert len(first['positives'])==100
    old_ids={p['target'] for group in ['development','holdout'] for p in old[group]}
    assert old_ids.isdisjoint(c['target'] for c in first['positives'])
    from collections import Counter
    assert set(Counter(c['stratum'] for c in first['positives']).values())=={20}


def test_populated_run_is_not_overwritten(tmp_path):
    output=tmp_path/'run';output.mkdir();(output/'keep').write_text('unchanged')
    with pytest.raises(FileExistsError):Protocol(output)
    assert (output/'keep').read_text()=='unchanged'


def test_resume_requires_identical_code_and_configuration(tmp_path):
    output=tmp_path/'run';Protocol(output)
    state=json.loads((output/'run.json').read_text())
    state['source_hashes']['minicic/main.py']='different'
    (output/'run.json').write_text(json.dumps(state))
    with pytest.raises(ValueError,match='Retomada recusada'):Protocol(output,resume=True)


def test_startup_fingerprint_detects_code_and_credential_changes(tmp_path,monkeypatch):
    (tmp_path/'minicic').mkdir();(tmp_path/'minicic/main.py').write_text('version-one')
    (tmp_path/'requirements.lock').write_text('fixed')
    auth=tmp_path/'.secrets/local/auth.json';auth.parent.mkdir(parents=True);auth.write_text('first')
    monkeypatch.setattr(runtime,'ROOT',tmp_path)
    first=runtime.api_configuration()
    (tmp_path/'minicic/main.py').write_text('version-two')
    second=runtime.api_configuration()
    assert first['source_sha256']!=second['source_sha256']
    auth.write_text('second')
    assert second['auth_sha256']!=runtime.api_configuration()['auth_sha256']


def test_occupied_port_is_rejected_before_api_spawn(monkeypatch):
    class Occupied:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def setsockopt(self,*args):pass
        def bind(self,*args):raise OSError('occupied')
    monkeypatch.setattr(runtime.socket,'socket',lambda:Occupied())
    with pytest.raises(RuntimeError,match='Porta da API ocupada'):runtime.ensure_port_free(8011)


@pytest.mark.integration
def test_every_response_identifies_instance(client,headers):
    for path in ['/health/live','/health/ready','/api/v1/atos','/missing']:
        response=client.get(path,headers=headers)
        assert response.headers['X-MiniCIC-Instance']=='local'


@pytest.mark.integration
def test_ready_rejects_missing_schema_column(client,engine):
    # Real schema fault in the dedicated *_test database, restored unconditionally.
    with engine.begin() as connection:connection.exec_driver_sql('ALTER TABLE auditoria RENAME COLUMN trace_id TO trace_id_temporarily_missing')
    try:
        assert client.get('/health/live').status_code==200
        response=client.get('/health/ready')
        assert response.status_code==503 and set(response.json())=={'error','request_id'}
    finally:
        with engine.begin() as connection:connection.exec_driver_sql('ALTER TABLE auditoria RENAME COLUMN trace_id_temporarily_missing TO trace_id')
    assert client.get('/health/ready').status_code==200
