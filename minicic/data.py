"""Reproducible, exclusively synthetic domain data and transactional loading.

The canonical representation contains domain data only. Execution timestamps,
credentials and audit records are deliberately not part of this format.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, timedelta
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import sys
from typing import Any

from faker import Faker

from minicic.normalization import normalize_name

GENERATOR_VERSION = "1.0.0"
DEFAULT_REFERENCE_DATE = date(2026, 1, 1)
TABLE_COLUMNS = {
    "pessoas": {"id", "nome", "nome_normalizado", "data_nascimento"},
    "serventias": {"id", "nome"},
    "atos": {"id", "tipo", "data_registro", "serventia_id"},
    "participacoes": {"ato_id", "pessoa_id", "papel"},
    "eventos": {"id", "ato_id", "tipo", "data_evento", "descricao"},
}
TABLE_KEYS = {
    name: ("ato_id", "pessoa_id") if name == "participacoes" else ("id",)
    for name in TABLE_COLUMNS
}
DATE_FIELDS = {"data_nascimento", "data_registro", "data_evento"}
INSERT_ORDER = ("serventias", "pessoas", "atos", "participacoes", "eventos")
Dataset = dict[str, list[dict[str, Any]]]


def _check_parameters(size: int, seed: int, reference_date: date) -> None:
    if type(size) is not int or size < 1:
        raise ValueError("size deve ser um inteiro positivo")
    if type(seed) is not int:
        raise ValueError("seed deve ser um inteiro")
    if type(reference_date) is not date or reference_date.year < 77:
        raise ValueError("reference_date deve ser uma data com ano igual ou posterior a 77")


def _canonical_dataset(dataset: Dataset) -> Dataset:
    return {
        table: sorted(
            (dict(row) for row in dataset[table]),
            key=lambda row: tuple(row[key] for key in TABLE_KEYS[table]),
        )
        for table in sorted(TABLE_COLUMNS)
    }


def generate_dataset(
    size: int = 1000,
    seed: int = 42,
    reference_date: date = DEFAULT_REFERENCE_DATE,
) -> Dataset:
    """Generate a stable population; dates never depend on the system clock.

    Every person has a birth act. There are floor(size/10) marriages between
    distinct people and the same number of deaths, all later than marriages.
    The reference year anchors the chronology (1950..2000, 2018 and 2024 for
    the default reference date). No identifiers or contacts from real sources
    are imported, and Faker only supplies fictitious names.
    """
    _check_parameters(size, seed, reference_date)
    fake = Faker("pt_BR")
    fake.seed_instance(seed)
    dataset: Dataset = {table: [] for table in TABLE_COLUMNS}
    serventia_count = min(10, size)
    for index in range(1, serventia_count + 1):
        dataset["serventias"].append({
            "id": f"SYN-SERVENTIA-{index:06d}",
            "nome": f"Serventia Fictícia {index:02d}",
        })

    birth_start = date(reference_date.year - 76, 1, 1)
    birth_end = date(reference_date.year - 26, 1, 1)
    marriage_date = date(reference_date.year - 8, 1, 1)
    death_date = date(reference_date.year - 2, 1, 1)
    known_names = ("José da Silva", "José da Silva", "Ana Maria de Souza")
    for index in range(1, size + 1):
        name = known_names[index - 1] if index <= len(known_names) else fake.name()
        birthday = birth_start + timedelta(days=fake.random.randint(0, (birth_end - birth_start).days))
        dataset["pessoas"].append({
            "id": f"SYN-PESSOA-{index:06d}",
            "nome": name,
            "nome_normalizado": normalize_name(name),
            "data_nascimento": birthday.isoformat(),
        })

    def append_act(kind: str, day: str, participants: list[tuple[str, str]]) -> None:
        index = len(dataset["atos"]) + 1
        act_id = f"SYN-ATO-{index:06d}"
        dataset["atos"].append({
            "id": act_id,
            "tipo": kind,
            "data_registro": day,
            "serventia_id": f"SYN-SERVENTIA-{(index - 1) % serventia_count + 1:06d}",
        })
        dataset["participacoes"].extend(
            {"ato_id": act_id, "pessoa_id": person_id, "papel": role}
            for person_id, role in participants
        )
        dataset["eventos"].append({
            "id": f"SYN-EVENTO-{index:06d}",
            "ato_id": act_id,
            "tipo": "registro_criado",
            "data_evento": day,
            "descricao": f"Criação sintética de registro de {kind}.",
        })

    for person in dataset["pessoas"]:
        append_act("nascimento", person["data_nascimento"], [(person["id"], "registrado")])
    for index in range(size // 10):
        participants = [(dataset["pessoas"][2 * index + offset]["id"], "conjuge") for offset in (0, 1)]
        append_act("casamento", marriage_date.isoformat(), participants)
    for person in dataset["pessoas"][:size // 10]:
        append_act("obito", death_date.isoformat(), [(person["id"], "falecido")])

    result = _canonical_dataset(dataset)
    validate_dataset(result)
    return result


def _domain_date(value: Any) -> date:
    if not isinstance(value, str):
        raise ValueError("datas de domínio devem ser strings ISO YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError("data de domínio inválida") from error
    if parsed.isoformat() != value:
        raise ValueError("data de domínio fora do formato canônico YYYY-MM-DD")
    return parsed


def validate_dataset(dataset: Dataset) -> None:
    """Reject malformed fields, broken references and inconsistent chronology."""
    if not isinstance(dataset, dict) or set(dataset) != set(TABLE_COLUMNS):
        raise ValueError("a base deve conter exatamente as cinco tabelas de domínio")
    for table, columns in TABLE_COLUMNS.items():
        if not isinstance(dataset[table], list):
            raise ValueError(f"a tabela {table} deve ser uma lista")
        seen = set()
        for row in dataset[table]:
            if not isinstance(row, dict) or set(row) != columns:
                raise ValueError(f"campos inválidos na tabela {table}")
            if any(not isinstance(value, str) or not value.strip() for value in row.values()):
                raise ValueError(f"valores vazios ou tipos inválidos na tabela {table}")
            key = tuple(row[field] for field in TABLE_KEYS[table])
            if key in seen:
                raise ValueError(f"identificador duplicado na tabela {table}")
            seen.add(key)
            for field in columns & DATE_FIELDS:
                _domain_date(row[field])

    prefixes = {"pessoas": "PESSOA", "serventias": "SERVENTIA", "atos": "ATO", "eventos": "EVENTO"}
    for table, prefix in prefixes.items():
        if any(not re.fullmatch(rf"SYN-{prefix}-[0-9]{{6,}}", row["id"]) for row in dataset[table]):
            raise ValueError(f"identificador fora do domínio sintético na tabela {table}")
    people = {row["id"]: row for row in dataset["pessoas"]}
    offices = {row["id"] for row in dataset["serventias"]}
    acts = {row["id"]: row for row in dataset["atos"]}
    if not people or not offices:
        raise ValueError("a base deve conter pessoas e serventias")
    for person in people.values():
        if person["nome_normalizado"] != normalize_name(person["nome"]):
            raise ValueError("nome_normalizado não corresponde à normalização comum")

    members = defaultdict(list)
    for participation in dataset["participacoes"]:
        if participation["ato_id"] not in acts or participation["pessoa_id"] not in people:
            raise ValueError("participação referencia ato ou pessoa inexistente")
        members[participation["ato_id"]].append(participation)
    births: Counter[str] = Counter()
    deaths: dict[str, date] = {}
    marriages = []
    roles = {"nascimento": (1, "registrado"), "casamento": (2, "conjuge"), "obito": (1, "falecido")}
    for act_id, act in acts.items():
        if act["tipo"] not in roles or act["serventia_id"] not in offices:
            raise ValueError("tipo de ato inválido ou serventia inexistente")
        expected_count, expected_role = roles[act["tipo"]]
        participants = members[act_id]
        if len(participants) != expected_count or any(p["papel"] != expected_role for p in participants):
            raise ValueError("quantidade ou papel de participações incompatível com o ato")
        act_day = _domain_date(act["data_registro"])
        for participant in participants:
            person_id = participant["pessoa_id"]
            birthday = _domain_date(people[person_id]["data_nascimento"])
            if act["tipo"] == "nascimento":
                births[person_id] += 1
                if act_day != birthday:
                    raise ValueError("registro de nascimento diverge da data sintética de nascimento")
            elif act_day <= birthday:
                raise ValueError("casamento ou óbito deve ocorrer após o nascimento")
            if act["tipo"] == "casamento":
                marriages.append((person_id, act_day))
                if (act_day.year, act_day.month, act_day.day) < (birthday.year + 18, birthday.month, birthday.day):
                    raise ValueError("cônjuge deve ter ao menos 18 anos no perfil sintético")
            elif act["tipo"] == "obito":
                if person_id in deaths:
                    raise ValueError("pessoa com mais de um registro de óbito")
                deaths[person_id] = act_day
    if any(births[person_id] != 1 for person_id in people):
        raise ValueError("cada pessoa deve possuir exatamente um registro de nascimento")
    if any(person_id in deaths and wedding >= deaths[person_id] for person_id, wedding in marriages):
        raise ValueError("casamento deve ocorrer antes do óbito")

    event_counts: Counter[str] = Counter()
    for event in dataset["eventos"]:
        if event["ato_id"] not in acts:
            raise ValueError("evento referencia ato inexistente")
        if event["tipo"] != "registro_criado":
            raise ValueError("tipo de evento fora do vocabulário controlado")
        if _domain_date(event["data_evento"]) != _domain_date(acts[event["ato_id"]]["data_registro"]):
            raise ValueError("evento de criação deve coincidir com a data do registro")
        event_counts[event["ato_id"]] += 1
    if any(event_counts[act_id] != 1 for act_id in acts):
        raise ValueError("cada ato deve possuir exatamente um evento de criação")


def canonical_hash(dataset: Dataset) -> str:
    """SHA-256 of validated UTF-8 JSON, independent of row or dictionary order."""
    validate_dataset(dataset)
    content = json.dumps(_canonical_dataset(dataset), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def build_manifest(
    dataset: Dataset,
    *,
    seed: int = 42,
    reference_date: date = DEFAULT_REFERENCE_DATE,
) -> dict[str, Any]:
    """Record reproducibility inputs and versions, never operational secrets."""
    _check_parameters(len(dataset.get("pessoas", [])), seed, reference_date)
    digest = canonical_hash(dataset)
    return {
        "generator_version": GENERATOR_VERSION,
        "python_version": platform.python_version(),
        "faker_version": version("Faker"),
        "locale": "pt_BR",
        "seed": seed,
        "size": len(dataset["pessoas"]),
        "reference_date": reference_date.isoformat(),
        "counts": {table: len(dataset[table]) for table in sorted(TABLE_COLUMNS)},
        "act_counts": dict(sorted(Counter(row["tipo"] for row in dataset["atos"]).items())),
        "canonical_sha256": digest,
        "canonical_format": "UTF-8 JSON; sorted table/field keys and primary keys; ISO dates; no operational data",
    }


def load_dataset(engine: Any, dataset: Dataset) -> bool:
    """Load into PostgreSQL atomically; return False only for identical content.

    Existing partial or different domain data causes a ValueError, with no
    mutation. A transaction-scoped table lock serializes concurrent loaders.
    Migrations must already have created the five domain tables.
    """
    from sqlalchemy import MetaData, select, text

    from contextlib import nullcontext
    validate_dataset(dataset)
    if engine.dialect.name != "postgresql":
        raise ValueError("a carga requer PostgreSQL; não existe fallback SQLite")
    expected_hash = canonical_hash(dataset)
    with (engine.begin() if hasattr(engine, "connect") else nullcontext(engine)) as connection:
        metadata = MetaData()
        metadata.reflect(bind=connection, only=list(TABLE_COLUMNS))
        connection.execute(text("LOCK TABLE pessoas, serventias, atos, participacoes, eventos IN SHARE ROW EXCLUSIVE MODE"))
        existing: Dataset = {}
        for name, columns in TABLE_COLUMNS.items():
            table = metadata.tables[name]
            rows = connection.execute(select(*(table.c[field] for field in sorted(columns)))).mappings().all()
            existing[name] = [
                {field: value.isoformat() if field in DATE_FIELDS and isinstance(value, date) else value for field, value in row.items()}
                for row in rows
            ]
        if any(existing.values()):
            try:
                matches = canonical_hash(existing) == expected_hash
            except ValueError as error:
                raise ValueError("base existente incompleta ou inválida; carga cancelada") from error
            if not matches:
                raise ValueError("base existente diverge da população solicitada; carga cancelada")
            return False
        for name in INSERT_ORDER:
            if dataset[name]:
                rows = [
                    {field: date.fromisoformat(value) if field in DATE_FIELDS else value for field, value in row.items()}
                    for row in dataset[name]
                ]
                connection.execute(metadata.tables[name].insert(), rows)
    return True


def _write_json(path: Path, content: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gerar e carregar a população sintética do Mini-CIC.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    generate = subparsers.add_parser("generate", help="gravar apenas o dataset JSON")
    load = subparsers.add_parser("load", help="gerar, carregar via DATABASE_URL e gravar o manifesto")
    for subparser in (generate, load):
        subparser.add_argument("--size", type=int, default=1000)
        subparser.add_argument("--seed", type=int, default=42)
        subparser.add_argument("--reference-date", type=date.fromisoformat, default=DEFAULT_REFERENCE_DATE)
    generate.add_argument("--output", type=Path, required=True)
    load.add_argument("--manifest", type=Path, required=True, help="arquivo de saída do manifesto validado")
    args = parser.parse_args(argv)
    try:
        dataset = generate_dataset(args.size, args.seed, args.reference_date)
        if args.command == "generate":
            _write_json(args.output, dataset)
            print(json.dumps({"canonical_sha256": canonical_hash(dataset), "size": args.size}))
            return 0
        from sqlalchemy import create_engine
        from sqlalchemy.exc import SQLAlchemyError

        database_url = os.environ.get("DATABASE_URL")
        if not database_url:
            raise ValueError("DATABASE_URL não configurada")
        engine = create_engine(database_url, hide_parameters=True)
        try:
            loaded = load_dataset(engine, dataset)
        except SQLAlchemyError:
            print("Falha na carga PostgreSQL; nenhuma credencial ou detalhe SQL será exibido.", file=sys.stderr)
            return 1
        finally:
            engine.dispose()
        manifest = build_manifest(dataset, seed=args.seed, reference_date=args.reference_date)
        _write_json(args.manifest, manifest)
        print(json.dumps({"loaded": loaded, "canonical_sha256": manifest["canonical_sha256"], "counts": manifest["counts"]}))
        return 0
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
