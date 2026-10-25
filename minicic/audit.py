"""Persist before sending data; never collect user input or domain payloads."""
from datetime import datetime, timezone
from uuid import uuid4
from minicic.models import Auditoria

def persist(engine, *, actor_id, operation, status, duration_ms, request_id, trace_id):
    with engine.begin() as connection:
        connection.execute(Auditoria.__table__.insert().values(
            id=str(uuid4()), horario=datetime.now(timezone.utc), ator_id=actor_id,
            operacao=operation, status=status, duracao_ms=duration_ms,
            request_id=request_id, trace_id=trace_id))
