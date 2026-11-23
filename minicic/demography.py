"""Offline period life table. The 90+ tail is an explicit modelling assumption."""
from bisect import bisect_right
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
from random import Random

SOURCE = Path(__file__).resolve().parents[1] / 'dados/demografia/ibge_tcm_2024_ambos.json'


@lru_cache(maxsize=1)
def life_table():
    table = json.loads(SOURCE.read_text())
    original = SOURCE.with_suffix('.xlsx')
    if hashlib.sha256(original.read_bytes()).hexdigest() != table['source_sha256']:
        raise ValueError('Fonte demográfica diverge do hash versionado.')
    rows = table['rows']
    if [row['age'] for row in rows] != list(range(91)):
        raise ValueError('Tábua deve conter idades 0 a 90.')
    survival = 1.0
    cdf = []
    for row in rows[:90]:
        q = row['qx_per_thousand'] / 1000
        if not 0 <= q < 1:
            raise ValueError('Probabilidade anual inválida.')
        survival *= 1 - q
        cdf.append(1 - survival)
    return table, tuple(cdf)


def sample_lifetime(rng: Random) -> float:
    table, cdf = life_table()
    u = rng.random()
    age = bisect_right(cdf, u)
    if age < 90:
        lower = cdf[age - 1] if age else 0.0
        return age + (u - lower) / (cdf[age] - lower)
    conditional = (u - cdf[-1]) / (1 - cdf[-1])
    return 90 - math.log1p(-conditional) * table['rows'][-1]['ex']


def source_manifest():
    table, _ = life_table()
    return {key: table[key] for key in ('source_url', 'source_sha256', 'year', 'population', 'units', 'tail')} | {
        'normalized_sha256': hashlib.sha256(SOURCE.read_bytes()).hexdigest()}


def evaluate_mortality(size=100000, seed=404):
    table, cdf = life_table()
    rng = Random(seed)
    lives = sorted(sample_lifetime(rng) for _ in range(size))
    from bisect import bisect_left
    observed = [1 - bisect_left(lives, age) / size for age in range(91)]
    expected = [1.0] + [1 - value for value in cdf]
    deviation = max(abs(a - b) for a, b in zip(observed, expected))
    mean = sum(lives) / size
    target = table['rows'][0]['ex']
    return {'n': size, 'seed': seed, 'mean_years': mean, 'ibge_e0': target,
            'mean_absolute_error': abs(mean-target), 'max_survival_deviation': deviation,
            'survival': [{'age': age, 'observed': a, 'expected': b}
                         for age, (a,b) in enumerate(zip(observed, expected))],
            'passed': deviation <= .01 and abs(mean-target) <= .5,
            'scope': 'Unconditional sampler; not the censored family population',
            'source': source_manifest()}
