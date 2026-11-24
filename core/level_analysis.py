#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
事件内的电流台阶（电导态）识别（纯 numpy/scipy，不依赖 Qt）。

单通道分析的标准两步:
  1. 定电平: 把所有事件内的采样点（相对基线的偏离 dev，事件内为正）做全点直方图，
     用一维高斯混合模型 (EM) 拟合，每个高斯分量是一个电流台阶。另加一个均匀分布的"背景"分量，
     吸收不属于任何电平的样本（台阶跳变过程中的过渡点、极短的闪烁、稀少的高电平）。没有它时，
     EM 会用一个很宽的高斯去拟合这些散布的样本，宽高斯与真实电平重叠，进而把相邻的峰并在一起。分量数可以固定，
     也可以按 BIC 自动选。可以把 0（基线）作为一个固定电平，用于事件内短暂回到基线的情况。
  2. 理想化 (idealization): 半幅阈值穿越——相邻两个电平的中点作阈值，每个采样点归到它所在
     区间的电平；短于最短时长 (min_dwell) 的片段并入相邻片段（逐个合并最短的那一段，
     并入电平与该段平均值更接近的一侧）。得到逐段表: 每段的电平、时长、平均幅值、前后电平。

注意:
  - BIC 假设样本独立。滤波后的数据有自相关、开放态常有额外噪声、电平跳变处有过渡点，
    都会让 BIC 偏向更多分量。自动选出的个数只是起点，应看直方图确认，必要时固定个数或手动改电平。
  - 理想化的时间分辨率受滤波器限制。最短时长应不小于约 2 倍滤波上升时间
    （例如 10 kHz 低通约 0.033 ms，取 >= 0.07 ms）；更短的片段测不准，故并入相邻片段。
所有幅值与输入数据同单位。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.signal import find_peaks

MAX_FIT_SAMPLES = 100_000      # EM 拟合最多使用的样本数（均匀抽取；10 万点已足够定电平，更多只会更慢）
EM_MAX_ITER = 500
EM_TOL = 1e-7
# 相邻两个电平的间距小于两者 sigma 的较大值时，在直方图上分不开（不是双峰），
# 半幅阈值也无法区分，视为同一个电平被拆成了两个分量
MIN_SEPARATION_SIGMA = 1.0
# 权重低于此值的分量（例如事件里几乎没有样本时的固定 0 电平，sigma 会被拉得很大）不参与上面的判断
MIN_WEIGHT_FOR_SEPARATION = 0.005
# 自动选择时，每个电平至少要有这么多样本；否则 BIC 会用极窄的分量去"拟合"零星几个点
MIN_LEVEL_COUNT = 50
# sigma 下限 = 该系数 × 噪声。噪声被事件抬高时（整段 MAD 偏大），系数大了会把所有 sigma 卡在下限
MIN_SIGMA_FACTOR = 0.05


