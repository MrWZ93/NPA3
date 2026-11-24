#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
事件检测核心（纯 numpy/scipy，不依赖 Qt）。

算法参考 Nanoscope (github.com/campos0170/Nanoscope) 的 analysis/detect.py、
analysis/detect_cusum.py、analysis/baseline.py、analysis/characterize.py，做了简化移植。

流程（两种检测器共用，只有"找事件区间"这一步不同）:
  1. 基线: 两遍中位数 (masked median)。先用长窗口 (rough_s) 取粗基线，把偏离超过
     mask_sigma 倍噪声的样本当作事件屏蔽并向两侧扩展 dilate_ms，在屏蔽处对信号做线性插值，
     再用短窗口 (base_s) 取中位数。也可选全局中位数或手动固定值。
  2. 噪声: sigma = 1.4826 * MAD(残差)。可指定一段无事件区间单独测量。
  3. 方向: 统计向上 / 向下超过 k_in*sigma 且至少连续 2 个样本的偏移段数，多者为事件方向；
     两边接近时改看超阈值样本总数。dev = polarity * (x - baseline)，事件内为正。
  4. 找区间:
       schmitt  dev > k_out*sigma 的连续段中，峰值 > k_in*sigma 的保留（双阈值滞回）。
       cusum    单侧 CUSUM (Page 检验): g = max(0, g + z - k)，g >= h 判定开始，起点取 g 最后
                一次为 0 的位置；事件电平在检测延迟内估计一次并冻结，再用 g' = max(0, g' + level - z - k)
                判定恢复。z = dev / sigma。
  5. 合并间隔 <= merge_gap_s 的事件（合并后整段被事件覆盖的比例 < 0.5 时拒绝合并），
     去掉短于 min_dwell_s 的事件，长于 max_dwell_s 的保留但标记 accepted=False。
  6. 特征: depth = 事件内 dev 的中位数（不用最大值，最大值偏高约 2-3 sigma 且随时长增加），
     另算 max_dev、电荷量、SNR、子电平数（二分分段 + BIC，最多 4 个）。

与 Nanoscope 的主要差别（简化）:
  - 基线屏蔽为双向（Nanoscope 只屏蔽一侧），因此不需要先知道方向。
  - 没有局部噪声阈值 (noise_policy='local')、没有上升/下降时间拟合、没有内置低通滤波
    （NPA3 主界面的 Process 已有滤波）。
所有数值单位与输入数据相同（不做 pA 换算）。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

import numpy as np
from scipy.ndimage import binary_dilation, median_filter, percentile_filter

MAD_TO_SIGMA = 1.4826
MIN_RUN_SAMPLES = 2            # 方向判断时，单个样本超阈值视为尖峰
RUN_VOTE_DECISIVE = 0.5        # 段数投票置信度低于此值时改看样本总数
TAPS_TARGET = 75               # 降采样中位数窗口的目标点数
MIN_TAPS = 3
MIN_MERGE_OCCUPANCY = 0.5      # 合并后事件覆盖比例低于此值则拒绝合并
CUSUM_LEVEL_FLOOR_OFFSET = 0.25
DUTY_CYCLE_WARN = 0.2          # 事件占比超过此值时 MAD 噪声不可靠
NOISE_INFLATION_WARN = 1.5     # 整段 sigma 超过安静段 sigma 的倍数时警告
TAIL_RATIO = 2.0               # 幅值分布两侧尾长之比超过此值时，按长尾一侧定事件方向
MIN_SAMPLES_FOR_LEVELS = 10
MAX_LEVELS = 4
MIN_LEVEL_SAMPLES = 3

METHODS = ("schmitt", "cusum")
NOISE_MODES = ("quiet", "mad")
BASELINE_MODES = ("masked_median", "global_median", "fixed")


