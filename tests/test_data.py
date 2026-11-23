"""Unit tests for the synthetic population; no database substitute is used."""

from collections import Counter
from copy import deepcopy
from datetime import date
from types import SimpleNamespace

import pytest

from minicic.data import build_manifest, canonical_hash, generate_dataset, load_dataset, validate_dataset
from minicic.legacy_data import generate_dataset
from minicic.normalization import normalize_name


@pytest.mark.parametrize(
    ("original", "expected"),
    [
        ("  JOSÉ\t DA\nSILVA  ", "jose da silva"),
        ("Jose\u0301 da Silva", "jose da silva"),
        ("Ana\u00a0Maria de Souza", "ana maria de souza"),
        ("D’Ávila-Souza", "d’avila-souza"),
        ("Straße", "strasse"),
        (" \t\n", ""),
    ],
)
def test_normalization_contract(original, expected):
    assert normalize_name(original) == expected
    assert normalize_name(normalize_name(original)) == expected


def test_default_population_counts_and_directed_examples():
    dataset = generate_dataset()
    assert {name: len(rows) for name, rows in dataset.items()} == {
        "pessoas": 1000,
        "serventias": 10,
        "atos": 1200,
        "participacoes": 1300,
        "eventos": 1200,
    }
    assert Counter(row["tipo"] for row in dataset["atos"]) == {"nascimento": 1000, "casamento": 100, "obito": 100}
    assert [person["nome"] for person in dataset["pessoas"][:3]] == ["José da Silva", "José da Silva", "Ana Maria de Souza"]
    assert [person["nome_normalizado"] for person in dataset["pessoas"][:2]] == ["jose da silva"] * 2
    assert all(set(person) == {"id", "nome", "nome_normalizado", "data_nascimento"} for person in dataset["pessoas"])
    assert validate_dataset(dataset) is None


