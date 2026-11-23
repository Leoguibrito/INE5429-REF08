#!/usr/bin/env python3
"""Start a Compose project without passing literal secrets on command lines."""
import argparse
import json
import os
import re
from pathlib import Path
import subprocess
import sys
from bootstrap import ROOT, bootstrap, read_env, compose_transport
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from minicic.population import resolve_population, population_arguments

def run(args, *, env=None, input=None):
    subprocess.run(args, cwd=ROOT, env=env, check=True, input=input, text=input is not None)

def export_runtime(compose, env, values):
    """Copy operational files without relying on Desktop bind-mount UID mapping."""
    result = subprocess.run(compose + ["ps", "-a", "-q", "api"], cwd=ROOT,
                            env=env, check=True, capture_output=True, text=True)
    if result.stdout.strip():
        output = ROOT / "runtime" / values["EQUIPE"]
        output.mkdir(parents=True, exist_ok=True)
        run(compose + ["cp", "api:/runtime/.", str(output)], env=env)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["up", "down", "reset"])
    parser.add_argument("--confirm")
    parser.add_argument("--equipe", default="a")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--size", type=int, choices=[1000, 10000])
    parser.add_argument("--profile", choices=["legado-v1", "familiar-v2"])
    parser.add_argument("--seed", type=int)
    parser.add_argument("--reference-date")
    parser.add_argument("--rules", type=Path)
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
        try:
            run(compose + ["stop", "api"], env=compose_env)
            export_runtime(compose, compose_env, values)
        finally:
            run(compose + ["down"], env=compose_env)
        return
    population = resolve_population(ROOT / "runtime" / args.equipe, profile=args.profile, size=args.size,
        seed=args.seed, reference_date=args.reference_date, rules=json.loads(args.rules.read_text()) if args.rules else None,
        allow_change=args.command=='reset')
    if args.command=='reset':
        if args.confirm!=args.equipe:raise ValueError('Confirme a instância com --confirm.')
        run(compose + ['stop','api'],env=compose_env)
        try:
            export_runtime(compose,compose_env,values)
            admin_env={**compose_env,'DATABASE_URL':values['ADMIN_DATABASE_URL']}
            run(compose+['run','--rm','--no-deps','-e','DATABASE_URL','api','python',
                'scripts/reset_population.py','--state','/runtime','--confirm',args.equipe,
                *population_arguments(population)],env=admin_env)
        finally:
            run(compose+['up','-d','--wait','api'],env=compose_env)
            export_runtime(compose,compose_env,values)
        return
    run(compose + ["build", "api"], env=compose_env)
    run(compose + ["up", "-d", "--wait", "db"], env=compose_env)
    # Desktop remaps host ownership. Seed private named volumes in a temporary
    # root helper; the persistent API continues with the configured non-root UID.
    prepare = (
        "import os,sys; from pathlib import Path; "
        "p=Path('/seed-auth/auth.json'); p.write_text(sys.stdin.read()); "
        "os.chmod(p,0o600); os.chown(p,int(sys.argv[1]),int(sys.argv[2])); "
        "r=Path('/runtime'); os.chown(r,int(sys.argv[1]),int(sys.argv[2])); os.chmod(r,0o700)"
    )
    run(compose + ["run", "--rm", "--no-deps", "--user", "0:0", "--volume",
                   values["COMPOSE_PROJECT_NAME"] + "_auth:/seed-auth", "api", "python", "-c",
                   prepare, values["LOCAL_UID"], values["LOCAL_GID"]], env=compose_env,
        input=(ROOT / values["SECRET_DIR"] / "auth.json").read_text())
    admin_env = {**compose_env, "DATABASE_URL": values["ADMIN_DATABASE_URL"], "MINICIC_READER_PASSWORD": values["MINICIC_READER_PASSWORD"]}
    run(compose + ["run", "--rm", "--no-deps", "-e", "DATABASE_URL", "-e", "MINICIC_READER_PASSWORD", "api", "python", "scripts/initialize.py", "--manifest", "/runtime/manifest.json", *population_arguments(population)], env=admin_env)
    run(compose + ["up", "-d", "--wait", "--force-recreate", "api"], env=compose_env)
    export_runtime(compose, compose_env, values)
    print(f"Mini-CIC pronto em http://127.0.0.1:{args.port}; credenciais no diretório local da instância.")

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError):
        sys.exit("Operação não concluída. Verifique Docker/Compose e a configuração da instância; segredos omitidos.")
