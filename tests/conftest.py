"""Integration fixtures: only an explicitly selected PostgreSQL test database."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from minicic.config import Settings
from minicic.data import generate_dataset, load_dataset
from minicic.legacy_data import generate_dataset
from minicic.main import create_app


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_TOKENS = {
    "consulta": "test-only-consulta-token-not-for-deployment",
    "auditoria": "test-only-auditoria-token-not-for-deployment",
}


@pytest.fixture(scope="session")
def dataset():
    return generate_dataset(size=1000, seed=42)


@pytest.fixture(scope="session")
def database_url():
    raw = os.environ.get("TEST_DATABASE_URL")
    if not raw:
        pytest.skip("Defina TEST_DATABASE_URL para executar a integração PostgreSQL 17.")
    url = make_url(raw)
    if url.get_backend_name() != "postgresql" or not (url.database or "").endswith("_test"):
        pytest.fail("TEST_DATABASE_URL deve selecionar PostgreSQL e um banco terminado em _test.")
    return raw


@pytest.fixture(scope="session")
def engine(database_url, dataset):
    """Migrate and reset only the five domain tables in the dedicated test DB."""
    db_engine = create_engine(database_url, pool_pre_ping=True)
    with db_engine.connect() as connection:
        version = int(connection.execute(text("SHOW server_version_num")).scalar_one())
        assert 170000 <= version < 180000, "Integração requer PostgreSQL 17."

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", database_url)
        command.upgrade(config, "head")

    with db_engine.begin() as connection:
        connection.execute(text("TRUNCATE TABLE filiacoes, eventos, participacoes, atos, serventias, pessoas"))
    assert load_dataset(db_engine, dataset) is True
    yield db_engine
    db_engine.dispose()


@pytest.fixture(scope="session")
def auth_file(tmp_path_factory):
    path = tmp_path_factory.mktemp("minicic-test-auth") / "auth.json"
    path.write_text(
        json.dumps(
            [
                {
                    "ator_id": f"teste-{role}",
                    "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
                    "papeis": [role],
                }
                for role, token in TEST_TOKENS.items()
            ]
        ),
        encoding="utf-8",
    )
    path.chmod(0o600)
    return path


@pytest.fixture(scope="session")
def app(database_url, auth_file, engine):
    application = create_app(Settings(database_url=database_url, auth_file=auth_file))
    yield application
    application.state.engine.dispose()


@pytest.fixture(scope="session")
def client(app):
    with TestClient(app, raise_server_exceptions=False) as http:
        yield http


@pytest.fixture
def headers():
    return {"Authorization": f"Bearer {TEST_TOKENS['consulta']}"}


@pytest.fixture
def auditor_headers():
    return {"Authorization": f"Bearer {TEST_TOKENS['auditoria']}"}


@pytest.fixture(autouse=True)
def reset_rate_window(request):
    if request.node.get_closest_marker("integration"):
        application = request.getfixturevalue("app")
        application.state.limiter._events.clear()
