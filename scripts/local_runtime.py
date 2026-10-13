#!/usr/bin/env python3
"""Run the same PostgreSQL 17/API prototype in an isolated local user directory.

Linux/Ubuntu 22.04 validation backend. Official .deb files are extracted, not
installed globally. PostgreSQL has no TCP listener; only a private Unix socket.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import time
import urllib.request

from bootstrap import ROOT, bootstrap

PACKAGES = {
    "postgresql-17": ("17.11-1.pgdg22.04+2", "pool/main/p/postgresql-17/postgresql-17_17.11-1.pgdg22.04+2_amd64.deb", "4a3db7ad8ebb016e966d5f1cc390782531f4c111fd234daaf766d18d2be885b4"),
    "postgresql-client-17": ("17.11-1.pgdg22.04+2", "pool/main/p/postgresql-17/postgresql-client-17_17.11-1.pgdg22.04+2_amd64.deb", "3719f32e1484b723c225cfb8c2cfdbf31bb56b8593c20c5264bab0376326e22f"),
    "libpq5": ("18.6-1.pgdg22.04+2", "pool/main/p/postgresql-18/libpq5_18.6-1.pgdg22.04+2_amd64.deb", "8af0b458834e219f3aa7c904fa1237ea484950486e3165a3a90204878e060530"),
}
PREFIX = ROOT / ".deps" / "postgresql"
PG_BIN = PREFIX / "usr/lib/postgresql/17/bin"
PG_SHARE = PREFIX / "usr/share/postgresql/17"
STATE = ROOT / "runtime/local"
PG_DATA = STATE / "pgdata"
PORT = 55517

def run(args, *, env=None, **kwargs):
    return subprocess.run([str(arg) for arg in args], cwd=ROOT, env=env, check=True, **kwargs)

def pg_env():
    return {**os.environ, "LD_LIBRARY_PATH": str(PREFIX / "usr/lib/x86_64-linux-gnu")}

def prepare():
    PREFIX.mkdir(parents=True, exist_ok=True)
    package_dir = ROOT / "runtime/packages"
    package_dir.mkdir(parents=True, exist_ok=True)
    evidence = {}
    for name, (version, filename, expected) in PACKAGES.items():
        path = package_dir / Path(filename).name
        url = "https://apt.postgresql.org/pub/repos/apt/" + filename
        if not path.exists():
            with urllib.request.urlopen(url, timeout=60) as response, path.open("wb") as output:
                output.write(response.read())
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError("Hash de pacote não corresponde ao índice oficial: " + name)
        run(["dpkg-deb", "-x", path, PREFIX])
        evidence[name] = {"version": version, "source": url, "sha256": actual}
    (package_dir / "verified.json").write_text(json.dumps(evidence, indent=2) + "\n")
    run([PG_BIN / "postgres", "--version"], env=pg_env())

def local_values():
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    STATE.chmod(0o700)
    return bootstrap("local", 8001, host=str(STATE), db_port=PORT)

def start_postgres(values):
    if not (PG_BIN / "postgres").exists():
        raise ValueError("Execute primeiro: python scripts/local_runtime.py prepare")
    if not (PG_DATA / "PG_VERSION").exists():
        password_file = ROOT / ".secrets/local/postgres.password"
        password_file.write_text(values["POSTGRES_PASSWORD"] + "\n")
        password_file.chmod(0o600)
        run([PG_BIN / "initdb", "-D", PG_DATA, "-U", "minicic_admin", "--pwfile", password_file,
             "-A", "scram-sha-256", "--no-locale", "--encoding=UTF8", "-L", PG_SHARE], env=pg_env())
    if (PG_DATA / "PG_VERSION").read_text().strip() != "17":
        raise ValueError("O diretório local contém outra versão PostgreSQL.")
    status = subprocess.run([str(PG_BIN / "pg_ctl"), "-D", str(PG_DATA), "status"], env=pg_env(), capture_output=True)
    if status.returncode != 0:
        options = " ".join([
            "-h", "''", "-p", str(PORT), "-k", shlex.quote(str(STATE)),
            "-c", "log_min_error_statement=fatal", "-c", "log_parameter_max_length=0",
            "-c", "log_parameter_max_length_on_error=0",
        ])
        run([PG_BIN / "pg_ctl", "-D", PG_DATA, "-l", STATE / "postgres.log", "-o", options, "-w", "start"], env=pg_env())
    import psycopg
    from psycopg import sql
    with psycopg.connect(host=str(STATE), port=PORT, user="minicic_admin", password=values["POSTGRES_PASSWORD"], dbname="postgres", autocommit=True) as connection:
        for name in ("minicic", "minicic_test"):
            if not connection.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
                connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))

def api_running():
    pid_file = STATE / "api.pid"
    if not pid_file.exists():
        return False
    try:
        pid = int(pid_file.read_text())
        command = Path(f"/proc/{pid}/cmdline").read_bytes()
        cwd = Path(f"/proc/{pid}/cwd").resolve()
        return b"uvicorn" in command and cwd == ROOT
    except (OSError, ValueError):
        return False

def up(values):
    start_postgres(values)
    env = {**os.environ, "PYTHONPATH": str(ROOT), "DATABASE_URL": values["ADMIN_DATABASE_URL"], "MINICIC_READER_PASSWORD": values["MINICIC_READER_PASSWORD"]}
    run([sys.executable, "scripts/initialize.py", "--manifest", "runtime/local/manifest.json"], env=env)
    if not api_running():
        api_env = {**os.environ, "DATABASE_URL": values["DATABASE_URL"], "MINICIC_AUTH_FILE": str(ROOT / ".secrets/local/auth.json")}
        with (STATE / "api.log").open("ab") as output:
            process = subprocess.Popen([sys.executable, "-m", "uvicorn", "minicic.main:create_app", "--factory", "--host", "127.0.0.1", "--port", "8001", "--workers", "1", "--no-access-log"], cwd=ROOT, env=api_env, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        (STATE / "api.pid").write_text(str(process.pid))
    import httpx
    for _ in range(40):
        try:
            response = httpx.get("http://127.0.0.1:8001/health/ready", timeout=1, trust_env=False)
            if response.status_code == 200:
                print("PostgreSQL 17 via socket privado e API pronta em http://127.0.0.1:8001.")
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError("A API local não ficou pronta; consulte runtime/local/api.log.")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "up", "down", "test"])
    args = parser.parse_args()
    if args.command == "prepare":
        prepare()
        return
    values = local_values()
    if args.command == "up":
        up(values)
    elif args.command == "test":
        start_postgres(values)
        from sqlalchemy.engine import make_url
        test_url = make_url(values["ADMIN_DATABASE_URL"]).set(database="minicic_test").render_as_string(hide_password=False)
        output = ROOT / "evidencias/parcial2"
        output.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "TEST_DATABASE_URL": test_url}
        result = subprocess.run([sys.executable, "-m", "pytest", "-q", "--junitxml=evidencias/parcial2/pytest.xml"], cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        (output / "pytest.txt").write_text(result.stdout)
        print(result.stdout)
        raise SystemExit(result.returncode)
    else:
        if api_running():
            os.kill(int((STATE / "api.pid").read_text()), signal.SIGTERM)
        status = subprocess.run([str(PG_BIN / "pg_ctl"), "-D", str(PG_DATA), "status"], env=pg_env(), capture_output=True)
        if status.returncode == 0:
            run([PG_BIN / "pg_ctl", "-D", PG_DATA, "-m", "fast", "-w", "stop"], env=pg_env())

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError):
        raise SystemExit("Operação local incompleta. Verifique dependências, arquivos e disponibilidade; detalhes potencialmente sensíveis omitidos.")