@dataclass
class LevelFit:
    means: np.ndarray            # 各电平（dev 单位，升序）
    sigmas: np.ndarray
    weights: np.ndarray
    fixed_zero: bool             # 是否包含固定的 0 电平
    n_samples: int
    loglik: float
    bic: float
    bic_by_k: dict[int, float] = field(default_factory=dict)
    unresolved_k: list[int] = field(default_factory=list)   # 自动选择时因电平分不开而排除的个数
    sparse_k: list[int] = field(default_factory=list)       # 自动选择时因有电平样本太少而排除的个数
    background_weight: float = 0.0        # 均匀背景分量的权重（不属于任何电平的样本比例）
    background_range: tuple[float, float] = (0.0, 1.0)

    def unresolved_pairs(self) -> list[tuple[int, int]]:
        """相邻电平间距 < MIN_SEPARATION_SIGMA × 较大 sigma 的电平对（下标对应 means）。"""
        o = np.argsort(self.means)
        o = o[self.weights[o] >= MIN_WEIGHT_FOR_SEPARATION]
        m, s = self.means[o], self.sigmas[o]
        return [(int(o[i]), int(o[i + 1])) for i in range(m.size - 1)
                if m[i + 1] - m[i] < MIN_SEPARATION_SIGMA * max(s[i], s[i + 1])]

    @property
    def k(self) -> int:
        return int(self.means.size)

    def density(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(各分量的密度 [k, len(x)], 总密度)，已乘权重。"""
        x = np.asarray(x, float)[None, :]
        m, s, w = self.means[:, None], self.sigmas[:, None], self.weights[:, None]
        comp = w * np.exp(-0.5 * ((x - m) / s) ** 2) / (s * np.sqrt(2 * np.pi))
        total = comp.sum(axis=0)
        if self.background_weight > 0:
            lo, hi = self.background_range
            total = total + self.background_weight / (hi - lo) * ((x[0] >= lo) & (x[0] <= hi))
        return comp, total


# ---------------------------------------------------------------------------
# 一维高斯混合 (EM)
# ---------------------------------------------------------------------------
def _em(x: np.ndarray, means: np.ndarray, sigmas: np.ndarray, weights: np.ndarray,
        fix_zero: bool, min_sigma: float, bg_weight: float = 0.0, bg_range: tuple[float, float] | None = None
        ) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float]:
    """一维高斯混合 EM；bg_weight > 0 时另有一个在 bg_range 上均匀分布的背景分量（权重同样迭代更新）。

    weights 为各高斯分量的权重，与 bg_weight 之和为 1。
    """
    n = x.size
    use_bg = bg_weight > 0 and bg_range is not None
    log_bg_dens = -np.log(bg_range[1] - bg_range[0]) if use_bg else 0.0
    ll_old = -np.inf
    for _ in range(EM_MAX_ITER):
        # E 步（对数域，避免下溢）
        z = (x[None, :] - means[:, None]) / sigmas[:, None]
        logp = np.log(weights[:, None]) - np.log(sigmas[:, None]) - 0.5 * z * z - 0.5 * np.log(2 * np.pi)
        if use_bg:
            logp = np.vstack([logp, np.full((1, n), np.log(bg_weight) + log_bg_dens)])
        mx = logp.max(axis=0)
        lse = mx + np.log(np.exp(logp - mx).sum(axis=0))
        ll = float(lse.sum())
        r = np.exp(logp - lse)
        if use_bg:
            bg_weight = max(float(r[-1].mean()), 1e-9)
            r = r[:-1]
        # M 步
        nk = r.sum(axis=1) + 1e-12
        weights = nk / n
        new_means = (r @ x) / nk
        if fix_zero:
            new_means[0] = 0.0
        var = (r * (x[None, :] - new_means[:, None]) ** 2).sum(axis=1) / nk
        sigmas = np.maximum(np.sqrt(var), min_sigma)
        means = new_means
        if abs(ll - ll_old) <= EM_TOL * abs(ll):
            break
        ll_old = ll
    return means, sigmas, weights, ll, (bg_weight if use_bg else 0.0)


def _initial_means(x: np.ndarray, k: int, fix_zero: bool, noise: float) -> np.ndarray:
    """初值: 平滑直方图的峰（按显著性取前几个），不够时用分位数补齐。"""
    n_free = k - (1 if fix_zero else 0)
    picks: list[float] = []
    if n_free > 0:
        lo, hi = np.percentile(x, [0.5, 99.5])
        bins = max(50, min(400, int((hi - lo) / max(noise / 4, 1e-12))))
        h, edges = np.histogram(x, bins=bins, range=(lo, hi))
        centers = 0.5 * (edges[1:] + edges[:-1])
        w = max(1, int(round(noise / max(edges[1] - edges[0], 1e-12))))
        hs = np.convolve(h, np.ones(2 * w + 1) / (2 * w + 1), mode="same")
        peaks, props = find_peaks(hs, prominence=0)
        order = np.argsort(props["prominences"])[::-1]
        for i in order:
            c = float(centers[peaks[i]])
            if fix_zero and abs(c) < 2 * noise:
                continue
            if all(abs(c - p) > 2 * noise for p in picks):
                picks.append(c)
            if len(picks) == n_free:
                break
        qs = np.linspace(0.1, 0.9, n_free)
        for q in np.quantile(x, qs):
            if len(picks) == n_free:
                break
            picks.append(float(q))
    means = np.sort(np.asarray(picks[:n_free], float))
    return np.r_[0.0, means] if fix_zero else means


def _within_level_noise(x: np.ndarray) -> float:
    """电平内部的噪声：相邻样本差的 1.4826·MAD / √2。

    不受电平结构影响（跳变只占极少数差值），比整段 MAD 更接近单个电平的宽度。
    数据经过低通时相邻样本相关，此值会偏小——只用于初值和下限，偏小无害。
    """
    d = np.diff(x)
    v = float(1.4826 * np.median(np.abs(d - np.median(d))) / np.sqrt(2)) if d.size else 0.0
    return v if np.isfinite(v) and v > 0 else float(np.std(x)) or 1.0


def _greedy_init(x: np.ndarray, prev: tuple, noise: float, bg_range) -> tuple:
    """在上一个（少一个电平的）解上，在直方图拟合不足最多的位置加一个新电平，作为 EM 初值。"""
    m, s, w, bgw = prev
    lo, hi = np.percentile(x, [0.5, 99.5])
    if hi <= lo:
        return None
    bins = 200
    counts, edges = np.histogram(x, bins=bins, range=(lo, hi))
    c = 0.5 * (edges[1:] + edges[:-1])
    width = edges[1] - edges[0]
    dens = (w[:, None] * np.exp(-0.5 * ((c[None, :] - m[:, None]) / s[:, None]) ** 2)
            / (s[:, None] * np.sqrt(2 * np.pi))).sum(axis=0)
    if bgw > 0:
        dens = dens + bgw / (bg_range[1] - bg_range[0])
    resid = counts - dens * x.size * width
    resid = np.convolve(resid, np.ones(3) / 3, mode="same")
    new_mean = float(c[int(np.argmax(resid))])
    scale = 0.95
    return (np.r_[m, new_mean], np.r_[s, noise], np.r_[w * scale, 0.05 * (1 - bgw)], bgw)


def fit_levels(dev: np.ndarray, *, k: int | None = None, k_max: int = 6, fixed_zero: bool = True,
               noise: float | None = None, background: bool = True, seed: int = 0) -> LevelFit:
    """用一维高斯混合拟合全点幅值分布。

    dev: 所有事件内的采样点（相对基线，事件内为正）。
    k: 电平个数（含 0 电平）；None 时在 k_min..k_max 中按 BIC 选，但跳过有相邻电平分不开
       （间距 < MIN_SEPARATION_SIGMA × sigma）或有电平几乎没有样本的解。
    noise: 基线噪声 sigma（可选）。只与电平内部噪声取较小值后用于初值和 sigma 下限——
       整段 MAD 在事件密集时会被抬高，直接用它会把直方图平滑过度、相邻的峰找不到。
    background: 是否加入均匀背景分量（见模块说明）。k 只计高斯电平，不含背景。

    每个电平个数用两组初值各跑一次 EM，取似然更高的: (1) 平滑直方图的峰；
    (2) 少一个电平的最优解 + 在直方图拟合不足最多处新加一个电平。EM 只会在初值附近收敛，
    第 (2) 组保证新加的电平落在没被拟合的峰上，而不是去拆一个已经拟合好的峰。
    """
    x_all = np.asarray(dev, float).ravel()
    x_all = x_all[np.isfinite(x_all)]
    if x_all.size < 50:
        raise ValueError("too few in-event samples to fit levels (need >= 50)")
    n_all = x_all.size
    level_noise = _within_level_noise(x_all)
    x = x_all[:: int(np.ceil(x_all.size / MAX_FIT_SAMPLES))] if x_all.size > MAX_FIT_SAMPLES else x_all
    if noise is not None and np.isfinite(noise) and noise > 0:
        level_noise = min(level_noise, float(noise))
    min_sigma = level_noise * MIN_SIGMA_FACTOR

    k_min = 2 if fixed_zero else 1
    bg_range = (float(x.min()), float(x.max()))
    if bg_range[1] - bg_range[0] <= 0:
        background = False
    bg0 = 0.02 if background else 0.0
    ks = [k] if k is not None else list(range(k_min, max(k_min, k_max) + 1))
    if ks[0] < k_min:
        raise ValueError(f"k must be >= {k_min}")
    best: LevelFit | None = None
    bic_by_k: dict[int, float] = {}
    unresolved: list[int] = []
    sparse: list[int] = []
    prev = None          # 上一个 k 的最优原始解 (means, sigmas, weights, bg)，0 电平在下标 0
    # 固定 k 时也从 k_min 逐步加上来，以便使用第 (2) 组初值
    for kk in range(k_min, ks[-1] + 1):
        inits = []
        m0 = _initial_means(x, kk, fixed_zero, level_noise)
        inits.append((m0, np.full(kk, level_noise), np.full(kk, (1.0 - bg0) / kk), bg0))
        if prev is not None:
            g = _greedy_init(x, prev, level_noise, bg_range)
            if g is not None:
                inits.append(g)
        best_raw = None
        for m_i, s_i, w_i, bg_i in inits:
            res = _em(x, m_i.astype(float), s_i.astype(float), w_i.astype(float), fixed_zero, min_sigma,
                      max(bg_i, 1e-3) if background else 0.0, bg_range)
            if best_raw is None or res[3] > best_raw[3]:
                best_raw = res
        m, s_, w, ll, bgw = best_raw
        prev = (m, s_, w, bgw)
        if kk not in ks:
            continue
        n_params = 3 * kk - 1 - (1 if fixed_zero else 0) + (1 if background else 0)
        bic = -2 * ll + n_params * np.log(x.size)
        bic_by_k[kk] = float(bic)
        order = np.argsort(m)
        fit = LevelFit(means=m[order], sigmas=s_[order], weights=w[order], fixed_zero=fixed_zero,
                       n_samples=n_all, loglik=float(ll), bic=float(bic),
                       background_weight=float(bgw), background_range=bg_range)
        if k is None and kk > k_min and fit.unresolved_pairs():
            unresolved.append(kk)          # BIC 更低也不要：多出来的分量和相邻电平分不开
            continue
        free = fit.weights[fit.means != 0.0] if fixed_zero else fit.weights   # 固定的 0 电平可以没有样本
        if k is None and kk > k_min and np.any(free * x.size < MIN_LEVEL_COUNT):
            sparse.append(kk)              # 有电平几乎没有样本
            continue
        if best is None or fit.bic < best.bic:
            best = fit
    best.bic_by_k = bic_by_k
    best.unresolved_k = unresolved
    best.sparse_k = sparse
    return best


# ---------------------------------------------------------------------------
# 理想化
# ---------------------------------------------------------------------------
def _runs(labels: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(starts, ends(不含), label) 的连续段。"""
    if labels.size == 0:
        e = np.empty(0, np.int64)
        return e, e, e
    change = np.flatnonzero(np.diff(labels)) + 1
    starts = np.r_[0, change]
    ends = np.r_[change, labels.size]
    return starts, ends, labels[starts]


def idealize(dev: np.ndarray, levels: np.ndarray, min_samples: int = 1) -> list[tuple[int, int, int]]:
    """半幅阈值穿越 + 最短时长合并。返回 [(start, end(不含), level_index)]，level_index 对应升序电平。"""
    lv = np.sort(np.asarray(levels, float))
    x = np.asarray(dev, float)
    if x.size == 0:
        return []
    if lv.size == 1:
        return [(0, x.size, 0)]
    thresholds = 0.5 * (lv[1:] + lv[:-1])
    labels = np.searchsorted(thresholds, x)
    s, e, lab = _runs(labels)
    segs = [[int(a), int(b), int(c)] for a, b, c in zip(s, e, lab)]
    if min_samples <= 1 or len(segs) == 1:
        return [tuple(v) for v in segs]
    cs = np.r_[0.0, np.cumsum(x)]
    # 反复把最短的过短片段并入相邻片段，直到没有过短片段（或只剩一段）
    while len(segs) > 1:
        lengths = [b - a for a, b, _ in segs]
        i = int(np.argmin(lengths))
        if lengths[i] >= min_samples:
            break
        a, b, _ = segs[i]
        mean = (cs[b] - cs[a]) / (b - a)
        cand = [j for j in (i - 1, i + 1) if 0 <= j < len(segs)]
        j = min(cand, key=lambda jj: (abs(lv[segs[jj][2]] - mean), -(segs[jj][1] - segs[jj][0])))
        if j < i:
            segs[j][1] = b
        else:
            segs[j][0] = a
        del segs[i]
        # 合并后相邻同电平的片段连成一段
        merged = [segs[0]]
        for seg in segs[1:]:
            if seg[2] == merged[-1][2]:
                merged[-1][1] = seg[1]
            else:
                merged.append(seg)
        segs = merged
    return [tuple(v) for v in segs]


def event_windows(events: list[dict[str, Any]], n: int, margin_samples: int) -> list[tuple[int, int]]:
    """每个事件向两侧各扩 margin_samples 的窗口 [a, b)，不超出数据，也不与相邻事件的窗口重叠。

    双阈值检测的事件从 k_out·sigma 处开始，比这更浅的台阶会被切掉；加一段边距把事件两侧的
    基线和浅台阶也包括进来（基线由固定的 0 电平吸收）。
    """
    order = sorted(range(len(events)), key=lambda i: events[i]["start_idx"])
    out: list[tuple[int, int]] = [(0, 0)] * len(events)
    m = max(0, int(margin_samples))
    for k, i in enumerate(order):
        s, t = int(events[i]["start_idx"]), int(events[i]["end_idx"])
        lo = 0 if k == 0 else int(events[order[k - 1]]["end_idx"])
        hi = n if k == len(order) - 1 else int(events[order[k + 1]]["start_idx"])
        a = max(s - m, lo + (s - lo) // 2 if k > 0 else 0)
        b = min(t + m, t + (hi - t) // 2 if k < len(order) - 1 else n)
        out[i] = (max(0, min(a, s)), min(n, max(b, t)))
    return out


def event_deviation(x: np.ndarray, baseline: np.ndarray | None, event: dict[str, Any],
                    polarity: int, window: tuple[int, int]) -> np.ndarray:
    a, b = window
    base = baseline[a:b] if baseline is not None else event["baseline"]
    return polarity * (np.asarray(x[a:b], float) - base)


def idealize_events(x: np.ndarray, baseline: np.ndarray | None, events: list[dict[str, Any]],
                    polarity: int, levels: np.ndarray, fs: float, min_dwell_s: float,
                    time_offset: float = 0.0, margin_s: float = 0.0) -> list[dict[str, Any]]:
    """对每个事件（含两侧边距）做理想化，返回逐段表（时间单位秒，幅值与数据同单位）。

    baseline 为 None 时使用事件自带的局部基线（e['baseline']）。
    """
    lv = np.sort(np.asarray(levels, float))
    min_samples = max(1, int(round(min_dwell_s * fs)))
    windows = event_windows(events, len(x), int(round(margin_s * fs)))
    rows: list[dict[str, Any]] = []
    for e, (s, t) in zip(events, windows):
        dev = event_deviation(x, baseline, e, polarity, (s, t))
        segs = idealize(dev, lv, min_samples)
        for i, (a, c, li) in enumerate(segs):
            seg = dev[a:c]
            rows.append({
                "event_id": int(e["id"]),
                "seg": i,
                "level": int(li),
                "level_value": float(lv[li]),
                "amplitude": float(seg.mean()),          # 该段实测平均幅值
                "start_s": (s + a) / fs + time_offset,
                "dwell_s": (c - a) / fs,
                "start_idx": s + a,
                "end_idx": s + c,
                "prev_level": int(segs[i - 1][2]) if i > 0 else -1,
                "next_level": int(segs[i + 1][2]) if i + 1 < len(segs) else -1,
                # 第一段 / 最后一段被事件边界截断，时长不完整
                "censored": i == 0 or i == len(segs) - 1,
            })
    return rows


def level_summary(rows: list[dict[str, Any]], levels: np.ndarray, total_time_s: float | None = None
                  ) -> list[dict[str, Any]]:
    """每个电平的统计: 段数、总时间、平均/中位时长（只用未被截断的段）、占事件时间比例。"""
    lv = np.sort(np.asarray(levels, float))
    tot = sum(r["dwell_s"] for r in rows) if total_time_s is None else total_time_s
    out = []
    for i, v in enumerate(lv):
        segs = [r for r in rows if r["level"] == i]
        full = [r["dwell_s"] for r in segs if not r["censored"]]
        t = sum(r["dwell_s"] for r in segs)
        out.append({
            "level": i,
            "level_value": float(v),
            "n_segments": len(segs),
            "n_complete": len(full),
            "mean_dwell_ms": float(np.mean(full) * 1e3) if full else float("nan"),
            "median_dwell_ms": float(np.median(full) * 1e3) if full else float("nan"),
            "total_time_s": t,
            "occupancy": t / tot if tot else float("nan"),
            "mean_amplitude": float(np.mean([r["amplitude"] for r in segs])) if segs else float("nan"),
        })
    return out


def transition_counts(rows: list[dict[str, Any]], n_levels: int) -> np.ndarray:
    """事件内电平间跳转次数矩阵 [from, to]。"""
    m = np.zeros((n_levels, n_levels), dtype=int)
    for r in rows:
        if r["next_level"] >= 0:
            m[r["level"], r["next_level"]] += 1
    return m