@dataclass
class DetectionParams:
    method: str = "schmitt"
    # 双阈值（单位: sigma）
    k_in: float = 5.0
    k_out: float = 2.0
    # CUSUM（单位: sigma）
    cusum_k: float = 0.75
    cusum_h: float = 28.0
    # 方向: None 自动, -1 向下, +1 向上
    polarity: int | None = None
    # 基线
    baseline_mode: str = "masked_median"
    rough_s: float = 0.5
    base_s: float = 0.1
    mask_sigma: float = 3.5
    dilate_ms: float = 1.0
    fixed_baseline: float = 0.0
    # 噪声: "quiet" 最安静时段（每 10 ms 窗口的 MAD，取第 10 百分位，默认）；
    # "mad" 整段 MAD；给出 noise_region 时用该区间（样本索引，左闭右开）
    noise_mode: str = "quiet"
    noise_region: tuple[int, int] | None = None
    # 事件筛选
    min_dwell_s: float = 2e-5
    max_dwell_s: float | None = None
    merge_gap_s: float | None = None

    @classmethod
    def defaults_for(cls, method: str) -> "DetectionParams":
        """各检测器的默认值（取自 Nanoscope）。CUSUM 默认最短 1 ms、合并间隔 0.5 ms。"""
        if method == "cusum":
            return cls(method="cusum", min_dwell_s=1e-3, merge_gap_s=5e-4)
        return cls(method="schmitt")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DetectionResult:
    events: list[dict[str, Any]]
    baseline: np.ndarray
    noise: float
    polarity: int
    polarity_evidence: dict[str, Any]
    params: DetectionParams
    fs: float
    n_samples: int
    counts: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def duty_cycle(self) -> float:
        covered = sum(e["end_idx"] - e["start_idx"] for e in self.events)
        return covered / self.n_samples if self.n_samples else 0.0

    def threshold_values(self) -> dict[str, float]:
        """检测阈值（相对基线的偏离量，数据单位）。"""
        p = self.params
        if p.method == "cusum":
            return {"cusum_k": p.cusum_k * self.noise}
        return {"enter": p.k_in * self.noise, "exit": p.k_out * self.noise}


# ---------------------------------------------------------------------------
# 噪声与基线
# ---------------------------------------------------------------------------
def noise_mad(x: np.ndarray) -> float:
    """稳健噪声 sigma = 1.4826 * MAD。事件会把标准差抬高很多，MAD 只轻微偏高。"""
    x = np.asarray(x, dtype=np.float64)
    if x.size == 0:
        return float("nan")
    return float(MAD_TO_SIGMA * np.median(np.abs(x - np.median(x))))


def quiet_noise(resid: np.ndarray, fs: float, window_s: float = 0.01) -> float:
    """最安静的那部分时间里的噪声：每 window_s 一个窗口算 MAD sigma，取第 10 百分位。

    用来诊断整段 MAD 是否被事件抬高（事件太密时整段 sigma 偏大，阈值随之偏高，
    事件反而检测不到，"事件占比"警告也就不会出现）。
    """
    w = max(100, int(window_s * fs))
    m = resid.size // w
    if m < 10:
        return float("nan")
    blocks = resid[: m * w].reshape(m, w)
    med = np.median(blocks, axis=1, keepdims=True)
    mads = MAD_TO_SIGMA * np.median(np.abs(blocks - med), axis=1)
    # 纯噪声时，各窗口 MAD 估计的相对标准差约为 sqrt(1 / (2·0.37·w))（MAD 的效率约 37%），
    # 第 10 百分位因此系统性偏低 1.28 倍该值；除掉这部分，使纯高斯噪声上的结果无偏
    bias = 1.0 - 1.2816 * np.sqrt(1.0 / (2 * 0.37 * w))
    return float(np.percentile(mads, 10) / bias)


def _decim_for(win_s: float, fs: float) -> int:
    hi = int(win_s * fs / MIN_TAPS)
    return int(max(1, min(int(win_s * fs / TAPS_TARGET), max(hi, 1))))


