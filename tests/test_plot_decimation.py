#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
min-max 降采样绘图的正确性测试。
运行: pytest tests/test_plot_decimation.py  或  python tests/test_plot_decimation.py
"""
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.plot_decimation import (  # noqa: E402
    MinMaxDecimator, DecimatedLine, plot_line, MIN_POINTS_FOR_DECIMATION,
)

FS = 250_000.0
SIZES = [60_001, 1_000_003, 3_000_017]   # 故意不能被桶大小整除
WIDTHS = [300, 1234, 2600]


def make_signal(n, seed=0, with_nan=False):
    rng = np.random.default_rng(seed)
    y = rng.standard_normal(n)
    spikes = np.unique(rng.integers(0, n, 60))
    spikes = np.unique(np.concatenate([spikes, [0, n - 1]]))   # 首尾也放尖峰
    sign = np.where(rng.random(len(spikes)) < 0.5, -1.0, 1.0)
    y[spikes] = sign * rng.uniform(30.0, 80.0, len(spikes))    # 单采样点尖峰，幅度各不相同
    if with_nan:
        nan_pos = rng.integers(0, n, 500)
        nan_pos = np.setdiff1d(nan_pos, spikes)
        y[nan_pos] = np.nan
        y[n // 3:n // 3 + 5000] = np.nan                        # 一整段 NaN
        spikes = spikes[(spikes < n // 3) | (spikes >= n // 3 + 5000)]
    return y, spikes


def views(n, rng, count=25):
    yield 0, n
    for _ in range(count):
        span = int(10 ** rng.uniform(2, np.log10(n)))
        a = int(rng.integers(0, max(n - span, 1)))
        yield a, min(a + span, n)


def check_channel(y, spikes, x=None):
    n = len(y)
    dec = MinMaxDecimator(y, x=x, sampling_rate=FS)
    assert dec.active
    t = np.arange(n) / FS if x is None else x
    rng = np.random.default_rng(1)
    for width in WIDTHS:
        for a, b in views(n, rng):
            key = dec.view_key(t[a], t[b - 1], width)
            idx = dec.select_indices(key)
            xs, ys = dec.select(key)
            # 1. 画出的点全部是真实采样点，且按时间升序
            assert np.all(np.diff(idx) >= 0)
            assert np.array_equal(ys, y[idx], equal_nan=True)
            assert np.array_equal(xs, t[idx])
            # 2. 首尾采样点始终存在（X 轴范围不变）
            assert idx[0] == 0 and idx[-1] == n - 1
            # 3. 可见范围内的每个尖峰都被画出。
            #    若同一个桶（不到一个像素宽）里有多个同向尖峰，只保留幅度最大的那个，
            #    所以检查：尖峰所在的一个桶宽以内，一定画了一个幅度不小于它的点。
            vis = spikes[(spikes >= a) & (spikes < b)]
            bucket = -(-(key[1] - key[0]) // key[2])
            for p in vis:
                near = idx[(idx > p - bucket) & (idx < p + bucket)]
                if y[p] > 0:
                    assert np.nanmax(y[near]) >= y[p], "visible spike dropped"
                else:
                    assert np.nanmin(y[near]) <= y[p], "visible spike dropped"
            # 4. 可见范围内的最大/最小值与完整数据一致
            sel = ys[(idx >= a) & (idx < b)]
            if not np.all(np.isnan(y[a:b])):
                assert np.nanmin(sel) == np.nanmin(y[a:b])
                assert np.nanmax(sel) == np.nanmax(y[a:b])
            # 5. 全局极值始终存在（Y 轴自动范围不变）
            assert np.nanmin(ys) == np.nanmin(y) and np.nanmax(ys) == np.nanmax(y)
            # 6. 放大到点数足够少时，可见范围内的原始点一个不少
            if b - a <= 2 * width:
                assert np.isin(np.arange(a, b), idx).all()


def test_spikes_and_extrema_uniform_axis():
    for n in SIZES:
        y, spikes = make_signal(n)
        check_channel(y, spikes)


def test_spikes_and_extrema_with_nan():
    for n in SIZES[:2]:
        y, spikes = make_signal(n, seed=3, with_nan=True)
        check_channel(y, spikes)


def test_explicit_time_axis_and_int_data():
    n = 1_000_003
    y, spikes = make_signal(n, seed=5)
    yi = (y * 100).astype(np.int16)
    y = yi
    t = np.cumsum(np.full(n, 1.0 / FS)) + 12.5       # 不从 0 开始的时间轴
    check_channel(y, spikes, x=t)


def test_small_or_unusual_data_is_not_decimated():
    y = np.random.default_rng(0).standard_normal(MIN_POINTS_FOR_DECIMATION)
    assert not MinMaxDecimator(y, sampling_rate=FS).active
    big = np.zeros(200_000)
    t = np.arange(200_000) / FS
    t_bad = t.copy(); t_bad[1000] = -1.0
    assert not MinMaxDecimator(big, x=t_bad, sampling_rate=FS).active   # 时间轴不单调
    assert not MinMaxDecimator(big.reshape(-1, 2), sampling_rate=FS).active
    fig = Figure(); FigureCanvasAgg(fig); ax = fig.add_subplot(111)
    line, x_axis = plot_line(ax, y, sampling_rate=FS)
    assert not isinstance(line, DecimatedLine)
    assert np.array_equal(line.get_ydata(), y) and np.array_equal(line.get_xdata(), x_axis)


def test_source_data_is_never_modified():
    y, _ = make_signal(1_000_003, seed=7, with_nan=True)
    before = y.copy()
    dec = MinMaxDecimator(y, sampling_rate=FS)
    for width in WIDTHS:
        dec.select(dec.view_key(0.3, 2.9, width))
    assert np.array_equal(y, before, equal_nan=True)


def _ink_envelope(canvas, ax):
    """返回每个像素列中曲线墨迹的最上/最下行号（没有墨迹为 -1）。"""
    buf = np.asarray(canvas.buffer_rgba())
    h = buf.shape[0]
    bb = ax.bbox
    x0, x1 = int(np.ceil(bb.x0)) + 2, int(np.floor(bb.x1)) - 2
    y0, y1 = h - int(np.floor(bb.y1)) + 2, h - int(np.ceil(bb.y0)) - 2
    ink = buf[y0:y1, x0:x1, 0] > 128        # 红色曲线、白底、无网格
    ink &= buf[y0:y1, x0:x1, 1] < 128
    has = ink.any(axis=0)
    top = np.where(has, ink.argmax(axis=0), -1)
    bot = np.where(has, ink.shape[0] - 1 - ink[::-1].argmax(axis=0), -1)
    return top, bot


def _render(y, xlim, decimate):
    import matplotlib.pyplot as plt
    with plt.rc_context({"path.simplify": False, "agg.path.chunksize": 20000}):
        fig = Figure(figsize=(10, 4), dpi=100)
        canvas = FigureCanvasAgg(fig)
        ax = fig.add_axes([0.08, 0.1, 0.9, 0.85])
        if decimate:
            line = DecimatedLine(MinMaxDecimator(y, sampling_rate=FS),
                                 color="red", linewidth=1.0, antialiased=False)
            ax.add_line(line)
            ax.autoscale_view()
        else:
            ax.plot(np.arange(len(y)) / FS, y, color="red", linewidth=1.0, antialiased=False)
        ylim = ax.get_ylim()
        ax.set_xlim(*xlim)
        canvas.draw()
        return _ink_envelope(canvas, ax), ylim


def _outside_neighbours(a_top, a_bot, b_top, b_bot):
    """b 的各列上下边界超出 a 相邻三列范围（左右 ±1 列、上下 ±1 px）的列数。"""
    lo = np.minimum.reduce([np.roll(a_top, 1), a_top, np.roll(a_top, -1)])
    hi = np.maximum.reduce([np.roll(a_bot, 1), a_bot, np.roll(a_bot, -1)])
    return int(((b_top < lo - 1) | (b_bot > hi + 1))[1:-1].sum())


def test_rendered_envelope_matches_full_plot():
    """逐像素列比较：降采样绘制与（关闭一切简化的）全量绘制的上下边界。"""
    n = 2_000_003
    y, _ = make_signal(n, seed=11)
    y += np.sin(np.arange(n) / 40000.0) * 5
    dur = n / FS
    for xlim in [(0, dur), (1.0, 3.5), (2.0, 2.2), (4.0, 4.01), (5.0, 5.0005)]:
        (top_f, bot_f), ylim_f = _render(y, xlim, decimate=False)
        (top_d, bot_d), ylim_d = _render(y, xlim, decimate=True)
        assert ylim_f == ylim_d, "Y 轴自动范围应与全量绘制一致"
        assert np.array_equal(top_f >= 0, top_d >= 0)
        # 允许 1 个像素的误差（尖峰可能落在相邻像素列）：两个方向都不能有超出的列
        assert _outside_neighbours(top_f, bot_f, top_d, bot_d) == 0, f"xlim={xlim}: extra ink"
        assert _outside_neighbours(top_d, bot_d, top_f, bot_f) == 0, f"xlim={xlim}: missing ink"
        # 同一列上完全对齐（±1 px）的列应占绝大多数
        exact = (np.abs(top_f - top_d) <= 1) & (np.abs(bot_f - bot_d) <= 1)
        assert exact.mean() >= 0.99, f"xlim={xlim}: only {exact.mean():.3f} columns identical"


if __name__ == "__main__":
    import time
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            t0 = time.time(); fn(); print(f"PASS {name} ({time.time() - t0:.1f}s)")
