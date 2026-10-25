#!/usr/bin/env python3
"""Apply administrative migrations, populate domain tables and grant read-only API access."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path

import psycopg
from psycopg import sql
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from minicic.data import build_manifest, generate_dataset, load_dataset

def initialize(manifest_path: Path, *, size: int = 1000) -> dict:
    url = os.environ["DATABASE_URL"]
    reader_password = os.environ["MINICIC_READER_PASSWORD"]
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(url, hide_parameters=True)
    try:
        dataset = generate_dataset(size=size)
        loaded = load_dataset(engine, dataset)
        native_url = make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)
        with psycopg.connect(native_url) as connection:
            exists = connection.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", ("minicic_reader",)).fetchone()
            verb = "ALTER" if exists else "CREATE"
            connection.execute(sql.SQL(verb + " ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION PASSWORD {}").format(sql.Identifier("minicic_reader"), sql.Literal(reader_password)))
            connection.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            connection.execute("GRANT USAGE ON SCHEMA public TO minicic_reader")
            connection.execute("REVOKE ALL ON pessoas, serventias, atos, participacoes, eventos FROM minicic_reader")
            connection.execute("GRANT SELECT ON pessoas, serventias, atos, participacoes, eventos TO minicic_reader")
            connection.execute("REVOKE ALL ON auditoria FROM minicic_reader")
            connection.execute("GRANT SELECT, INSERT ON auditoria TO minicic_reader")
        manifest = build_manifest(dataset)
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        return {"loaded": loaded, "counts": manifest["counts"], "canonical_sha256": manifest["canonical_sha256"]}
    finally:
        engine.dispose()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("runtime/manifest.json"))
    parser.add_argument("--size", type=int, choices=[1000, 10000], default=1000)
    args = parser.parse_args()
    try:
        print(json.dumps(initialize(args.manifest, size=args.size)))
    except Exception:
        raise SystemExit("Inicialização falhou; verifique disponibilidade, migrações e configuração local. Segredos e SQL omitidos.")
