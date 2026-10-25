#!/usr/bin/env python3
"""Create local laboratory secrets once; never print their values."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]

def read_env(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if line and not line.startswith("#"))

def compose_transport(values: dict[str, str]) -> dict[str, str]:
    """Select container DNS without rewriting native instance credentials."""
    from urllib.parse import urlsplit, urlunsplit
    result = values.copy()
    for key in ("DATABASE_URL", "ADMIN_DATABASE_URL"):
        parts = urlsplit(result[key])
        credentials = parts.netloc.rsplit("@", 1)[0]
        result[key] = urlunsplit((parts.scheme, credentials + "@db:5432", parts.path, "", ""))
    return result


def bootstrap(equipe: str = "a", port: int = 8001, *, host: str = "db", db_port: int = 5432) -> dict[str, str]:
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", equipe) or not 1024 <= port <= 65535:
        raise ValueError("Equipe ou porta inválida.")
    secret_dir = ROOT / ".secrets" / equipe
    secret_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    env_path = secret_dir / "instance.env"
    if env_path.exists():
        values = read_env(env_path)
        if values["MINICIC_PORT"] != str(port):
            raise ValueError("A instância já tem outra porta; use a porta registrada em instance.env.")
        if not all((secret_dir / name).is_file() for name in ("auth.json", "credentials.json")):
            raise ValueError("Configuração local incompleta; não serão substituídas credenciais automaticamente.")
        return values
    tokens = {role: secrets.token_urlsafe(32) for role in ("consulta", "auditoria")}
    tokens.update({f"consulta-{i:02d}": secrets.token_urlsafe(32) for i in range(1, 11)})
    actors = [{"ator_id": f"{equipe}-{role}", "token_hash": hashlib.sha256(token.encode()).hexdigest(), "papeis": ["consulta" if role.startswith("consulta") else "auditoria"]} for role, token in tokens.items()]
    admin_password, reader_password = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    suffix = f"@{host}:{db_port}/minicic" if not host.startswith("/") else f"@/minicic?host={quote(host, safe='')}&port={db_port}"
    values = {
        "COMPOSE_PROJECT_NAME": f"minicic-{equipe}", "EQUIPE": equipe,
        "MINICIC_PORT": str(port), "LOCAL_UID": str(os.getuid()), "LOCAL_GID": str(os.getgid()),
        "SECRET_DIR": f".secrets/{equipe}", "POSTGRES_USER": "minicic_admin",
        "POSTGRES_PASSWORD": admin_password, "MINICIC_READER_PASSWORD": reader_password,
        "ADMIN_DATABASE_URL": f"postgresql+psycopg://minicic_admin:{admin_password}{suffix}",
        "DATABASE_URL": f"postgresql+psycopg://minicic_reader:{reader_password}{suffix}",
    }
    for path, content in (
        (secret_dir / "auth.json", json.dumps(actors, indent=2) + "\n"),
        (secret_dir / "credentials.json", json.dumps(tokens, indent=2) + "\n"),
        (env_path, "".join(f"{key}={value}\n" for key, value in values.items())),
    ):
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(content)
    (ROOT / "runtime" / equipe).mkdir(parents=True, exist_ok=True)
    return values

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--equipe", default="a")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    bootstrap(args.equipe, args.port)
    print("Configuração local preparada; valores secretos não foram exibidos.")
