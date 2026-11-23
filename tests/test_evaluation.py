"""Known-rank examples, stratification and freezing inputs."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from experiments import metrics, percentile, sets
from minicic.data import generate_dataset
from minicic.legacy_data import generate_dataset
from minicic.normalization import normalize_name


def test_retrieval_metrics_known_positions():
    result = metrics([{'rank': 1}, {'rank': 5}, {'rank': 20}, {'rank': 0}, {'rank': 21}])
    assert result['Recall@5'] == .4
    assert result['MRR@20'] == (1 + 1/5 + 1/20)/5
    assert percentile([10, 20, 30], .5) == 20


def test_sets_are_deterministic_and_disjoint():
    dataset = generate_dataset(size=1000)
    queries = sets(dataset)
    assert queries == sets(dataset)
    assert len(queries['holdout']) == 100
    assert {x['target'] for x in queries['development']}.isdisjoint(x['target'] for x in queries['holdout'])
    from collections import Counter
    assert set(Counter(x['stratum'] for x in queries['holdout']).values()) == {20}
    for case in queries['holdout']:
        person = dataset['pessoas'][int(case['target'].split('-')[-1])-1]
        assert case['normalization_only'] == (normalize_name(case['term']) == person['nome_normalizado'])