def _decimated_median(x: np.ndarray, fs: float, win_s: float, decim: int,
                      percentile: float = 50.0) -> np.ndarray:
    """降采样后的滑动中位数（或滑动百分位数），再线性插值回原长度。"""
    n = x.size
    xd = x[::decim]
    w = max(MIN_TAPS, int(win_s * fs / decim))
    if w % 2 == 0:
        w += 1
    max_w = xd.size if xd.size % 2 else xd.size - 1
    w = max(1, min(w, max_w))
    if percentile == 50.0:
        med = median_filter(xd, size=w, mode="nearest")
    else:
        med = percentile_filter(xd, percentile, size=w, mode="nearest")
    if decim == 1:
        return med.astype(np.float64)
    idx = np.arange(0, n, decim)
    return np.interp(np.arange(n), idx, med)


def masked_median_baseline(x: np.ndarray, fs: float, *, rough_s: float, base_s: float,
                           mask_sigma: float, dilate_ms: float, polarity: int | None = None,
                           mask_noise: float | None = None, return_mask: bool = False):
    """两遍基线。返回 (baseline, 被屏蔽样本比例)。

    第一遍（长窗口）的粗基线: 方向未知时取滑动中位数；事件向上时取滑动 25% 分位数，向下时取
    75% 分位数——基线是事件方向另一侧的"下沿/上沿"。只取中位数时，如果某个台阶占了窗口一半以上的
    时间，粗基线就落在这个台阶上。
    屏蔽阈值 mask_sigma × sigma 中的 sigma 用最安静时段的噪声（quiet_noise）或传入的 mask_noise，
    不用整段 MAD——事件密集时整段 MAD 偏大，与基线相距几个 sigma 的浅台阶就屏蔽不掉，
    会被第二遍中位数算进基线。
    """
    if not (base_s > 0 and rough_s > 0):
        raise ValueError("baseline windows must be positive")
    decim = _decim_for(base_s, fs)
    pct = 50.0 if not polarity else (25.0 if polarity > 0 else 75.0)
    rough = x - _decimated_median(x, fs, rough_s, decim, pct)
    scale = mask_noise if mask_noise is not None and mask_noise > 0 else quiet_noise(rough, fs)
    if not np.isfinite(scale) or scale <= 0:
        scale = noise_mad(rough)
    if not np.isfinite(scale) or scale <= 0:
        out = _decimated_median(x, fs, base_s, decim), 0.0
        return (*out, np.zeros(x.size, bool)) if return_mask else out
    # 粗基线取分位数时，基线态在 rough 里不以 0 为中心：在 0 附近找它的中心
    center = float(np.median(rough))
    if pct != 50.0:
        center = 0.0
        for _ in range(3):
            near = rough[np.abs(rough - center) < 3 * scale]
            if near.size == 0:
                break
            center = float(np.median(near))
    mask = np.abs(rough - center) > mask_sigma * scale
    iterations = max(1, int(dilate_ms * 1e-3 * fs))
    mask = binary_dilation(mask, iterations=iterations)
    masked_frac = float(mask.mean())
    if mask.all():
        out = np.full_like(x, float(np.median(x)), dtype=np.float64), masked_frac
        return (*out, mask) if return_mask else out
    filled = x.astype(np.float64, copy=True)
    if mask.any():
        keep = np.flatnonzero(~mask)
        filled[mask] = np.interp(np.flatnonzero(mask), keep, x[keep])
    out = _decimated_median(filled, fs, base_s, decim), masked_frac
    return (*out, mask) if return_mask else out


