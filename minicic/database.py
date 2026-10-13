"""Engine criado sem conectar; sessões são limitadas a cada requisição."""

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session


def build_engine(database_url: str) -> Engine:
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        raise ValueError("O protótipo requer PostgreSQL; não há backend alternativo.")
    connect_args = {"connect_timeout": 3}
    return create_engine(
        url, pool_pre_ping=True, hide_parameters=True, connect_args=connect_args
    )


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session
