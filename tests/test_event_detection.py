#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
事件检测核心 (core/event_detection.py) 的测试。
运行: pytest tests/test_event_detection.py
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.event_detection import (DetectionParams, count_levels, detect_events,  # noqa: E402
                                  merge_close, noise_mad)

FS = 50000.0


def square_events(n=400000, base=1000.0, sigma=10.0, depth=100.0, sign=-1,
                  starts=(50000, 150000, 250000), length=500, seed=0):
    rng = np.random.default_rng(seed)
    x = base + rng.normal(0, sigma, n)
    for s in starts:
        x[s:s + length] += sign * depth
    return x


@pytest.mark.parametrize("method", ["schmitt", "cusum"])
@pytest.mark.parametrize("sign", [-1, 1])
def test_finds_square_events_both_directions(method, sign):
    x = square_events(sign=sign)
    r = detect_events(x, FS, DetectionParams.defaults_for(method))
    assert r.polarity == sign
    assert len(r.events) == 3
    for e, s in zip(r.events, (50000, 150000, 250000)):
        assert abs(e["start_idx"] - s) <= 3
        # CUSUM 的事件电平只在起始几个样本里估一次并冻结，深事件的终点可能提前十几个样本
        # （Nanoscope 的同一算法也是如此）
        assert abs(e["end_idx"] - (s + 500)) <= (3 if method == "schmitt" else 20)
        assert e["depth"] == pytest.approx(100.0, rel=0.05)   # 中位数深度无偏
        assert e["max_dev"] > e["depth"]                     # 最大值偏高
        if method == "schmitt":
            # CUSUM 的起点可能多包含 1 个基线样本，二分分段会把它当成第二个电平（Nanoscope 相同）
            assert e["n_levels"] == 1
    assert r.noise == pytest.approx(10.0, rel=0.05)


def test_noise_is_mad_not_std():
    rng = np.random.default_rng(1)
    x = rng.normal(0, 1, 100000)
    x[:5000] -= 20                       # 5% 事件
    assert noise_mad(x) == pytest.approx(1.0, rel=0.1)
    assert np.std(x) > 3


def test_shallow_sustained_event_cusum_whole_schmitt_fragments():
    # 2.5 sigma、持续 100 ms 的浅事件：双阈值只在噪声凑巧冲过 5 sigma 处触发，碎成很多短事件；
    # CUSUM 累积整段偏离，给出一个完整事件
    x = square_events(depth=25.0, length=5000, starts=(100000,))
    sch = detect_events(x, FS, DetectionParams(method="schmitt", polarity=-1))
    cus = detect_events(x, FS, DetectionParams(method="cusum", polarity=-1, min_dwell_s=1e-3,
                                               merge_gap_s=5e-4))
    assert len(sch.events) > 10
    assert max(e["end_idx"] - e["start_idx"] for e in sch.events) < 2500
    assert len(cus.events) == 1
    assert abs(cus.events[0]["start_idx"] - 100000) < 50


def test_hysteresis_does_not_fragment():
    # 7 sigma 的事件：退出阈值 2 sigma 时是一个事件；退出阈值接近进入阈值（相当于单阈值）时碎成多段
    x = square_events(depth=70.0, length=1000, starts=(100000,))
    fixed = dict(method="schmitt", polarity=-1, baseline_mode="fixed", fixed_baseline=1000.0)
    assert len(detect_events(x, FS, DetectionParams(**fixed)).events) == 1
    assert len(detect_events(x, FS, DetectionParams(k_in=5.0, k_out=4.99, **fixed)).events) > 5


def test_merge_and_occupancy_refusal():
    s = np.array([0, 110, 1000, 2000])
    e = np.array([100, 200, 1010, 2010])
    s2, e2, merged, refused = merge_close(s, e, gap=20)
    assert list(s2) == [0, 1000, 2000] and list(e2) == [200, 1010, 2010]
    assert merged == 1 and refused == 0
    # 两个短事件隔得远：合并后大部分是基线 → 拒绝
    s3, e3, merged, refused = merge_close(np.array([0, 90]), np.array([10, 100]), gap=100)
    assert len(s3) == 2 and refused == 1


