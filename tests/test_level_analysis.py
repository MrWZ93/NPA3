#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
事件内台阶识别 (core/level_analysis.py) 的测试。
运行: pytest tests/test_level_analysis.py
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.level_analysis import (event_windows, fit_levels, idealize,  # noqa: E402
                                 idealize_events, level_summary, transition_counts)

FS = 50000.0
LEVELS = (0.0, 10.0, 20.0, 30.0)


def staircase(seed=0, sigma=2.0, n_events=60):
    """基线 0 上的多台阶事件：每个事件随机走 2-5 个电平，每段 40-400 个样本。"""
    rng = np.random.default_rng(seed)
    x, events, truth = [], [], []
    pos = 0
    for i in range(n_events):
        gap = rng.integers(500, 1500)
        x.append(np.zeros(gap)); pos += gap
        start = pos
        n_seg = rng.integers(2, 6)
        prev = 0
        for _ in range(n_seg):
            lv = rng.choice([l for l in (1, 2, 3) if l != prev])
            L = int(rng.integers(40, 400))
            x.append(np.full(L, LEVELS[lv])); truth.append((pos, pos + L, lv)); pos += L
            prev = lv
        events.append({"id": i, "start_idx": start, "end_idx": pos, "baseline": 0.0})
    x.append(np.zeros(1000))
    sig = np.concatenate(x)
    return sig + rng.normal(0, sigma, sig.size), events, truth


def in_event(x, events):
    return np.concatenate([x[e["start_idx"]:e["end_idx"]] for e in events])


def test_fit_levels_recovers_levels_with_fixed_k():
    x, events, _ = staircase()
    fit = fit_levels(in_event(x, events), k=4, fixed_zero=True, noise=2.0)
    assert fit.means[0] == 0.0
    assert np.allclose(fit.means[1:], LEVELS[1:], atol=0.5)
    assert np.allclose(fit.sigmas[1:], 2.0, rtol=0.15)


def test_bic_picks_number_of_levels():
    x, events, _ = staircase()
    fit = fit_levels(in_event(x, events), k=None, k_max=6, fixed_zero=True, noise=2.0)
    assert fit.k == 4, fit.bic_by_k


def test_without_fixed_zero():
    x, events, _ = staircase()
    fit = fit_levels(in_event(x, events), k=3, fixed_zero=False, noise=2.0)
    assert np.allclose(fit.means, LEVELS[1:], atol=0.5)


def test_idealize_recovers_segments():
    x, events, truth = staircase()
    rows = idealize_events(x, None, events, +1, np.array(LEVELS), FS, min_dwell_s=10 / FS)
    assert len(rows) == len(truth)
    for r, (a, b, lv) in zip(rows, truth):
        assert r["level"] == lv
        assert abs(r["start_idx"] - a) <= 2 and abs(r["end_idx"] - b) <= 2
    # 首尾段标记为被截断
    assert rows[0]["censored"]


def test_min_duration_merges_noise_flicker():
    rng = np.random.default_rng(1)
    dev = np.r_[np.full(300, 10.0), np.full(300, 20.0)] + rng.normal(0, 3.0, 600)   # 间距 10，sigma 3
    raw = idealize(dev, np.array([0.0, 10.0, 20.0]), min_samples=1)
    clean = idealize(dev, np.array([0.0, 10.0, 20.0]), min_samples=20)
    assert len(raw) > 10                      # 不设最短时长时噪声来回穿越阈值
    assert [s[2] for s in clean] == [1, 2]
    assert abs(clean[0][1] - 300) <= 10


def test_brief_real_level_kept_when_long_enough():
    dev = np.r_[np.full(200, 10.0), np.full(30, 30.0), np.full(200, 10.0)]
    segs = idealize(dev, np.array([0.0, 10.0, 20.0, 30.0]), min_samples=10)
    assert [s[2] for s in segs] == [1, 3, 1]


def test_polarity_and_baseline_array():
    x, events, truth = staircase()
    base = np.full(x.size, 100.0)
    down = base - x                      # 向下的事件，基线 100
    rows = idealize_events(down, base, events, -1, np.array(LEVELS), FS, min_dwell_s=10 / FS)
    assert [r["level"] for r in rows] == [lv for _, _, lv in truth]


