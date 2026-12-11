"""两组事件里哪些是同一个事件（第 2 期设计文档 3.5、3.6）。"""
import numpy as np
import pytest

from core.analysis import matching as m


def arrays(spans):
    spans = sorted(spans)
    return np.array([s for s, _ in spans], dtype=np.int64), np.array([e for _, e in spans], dtype=np.int64)


def test_same_event_needs_half_of_the_shorter_one():
    assert m.is_same(100, 200, 100, 200)
    assert m.is_same(100, 200, 150, 400)            # 重叠 50 = 较短者（100）的一半
    assert not m.is_same(100, 200, 151, 400)
    assert m.is_same(100, 1000, 500, 520)           # 短的整个落在长的里面
    assert not m.is_same(100, 200, 200, 300)        # 只是相接


def test_boundary_tolerance_is_the_larger_of_the_two():
    assert m.boundary_tolerance(10, 50_000.0) == pytest.approx(10.0)          # 0.2 ms = 10 个采样点
    assert m.boundary_tolerance(1000, 50_000.0) == pytest.approx(250.0)       # 25%
    assert m.boundary_tolerance(1000, 50_000.0, 0.5, 0.0) == pytest.approx(25.0)


def test_links_match_brute_force():
    rng = np.random.default_rng(3)
    for _ in range(20):
        a = arrays([(int(s), int(s + d)) for s, d in zip(rng.integers(0, 5000, 60), rng.integers(1, 200, 60))])
        b = arrays([(int(s), int(s + d)) for s, d in zip(rng.integers(0, 5000, 70), rng.integers(1, 200, 70))])
        expected = sorted((i, j) for i in range(60) for j in range(70) if m.is_same(a[0][i], a[1][i], b[0][j], b[1][j]))
        assert [tuple(p) for p in m.links(*a, *b)] == expected                 # 两边内部都有重叠的事件


def test_links_with_empty_lists():
    a = arrays([(0, 10)])
    empty = (np.empty(0, dtype=np.int64), np.empty(0, dtype=np.int64))
    assert m.links(*a, *empty).shape == (0, 2) and m.links(*empty, *a).shape == (0, 2)


def test_relations_and_boundary_differences():
    a = arrays([(100, 200), (300, 400), (500, 900), (1000, 1100), (1200, 1250), (1260, 1300)])
    b = arrays([(105, 190), (510, 600), (700, 880), (1195, 1305), (2000, 2100)])
    result = m.compare(*a, *b)
    assert [tuple(p) for p in result["pairs"]] == [(0, 0), (2, 1), (2, 2), (4, 3), (5, 3)]
    assert list(result["relation_a"]) == [m.ONE_TO_ONE, m.ONLY, m.MULTI, m.ONLY, m.MULTI, m.MULTI]
    assert list(result["relation_b"]) == [m.ONE_TO_ONE, m.MULTI, m.MULTI, m.MULTI, m.ONLY]
    assert list(result["partner_a"]) == [0, -1, -1, -1, -1, -1] and result["partner_b"][0] == 0
    assert result["start_difference"][0] == 5 and result["end_difference"][0] == -10
    assert result["counts"] == {"one_to_one": 1, "multi_a": 3, "multi_b": 3, "only_a": 2, "only_b": 1}
