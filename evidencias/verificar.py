"""Confere a seleção publicada, sem PostgreSQL ou novos experimentos."""
from pathlib import Path
from collections import Counter
import hashlib
import json
import math
import statistics

BASE = Path(__file__).resolve().parent


def read(path):
    return json.loads((BASE / path).read_text())


def main():
    manifest = read('artifact-hashes.json')
    for name, entry in manifest['files'].items():
        path = BASE / name
        assert path.is_file(), f'Arquivo ausente: {name}'
        data = path.read_bytes()
        assert len(data) == entry['bytes'], f'Tamanho divergente: {name}'
        assert hashlib.sha256(data).hexdigest() == entry['sha256'], f'Hash divergente: {name}'

    current = 'extensoes-busca/20261123T004240119066Z/'
    positive = read(current + 'positive-diagnostics.json')
    negative = read(current + 'negative-diagnostics.json')
    quality = read(current + 'quality.json')
    recall = sum(r['rank'] is not None and r['rank'] <= 5 for r in positive) / len(positive)
    mrr = sum(1 / r['rank'] if r['rank'] is not None and r['rank'] <= 20 else 0 for r in positive) / len(positive)
    assert math.isclose(recall, quality['overall']['Recall@5'])
    assert math.isclose(mrr, quality['overall']['MRR@20'])
    assert sum(r['candidate_count'] > 0 for r in negative) == quality['negatives']['with_candidates']

    raw = read(current + 'benchmark/http-raw.json')
    benchmark = read(current + 'benchmark/benchmark.json')
    assert dict(Counter(str(r['status']) for r in raw)) == benchmark['status_counts']
    for phase, modes in benchmark['by_round'].items():
        for mode, measured in modes.items():
            values = [r['elapsed_ms'] for r in raw if r['phase'] == phase and r['mode'] == mode]
            cuts = statistics.quantiles(values, n=100, method='inclusive')
            assert math.isclose(cuts[49], measured['p50_ms'], abs_tol=1e-8)
            assert math.isclose(cuts[94], measured['p95_ms'], abs_tol=1e-8)
    print(json.dumps({'status': 'passed', 'files_checked': len(manifest['files']),
                      'Recall@5': recall, 'MRR@20': mrr, 'http_records': len(raw),
                      'new_experiments': False}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
