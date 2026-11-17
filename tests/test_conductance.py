#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
电流 -> 电导换算 (G = I / V) 的测试。
运行: pytest tests/test_conductance.py
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.data_processor import FileDataProcessor, ConductanceProcessor  # noqa: E402


def make_data(n=1000):
    rng = np.random.default_rng(0)
    return {
        "Dev1/Current (nA)": rng.standard_normal(n) * 0.05 + 1.0,
        "Dev1/Voltage (V)": rng.standard_normal(n) * 0.002 + 0.5,
    }


BASE = dict(current_channel="Dev1/Current (nA)", current_scale=1e-9,
            output_scale=1e9, output_unit="nS", keep_current=True)


def test_constant_voltage_in_mV():
    data = make_data()
    out = ConductanceProcessor().process(
        data, dict(BASE, voltage_source="constant", voltage_value=500.0, voltage_scale=1e-3))
    # 1 nA / 0.5 V = 2 nS
    assert np.allclose(out["Dev1/Conductance (nS)"], data["Dev1/Current (nA)"] / 0.5)
    assert list(out) == ["Dev1/Current (nA)", "Dev1/Conductance (nS)", "Dev1/Voltage (V)"]


def test_channel_mean_and_point_by_point():
    data = make_data()
    i, v = data["Dev1/Current (nA)"], data["Dev1/Voltage (V)"]
    common = dict(BASE, voltage_channel="Dev1/Voltage (V)", voltage_scale=1.0)
    mean = ConductanceProcessor().process(data, dict(common, voltage_source="channel_mean"))
    assert np.allclose(mean["Dev1/Conductance (nS)"], i / v.mean())
    point = ConductanceProcessor().process(data, dict(common, voltage_source="channel"))
    assert np.allclose(point["Dev1/Conductance (nS)"], i / v)


def test_units():
    data = {"I (pA)": np.array([100.0, 200.0]), "V (mV)": np.array([100.0, 100.0])}
    out = ConductanceProcessor().process(data, dict(
        current_channel="I (pA)", current_scale=1e-12, voltage_source="constant",
        voltage_value=100.0, voltage_scale=1e-3, output_scale=1e12, output_unit="pS",
        keep_current=True))
    # 100 pA / 100 mV = 1 nS = 1000 pS
    assert np.allclose(out["Conductance (pS)"], [1000.0, 2000.0])


def test_source_untouched_name_collision_and_replace():
    data = make_data()
    before = {k: v.copy() for k, v in data.items()}
    params = dict(BASE, voltage_source="constant", voltage_value=500.0, voltage_scale=1e-3)
    first = ConductanceProcessor().process(data, params)
    second = ConductanceProcessor().process(first, params)
    assert "Dev1/Conductance 2 (nS)" in second and "Dev1/Conductance (nS)" in second
    for k in before:
        assert np.array_equal(data[k], before[k])
    replaced = ConductanceProcessor().process(data, dict(params, keep_current=False))
    assert "Dev1/Current (nA)" not in replaced and "Dev1/Conductance (nS)" in replaced


def test_point_by_point_near_zero_voltage_is_not_infinite():
    data = {"I": np.array([1.0, 1.0, 1.0]), "V": np.array([0.5, 0.0, 0.5])}
    out = ConductanceProcessor().process(data, dict(
        current_channel="I", current_scale=1e-9, voltage_source="channel",
        voltage_channel="V", voltage_scale=1.0, output_scale=1e9, output_unit="nS",
        keep_current=True))
    g = out["Conductance (nS)"]
    assert np.isnan(g[1]) and np.allclose(g[[0, 2]], 2.0)


def test_errors_are_reported_not_raised_through_file_processor():
    fp = FileDataProcessor()
    fp.current_data = make_data()
    ok, _, msg = fp.process_data("Conductance", dict(
        BASE, voltage_source="constant", voltage_value=0.0, voltage_scale=1e-3))
    assert not ok and "zero" in msg.lower()
    ok, out, _ = fp.process_data("Conductance", dict(
        BASE, voltage_source="constant", voltage_value=500.0, voltage_scale=1e-3))
    assert ok and "Dev1/Conductance (nS)" in out


def test_saved_file_contains_conductance(tmp_path):
    fp = FileDataProcessor()
    fp.current_data = make_data()
    fp.file_path, fp.file_type = "source.tdms", ".tdms"
    ok, out, _ = fp.process_data("Conductance", dict(
        BASE, voltage_source="constant", voltage_value=500.0, voltage_scale=1e-3))
    path = str(tmp_path / "g.h5")
    assert fp.save_processed_data(out, path)[0]
    ok, loaded, _ = FileDataProcessor().load_file(path)
    assert ok and np.allclose(loaded["Dev1/Conductance (nS)"], out["Dev1/Conductance (nS)"])


def test_voltage_gain_applies_to_voltage_channels_only():
    # 记录的电压是实际电压的 10 倍 (Axopatch 200B 10 Vm)：实际 0.5 V 记录为 5 V
    data = make_data()
    data["Dev1/Voltage (V)"] = data["Dev1/Voltage (V)"] * 10.0
    i, v_rec = data["Dev1/Current (nA)"], data["Dev1/Voltage (V)"]
    common = dict(BASE, voltage_channel="Dev1/Voltage (V)", voltage_scale=1.0, voltage_gain=10.0)
    mean = ConductanceProcessor().process(data, dict(common, voltage_source="channel_mean"))
    assert np.allclose(mean["Dev1/Conductance (nS)"], i / (v_rec.mean() / 10.0))
    point = ConductanceProcessor().process(data, dict(common, voltage_source="channel"))
    assert np.allclose(point["Dev1/Conductance (nS)"], i / (v_rec / 10.0))
    # 恒定值填的就是实际电压，不受倍数因子影响
    const = ConductanceProcessor().process(data, dict(
        BASE, voltage_source="constant", voltage_value=500.0, voltage_scale=1e-3, voltage_gain=10.0))
    assert np.allclose(const["Dev1/Conductance (nS)"], i / 0.5)
