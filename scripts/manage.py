#!/usr/bin/env python3
"""Start a Compose project without passing literal secrets on command lines."""
import argparse
import os
import re
from pathlib import Path
import subprocess
import sys
from bootstrap import ROOT, bootstrap, read_env, compose_transport

def run(args, *, env=None):
    subprocess.run(args, cwd=ROOT, env=env, check=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["up", "down"])
    parser.add_argument("--equipe", default="a")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", args.equipe):
        raise ValueError("Equipe inválida.")
    if args.command == "up":
        values = bootstrap(args.equipe, args.port)
    else:
        values = read_env(ROOT / ".secrets" / args.equipe / "instance.env")
    values = compose_transport(values)
    compose_env = {**os.environ, **values}
    compose = ["docker", "compose", "--env-file", str(ROOT / values["SECRET_DIR"] / "instance.env"), "--project-name", values["COMPOSE_PROJECT_NAME"]]
    if args.command == "down":
        run(compose + ["down"], env=compose_env)
        return
    run(compose + ["build", "api"], env=compose_env)
    run(compose + ["up", "-d", "--wait", "db"], env=compose_env)
    admin_env = {**compose_env, "DATABASE_URL": values["ADMIN_DATABASE_URL"], "MINICIC_READER_PASSWORD": values["MINICIC_READER_PASSWORD"]}
    run(compose + ["run", "--rm", "--no-deps", "-e", "DATABASE_URL", "-e", "MINICIC_READER_PASSWORD", "api", "python", "scripts/initialize.py", "--manifest", "/runtime/manifest.json"], env=admin_env)
    run(compose + ["up", "-d", "--wait", "api"], env=compose_env)
    print(f"Mini-CIC pronto em http://127.0.0.1:{args.port}; credenciais no diretório local da instância.")

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError):
        sys.exit("Operação não concluída. Verifique Docker/Compose e a configuração da instância; segredos omitidos.")
