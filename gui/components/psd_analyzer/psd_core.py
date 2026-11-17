#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PSD 计算核心（不依赖界面，可单独测试）

使用 Welch 方法估计单边功率谱密度，单位为 (数据单位)²/Hz。
对任意长度的数据结果都与 scipy.signal.welch 对整段数据的结果一致：
长数据只是按"若干个分段为一批"分批计算再按分段数加权平均，以控制内存，
不对数据做任何额外加窗或加权。
"""

import re
import numpy as np
from scipy import signal

# 每批处理的采样点数上限（约 32 MB 的 float64），只影响内存占用，不影响结果
BLOCK_SAMPLES = 4_000_000

WINDOWS = {
    "Hann": "hann",
    "Hamming": "hamming",
    "Blackman": "blackman",
    "Flat top": "flattop",
    "Rectangular": "boxcar",
}


class PSDCancelled(Exception):
    pass


def segment_count(n_samples, nperseg, overlap=0.5):
    """Welch 方法在给定参数下会平均的分段数"""
    noverlap = int(nperseg * overlap)
    hop = nperseg - noverlap
    if n_samples < nperseg or hop <= 0:
        return 0
    return (n_samples - noverlap) // hop


def default_nperseg(n_samples, choices):
    """
    默认分段长度：在保证至少平均约 16 段的前提下取尽量长的分段（频率分辨率尽量高），
    上限 131072 点。数据很短时退到能用的最小选项。
    """
    usable = [c for c in choices if c <= n_samples]
    if not usable:
        return None
    good = [c for c in usable if c <= 131072 and segment_count(n_samples, c) >= 16]
    return max(good) if good else min(usable)


def compute_psd(data, fs, nperseg, window="hann", overlap=0.5, detrend="constant",
                progress=None, cancelled=None):
    """
    Welch 单边功率谱密度。

    参数:
        data     一维数据
        fs       采样率 (Hz)
        nperseg  每段点数（同时也是 FFT 长度，频率分辨率 = fs / nperseg）
        window   scipy 窗函数名
        overlap  相邻分段的重叠比例 (0 ~ <1)
        detrend  "constant"（每段去均值）、"linear" 或 False
        progress 可选回调 progress(0..100)
        cancelled 可选回调，返回 True 时中止并抛出 PSDCancelled

    返回 (frequencies, psd, n_segments)
    """
    data = np.asarray(data)
    if data.ndim != 1:
        raise ValueError("PSD needs one-dimensional data")
    n = len(data)
    nperseg = int(nperseg)
    if fs <= 0:
        raise ValueError("Sampling rate must be positive")
    if nperseg < 8:
        raise ValueError("Segment length is too short")
    if n < nperseg:
        raise ValueError(f"Data has {n} points, fewer than one segment ({nperseg} points)")

    noverlap = int(nperseg * overlap)
    hop = nperseg - noverlap
    n_segments = (n - noverlap) // hop

    block_segments = max(8, BLOCK_SAMPLES // nperseg)
    frequencies = None
    psd_sum = None
    done = 0
    while done < n_segments:
        if cancelled is not None and cancelled():
            raise PSDCancelled()
        count = min(block_segments, n_segments - done)
        start = done * hop
        stop = start + (count - 1) * hop + nperseg
        block = np.asarray(data[start:stop], dtype=np.float64)
        if not np.all(np.isfinite(block)):
            raise ValueError("Data contains NaN or Inf values")
        f, p = signal.welch(block, fs=fs, window=window, nperseg=nperseg, noverlap=noverlap,
                            nfft=nperseg, detrend=detrend, scaling="density",
                            return_onesided=True, average="mean")
        if psd_sum is None:
            frequencies, psd_sum = f, p * count
        else:
            psd_sum += p * count
        done += count
        if progress is not None:
            progress(int(100 * done / n_segments))

    return frequencies, psd_sum / n_segments, n_segments


def band_rms(frequencies, psd, f_low=None, f_high=None):
    """频带 [f_low, f_high] 内的 RMS（PSD 对频率积分后开方），单位与数据相同"""
    mask = np.ones(len(frequencies), dtype=bool)
    if f_low is not None:
        mask &= frequencies >= f_low
    if f_high is not None:
        mask &= frequencies <= f_high
    if not mask.any() or len(frequencies) < 2:
        return 0.0
    df = frequencies[1] - frequencies[0]
    return float(np.sqrt(np.sum(psd[mask]) * df))


def unit_from_channel_name(name):
    """从 "Dev1/Current (nA)" 这类通道名里取出单位；取不到时返回空字符串"""
    match = re.search(r"[\(\[]\s*([^\)\]]{1,8})\s*[\)\]]\s*$", str(name))
    return match.group(1).strip() if match else ""
