#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PSD 计算核心的正确性测试：用已知答案的信号核对绝对数值。
运行: pytest tests/test_psd.py
"""
import os
import sys

import numpy as np
from scipy import signal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.analysis import psd as psd_core  # noqa: E402
from core.analysis.psd import (  # noqa: E402
    compute_psd, band_rms, segment_count, default_nperseg, unit_from_channel_name)

FS = 100_000.0


def make_signal(n, sigma=1.0, amp=0.5, f0=1000.0, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(n) / FS
    return sigma * rng.standard_normal(n) + amp * np.sin(2 * np.pi * f0 * t)


def test_white_noise_floor_matches_theory():
    # 方差 σ² 的白噪声，单边 PSD = 2σ²/fs
    sigma = 0.3
    x = make_signal(2_000_000, sigma=sigma, amp=0.0)
    f, psd, _ = compute_psd(x, FS, 16384)
    floor = np.mean(psd[(f > 1000) & (f < 45000)])
    assert abs(floor / (2 * sigma ** 2 / FS) - 1) < 0.02


def test_sine_power_and_parseval():
    amp = 0.5
    x = make_signal(2_000_000, sigma=1.0, amp=amp)
    f, psd, _ = compute_psd(x, FS, 16384)
    df = f[1] - f[0]
    # 总功率（PSD 积分）= 信号方差
    assert abs(np.sum(psd) * df / x.var() - 1) < 0.01
    # 1 kHz 正弦的功率 = A²/2
    band = (f > 1000 - 10 * df) & (f < 1000 + 10 * df)
    floor = np.median(psd[(f > 5000) & (f < 40000)])
    sine_power = np.sum(psd[band]) * df - floor * band.sum() * df
    assert abs(sine_power / (amp ** 2 / 2) - 1) < 0.03
    # band_rms：该频带内的 RMS ≈ A/√2（加上少量噪声）
    assert abs(band_rms(f, psd, 990, 1010) - amp / np.sqrt(2)) < 0.02


def test_identical_to_scipy_welch_including_block_processing(monkeypatch):
    x = make_signal(700_001, seed=3)
    for nperseg, overlap, window, detrend in [
            (4096, 0.5, "hann", "constant"), (8192, 0.75, "hamming", "linear"),
            (2048, 0.0, "boxcar", False)]:
        ref_f, ref_p = signal.welch(x, fs=FS, window=window, nperseg=nperseg,
                                    noverlap=int(nperseg * overlap), detrend=detrend)
        # 强制分成很多批计算，结果必须与一次算完完全一致
        monkeypatch.setattr(psd_core, "BLOCK_SAMPLES", 40_000)
        progress = []
        f, p, n_seg = compute_psd(x, FS, nperseg, window=window, overlap=overlap,
                                  detrend=detrend, progress=progress.append)
        assert len(progress) > 1 and progress[-1] == 100
        assert np.array_equal(f, ref_f)
        assert np.allclose(p, ref_p, rtol=1e-10, atol=0)
        assert n_seg == segment_count(len(x), nperseg, overlap)


def test_long_data_has_no_level_bias():
    # 旧实现在超过 1000 万点时结果偏低到 0.375 倍 (-4.26 dB)
    sigma = 1.0
    x = make_signal(12_000_000, sigma=sigma, amp=0.0, seed=5).astype(np.float32)
    f, psd, _ = compute_psd(x, FS, 16384)
    floor = np.mean(psd[(f > 1000) & (f < 45000)])
    assert abs(floor / (2 * sigma ** 2 / FS) - 1) < 0.01


def test_integer_data_and_frequency_axis():
    x = (make_signal(200_000, sigma=100, amp=0.0) + 5000).astype(np.int16)
    f, psd, _ = compute_psd(x, FS, 4096)
    assert f[0] == 0 and abs(f[-1] - FS / 2) < 1e-9 and abs((f[1] - f[0]) - FS / 4096) < 1e-9
    assert np.all(np.isfinite(psd))


def test_cancel_and_errors():
    x = make_signal(100_000)
    try:
        compute_psd(x, FS, 4096, cancelled=lambda: True)
        assert False, "should have been cancelled"
    except psd_core.PSDCancelled:
        pass
    for bad in (dict(data=x[:100], nperseg=4096), dict(data=np.r_[x[:5000], np.nan, x[:5000]], nperseg=4096)):
        try:
            compute_psd(bad["data"], FS, bad["nperseg"])
            assert False
        except ValueError:
            pass


def test_helpers():
    choices = [2 ** k for k in range(10, 23)]
    assert default_nperseg(2_000_000, choices) == 131072
    assert default_nperseg(100_000, choices) == 8192
    assert default_nperseg(1500, choices) == 1024
    assert default_nperseg(500, choices) is None
    assert unit_from_channel_name("Dev1/Current (nA)") == "nA"
    assert unit_from_channel_name("Voltage [mV]") == "mV"
    assert unit_from_channel_name("Channel 1") == ""
