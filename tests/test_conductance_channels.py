#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Conductance 的电流/电压通道选择：打开通道命名不同的文件后，下拉框必须跟着更新。
（新格式通道名如 "Dev1/Current (nA)"，旧格式如 "Untitled/Untitled 1"、"Dev1/ai0"）
运行: pytest tests/test_conductance_channels.py
"""
import os
import sys

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(scope="module")
def tab(tmp_path_factory):
    os.environ["HOME"] = str(tmp_path_factory.mktemp("home"))   # 不读写真实配置
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from gui.tabs import ProcessingTab
    t = ProcessingTab()
    yield t
    t.deleteLater()
    app.processEvents()


def load(tab, data):
    """模拟主窗口载入数据（update_channel_selector 的效果）"""
    tab.channel_combo.clear()
    tab.channel_combo.addItem("All Channels")
    for name in data:
        tab.channel_combo.addItem(name)
    tab.set_channel_data(data)
    tab.refresh_channel_dependent_params()


def chosen(tab):
    w = tab.param_widgets
    return w["current_channel"].currentData(), w["voltage_channel"].currentData()


def make(names, swap=False):
    rng = np.random.default_rng(0)
    i = rng.standard_normal(1000) * 0.05 + 1.0
    v = np.full(1000, 5.0)
    values = (v, i) if swap else (i, v)
    return dict(zip(names, values))


def test_channels_follow_the_loaded_file(tab):
    load(tab, make(["Dev1/Current (nA)", "Dev1/Voltage (V)"]))
    tab.operation_combo.setCurrentText("Conductance")
    assert chosen(tab) == ("Dev1/Current (nA)", "Dev1/Voltage (V)")

    # 旧格式文件：下拉框必须换成新文件的通道，而不是保留上一个文件的通道名
    load(tab, make(["Untitled/Untitled", "Untitled/Untitled 1"]))
    assert chosen(tab) == ("Untitled/Untitled", "Untitled/Untitled 1")
    params = tab.get_parameters()
    assert params["current_channel"] == "Untitled/Untitled"
    assert params["voltage_channel"] == "Untitled/Untitled 1"

    load(tab, make(["Dev1/Current (nA)", "Dev1/Voltage (V)"]))
    assert chosen(tab) == ("Dev1/Current (nA)", "Dev1/Voltage (V)")


def test_users_choice_is_kept_for_unnamed_channels(tab):
    # 旧格式、电压在前：用户手动选一次
    load(tab, make(["Dev1/ai0", "Dev1/ai1"], swap=True))
    tab.operation_combo.setCurrentText("Conductance")
    w = tab.param_widgets
    w["current_channel"].setCurrentIndex(w["current_channel"].findData("Dev1/ai1"))
    w["voltage_channel"].setCurrentIndex(w["voltage_channel"].findData("Dev1/ai0"))
    tab.get_parameters()

    # 同样命名的下一个文件沿用这次的选择；新格式文件仍按名字识别
    load(tab, make(["Dev1/ai0", "Dev1/ai1"], swap=True))
    assert chosen(tab) == ("Dev1/ai1", "Dev1/ai0")
    load(tab, make(["Dev1/Current (nA)", "Dev1/Voltage (V)"]))
    assert chosen(tab) == ("Dev1/Current (nA)", "Dev1/Voltage (V)")


def test_channel_list_shows_values_and_skips_time(tab):
    data = make(["Untitled/Untitled", "Untitled/Untitled 1"])
    data["Untitled/Time"] = np.arange(1000.0)
    load(tab, data)
    tab.operation_combo.setCurrentText("Conductance")
    combo = tab.param_widgets["current_channel"]
    names = [combo.itemData(i) for i in range(combo.count())]
    assert "Untitled/Time" not in names
    import re
    means = [float(re.search(r"mean ([-\d.e+]+)", combo.itemText(i)).group(1)) for i in range(2)]
    assert abs(means[0] - 1.0) < 0.01 and abs(means[1] - 5.0) < 1e-9
