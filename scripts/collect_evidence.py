#!/usr/bin/env python3
"""Collect observed PostgreSQL/API results and verify evidence contains no live secrets."""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from xml.etree import ElementTree

from sqlalchemy import create_engine, text
from sqlalchemy import MetaData, select
from bootstrap import ROOT, read_env
from minicic.data import DATE_FIELDS, TABLE_COLUMNS, build_manifest, canonical_hash, generate_dataset
from minicic.legacy_data import generate_dataset

BASELINES = {
    "PLANO_IMPLEMENTACAO_REF08.md": "f2102271a961ef7f639f2866cda8f743d6953d20d1f73559f6e13e54ec76e80e",
    "Relatorio/relatorio-ref08.tex": "7e9d3f542ad79964c230354ff184471c5408766e8f13627561f14af00b928f3c",
    "Relatorio/relatorio-ref08.pdf": "1a9bf914c396316b55eda0711d766133d8885e70b98c15dd71e6584dc14ea7d8",
    "Relatorio/relatorio-ref08-parcial1.tex": "5fdf70018d3509be48e893e1d26baf64cf615e3c3780dec7b14a3572a23781ce",
    "Relatorio/relatorio-ref08-parcial1.pdf": "1c9fb1698c2e178321ccc23c544f97830bc29ef3b29e9d21ff6ab718e5237f2b",
}

def write_json(path: Path, content):
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n")

def main():
    output = ROOT / "evidencias/parcial2"
    output.mkdir(parents=True, exist_ok=True)
    values = read_env(ROOT / ".secrets/local/instance.env")
    engine = create_engine(values["DATABASE_URL"], hide_parameters=True)
    with engine.connect() as connection:
        pg_version = connection.execute(text("SHOW server_version")).scalar_one()
        listen = connection.execute(text("SHOW listen_addresses")).scalar_one()
        counts = {table: connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() for table in ("pessoas", "serventias", "atos", "participacoes", "eventos")}
        privileges = dict(connection.execute(text("SELECT current_user AS usuario, has_table_privilege(current_user, 'pessoas', 'SELECT') AS leitura, has_table_privilege(current_user, 'pessoas', 'INSERT') AS insercao, has_table_privilege(current_user, 'pessoas', 'UPDATE') AS alteracao, has_table_privilege(current_user, 'pessoas', 'DELETE') AS exclusao")).mappings().one())
        per_table = {}
        for table in TABLE_COLUMNS:
            per_table[table] = {permission: connection.execute(text("SELECT has_table_privilege(current_user, :table, :permission)"), {"table": table, "permission": permission}).scalar_one() for permission in ("SELECT", "INSERT", "UPDATE", "DELETE")}
        assert all(perms["SELECT"] and not any(perms[p] for p in ("INSERT", "UPDATE", "DELETE")) for perms in per_table.values())
        privileges["por_tabela"] = per_table
        metadata = MetaData()
        metadata.reflect(bind=connection, only=list(TABLE_COLUMNS))
        actual_dataset = {}
        for table, columns in TABLE_COLUMNS.items():
            rows = connection.execute(select(*(metadata.tables[table].c[field] for field in sorted(columns)))).mappings()
            actual_dataset[table] = [{field: value.isoformat() if field in DATE_FIELDS else value for field, value in row.items()} for row in rows]
        database_hash = canonical_hash(actual_dataset)
    engine.dispose()
    assert privileges["leitura"] and not any(privileges[key] for key in ("insercao", "alteracao", "exclusao"))
    datasets = [generate_dataset() for _ in range(3)]
    hashes = [canonical_hash(dataset) for dataset in datasets]
    assert len(set(hashes)) == 1
    assert database_hash == hashes[0]
    manifest = build_manifest(datasets[0])
    assert counts == manifest["counts"]
    write_json(output / "manifesto.json", manifest)
    write_json(output / "reproducibilidade.json", {"procedimento": "Três gerações independentes com Faker local, mesmos parâmetros e versões; não são ciclos de reset do banco.", "sha256_por_geracao": hashes, "sha256_do_dominio_lido_do_banco": database_hash, "iguais": True})
    tree = ElementTree.parse(output / "pytest.xml")
    cases = tree.findall(".//testcase")
    assert not tree.findall(".//failure") and not tree.findall(".//error") and not tree.findall(".//skipped")
    test_summary = {"total": len(cases), "dados_normalizacao": sum(case.get("classname", "").endswith("test_data") for case in cases), "api_postgresql": sum(case.get("classname", "").endswith("test_api") for case in cases), "falhas": 0, "pulados": 0, "indisponibilidade_banco": "Falha de conexão injetada na engine SQLAlchemy com verificação de 503, minimização e recuperação; sem desligamento físico do PostgreSQL."}
    demo = json.loads((output / "demo.json").read_text())
    assert demo["sucesso"] and len(demo["requests"]) == 12
    versions = {name: version(name) for name in ("fastapi", "pydantic", "SQLAlchemy", "alembic", "psycopg", "Faker", "httpx", "uvicorn", "pytest", "starlette")}
    write_json(output / "resultados.json", {"coletado_em_utc": datetime.now(timezone.utc).isoformat(), "ambiente": {"execucao": "Processos locais isolados; PostgreSQL via socket Unix privado, sem listener TCP. API em 127.0.0.1:8001.", "python": platform.python_version(), "postgresql": pg_version, "sistema": platform.system(), "arquitetura": platform.machine(), "dependencias": versions, "postgres_listen_addresses": listen, "compose": "Configuração preparada e validada sintaticamente; execução de containers não realizada por falta de acesso ao daemon."}, "counts": counts, "privilegios_api": privileges, "testes": test_summary, "demo": {"requisicoes": len(demo["requests"]), "sucesso": True, "status_observados": sorted(set(item["status_observado"] for item in demo["requests"]))}, "pendentes": ["busca aproximada", "auditoria", "limitação de frequência", "reset e isolamento A/B", "instrumentação OpenTelemetry", "avaliação final de qualidade e desempenho"]})
    shutil.copyfile(ROOT / "runtime/packages/verified.json", output / "postgresql-packages.json")
    write_json(output / "preservacao.json", {path: {"sha256_inicial": expected, "sha256_atual": hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), "preservado": hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == expected} for path, expected in BASELINES.items()})
    assert all(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == expected for path, expected in BASELINES.items())
    credentials = json.loads((ROOT / ".secrets/local/credentials.json").read_text())
    secrets = [*credentials.values(), values["POSTGRES_PASSWORD"], values["MINICIC_READER_PASSWORD"]]
    files = [path for path in output.iterdir() if path.is_file()] + [ROOT / "runtime/local/api.log", ROOT / "runtime/local/postgres.log"]
    assert not any(secret in path.read_text(errors="replace") for secret in secrets for path in files)
    log = (ROOT / "runtime/local/api.log").read_text()
    assert "José da Silva" not in log and "termo=" not in log
    write_json(output / "minimizacao.json", {"credenciais_presentes_nas_evidencias_ou_logs": False, "termo_de_busca_presente_no_log_api": False, "uvicorn_access_log": False, "privilegios_domino_api": "SELECT; INSERT/UPDATE/DELETE recusados por permissões", "limite": "Verificação dos arquivos desta execução, sem garantia geral de auditoria ou imutabilidade."})
    print(f"Evidências verificadas: {len(cases)} testes, 12 requisições HTTP e três hashes iguais; segredos ausentes.")

if __name__ == "__main__":
    main()
