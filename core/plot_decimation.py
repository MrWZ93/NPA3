#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大数据量绘图加速：min-max 包络降采样 (仅影响显示，不修改任何数据)

原理
----
把当前可见的采样点按屏幕像素列分桶，每个桶只保留"最小值点"和"最大值点"
两个真实采样点，再加上桶的首尾点和极值点的相邻点，按时间先后连线。因此：

- 画出来的每一个点都是原始数据里真实存在的 (时间, 数值) 采样点；
- 任何尖峰（哪怕只有一个采样点）一定是所在桶的极值，不会被丢掉；
- 每次重绘都会按当前可见范围、当前像素宽度从完整数据重新计算，
  放大到可见点数足够少时直接画全部原始点；
- 可见范围之外保留一份粗略包络，保证坐标轴自动范围与全量绘制一致。

完整数据始终保存在 DataVisualizer.data / FileDataProcessor 中，
分析、处理、保存都不经过这里。
"""

import logging

import numpy as np
from matplotlib.lines import Line2D

logger = logging.getLogger(__name__)

# 点数不超过该值的通道不做任何降采样，完全按原方式绘制
MIN_POINTS_FOR_DECIMATION = 50_000
# 每个像素列使用的桶数
BUCKETS_PER_PIXEL = 2
# 可见点数 <= RAW_FACTOR * 桶数 时，直接画可见范围内的全部原始点
RAW_FACTOR = 8
# 可见范围之外的粗略包络桶数
COARSE_BUCKETS = 2000
# 预计算层的桶大小（采样点数）
PYRAMID_BUCKET = 64
# 首次绘制（尚不知道像素宽度）时使用的桶数
DEFAULT_BUCKETS = 4000


class MinMaxDecimator:
    """单个通道的 min-max 降采样器。只读取数据，不修改、不复制完整数据。"""

    def __init__(self, y, x=None, sampling_rate=1.0):
        self.y = y
        self.x = x
        self.fs = float(sampling_rate) if sampling_rate else 1.0
        self.n = int(len(y)) if hasattr(y, "__len__") else 0
        self.has_nan = False
        self._pyr = None
        self._coarse = None
        self.active = self._check_usable()
        if self.active:
            self.has_nan = bool(
                np.issubdtype(self.y.dtype, np.floating) and np.isnan(self.y).any()
            )

    # ------------------------------------------------------------------ 可用性
    def _check_usable(self):
        y, x = self.y, self.x
        if not isinstance(y, np.ndarray) or y.ndim != 1:
            return False
        if self.n <= MIN_POINTS_FOR_DECIMATION:
            return False
        if not (np.issubdtype(y.dtype, np.integer) or np.issubdtype(y.dtype, np.floating)):
            return False
        if x is None:
            return self.fs > 0 and np.isfinite(self.fs)
        if not isinstance(x, np.ndarray) or x.ndim != 1 or len(x) != self.n:
            return False
        if not (np.issubdtype(x.dtype, np.integer) or np.issubdtype(x.dtype, np.floating)):
            return False
        # 时间轴必须单调不减（含 NaN 时该判断为 False），否则退回全量绘制
        return bool(np.all(x[1:] >= x[:-1]))

    # ------------------------------------------------------------------ 极值
    def _nan_safe(self, seg):
        if not self.has_nan:
            return seg, seg
        mask = np.isnan(seg)
        return np.where(mask, np.inf, seg), np.where(mask, -np.inf, seg)

    def _one_bucket(self, a, b):
        lo, hi = self._nan_safe(self.y[a:b])
        return a + int(lo.argmin()), a + int(hi.argmax())

    def _raw_extrema(self, a, b, s):
        """
        把 [a, b) 按每桶 s 个点分桶（最后一桶可以不满）。
        返回 (starts, imin, imax)：各桶起始下标、最小值下标、最大值下标（均为绝对下标）。
        """
        m = (b - a) // s
        starts, imin, imax = [], [], []
        if m > 0:
            seg = self.y[a:a + m * s].reshape(m, s)
            lo, hi = self._nan_safe(seg)
            base = a + np.arange(m, dtype=np.int64) * s
            starts.append(base)
            imin.append(base + lo.argmin(axis=1))
            imax.append(base + hi.argmax(axis=1))
        r = a + m * s
        if r < b:  # 尾部余数单独成桶，不能丢
            self._append_one_bucket(r, b, starts, imin, imax)
        return self._concat(starts, imin, imax)

    def _append_one_bucket(self, a, b, starts, imin, imax):
        i_lo, i_hi = self._one_bucket(a, b)
        starts.append(np.array([a], dtype=np.int64))
        imin.append(np.array([i_lo], dtype=np.int64))
        imax.append(np.array([i_hi], dtype=np.int64))

    @staticmethod
    def _concat(*lists):
        empty = np.empty(0, dtype=np.int64)
        return tuple(np.concatenate(l) if l else empty for l in lists)

    def _pyramid(self):
        if self._pyr is None:
            _, imin, imax = self._raw_extrema(0, self.n, PYRAMID_BUCKET)
            self._pyr = (imin, imax)
        return self._pyr

    def _group_pyramid(self, pidx, k, use_min):
        """把预计算层的极值下标 pidx 每 k 个合并成一个桶（最后一组可以不满）。"""
        out = []
        m = len(pidx) // k
        fill = np.inf if use_min else -np.inf

        def pick(block_idx):
            vals = self.y[block_idx]
            if self.has_nan:
                vals = np.where(np.isnan(vals), fill, vals)
            return vals

        if m > 0:
            blk = pidx[:m * k].reshape(m, k)
            vals = pick(blk)
            arg = vals.argmin(axis=1) if use_min else vals.argmax(axis=1)
            out.append(blk[np.arange(m), arg])
        if m * k < len(pidx):
            blk = pidx[m * k:]
            vals = pick(blk)
            arg = int(vals.argmin() if use_min else vals.argmax())
            out.append(blk[arg:arg + 1])
        return np.concatenate(out) if out else np.empty(0, dtype=np.int64)

    def _extrema(self, a, b, s):
        """[a, b) 每桶约 s 个点的 (starts, imin, imax)。桶完整覆盖 [a, b)。"""
        L = PYRAMID_BUCKET
        if s < 2 * L:
            return self._raw_extrema(a, b, s)
        A = -(-a // L)          # 完全落在 [a, b) 内的预计算桶范围 [A, B)
        B = b // L
        if B - A < 2:
            return self._raw_extrema(a, b, s)
        p_imin, p_imax = self._pyramid()
        k = s // L
        starts, imin, imax = [], [], []
        if a < A * L:           # 头部不满一个预计算桶的部分
            self._append_one_bucket(a, A * L, starts, imin, imax)
        starts.append(np.arange(A, B, k, dtype=np.int64) * L)
        imin.append(self._group_pyramid(p_imin[A:B], k, True))
        imax.append(self._group_pyramid(p_imax[A:B], k, False))
        if B * L < b:           # 尾部
            self._append_one_bucket(B * L, b, starts, imin, imax)
        return self._concat(starts, imin, imax)

    @staticmethod
    def _interleave(starts, imin, imax, b):
        """
        每桶保留：第一个点、最后一个点、最小值点、最大值点，以及两个极值点各自
        前后相邻的采样点（这样尖峰的上升沿和下降沿就是真实的线段），按时间先后排列。
        """
        ends = np.empty_like(starts)
        ends[:-1] = starts[1:] - 1
        ends[-1] = b - 1
        out = np.empty((len(starts), 8), dtype=np.int64)
        out[:, 0] = starts
        out[:, 1] = imin - 1
        out[:, 2] = imin
        out[:, 3] = imin + 1
        out[:, 4] = imax - 1
        out[:, 5] = imax
        out[:, 6] = imax + 1
        out[:, 7] = ends
        np.clip(out, starts[:, None], ends[:, None], out=out)
        out.sort(axis=1)
        return out.ravel()

    def _coarse_indices(self):
        if self._coarse is None:
            s = max(-(-self.n // COARSE_BUCKETS), 1)
            _, imin, imax = self._extrema(0, self.n, s)
            ends = np.array([0, self.n - 1], dtype=np.int64)
            self._coarse = np.unique(np.concatenate([imin, imax, ends]))
        return self._coarse

    # ------------------------------------------------------------------ 视图
    def view_key(self, x0, x1, width_px):
        """把可见范围 [x0, x1] 和像素宽度换算成 (起始下标, 结束下标, 桶数)。"""
        if x0 > x1:
            x0, x1 = x1, x0
        n = self.n
        if self.x is None:
            i0 = int(np.floor(np.clip(x0 * self.fs, -1.0, n + 1.0))) if np.isfinite(x0) else 0
            i1 = int(np.ceil(np.clip(x1 * self.fs, -1.0, n + 1.0))) + 1 if np.isfinite(x1) else n
        else:
            i0 = int(np.searchsorted(self.x, x0, side="left"))
            i1 = int(np.searchsorted(self.x, x1, side="right"))
        i0 = min(max(i0, 0), n)
        i1 = min(max(i1, i0), n)
        nb = max(int(width_px) * BUCKETS_PER_PIXEL, 200)
        return (i0, i1, nb)

    def full_key(self):
        return (0, self.n, DEFAULT_BUCKETS)

    def select_indices(self, key):
        """返回该视图下要绘制的采样点下标（升序）。"""
        i0, i1, nb = key
        n = self.n
        span = i1 - i0
        coarse = self._coarse_indices()
        if span <= 0:
            return coarse
        if span <= RAW_FACTOR * nb:
            a, b = max(i0 - 1, 0), min(i1 + 1, n)
            fine = np.arange(a, b, dtype=np.int64)
        else:
            s = -(-span // nb)
            a, b = max(i0 - s, 0), min(i1 + s, n)
            fine = self._interleave(*self._extrema(a, b, s), b)
        left = coarse[:np.searchsorted(coarse, a, side="left")]
        right = coarse[np.searchsorted(coarse, b, side="left"):]
        return np.concatenate([left, fine, right])

    def select(self, key):
        idx = self.select_indices(key)
        ys = self.y[idx]
        xs = idx / self.fs if self.x is None else self.x[idx]
        return xs, ys

    def select_visible(self, x0, x1, width_px):
        """仅返回可见范围 [x0, x1]（含边界缓冲）内的采样点，用于高清图导出。"""
        i0, i1, nb = self.view_key(x0, x1, width_px)
        n = self.n
        span = i1 - i0
        if span <= 0:
            return np.empty(0, dtype=np.float64), np.empty(0, dtype=self.y.dtype)
        if not self.active or span <= RAW_FACTOR * nb:
            a, b = max(i0 - 1, 0), min(i1 + 1, n)
            idx = np.arange(a, b, dtype=np.int64)
        else:
            s = -(-span // nb)
            a, b = max(i0 - s, 0), min(i1 + s, n)
            idx = self._interleave(*self._extrema(a, b, s), b)
        ys = self.y[idx]
        xs = idx / self.fs if self.x is None else self.x[idx]
        return xs, ys


class DecimatedLine(Line2D):
    """在每次绘制时按当前可见范围重新做 min-max 降采样的曲线。"""

    def __init__(self, decimator, **kwargs):
        self._decimator = decimator
        self._dec_key = decimator.full_key()
        xs, ys = decimator.select(self._dec_key)
        super().__init__(xs, ys, **kwargs)

    def refresh_for_view(self):
        ax = self.axes
        if ax is None:
            return
        x0, x1 = ax.get_xlim()
        key = self._decimator.view_key(x0, x1, ax.bbox.width)
        if key != self._dec_key:
            xs, ys = self._decimator.select(key)
            self.set_data(xs, ys)
            self._dec_key = key

    def draw(self, renderer):
        try:
            self.refresh_for_view()
        except Exception as e:  # 降采样出错时保持上一次的数据，不影响界面
            logger.warning("Decimation refresh failed (%s)", type(e).__name__)
        super().draw(renderer)


def plot_line(ax, values, time_data=None, sampling_rate=1.0, enabled=True, **line_kwargs):
    """
    在 ax 上绘制一条曲线。数据量大时使用 min-max 降采样，否则与 ax.plot 完全一致。

    time_data 为 None 时，X 轴为 采样点下标 / sampling_rate。
    line_kwargs 为曲线外观参数（如 linewidth），两种绘制方式都会使用。
    返回 (line, x_axis)；x_axis 仅在走全量绘制且自动生成时间轴时返回，否则为 None。
    """
    if enabled:
        dec = MinMaxDecimator(values, x=time_data, sampling_rate=sampling_rate)
        if dec.active:
            line_kwargs.setdefault("color", ax._get_lines.get_next_color())
            line = DecimatedLine(dec, **line_kwargs)
            ax.add_line(line)
            ax.autoscale_view()
            return line, None
    if time_data is not None:
        return ax.plot(time_data, values, **line_kwargs)[0], None
    x_axis = np.arange(len(values)) / sampling_rate
    return ax.plot(x_axis, values, **line_kwargs)[0], x_axis
