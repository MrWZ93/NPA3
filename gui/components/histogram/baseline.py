#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Histogram 台阶分析的基线 I₀

所有数值都在"显示坐标"下（勾选 Invert 后即取反后的数据），与直方图、拟合的 μ 同一坐标。
原始数据不做减法，也不重新拟合；只为每个高斯拟合额外给出 Δμ = μ − I₀。

两种模式：
- auto ：取当前拟合中 μ 离 0 最近的那个（关闭态）。随拟合增删自动更新。
- fixed：固定数值，来源可以是某个拟合（右键 Set as baseline）、Lock 当前自动值、
         同一条记录另一段只有基线的时间窗、cursor 位置，或手动输入。
         截取的高亮区里没有基线时用 fixed；移动高亮区、重新拟合都不会改变它。
换文件、换通道时回到 auto。
"""

import logging
import math
import re
from collections import namedtuple

import numpy as np
from PyQt6.QtCore import QObject, pyqtSignal
from matplotlib.ticker import Locator, MaxNLocator, FuncFormatter, ScalarFormatter

logger = logging.getLogger(__name__)

BASELINE_COLOR = "#3c4650"

# resolve() 的结果：I₀、I₀ 的标准误差、来源说明、作为基线的拟合下标（0 起，非拟合来源为 None）、
# 基线的噪声宽度 σ₀（未知为 None）
Resolved = namedtuple("Resolved", "value se label fit_index sigma")


def _finite(x):
    return x is not None and np.isfinite(x)


def fit_mu(fit):
    try:
        return float(fit['popt'][1])
    except (KeyError, IndexError, TypeError, ValueError, OverflowError):
        # 缺少有效的拟合参数时，自动基线跳过这一项。
        return None


def fit_mu_se(fit):
    se = fit.get('mu_se') if isinstance(fit, dict) else None
    return float(se) if _finite(se) else None


def fit_sigma(fit):
    try:
        return abs(float(fit['popt'][2]))
    except (KeyError, IndexError, TypeError, ValueError, OverflowError):
        # 缺少有效的拟合参数时，自动基线跳过这一项。
        return None


def parse_value_sigma(text):
    """'0.12' / '0.12 ± 0.008' / '0.12, 0.008' / '0.12 +- 0.008' → (I₀, σ₀ 或 None)"""
    t = text.strip().replace("±", " ").replace("+-", " ").replace("+/-", " ").replace(",", " ")
    t = re.sub(r"\s+", " ", t)
    parts = t.split(" ") if t else []
    if not parts or len(parts) > 2:
        raise ValueError("Enter I₀, or I₀ ± σ₀")
    value = float(parts[0])
    sigma = abs(float(parts[1])) if len(parts) == 2 else None
    return value, sigma


def estimate_level(samples):
    """一段只含基线的样本 → (I₀, I₀ 的标准误差, σ, 样本数)。

    对样本直方图（中位数 ± 5·MAD 范围内）做高斯拟合取 μ；拟合失败时用中位数。
    标准误差按相邻样本相关做了修正（有效样本数 N/τ，τ 由滞后 1 自相关估计），
    滤波后的数据仍可能偏乐观。"""
    x = np.asarray(samples, dtype=float)
    x = x[np.isfinite(x)]
    n = x.size
    if n < 10:
        raise ValueError("Need at least 10 samples in the baseline window")
    med = float(np.median(x))
    mad = 1.4826 * float(np.median(np.abs(x - med)))
    sigma = mad if mad > 0 else float(np.std(x))
    if sigma <= 0:
        return med, 0.0, 0.0, n
    core = x[np.abs(x - med) <= 5 * sigma]
    mu = med
    try:
        from scipy.optimize import curve_fit
        bins = int(np.clip(np.sqrt(core.size), 20, 200))
        counts, edges = np.histogram(core, bins=bins)
        centers = (edges[:-1] + edges[1:]) / 2

        def g(v, a, m, s):
            return a * np.exp(-(v - m) ** 2 / (2 * s ** 2))

        popt, _ = curve_fit(g, centers, counts, p0=[counts.max(), med, sigma],
                            bounds=([0, core.min(), sigma * 0.05], [counts.max() * 3, core.max(), sigma * 20]),
                            maxfev=4000)
        mu, sigma = float(popt[1]), float(popt[2])
    except Exception as exc:
        logger.warning("Baseline fit unavailable, using the median (%s)", type(exc).__name__)
    # 有效样本数：滤波数据的相邻样本相关
    d = core - core.mean()
    denom = float(np.dot(d, d))
    rho = float(np.dot(d[:-1], d[1:]) / denom) if denom > 0 and d.size > 2 else 0.0
    rho = min(max(rho, 0.0), 0.999)
    tau = (1 + rho) / (1 - rho)
    se = sigma / math.sqrt(max(core.size / tau, 1.0))
    return mu, se, sigma, n


class OffsetLocator(Locator):
    """在相对坐标 (x − offset) 下取整齐的刻度，再换回原始坐标"""

    def __init__(self, offset):
        self.offset = float(offset)
        self._base = MaxNLocator(nbins='auto', steps=[1, 2, 2.5, 5, 10])

    def __call__(self):
        vmin, vmax = self.axis.get_view_interval()
        return self.tick_values(vmin, vmax)

    def tick_values(self, vmin, vmax):
        self._base.set_axis(self.axis)
        return np.asarray(self._base.tick_values(vmin - self.offset, vmax - self.offset)) + self.offset


def relative_formatter(offset):
    def fmt(x, pos=None):
        v = x - offset
        if abs(v) < 1e-12 * max(1.0, abs(offset)):
            v = 0.0
        return f"{v:.6g}"
    return FuncFormatter(fmt)


class HistogramBaseline(QObject):
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mode = 'auto'
        self.value = None          # fixed 模式的数值
        self.se = None             # fixed 模式数值的标准误差（手动输入为 None）
        self.source = ''           # fixed 模式的来源说明
        self.window = None         # (t0, t1)：来源为时间窗时
        self.sigma = None          # fixed 模式基线的噪声宽度 σ₀（未知为 None）
        self.relative_axis = False

    # ------------------------------------------------------------------
    # 设置
    # ------------------------------------------------------------------
    def set_auto(self):
        self.mode, self.value, self.se, self.source, self.window = 'auto', None, None, '', None
        self.sigma = None
        self.changed.emit()

    def set_fixed(self, value, se=None, source='manual', window=None, sigma=None):
        value = float(value)
        if not np.isfinite(value):
            raise ValueError("Baseline must be a finite number")
        self.mode = 'fixed'
        self.value = value
        self.se = float(se) if _finite(se) else None
        self.source = source
        self.window = tuple(window) if window is not None else None
        self.sigma = abs(float(sigma)) if _finite(sigma) else None
        self.changed.emit()

    def lock(self, fits):
        """把当前的自动值固定下来"""
        r = self.resolve(fits)
        if r is None:
            return False
        self.set_fixed(r.value, r.se, f"locked {r.label}", sigma=r.sigma)
        return True

    def set_relative_axis(self, on):
        on = bool(on)
        if on != self.relative_axis:
            self.relative_axis = on
            self.changed.emit()

    def on_invert_toggled(self):
        """勾选/取消 Invert：显示坐标取反，固定值随之取反"""
        if self.mode == 'fixed' and self.value is not None:
            self.value = -self.value
            self.changed.emit()

    def reset(self):
        """换文件 / 换通道：回到自动"""
        if self.mode != 'auto':
            self.set_auto()

    # ------------------------------------------------------------------
    # 取值
    # ------------------------------------------------------------------
    @staticmethod
    def auto_index(fits):
        """μ 离 0 最近的拟合下标（0 起），没有拟合时 None"""
        best, best_abs = None, None
        for i, f in enumerate(fits or []):
            mu = fit_mu(f)
            if mu is None or not np.isfinite(mu):
                continue
            if best_abs is None or abs(mu) < best_abs:
                best, best_abs = i, abs(mu)
        return best

    def resolve(self, fits):
        """→ Resolved(value, se, label, fit_index, sigma)；没有基线时 None"""
        if self.mode == 'fixed' and self.value is not None:
            return Resolved(self.value, self.se, self.source, None, self.sigma)
        i = self.auto_index(fits)
        if i is None:
            return None
        f = fits[i]
        return Resolved(fit_mu(f), fit_mu_se(f), f"auto · G{i + 1}", i, fit_sigma(f))

    @staticmethod
    def delta(mu, mu_se, value, se):
        """Δμ 与其标准误差（任一方误差未知时，只用已知的部分；都未知时 None）"""
        d = mu - value
        parts = [s for s in (mu_se, se) if _finite(s)]
        d_se = math.sqrt(sum(s * s for s in parts)) if parts else None
        return d, d_se

    @staticmethod
    def delta_std(sigma, sigma0):
        """Δμ 的标准差 √(σ² + σ₀²)：两者的噪声宽度合成；σ₀ 未知时 None"""
        if not _finite(sigma) or not _finite(sigma0):
            return None
        return math.hypot(sigma, sigma0)

    def describe(self, fits):
        r = self.resolve(fits)
        if r is None:
            return "I₀: — (no fits yet)" if self.mode == 'auto' else "I₀: —"
        sig = f"   σ₀ = {r.sigma:.4g}" if _finite(r.sigma) else "   σ₀ unknown"
        return f"I₀ = {r.value:.6g}{sig}"


def format_delta(d, d_se):
    return f"{d:.4f}" + (f" ± {d_se:.2g}" if _finite(d_se) else "")


def default_formatter():
    return ScalarFormatter()
