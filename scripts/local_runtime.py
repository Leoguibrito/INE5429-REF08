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
import socket
import subprocess
import sys
import time
import urllib.request

from bootstrap import ROOT, bootstrap
# CLI execution puts scripts/, not the repository root, on sys.path.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from minicic.population import (resolve_population, population_arguments, generation_kwargs,
                               validation_kwargs, manifest_kwargs)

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
INSTANCE = "local"
API_PORT = 8001
SIZE = 1000
THRESHOLD = 0.30
POPULATION = None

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
    values = bootstrap(INSTANCE, API_PORT, host=str(STATE), db_port=PORT).copy()
    # Existing Compose credentials stay untouched; native transport is selected here.
    from sqlalchemy.engine import make_url
    for key in ("DATABASE_URL", "ADMIN_DATABASE_URL"):
        values[key] = make_url(values[key]).set(host=None, port=None,
            query={"host": str(STATE), "port": str(PORT)}).render_as_string(hide_password=False)
    return values

def start_postgres(values):
    if not (PG_BIN / "postgres").exists():
        raise ValueError("Execute primeiro: python scripts/local_runtime.py prepare")
    if not (PG_DATA / "PG_VERSION").exists():
        password_file = ROOT / ".secrets" / INSTANCE / "postgres.password"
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
        environment = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
        expected = ("MINICIC_INSTANCE=" + INSTANCE).encode()
        return b"uvicorn" in command and cwd == ROOT and expected in environment
    except (OSError, ValueError):
        return False

def api_configuration():
    inputs = sorted((ROOT / "minicic").glob("*.py")) + [ROOT / "requirements.lock"]
    digest = hashlib.sha256()
    for path in inputs:
        digest.update(str(path.relative_to(ROOT)).encode())
        digest.update(path.read_bytes())
    return {"threshold": THRESHOLD, "size": SIZE, "port": API_PORT, "instance": INSTANCE,
            "source_sha256": digest.hexdigest(),
            "auth_sha256": hashlib.sha256((ROOT / ".secrets" / INSTANCE / "auth.json").read_bytes()).hexdigest()}


def ensure_port_free(port):
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            raise RuntimeError("Porta da API ocupada; nenhum processo externo será encerrado.") from None


def up(values):
    start_postgres(values)
    env = {**os.environ, "PYTHONPATH": str(ROOT), "DATABASE_URL": values["ADMIN_DATABASE_URL"], "MINICIC_READER_PASSWORD": values["MINICIC_READER_PASSWORD"]}
    population = POPULATION or resolve_population(STATE)
    run([sys.executable, "scripts/initialize.py", "--manifest", STATE / "manifest.json", *population_arguments(population)], env=env)
    config = api_configuration()
    config_path = STATE / "api-config.json"
    if api_running() and (not config_path.exists() or json.loads(config_path.read_text()) != config):
        stop_api()
    if not api_running():
        ensure_port_free(API_PORT)
        api_env = {**os.environ, "DATABASE_URL": values["DATABASE_URL"], "MINICIC_AUTH_FILE": str(ROOT / ".secrets" / INSTANCE / "auth.json"),
            "MINICIC_THRESHOLD": str(THRESHOLD), "MINICIC_INSTANCE": INSTANCE,
            "MINICIC_TELEMETRY_DIR": str(STATE / "telemetry")}
        with (STATE / "api.log").open("ab") as output:
            process = subprocess.Popen([sys.executable, "-m", "uvicorn", "minicic.main:create_app", "--factory", "--host", "127.0.0.1", "--port", str(API_PORT), "--workers", "1", "--no-access-log"], cwd=ROOT, env=api_env, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        (STATE / "api.pid").write_text(str(process.pid))
        config_path.write_text(json.dumps(config))
    import httpx
    for _ in range(40):
        try:
            response = httpx.get(f"http://127.0.0.1:{API_PORT}/health/ready", timeout=1, trust_env=False)
            if response.status_code == 200 and response.headers.get("X-MiniCIC-Instance") == INSTANCE and api_running():
                print(f"Instância {INSTANCE}: PostgreSQL 17 via socket privado; API em http://127.0.0.1:{API_PORT}.")
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError("A API local não ficou pronta; consulte o api.log da instância.")

def stop_api():
    if api_running():
        pid = int((STATE / "api.pid").read_text())
        os.kill(pid, signal.SIGTERM)
        for _ in range(100):
            if not api_running():
                return
            time.sleep(0.1)
        raise RuntimeError("API não encerrou; reset cancelado.")


def reset(values, confirm, output):
    global POPULATION, SIZE
    if confirm != INSTANCE:
        raise ValueError("Confirme a instância com --confirm <instancia>.")
    from sqlalchemy import create_engine, text
    from minicic.data import generate_dataset, load_dataset, build_manifest
    from datetime import datetime, timezone
    start_postgres(values)
    stop_api()
    engine = create_engine(values["ADMIN_DATABASE_URL"], hide_parameters=True)
    previous = resolve_population(STATE)
    try:
        archive = output / (INSTANCE + "-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f"))
        archive.mkdir(parents=True)
        with engine.begin() as connection:
            # Locks also protect against a concurrent writer before export/truncate.
            connection.execute(text("LOCK TABLE auditoria, pessoas, serventias, atos, participacoes, eventos, filiacoes IN ACCESS EXCLUSIVE MODE"))
            records = connection.execute(text("SELECT * FROM auditoria ORDER BY horario, id")).mappings().all()
            (archive / "audit.json").write_text(json.dumps([dict(row) for row in records], default=str, indent=2) + "\n")
            import shutil
            if (STATE / "telemetry").exists():
                shutil.copytree(STATE / "telemetry", archive / "telemetry")
            connection.execute(text("TRUNCATE auditoria, filiacoes, eventos, participacoes, atos, serventias, pessoas"))
            dataset = generate_dataset(**generation_kwargs(POPULATION))
            load_dataset(connection, dataset, **validation_kwargs(POPULATION))
        (STATE / "manifest.json").write_text(json.dumps(build_manifest(dataset, **manifest_kwargs(POPULATION)), indent=2) + "\n")
        (STATE / "population.json").write_text(json.dumps(POPULATION, indent=2) + "\n")
        # Rotate the telemetry directory after its archived snapshot.
        if (STATE / "telemetry").exists():
            import shutil
            shutil.rmtree(STATE / "telemetry")
    except Exception:
        POPULATION = previous
        SIZE = previous['size']
        up(values)
        raise
    finally:
        engine.dispose()
    up(values)


