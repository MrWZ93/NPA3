"""Histogram range helpers and shared navigation compatibility imports."""
import numpy as np
from gui.plot_interaction import AxisView, RegionInteraction

AUTO_Y_MARGIN = 0.06


def visible_range(y, fs, x0, x1):
    """均匀采样数据 y（第一个点时间为 0）在 [x0, x1] 内的 (min, max)；无数据返回 None。"""
    n = len(y)
    i0 = max(0, int(np.floor(min(x0, x1) * fs)))
    i1 = min(n, int(np.ceil(max(x0, x1) * fs)) + 1)
    if i1 <= i0:
        return None
    seg = y[i0:i1]
    with np.errstate(all='ignore'):
        lo, hi = np.nanmin(seg), np.nanmax(seg)
    if not (np.isfinite(lo) and np.isfinite(hi)):
        return None
    return float(lo), float(hi)


def padded_ylim(lo, hi, margin=AUTO_Y_MARGIN):
    span = hi - lo
    if span <= 0:
        span = abs(lo) * 0.1 if lo != 0 else 1.0
        lo, hi = lo - span / 2, hi + span / 2
    pad = span * margin
    return lo - pad, hi + pad
