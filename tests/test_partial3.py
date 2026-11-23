"""Security boundaries and approximate search on the pinned PostgreSQL version."""
from concurrent.futures import ThreadPoolExecutor
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from minicic import audit
from minicic.config import Settings
from minicic.limiter import RateLimiter
from minicic.main import create_app


def test_sliding_window_exact_expiry_and_concurrency():
    now = [100.0]
    limiter = RateLimiter(clock=lambda: now[0])
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda _: limiter.check('known'), range(70)))
    assert results.count(0) == 60
    assert results.count(60) == 10
    now[0] = 159.2
    assert limiter.check('known') == 1
    now[0] = 160.0
    assert limiter.check('known') == 0
    assert limiter.check('other') == 0


@pytest.mark.integration
def test_approximate_order_pagination_and_homonyms(client, headers):
    params = {'modo': 'aproximada', 'termo': 'Jose da Silv', 'limit': 50}
    response = client.get('/api/v1/busca', params=params, headers=headers)
    assert response.status_code == 200
    items = response.json()['items']
    assert {'SYN-PESSOA-000001', 'SYN-PESSOA-000002'} <= {x['pessoa_id'] for x in items[:5]}
    assert all(x['similaridade'] >= .30 for x in items)
    assert items == sorted(items, key=lambda x: (-x['similaridade'], x['pessoa_id']))
    page = client.get('/api/v1/busca', params={**params, 'limit': 1, 'offset': 1}, headers=headers)
    assert page.json()['items'] == items[1:2]


@pytest.mark.integration
def test_threshold_inclusive_and_transaction_scoped(engine):
    with engine.connect() as connection:
        original = connection.execute(text('SHOW pg_trgm.similarity_threshold')).scalar_one()
        connection.rollback()
        for threshold, expected in [('1', True), ('0.999999', True)]:
            with connection.begin():
                connection.execute(text("SELECT set_config('pg_trgm.similarity_threshold', :t, true)"), {'t': threshold})
                assert connection.execute(text("SELECT 'abcdef' % 'abcdef'")).scalar_one() == expected
            assert connection.execute(text('SHOW pg_trgm.similarity_threshold')).scalar_one() == original
            connection.rollback()
        with connection.begin():
            connection.execute(text("SELECT set_config('pg_trgm.similarity_threshold', '0.3', true)"))
            assert connection.execute(text("SELECT 'abcdef' % 'zzzzzz'")).scalar_one() is False
        # Same representable score passed as threshold proves the nontrivial boundary.
        for delta, expected in [(-0.00001, True), (0, True), (0.00001, False)]:
            with connection.begin():
                score = connection.execute(text("SELECT similarity('jose da silva', 'jose da silv')")).scalar_one()
                connection.execute(text("SELECT set_config('pg_trgm.similarity_threshold', :t, true)"), {'t': str(score + delta)})
                assert connection.execute(text("SELECT 'jose da silva' % 'jose da silv'")).scalar_one() == expected


@pytest.mark.integration
def test_audit_roles_and_self_access(client, headers, auditor_headers, engine):
    first = client.get('/api/v1/atos', headers=headers)
    assert first.status_code == 200
    assert client.get('/api/v1/auditoria', headers=headers).status_code == 403
    response = client.get('/api/v1/auditoria', headers=auditor_headers)
    assert response.status_code == 200
    with engine.connect() as connection:
        row = connection.execute(text('SELECT * FROM auditoria WHERE request_id=:id'), {'id': first.headers['X-Request-ID']}).mappings().one()
        assert row['operacao'] == 'GET /api/v1/atos' and row['ator_id'] == 'teste-consulta'
        assert row['status'] == 200 and len(row['trace_id']) == 32
        assert connection.execute(text('SELECT count(*) FROM auditoria WHERE request_id=:id'), {'id': response.headers['X-Request-ID']}).scalar_one() == 1


@pytest.mark.integration
def test_audit_fail_closed(client, headers, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError('private-audit-secret')
    with monkeypatch.context() as patch:
        patch.setattr(audit, 'persist', fail)
        response = client.get('/api/v1/atos', headers=headers)
        assert response.status_code == 503
        assert set(response.json()) == {'error', 'request_id'}
        assert 'SYN-' not in response.text and 'private-audit-secret' not in response.text
        assert client.get('/api/v1/atos').status_code == 401
    assert client.get('/api/v1/atos', headers=headers).status_code == 200


@pytest.mark.integration
def test_http_limiter_bounded_unknown_tokens(client, headers, app):
    before = set(app.state.limiter._events)
    for i in range(5):
        assert client.get('/api/v1/atos', headers={'Authorization': f'Bearer unknown-{i}'}).status_code == 401
    assert set(app.state.limiter._events) == before
    for _ in range(60):
        assert client.get('/api/v1/atos', params={'limit': 1}, headers=headers).status_code == 200
    response = client.get('/api/v1/atos', headers=headers)
    assert response.status_code == 429 and 1 <= int(response.headers['Retry-After']) <= 60


@pytest.mark.integration
def test_telemetry_and_audit_minimize_input(database_url, auth_file, headers, tmp_path, engine):
    app = create_app(Settings(database_url, auth_file, telemetry_dir=tmp_path))
    secret_term = 'SEGREDO_SENTINELA_NAO_EXPORTAR'
    with TestClient(app) as client:
        r = client.get('/api/v1/busca', params={'termo': secret_term, 'modo': 'aproximada'}, headers=headers)
        assert r.status_code == 200
    output = ''.join(p.read_text() for p in tmp_path.glob('*.jsonl'))
    assert 'http.request' in output and 'db.SELECT' in output and 'http.requests' in output
    assert secret_term not in output and headers['Authorization'].split()[1] not in output
    assert 'db.statement' not in output and 'url.query' not in output
    assert json.loads((tmp_path / 'export-status.json').read_text())['export_failures'] == 0
    with engine.connect() as connection:
        row = connection.execute(text('SELECT * FROM auditoria WHERE request_id=:id'), {'id': r.headers['X-Request-ID']}).mappings().one()
        assert secret_term not in str(dict(row))


@pytest.mark.integration
def test_reset_transaction_rolls_back_on_invalid_population(engine, dataset):
    from copy import deepcopy
    from minicic.data import load_dataset
    broken = deepcopy(dataset)
    broken['pessoas'][0]['nome_normalizado'] = 'divergente'
    with pytest.raises(ValueError):
        with engine.begin() as connection:
            connection.execute(text('TRUNCATE filiacoes, eventos, participacoes, atos, serventias, pessoas'))
            load_dataset(connection, broken)
    with engine.connect() as connection:
        assert connection.execute(text('SELECT count(*) FROM pessoas')).scalar_one() == 1000


@pytest.mark.integration
def test_failed_telemetry_export_does_not_block_data(database_url, auth_file, headers, tmp_path, monkeypatch):
    app = create_app(Settings(database_url, auth_file, telemetry_dir=tmp_path))
    def unavailable(*args, **kwargs):
        raise OSError('private-export-error')
    with monkeypatch.context() as patch:
        patch.setattr(app.state.telemetry.exporters[0].logger, 'info', unavailable)
        with TestClient(app) as http:
            response = http.get('/api/v1/atos', headers=headers)
            assert response.status_code == 200 and response.json()['items']
    status = json.loads((tmp_path / 'export-status.json').read_text())
    assert status['export_failures'] > 0
    assert 'private-export-error' not in ''.join(p.read_text() for p in tmp_path.iterdir() if p.is_file())