def main():
    global STATE, PG_DATA, INSTANCE, API_PORT, SIZE, THRESHOLD, POPULATION
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "up", "down", "test", "reset", "db-down", "db-up"])
    parser.add_argument("--instance", default="local")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--size", type=int, choices=[1000, 10000])
    parser.add_argument("--profile", choices=["legado-v1", "familiar-v2"])
    parser.add_argument("--seed", type=int)
    parser.add_argument("--reference-date")
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--threshold", type=float, default=0.30)
    parser.add_argument("--confirm")
    parser.add_argument("--output", type=Path, default=ROOT / "runtime/verificacoes")
    args = parser.parse_args()
    import re
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", args.instance) or not 0.05 <= args.threshold <= 1.0:
        raise ValueError("Instância ou limiar inválido.")
    INSTANCE, API_PORT, THRESHOLD = args.instance, args.port, args.threshold
    STATE = ROOT / "runtime" / INSTANCE
    PG_DATA = STATE / "pgdata"
    if args.command == "prepare":
        prepare()
        return
    POPULATION = resolve_population(STATE, profile=args.profile, size=args.size, seed=args.seed,
        reference_date=args.reference_date, rules=json.loads(args.rules.read_text()) if args.rules else None,
        allow_change=args.command == 'reset')
    SIZE = POPULATION['size']
    values = local_values()
    if args.command == "up":
        up(values)
    elif args.command == "db-up":
        start_postgres(values)
    elif args.command == "db-down":
        run([PG_BIN / "pg_ctl", "-D", PG_DATA, "-m", "fast", "-w", "stop"], env=pg_env())
    elif args.command == "reset":
        reset(values, args.confirm, args.output / "resets")
    elif args.command == "test":
        start_postgres(values)
        from sqlalchemy.engine import make_url
        test_url = make_url(values["ADMIN_DATABASE_URL"]).set(database="minicic_test").render_as_string(hide_password=False)
        output = args.output
        output.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "TEST_DATABASE_URL": test_url}
        result = subprocess.run([sys.executable, "-m", "pytest", "-q", f"--junitxml={output / 'pytest.xml'}"], cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        secret_values = [values["POSTGRES_PASSWORD"], values["MINICIC_READER_PASSWORD"]]
        secret_values.extend(json.loads((ROOT / ".secrets" / INSTANCE / "credentials.json").read_text()).values())
        sanitized = result.stdout
        for secret in secret_values:
            sanitized = sanitized.replace(secret, "[credencial omitida]")
        (output / "pytest.txt").write_text(sanitized)
        xml_path = output / "pytest.xml"
        if xml_path.exists():
            xml_text = xml_path.read_text()
            for secret in secret_values:
                xml_text = xml_text.replace(secret, "[credencial omitida]")
            xml_path.write_text(xml_text)
        print(sanitized)
        raise SystemExit(result.returncode)
    else:
        stop_api()
        status = subprocess.run([str(PG_BIN / "pg_ctl"), "-D", str(PG_DATA), "status"], env=pg_env(), capture_output=True)
        if status.returncode == 0:
            run([PG_BIN / "pg_ctl", "-D", PG_DATA, "-m", "fast", "-w", "stop"], env=pg_env())

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError):
        raise SystemExit("Operação local incompleta. Verifique dependências, arquivos e disponibilidade; detalhes potencialmente sensíveis omitidos.")
