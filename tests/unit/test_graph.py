import numpy as np

from most.library.graph import sim_edges


def unit(rows):
    m = np.asarray(rows, dtype=np.float32)
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def test_no_self_loops_and_each_pair_once():
    v = unit(np.random.default_rng(1).random((10, 6)))
    edges = sim_edges(v, k=4, min_cos=0.0)
    assert all(a != b for a, b, _ in edges)
    pairs = [tuple(sorted((a, b))) for a, b, _ in edges]
    assert len(pairs) == len(set(pairs))
    assert all(a < b for a, b, _ in edges)


def test_each_node_contributes_at_most_k_neighbours():
    v = unit(np.random.default_rng(2).random((12, 5)))
    k = 3
    edges = sim_edges(v, k=k, min_cos=0.0)
    assert len(edges) <= 12 * k


def test_min_cos_filters_weak_pairs():
    v = unit([[1, 0], [0.99, 0.14], [0, 1]])
    edges = sim_edges(v, k=2, min_cos=0.5)
    assert [(a, b) for a, b, _ in edges] == [(0, 1)]
    assert edges[0][2] > 0.9


def test_empty_and_single_node():
    assert sim_edges(np.zeros((0, 3), np.float32)) == []
    assert sim_edges(unit([[1, 0]])) == []