def test_summary_and_transitions():
    x, events, truth = staircase()
    rows = idealize_events(x, None, events, +1, np.array(LEVELS), FS, min_dwell_s=10 / FS)
    summ = level_summary(rows, np.array(LEVELS))
    assert summ[0]["n_segments"] == 0
    assert sum(s["n_segments"] for s in summ) == len(truth)
    assert sum(s["occupancy"] for s in summ) == pytest.approx(1.0)
    tm = transition_counts(rows, 4)
    assert tm.sum() == len(truth) - len(events)
    assert np.all(np.diag(tm) == 0)


def test_too_few_samples_refused():
    with pytest.raises(ValueError):
        fit_levels(np.zeros(10))


def test_event_windows_margin_does_not_overlap():
    events = [{"start_idx": 100, "end_idx": 200}, {"start_idx": 210, "end_idx": 300},
              {"start_idx": 1000, "end_idx": 1100}]
    w = event_windows(events, 1200, 50)
    assert w[0] == (50, 205) and w[1] == (205, 350) and w[2] == (950, 1150)
    assert event_windows(events, 1120, 50)[2] == (950, 1120)


def test_margin_adds_baseline_segments():
    x, events, truth = staircase()
    rows = idealize_events(x, None, events, +1, np.array(LEVELS), FS, min_dwell_s=10 / FS,
                           margin_s=100 / FS)
    first = [r for r in rows if r["seg"] == 0]
    assert all(r["level"] == 0 and r["censored"] for r in first)
    inner = [r for r in rows if r["level"] != 0]
    assert len(inner) == len(truth)


def test_auto_k_skips_unresolvable_split_of_one_level():
    # 基线噪声不是严格高斯（两种噪声混合）时，BIC 会想用两个分量拟合 0 电平
    rng = np.random.default_rng(4)
    base = np.r_[rng.normal(0, 2.0, 40000), rng.normal(0, 4.0, 40000)]
    lv = np.r_[rng.normal(20, 2.0, 30000), rng.normal(40, 2.0, 30000)]
    fit = fit_levels(np.r_[base, lv], k=None, k_max=6, fixed_zero=True, noise=2.0)
    assert fit.unresolved_pairs() == []
    assert np.allclose(sorted(fit.means), [0, 20, 40], atol=1.0)


def _user_case(seed=0, n=150000):
    """仿照实际遇到的直方图：5 个电平 + 散布在电平之间和上方的过渡/稀少样本。"""
    rng = np.random.default_rng(seed)
    spec = [(0, .002, .12), (.014, .003, .35), (.028, .0035, .06), (.063, .009, .28), (.125, .006, .07)]
    parts = [rng.normal(m, s, int(n * w)) for m, s, w in spec]
    parts += [rng.uniform(0.0, .35, int(n * .07))]
    return np.concatenate(parts), [m for m, _, _ in spec]


@pytest.mark.parametrize("k_max", [7, 9])
def test_scattered_samples_do_not_merge_peaks(k_max):
    # 回归：没有背景分量时，宽高斯吸收散布样本并与真实电平重叠，自动选择退到 3 个电平
    x, truth = _user_case()
    fit = fit_levels(x, k=None, k_max=k_max, noise=0.002)
    assert fit.k == 5
    assert np.allclose(sorted(fit.means), truth, atol=0.002)
    assert 0.02 < fit.background_weight < 0.12


def test_inflated_noise_does_not_hide_close_peaks():
    # 回归：传入的噪声被事件抬高（这里是真实值的 8 倍）时，初值平滑过度，相距较近的峰找不到
    rng = np.random.default_rng(5)
    levels = [0.0, 0.043, 0.066, 0.087, 0.104, 0.13]
    x = np.concatenate([rng.normal(m, 0.0025, 4000) for m in levels])
    fit = fit_levels(x, k=None, k_max=7, noise=0.02)
    assert fit.k == 6
    assert np.allclose(sorted(fit.means), levels, atol=0.002)