@pytest.mark.parametrize("size", [1, 2, 3, 9, 10, 17, 20])
def test_small_profiles_keep_proportions_and_integrity(size):
    dataset = generate_dataset(size=size)
    assert len(dataset["pessoas"]) == size
    assert len(dataset["serventias"]) == min(10, size)
    assert len(dataset["atos"]) == size + 2 * (size // 10)
    assert len(dataset["participacoes"]) == size + 3 * (size // 10)
    assert validate_dataset(dataset) is None


def test_three_generations_have_equal_data_hashes_and_manifests():
    datasets = [generate_dataset() for _ in range(3)]
    assert datasets[0] == datasets[1] == datasets[2]
    assert len({canonical_hash(dataset) for dataset in datasets}) == 1
    manifests = [build_manifest(dataset) for dataset in datasets]
    assert manifests[0] == manifests[1] == manifests[2]
    manifest = manifests[0]
    assert manifest["reference_date"] == "2026-01-01"
    assert manifest["seed"] == 42
    assert manifest["locale"] == "pt_BR"
    assert manifest["size"] == 1000
    assert manifest["act_counts"] == {"nascimento": 1000, "casamento": 100, "obito": 100}
    assert manifest["python_version"] and manifest["faker_version"] and manifest["generator_version"]
    assert not ({"timestamp", "generated_at", "database_url", "token", "auditoria"} & set(manifest))


def test_canonical_hash_ignores_mapping_and_row_order():
    dataset = generate_dataset(size=20)
    reordered = {
        table: [dict(reversed(list(row.items()))) for row in reversed(rows)]
        for table, rows in reversed(list(dataset.items()))
    }
    assert canonical_hash(reordered) == canonical_hash(dataset)


def test_hash_changes_when_seed_or_domain_dates_change():
    dataset = generate_dataset(size=20)
    assert canonical_hash(dataset) != canonical_hash(generate_dataset(size=20, seed=43))
    assert canonical_hash(dataset) != canonical_hash(generate_dataset(size=20, reference_date=date(2027, 1, 1)))
    changed = deepcopy(dataset)
    changed["pessoas"][0]["nome"] = "Nome Sintético Alterado"
    changed["pessoas"][0]["nome_normalizado"] = normalize_name(changed["pessoas"][0]["nome"])
    assert canonical_hash(dataset) != canonical_hash(changed)


def test_chronology_and_foreign_keys_are_consistent():
    dataset = generate_dataset()
    people = {row["id"]: row for row in dataset["pessoas"]}
    acts = {row["id"]: row for row in dataset["atos"]}
    offices = {row["id"] for row in dataset["serventias"]}
    married_people = set()
    for participant in dataset["participacoes"]:
        act = acts[participant["ato_id"]]
        person = people[participant["pessoa_id"]]
        assert act["serventia_id"] in offices
        assert person["data_nascimento"] <= act["data_registro"] <= "2026-01-01"
        if act["tipo"] == "casamento":
            assert person["id"] not in married_people
            married_people.add(person["id"])
            assert act["data_registro"] == "2018-01-01"
        elif act["tipo"] == "obito":
            assert act["data_registro"] == "2024-01-01"
    assert len(married_people) == 200
    assert all(event["data_evento"] == acts[event["ato_id"]]["data_registro"] for event in dataset["eventos"])


@pytest.mark.parametrize(
    "mutation",
    [
        lambda data: data["pessoas"].append(dict(data["pessoas"][0])),
        lambda data: data["pessoas"][0].update(id="12345678900"),
        lambda data: data["pessoas"][0].update(cpf="00000000000"),
        lambda data: data["pessoas"][0].update(nome_normalizado="incorrect"),
        lambda data: data["pessoas"][0].update(data_nascimento="01/01/2000"),
        lambda data: data["atos"][0].update(serventia_id="SYN-SERVENTIA-999999"),
        lambda data: data["atos"][0].update(tipo="divorcio"),
        lambda data: data["participacoes"][0].update(pessoa_id="SYN-PESSOA-999999"),
        lambda data: data["participacoes"][0].update(ato_id="SYN-ATO-999999"),
        lambda data: data["participacoes"][0].update(papel="conjuge"),
        lambda data: data["participacoes"].pop(),
        lambda data: data["eventos"][0].update(ato_id="SYN-ATO-999999"),
        lambda data: data["eventos"][0].update(data_evento="1900-01-01"),
        lambda data: data["eventos"].pop(),
        lambda data: data.update(auditoria=[]),
    ],
)
def test_invalid_population_is_rejected_before_hashing_or_loading(mutation):
    dataset = generate_dataset(size=20)
    mutation(dataset)
    with pytest.raises(ValueError):
        validate_dataset(dataset)
    with pytest.raises(ValueError):
        canonical_hash(dataset)
    # No connection is attempted even when an unusable engine is supplied.
    with pytest.raises(ValueError):
        load_dataset(None, dataset)


def test_marriage_after_death_is_rejected():
    dataset = generate_dataset(size=20)
    marriage = next(row for row in dataset["atos"] if row["tipo"] == "casamento")
    marriage["data_registro"] = "2025-01-01"
    next(row for row in dataset["eventos"] if row["ato_id"] == marriage["id"])["data_evento"] = "2025-01-01"
    with pytest.raises(ValueError, match="casamento deve ocorrer antes do óbito"):
        validate_dataset(dataset)


def test_missing_birth_is_rejected_even_without_broken_foreign_keys():
    dataset = generate_dataset(size=20)
    missing = dataset["atos"].pop(0)["id"]
    dataset["eventos"] = [row for row in dataset["eventos"] if row["ato_id"] != missing]
    dataset["participacoes"] = [row for row in dataset["participacoes"] if row["ato_id"] != missing]
    with pytest.raises(ValueError, match="exatamente um registro de nascimento"):
        validate_dataset(dataset)


@pytest.mark.parametrize("size", [0, -1, True, 1.5])
def test_invalid_size_is_rejected(size):
    with pytest.raises(ValueError, match="size"):
        generate_dataset(size=size)


def test_load_explicitly_requires_postgresql():
    engine = SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))
    with pytest.raises(ValueError, match="requer PostgreSQL"):
        load_dataset(engine, generate_dataset(size=3))