# ---------------------------------------------------------------------------
# 区间工具
# ---------------------------------------------------------------------------
def _runs(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """mask 中每个 True 连续段的 [start, end)。"""
    padded = np.zeros(mask.size + 2, dtype=np.int8)
    padded[1:-1] = mask
    d = np.diff(padded)
    return np.flatnonzero(d == 1), np.flatnonzero(d == -1)


def _run_maxima(x: np.ndarray, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    if starts.size == 0:
        return np.empty(0)
    padded = np.append(x, -np.inf)
    bounds = np.empty(2 * starts.size, dtype=np.intp)
    bounds[0::2] = starts
    bounds[1::2] = ends
    return np.maximum.reduceat(padded, bounds)[0::2]


def _count_coherent(mask: np.ndarray) -> tuple[int, int]:
    s, e = _runs(mask)
    lengths = e - s
    keep = lengths >= MIN_RUN_SAMPLES
    return int(keep.sum()), int(lengths[keep].sum())


def detect_polarity(resid: np.ndarray, noise: float, k: float) -> tuple[int, dict[str, Any]]:
    """由数据判断事件方向。返回 (polarity, evidence)。"""
    thr = k * noise
    n_down, s_down = _count_coherent(resid < -thr)
    n_up, s_up = _count_coherent(resid > thr)
    total = n_down + n_up
    decided_by = "runs"
    if total == 0:
        polarity, conf, verdict = -1, 0.0, "undetermined"
    elif n_down == n_up:
        polarity, conf, verdict = -1, 0.0, "tie"
    else:
        polarity = -1 if n_down > n_up else 1
        conf = abs(n_down - n_up) / total
        verdict = "measured"
    if total > 0 and conf < RUN_VOTE_DECISIVE:
        s_total = s_down + s_up
        s_conf = abs(s_down - s_up) / s_total
        if s_conf >= RUN_VOTE_DECISIVE:
            s_pol = -1 if s_down > s_up else 1
            if s_pol != polarity or verdict == "tie":
                polarity, verdict, decided_by = s_pol, "measured", "samples"
            conf = s_conf
        else:
            verdict = "ambiguous" if verdict == "measured" else verdict
    return polarity, {
        "verdict": verdict, "confidence": conf, "decided_by": decided_by,
        "n_down_runs": n_down, "n_up_runs": n_up,
        "n_down_samples": s_down, "n_up_samples": s_up,
    }


def schmitt_regions(dev: np.ndarray, enter: float, exit_: float) -> tuple[np.ndarray, np.ndarray, int]:
    """双阈值: dev > exit_ 的连续段中峰值 > enter 的保留。返回 (starts, ends, 候选段数)。"""
    starts, ends = _runs(dev > exit_)
    n_cand = int(starts.size)
    if n_cand:
        keep = _run_maxima(dev, starts, ends) > enter
        starts, ends = starts[keep], ends[keep]
    return starts, ends, n_cand


def _cusum_scan(z: np.ndarray, start: int, h: float, sign: float, offset: float) -> tuple[int, int]:
    """从 start 开始的单侧 CUSUM g = max(0, g + sign*z + offset)。

    返回 (首次 g >= h 的位置, Page 变化点估计 = g 最后一次为 0 的下一个样本)；未触发返回 (-1, -1)。
    用闭式 g_i = S_i - min(S_0..S_i) 分块向量化计算。
    """
    n = z.size
    run_min, run_arg, s_off = 0.0, int(start), 0.0
    pos, width = int(start), 1024
    while pos < n:
        stop = min(n, pos + width)
        m = stop - pos
        s = np.cumsum(z[pos:stop])
        if sign < 0:
            s = -s
        s += offset * np.arange(1, m + 1, dtype=np.float64)
        s += s_off
        mins = np.minimum(np.minimum.accumulate(s), run_min)
        g = s - mins
        armed = np.where(s == mins, np.arange(pos + 1, stop + 1, dtype=np.int64), run_arg)
        last_arg = np.maximum.accumulate(armed)
        hits = np.flatnonzero(g >= h)
        if hits.size:
            j = int(hits[0])
            return pos + j, int(last_arg[j])
        base = float(mins[-1])
        s_off = float(s[-1]) - base
        run_min = 0.0
        run_arg = int(last_arg[-1])
        pos = stop
        width = min(width * 2, 1 << 20)
    return -1, -1


def cusum_regions(z: np.ndarray, k: float, h: float) -> tuple[np.ndarray, np.ndarray, int]:
    """CUSUM 起止检测。z = dev/sigma。返回 (starts, ends(不含), 到末尾仍未恢复的事件数)。"""
    if not (k > 0 and h > 0):
        raise ValueError("CUSUM k and h must be positive")
    n = z.size
    regions: list[tuple[int, int]] = []
    open_at_end = 0
    floor = k + CUSUM_LEVEL_FLOOR_OFFSET
    i = 0
    while i < n:
        cross, cand = _cusum_scan(z, i, h, +1.0, -k)
        if cross < 0:
            break
        start = min(max(cand, 0), cross)
        level = max(float(z[start:cross + 1].mean()), floor)   # 冻结的事件电平
        cross_off, cand_off = _cusum_scan(z, cross + 1, h, -1.0, level - k)
        if cross_off < 0:
            regions.append((start, n))
            open_at_end += 1
            break
        end = max(start + 1, cand_off)     # cand_off 是恢复的第一个样本 → 不含
        regions.append((start, end))
        i = cross_off + 1
    if not regions:
        return np.empty(0, np.int64), np.empty(0, np.int64), open_at_end
    arr = np.asarray(regions, dtype=np.int64)
    return arr[:, 0], arr[:, 1], open_at_end


def merge_close(starts: np.ndarray, ends: np.ndarray, gap: int) -> tuple[np.ndarray, np.ndarray, int, int]:
    """合并间隔 <= gap 个样本的事件；合并后覆盖比例 < MIN_MERGE_OCCUPANCY 的组拒绝合并。

    返回 (starts, ends, 合并掉的事件数, 被拒绝的合并组数)。
    """
    n = starts.size
    if n < 2:
        return starts, ends, 0, 0
    groups: list[list[int]] = [[0]]
    cur_end = ends[0]
    for i in range(1, n):
        if starts[i] - cur_end <= gap:
            groups[-1].append(i)
            cur_end = max(cur_end, ends[i])
        else:
            groups.append([i])
            cur_end = ends[i]
    out_s, out_e, refused = [], [], 0
    for g in groups:
        if len(g) == 1:
            out_s.append(starts[g[0]]); out_e.append(ends[g[0]])
            continue
        s0, e0 = int(starts[g[0]]), int(max(ends[j] for j in g))
        covered = sum(int(ends[j] - starts[j]) for j in g)
        if covered / max(e0 - s0, 1) < MIN_MERGE_OCCUPANCY:
            refused += 1
            out_s.extend(starts[j] for j in g); out_e.extend(ends[j] for j in g)
        else:
            out_s.append(s0); out_e.append(e0)
    s, e = np.asarray(out_s, np.int64), np.asarray(out_e, np.int64)
    return s, e, n - s.size, refused


# ---------------------------------------------------------------------------
# 特征
# ---------------------------------------------------------------------------
def _best_split(x: np.ndarray, a: int, b: int) -> tuple[int, float] | None:
    n = b - a
    if n < 2 * MIN_LEVEL_SAMPLES:
        return None
    seg = x[a:b]
    cs, cq = np.cumsum(seg), np.cumsum(seg * seg)
    m = np.arange(MIN_LEVEL_SAMPLES, n - MIN_LEVEL_SAMPLES + 1)
    sl, ql = cs[m - 1], cq[m - 1]
    sr, qr = cs[-1] - sl, cq[-1] - ql
    rss_split = (ql - sl * sl / m) + (qr - sr * sr / (n - m))
    whole = float(cq[-1] - cs[-1] * cs[-1] / n)
    k = int(np.argmin(rss_split))
    return a + int(m[k]), whole - float(rss_split[k])


def _bic(rss: float, n: int, k: int) -> float:
    return n * np.log(max(rss, 1e-300) / n) + 2 * k * np.log(n)


def count_levels(x: np.ndarray) -> int:
    """事件内分段常数电平数（二分分段 + BIC，最多 MAX_LEVELS）。

    BIC 假设样本独立；滤波后的数据有自相关，会多分。>1 应理解为"值得看一眼"，不是测量值。
    """
    n = x.size
    if n < MIN_SAMPLES_FOR_LEVELS:
        return 1
    x = x - x.mean()
    segments = [(0, n)]
    rss = float((x * x).sum())
    bic = _bic(rss, n, 1)
    while len(segments) < MAX_LEVELS:
        best_gain, best = -np.inf, None
        for si, (a, b) in enumerate(segments):
            cut = _best_split(x, a, b)
            if cut is not None and cut[1] > best_gain:
                best_gain, best = cut[1], (si, cut[0])
        if best is None or best_gain <= 0:
            break
        new_rss = rss - best_gain
        new_bic = _bic(new_rss, n, len(segments) + 1)
        if new_bic >= bic:
            break
        si, m = best
        a, b = segments[si]
        segments = segments[:si] + [(a, m), (m, b)] + segments[si + 1:]
        rss, bic = new_rss, new_bic
    return len(segments)


def characterize(x: np.ndarray, base: np.ndarray, dev: np.ndarray, starts: np.ndarray,
                 ends: np.ndarray, fs: float, noise: float, polarity: int,
                 max_dwell_s: float | None) -> list[dict[str, Any]]:
    n = x.size
    events = []
    for i, (s, e) in enumerate(zip(starts.tolist(), ends.tolist())):
        d = dev[s:e]
        depth = float(np.median(d))
        b = float(np.median(base[s:e]))
        dwell = (e - s) / fs
        flags = []
        accepted = True
        if s <= 0 or e >= n:
            flags.append("clipped")
            accepted = False
        if max_dwell_s is not None and dwell > max_dwell_s:
            flags.append("dwell>max")
            accepted = False
        events.append({
            "id": i,
            "start_idx": int(s),
            "end_idx": int(e),                      # 不含
            "peak_idx": int(s + int(np.argmax(d))),
            "dwell_s": dwell,
            "depth": depth,                         # 事件内 |偏离| 的中位数
            "max_dev": float(d.max()),
            "baseline": b,
            "level": b + polarity * depth,          # 事件电平（原始数据坐标）
            "frac_depth": depth / abs(b) if b != 0 else float("nan"),
            "charge": float(d.sum() / fs),          # 数据单位 x 秒
            "snr": depth / noise,
            "n_levels": count_levels(x[s:e]),
            "accepted": accepted,
            "flag": ";".join(flags),
        })
    return events


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
def detect_events(signal: np.ndarray, fs: float, params: DetectionParams | None = None) -> DetectionResult:
    """在一段电流信号上检测事件。"""
    p = params or DetectionParams()
    if p.method not in METHODS:
        raise ValueError(f"unknown method {p.method!r}")
    if p.noise_mode not in NOISE_MODES:
        raise ValueError(f"unknown noise mode {p.noise_mode!r}")
    if p.baseline_mode not in BASELINE_MODES:
        raise ValueError(f"unknown baseline mode {p.baseline_mode!r}")
    if not (fs and fs > 0):
        raise ValueError("sampling rate must be positive")
    if p.method == "schmitt" and not (0 < p.k_out < p.k_in):
        raise ValueError("need 0 < k_out < k_in (equal thresholds chatter and fragment events)")
    if p.polarity not in (None, -1, 1):
        raise ValueError("polarity must be None, -1 or +1")

    x = np.asarray(signal, dtype=np.float64).ravel()
    if x.size < 10:
        raise ValueError("signal is too short")
    finite = np.isfinite(x)
    if not finite.all():
        raise ValueError(f"signal contains {int((~finite).sum())} NaN/Inf samples")
    n = x.size

    warnings: list[str] = []

    # 1. 基线（自适应时分两步: 先按中位数得到初始基线并判断方向，再按方向取下沿/上沿重算）
    masked_frac = 0.0
    region = None
    if p.noise_region is not None:
        region = (max(0, int(p.noise_region[0])), min(n, int(p.noise_region[1])))
        if region[1] - region[0] < 100:
            raise ValueError("noise region must contain at least 100 samples")

    def measure_noise(r: np.ndarray) -> float:
        if region is not None:
            return noise_mad(r[region[0]:region[1]])
        if p.noise_mode == "quiet":
            q = quiet_noise(r, fs)
            if np.isfinite(q) and q > 0:
                return q
        return noise_mad(r)

    base_gap_mask = np.zeros(n, bool)
    if p.baseline_mode == "masked_median":
        base, masked_frac, base_gap_mask = masked_median_baseline(
            x, fs, rough_s=p.rough_s, base_s=p.base_s,
            mask_sigma=p.mask_sigma, dilate_ms=p.dilate_ms, return_mask=True)
    elif p.baseline_mode == "global_median":
        base = np.full(n, float(np.median(x)))
    else:
        base = np.full(n, float(p.fixed_baseline))
    resid = x - base
    noise = measure_noise(resid)
    if not np.isfinite(noise) or noise <= 0:
        raise ValueError("noise is zero or undefined (constant signal?)")

    # 2. 方向
    k_pol = p.k_in if p.method == "schmitt" else 5.0
    measured_pol, evidence = detect_polarity(resid, noise, max(k_pol, 3.0))
    # 尾部不对称: 事件把幅值分布往一侧拉出长尾，另一侧在主体附近就结束。它不依赖初始基线的位置——
    # 某个浅台阶占一半以上时间时，初始基线落在台阶上，回到基线的下凹会被当成反方向的"事件"，
    # 上面按段数投票的结果就会反过来。两侧尾长相差 TAIL_RATIO 倍以上时以此为准。
    q_lo, q_mid, q_hi = np.percentile(x, [0.5, 50, 99.5])
    up_tail, down_tail = q_hi - q_mid, q_mid - q_lo
    evidence["tail_up"], evidence["tail_down"] = float(up_tail), float(down_tail)
    if up_tail > TAIL_RATIO * down_tail or down_tail > TAIL_RATIO * up_tail:
        tail_pol = 1 if up_tail > down_tail else -1
        if tail_pol != measured_pol or evidence["verdict"] != "measured":
            evidence["run_vote_polarity"] = measured_pol
            measured_pol = tail_pol
            evidence["verdict"] = "measured"
            evidence["decided_by"] = "tail_asymmetry"
    polarity = measured_pol if p.polarity is None else int(p.polarity)
    evidence["source"] = "measured" if p.polarity is None else "manual"
    if p.polarity is None and evidence["verdict"] != "measured":
        warnings.append(f"Direction could not be determined reliably ({evidence['verdict']}); "
                        f"using {'down' if polarity < 0 else 'up'}. Set it manually if wrong.")
    if p.baseline_mode == "masked_median" and (p.polarity is not None or evidence["verdict"] == "measured"):
        mask_noise = noise_mad((x - base)[region[0]:region[1]]) if region is not None else None
        base, masked_frac, base_gap_mask = masked_median_baseline(
            x, fs, rough_s=p.rough_s, base_s=p.base_s, mask_sigma=p.mask_sigma,
            dilate_ms=p.dilate_ms, polarity=polarity, mask_noise=mask_noise, return_mask=True)
        resid = x - base

    # 3. 噪声（在最终基线上测）
    noise = measure_noise(resid)
    if not np.isfinite(noise) or noise <= 0:
        raise ValueError("noise is zero or undefined (constant signal?)")
    if region is None and p.noise_mode == "mad":
        quiet = quiet_noise(resid, fs)
        if np.isfinite(quiet) and quiet > 0 and noise > NOISE_INFLATION_WARN * quiet:
            warnings.append(
                f"Whole-trace σ ({noise:.4g}) is {noise / quiet:.1f}× the σ of the quietest stretches "
                f"({quiet:.4g}). Events or drift are probably inflating it, which raises the thresholds; "
                "use σ from quiet stretches or an event-free region.")
    evidence["noise_source"] = "region" if region is not None else p.noise_mode
    dev = polarity * resid

    # 4. 找区间
    counts: dict[str, int] = {}
    if p.method == "schmitt":
        starts, ends, n_cand = schmitt_regions(dev, p.k_in * noise, p.k_out * noise)
        counts["candidate_runs"] = n_cand
        counts["rejected_below_enter"] = n_cand - int(starts.size)
    else:
        starts, ends, open_end = cusum_regions(dev / noise, p.cusum_k, p.cusum_h)
        counts["open_at_end"] = open_end
    counts["raw_regions"] = int(starts.size)

    # 5. 合并 / 时长筛选
    counts["merged"] = counts["merge_refused"] = 0
    if p.merge_gap_s and starts.size > 1:
        starts, ends, merged, refused = merge_close(starts, ends, int(round(p.merge_gap_s * fs)))
        counts["merged"], counts["merge_refused"] = merged, refused
    keep = (ends - starts) / fs >= p.min_dwell_s
    counts["rejected_short"] = int((~keep).sum())
    starts, ends = starts[keep], ends[keep]

    # 6. 特征
    events = characterize(x, base, dev, starts, ends, fs, noise, polarity, p.max_dwell_s)
    counts["events"] = len(events)

    result = DetectionResult(events=events, baseline=base, noise=noise, polarity=polarity,
                             polarity_evidence=evidence, params=p, fs=float(fs),
                             n_samples=n, counts=counts, warnings=warnings)
    duty = result.duty_cycle
    if p.noise_region is None and p.noise_mode == "mad" and duty > DUTY_CYCLE_WARN:
        warnings.append(
            f"Events cover {duty:.0%} of the trace. Above ~20% the MAD noise estimate is inflated "
            "by the events themselves, which raises the thresholds; measure noise on an "
            "event-free region instead.")
    if p.baseline_mode == "masked_median":
        # 屏蔽比例高本身没问题（通道大部分时间开放时就是如此）；问题在于长时间没有基线样本，
        # 那一段的基线只是两侧的插值
        gs, ge = _runs(base_gap_mask)
        longest = int((ge - gs).max()) if gs.size else 0
        if longest > p.rough_s * fs / 2:
            t0 = gs[int(np.argmax(ge - gs))] / fs
            warnings.append(
                f"No baseline samples for {longest / fs * 1e3:.0f} ms (from {t0:.3f} s); the baseline there "
                f"is interpolated. Check it, or use a longer long window / a fixed baseline.")
    return result


def events_to_rows(result: DetectionResult, time_offset: float = 0.0) -> list[dict[str, Any]]:
    """导出用的扁平行（时间为秒，含 time_offset）。"""
    rows = []
    fs = result.fs
    for e in result.events:
        rows.append({
            "id": e["id"] + 1,
            "start_s": e["start_idx"] / fs + time_offset,
            "end_s": e["end_idx"] / fs + time_offset,
            "dwell_ms": e["dwell_s"] * 1e3,
            "depth": e["depth"],
            "max_dev": e["max_dev"],
            "baseline": e["baseline"],
            "level": e["level"],
            "frac_depth": e["frac_depth"],
            "charge": e["charge"],
            "snr": e["snr"],
            "n_levels": e["n_levels"],
            "accepted": e["accepted"],
            "flag": e["flag"],
        })
    return rows