def test_noise_region_and_duty_cycle_warning():
    # 事件占一半时间：整段 MAD 被抬高，并给出警告；指定无事件区间后恢复
    x = square_events(n=200000, depth=80.0, length=1000, starts=range(10000, 200000, 2000))
    whole = detect_events(x, FS, DetectionParams(method="schmitt", polarity=-1, baseline_mode="fixed",
                                                  fixed_baseline=1000.0, noise_mode="mad"))
    # 整段 sigma 被事件抬高到 >4 倍，阈值跟着变高，一个事件都找不到；此时只能靠"安静段"诊断给出警告
    assert whole.noise > 15 and len(whole.events) == 0
    assert any("quietest" in w for w in whole.warnings)
    reg = detect_events(x, FS, DetectionParams(method="schmitt", polarity=-1, baseline_mode="fixed",
                                                fixed_baseline=1000.0, noise_region=(0, 9000)))
    assert reg.noise == pytest.approx(10.0, rel=0.1)
    assert len(reg.events) == 95
    # 默认的"最安静时段"噪声不需要指定区间
    quiet = detect_events(x, FS, DetectionParams(method="schmitt", polarity=-1, baseline_mode="fixed",
                                                  fixed_baseline=1000.0))
    assert quiet.noise == pytest.approx(10.0, rel=0.1)
    assert len(quiet.events) == 95 and quiet.warnings == []


def test_adaptive_baseline_follows_drift_not_events():
    n = 500000
    x = square_events(n=n, starts=(100000, 300000), length=1000)
    x += np.linspace(0, 200, n)                   # 漂移 200
    r = detect_events(x, FS, DetectionParams(method="schmitt"))
    assert len(r.events) == 2
    for e in r.events:
        assert e["depth"] == pytest.approx(100.0, rel=0.1)


def test_count_levels_two_steps():
    rng = np.random.default_rng(3)
    seg = np.r_[np.full(300, 50.0), np.full(300, 100.0)] + rng.normal(0, 5, 600)
    assert count_levels(seg) == 2
    assert count_levels(rng.normal(0, 5, 600)) == 1


def test_bad_parameters_are_refused():
    x = square_events()
    with pytest.raises(ValueError):
        detect_events(x, FS, DetectionParams(k_in=2.0, k_out=2.0))
    with pytest.raises(ValueError):
        detect_events(x, FS, DetectionParams(polarity=3))
    x[5] = np.nan
    with pytest.raises(ValueError):
        detect_events(x, FS)


def test_max_dwell_keeps_but_rejects():
    x = square_events(length=5000)
    r = detect_events(x, FS, DetectionParams(method="schmitt", max_dwell_s=0.05))
    assert len(r.events) == 3
    assert all(not e["accepted"] and "dwell>max" in e["flag"] for e in r.events)


def test_no_noise_warning_on_clean_trace():
    r = detect_events(square_events(), FS, DetectionParams())
    assert r.warnings == []


def test_quiet_noise_unbiased_on_pure_noise():
    from core.event_detection import quiet_noise
    rng = np.random.default_rng(7)
    assert quiet_noise(rng.normal(0, 3.0, 500000), FS) == pytest.approx(3.0, rel=0.03)


def _frequent_sublevel_trace(seed=0, n=162000):
    """关闭态只占约 40% 的时间，最小台阶 (+12，约 5.5 sigma) 占约 35%，另有更高台阶和缓慢漂移。"""
    rng = np.random.default_rng(seed)
    levels = np.array([0.0, 12.0, 45.0, 90.0, 170.0])
    dwell = [4, 2.5, 1.5, 1.2, 1.0]
    state = np.zeros(n, int)
    i = s_ = 0
    while i < n:
        L = max(1, int(rng.exponential(dwell[s_] * 1e-3 * FS)))
        state[i:i + L] = s_
        i += L
        if s_ == 0:
            s_ = 1 if rng.random() < 0.9 else 0
        elif s_ == len(levels) - 1:
            s_ -= 1
        else:
            s_ = s_ + 1 if rng.random() < 0.35 else s_ - 1
    drift = 2.0 * np.sin(2 * np.pi * np.arange(n) / FS / 2)
    x = 30.0 + drift + levels[state] + rng.normal(0, 2.2, n)
    return x, 30.0 + drift, state


def test_baseline_is_closed_state_when_sublevel_is_frequent():
    # 回归：基线用中位数 + 整段 MAD 屏蔽时，被频繁出现的最小台阶抬高约一个台阶
    x, true_base, state = _frequent_sublevel_trace()
    r = detect_events(x, FS, DetectionParams(method="schmitt", k_in=4.0, k_out=2.0))
    assert r.polarity == 1
    assert np.median(np.abs(r.baseline - true_base)) < 1.0      # 台阶间距 12，噪声 2.2
    assert r.noise == pytest.approx(2.2, rel=0.2)
