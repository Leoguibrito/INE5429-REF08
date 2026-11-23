"""HTTP contract and persistence checks against the real PostgreSQL 17 DB."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from minicic.data import generate_dataset, load_dataset
from minicic.legacy_data import generate_dataset


pytestmark = pytest.mark.integration
DOMAIN_COUNTS = {"pessoas": 1000, "serventias": 10, "atos": 1200, "participacoes": 1300, "eventos": 1200}
PROTECTED_ROUTES = [
    "/api/v1/atos",
    "/api/v1/atos/SYN-ATO-000001",
    "/api/v1/atos/SYN-ATO-000001/eventos",
    "/api/v1/busca?termo=Jos%C3%A9%20da%20Silva&modo=exata",
]


def counts(engine):
    with engine.connect() as connection:
        # All identifiers come from the fixed test table inventory, never HTTP input.
        return {table: connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() for table in DOMAIN_COUNTS}


@pytest.mark.parametrize("path", ["/health/live", "/health/ready"])
def test_health_without_credentials(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("path", PROTECTED_ROUTES)
@pytest.mark.parametrize("authorization", [None, "Bearer invalid-test-token", "Basic invalid-test-token"])
def test_authentication_required(client, path, authorization):
    headers = {} if authorization is None else {"Authorization": authorization}
    response = client.get(path, headers=headers)
    assert response.status_code == 401
    assert response.headers.get("WWW-Authenticate") == "Bearer"
    assert response.headers.get("X-Request-ID")


@pytest.mark.parametrize("path", PROTECTED_ROUTES)
def test_auditoria_role_does_not_grant_domain_access(client, auditor_headers, path):
    response = client.get(path, headers=auditor_headers)
    assert response.status_code == 403


def test_list_default_pagination_and_stable_order(client, headers):
    response = client.get("/api/v1/atos", headers=headers)
    assert response.status_code == 200
    payload = response.json()
    assert payload["limit"] == 20
    assert payload["offset"] == 0
    assert len(payload["items"]) == 20
    ids = [item["ato_id"] for item in payload["items"]]
    assert ids == sorted(ids)
    next_page = client.get("/api/v1/atos", params={"limit": 20, "offset": 20}, headers=headers).json()
    next_ids = [item["ato_id"] for item in next_page["items"]]
    assert len(next_ids) == 20
    assert len(set(ids + next_ids)) == 40
    assert ids[-1] < next_ids[0]


@pytest.mark.parametrize("tipo", ["nascimento", "casamento", "obito"])
def test_type_and_registry_filters(client, headers, tipo):
    response = client.get(
        "/api/v1/atos", params={"tipo": tipo, "serventia_id": "SYN-SERVENTIA-000001", "limit": 50}, headers=headers
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert items
    assert all(item["tipo"] == tipo and item["serventia_id"] == "SYN-SERVENTIA-000001" for item in items)


def test_valid_pagination_boundary(client, headers):
    response = client.get("/api/v1/atos", params={"limit": 50, "offset": 950}, headers=headers)
    assert response.status_code == 200
    assert len(response.json()["items"]) == 50


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 51}, {"offset": -1}, {"offset": 981}, {"offset": 951, "limit": 50}, {"tipo": "desconhecido"}],
)
def test_invalid_list_parameters(client, headers, params):
    response = client.get("/api/v1/atos", params=params, headers=headers)
    assert response.status_code == 422


def test_exact_search_normalizes_accents_case_and_spaces_preserving_homonyms(client, headers):
    responses = [
        client.get("/api/v1/busca", params={"termo": name, "modo": "exata"}, headers=headers)
        for name in ["José da Silva", "  joSE\u0301   DA SILVA  ", "JOSE DA SILVA"]
    ]
    assert all(response.status_code == 200 for response in responses)
    results = [response.json() for response in responses]
    assert results[0] == results[1] == results[2]
    assert {item["pessoa_id"] for item in results[0]["items"]} == {"SYN-PESSOA-000001", "SYN-PESSOA-000002"}
    assert all(item["nome"] == "José da Silva" for item in results[0]["items"])
    assert all(item["ato_ids"] == sorted(item["ato_ids"]) and item["ato_ids"] for item in results[0]["items"])


def test_search_paginates_distinct_homonyms(client, headers):
    pages = [
        client.get("/api/v1/busca", params={"termo": "José da Silva", "limit": 1, "offset": offset}, headers=headers).json()
        for offset in [0, 1, 2]
    ]
    assert [len(page["items"]) for page in pages] == [1, 1, 0]
    assert pages[0]["items"][0]["pessoa_id"] != pages[1]["items"][0]["pessoa_id"]


def test_search_does_not_match_substrings_or_reorder_names(client, headers):
    for term in ["José da", "Silva da José", "Pessoa certamente inexistente zzzz"]:
        response = client.get("/api/v1/busca", params={"termo": term}, headers=headers)
        assert response.status_code == 200
        assert response.json()["items"] == []


def test_query_is_parameterized(client, headers, engine):
    before = counts(engine)
    response = client.get("/api/v1/busca", params={"termo": "x' OR '1'='1"}, headers=headers)
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert counts(engine) == before


@pytest.mark.parametrize(
    "params",
    [{}, {"termo": "  é  "}, {"termo": "x" * 121}, {"termo": "José da Silva", "modo": "inexistente"}, {"termo": "José da Silva", "limit": 51}, {"termo": "José da Silva", "offset": 1000}],
)
def test_search_rejects_invalid_or_unimplemented_requests(client, headers, params):
    response = client.get("/api/v1/busca", params=params, headers=headers)
    assert response.status_code == 422


def test_act_detail_includes_people_and_linked_events(client, headers):
    response = client.get("/api/v1/atos/SYN-ATO-000001", headers=headers)
    assert response.status_code == 200
    act = response.json()
    assert act["ato_id"] == "SYN-ATO-000001"
    assert any(person["pessoa_id"] == "SYN-PESSOA-000001" and person["nome"] == "José da Silva" for person in act["participacoes"])
    response = client.get("/api/v1/atos/SYN-ATO-000001/eventos", headers=headers)
    assert response.status_code == 200
    events = response.json()["items"]
    assert events
    assert all(event["ato_id"] == act["ato_id"] and event["data_evento"] >= act["data_registro"] for event in events)


@pytest.mark.parametrize("suffix", ["", "/eventos"])
def test_nonexistent_act(client, headers, suffix):
    response = client.get(f"/api/v1/atos/SYN-ATO-999999{suffix}", headers=headers)
    assert response.status_code == 404


def test_database_counts_and_consistency(engine):
    assert counts(engine) == DOMAIN_COUNTS
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM participacoes p LEFT JOIN pessoas pe ON pe.id=p.pessoa_id LEFT JOIN atos a ON a.id=p.ato_id WHERE pe.id IS NULL OR a.id IS NULL")).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM eventos e LEFT JOIN atos a ON a.id=e.ato_id WHERE a.id IS NULL OR e.data_evento < a.data_registro")).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM participacoes p JOIN pessoas pe ON pe.id=p.pessoa_id JOIN atos a ON a.id=p.ato_id WHERE a.tipo IN ('casamento', 'obito') AND a.data_registro <= pe.data_nascimento")).scalar_one() == 0


def test_loading_same_dataset_is_idempotent(engine, dataset):
    before = counts(engine)
    assert load_dataset(engine, dataset) is False
    assert counts(engine) == before == DOMAIN_COUNTS


def test_loading_different_dataset_is_rejected_without_changes(engine):
    before = counts(engine)
    with pytest.raises(ValueError):
        load_dataset(engine, generate_dataset(size=1000, seed=43))
    assert counts(engine) == before


def test_database_unavailability_is_sanitized_and_recovers(client, headers, app, monkeypatch):
    """Inject a connection failure; this is not a physical database shutdown."""
    def unavailable(*args, **kwargs):
        raise OperationalError("private-db-statement", {}, RuntimeError("private-db-credential"), connection_invalidated=True)

    with monkeypatch.context() as patch:
        patch.setattr(app.state.engine, "connect", unavailable)
        for route in ["/health/ready", "/api/v1/atos"]:
            response = client.get(route, headers=headers)
            assert response.status_code == 503
            assert "private-db" not in response.text
            assert response.headers.get("X-Request-ID")
        assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 200
    assert client.get("/api/v1/atos", headers=headers).status_code == 200
