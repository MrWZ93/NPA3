#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主界面子图分隔条拖动与通道配色测试：python -m pytest tests/test_subplot_splitter.py"""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
import pytest
from PyQt6.QtWidgets import QApplication
from matplotlib.backend_bases import MouseEvent

from gui.styles import MAIN_TRACE_PALETTE


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def vis(app):
    from core.data_visualizer import DataVisualizer
    v = DataVisualizer(width=9, height=6, dpi=100)
    v.resize(900, 600)
    n = 60000
    t = np.arange(n) / 50000
    v.test_data = {"Time": t, "I": np.sin(t * 20), "V": np.sign(np.sin(t * 3)), "Aux": np.cos(t)}
    v.plot_data(v.test_data, title="t", sampling_rate=50000)
    v.draw()
    return v


def _send(v, name, x, y, dbl=False):
    v.callbacks.process(name, MouseEvent(name, v, x, y, button=1, dblclick=dbl))


def _gap(v, k=0):
    up, lo = v.axes[k].get_window_extent(), v.axes[k + 1].get_window_extent()
    return (up.x0 + up.x1) / 2, (up.y0 + lo.y1) / 2


def _heights(v):
    return [a.get_window_extent().height for a in v.axes]


def test_drag_resizes_pair_and_keeps_view(vis):
    before = _heights(vis)
    xlim = vis.axes[0].get_xlim()
    x, y = _gap(vis)
    _send(vis, "button_press_event", x, y)
    _send(vis, "motion_notify_event", x, y - 60)   # 向下拖：上面的子图变高
    _send(vis, "button_release_event", x, y - 60)
    vis.draw()
    after = _heights(vis)
    assert after[0] == pytest.approx(before[0] + 60, abs=2)
    assert after[1] == pytest.approx(before[1] - 60, abs=2)
    assert after[2] == pytest.approx(before[2], abs=1)
    assert vis.axes[0].get_xlim() == xlim          # 没有触发平移
    assert not vis.controller.is_panning
    assert vis.subplot_heights["I"] > vis.subplot_heights["V"]


def test_heights_survive_replot_and_double_click_resets(vis):
    x, y = _gap(vis)
    _send(vis, "button_press_event", x, y)
    _send(vis, "motion_notify_event", x, y - 60)
    _send(vis, "button_release_event", x, y - 60)
    vis.plot_data(vis.test_data, title="t", sampling_rate=50000)
    vis.draw()
    h = _heights(vis)
    assert h[0] > h[1] + 50
    x, y = _gap(vis)
    _send(vis, "button_press_event", x, y, dbl=True)
    vis.draw()
    h = _heights(vis)
    assert max(h) - min(h) < 2


def test_drag_is_clamped(vis):
    x, y = _gap(vis)
    _send(vis, "button_press_event", x, y)
    _send(vis, "motion_notify_event", x, y + 5000)
    _send(vis, "button_release_event", x, y + 5000)
    vis.draw()
    assert _heights(vis)[0] >= vis.splitter.MIN_HEIGHT_PX - 1


def test_channel_color_follows_channel_not_position(vis):
    colors = {vis.axes_channels[a]: a.get_lines()[0].get_color() for a in vis.axes}
    assert colors == {"I": MAIN_TRACE_PALETTE[0], "V": MAIN_TRACE_PALETTE[1], "Aux": MAIN_TRACE_PALETTE[2]}
    vis.set_visible_channels(["V", "Aux"])
    colors = {vis.axes_channels[a]: a.get_lines()[0].get_color() for a in vis.axes}
    assert colors == {"V": MAIN_TRACE_PALETTE[1], "Aux": MAIN_TRACE_PALETTE[2]}


def test_current_blue_voltage_orange_regardless_of_order(app):
    from core.data_visualizer import DataVisualizer
    v = DataVisualizer()
    t = np.arange(1000) / 1000
    v.plot_data({"Time": t, "Voltage (mV)": t, "Current (nA)": t, "Aux": t}, sampling_rate=1000)
    colors = {v.axes_channels[a]: a.get_lines()[0].get_color() for a in v.axes}
    assert colors["Current (nA)"] == MAIN_TRACE_PALETTE[0]
    assert colors["Voltage (mV)"] == MAIN_TRACE_PALETTE[1]
    assert colors["Aux"] == MAIN_TRACE_PALETTE[2]
    v.set_visible_channels(["Voltage (mV)"])
    assert v.axes[0].get_lines()[0].get_color() == MAIN_TRACE_PALETTE[1]


def test_apply_subplot_heights_keeps_zoom(vis):
    vis.axes[0].set_xlim(0.2, 0.4)
    vis.subplot_heights.update({"I": 3, "V": 1, "Aux": 1})
    assert vis.apply_subplot_heights()
    vis.draw()
    h = _heights(vis)
    assert h[0] == pytest.approx(3 * h[1], rel=0.05)
    assert tuple(vis.axes[0].get_xlim()) == (0.2, 0.4)
