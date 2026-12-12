#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Histogram 台阶分析基线 I₀：python -m pytest tests/test_histogram_baseline.py"""

import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from core.data_context import DataContext
import pytest
from PyQt6.QtWidgets import QApplication

from gui.components.histogram.baseline import HistogramBaseline, estimate_level, parse_value_sigma


def _fit(mu, se=None, sigma=0.01):
    return {'popt': np.array([100.0, mu, sigma]), 'mu_se': se}


# ---------------------------------------------------------------- 模型
def test_auto_picks_fit_closest_to_zero_for_both_polarities():
    assert HistogramBaseline.auto_index([_fit(0.15), _fit(0.003), _fit(0.30)]) == 1
    # 负电压：数值最低的是最大电导，不是关闭态
    assert HistogramBaseline.auto_index([_fit(-0.30), _fit(-0.15), _fit(-0.002)]) == 2
    assert HistogramBaseline.auto_index([]) is None


def test_resolve_and_delta():
    b = HistogramBaseline()
    fits = [_fit(0.002, 1e-4), _fit(0.152, 2e-4)]
    r = b.resolve(fits)
    assert (r.value, r.se, r.fit_index, r.sigma) == (0.002, 1e-4, 0, 0.01) and "auto" in r.label
    value, se = r.value, r.se
    d, d_se = HistogramBaseline.delta(0.152, 2e-4, value, se)
    assert d == pytest.approx(0.150)
    assert d_se == pytest.approx(np.hypot(1e-4, 2e-4))
    assert HistogramBaseline.delta(0.152, None, 0.0, None)[1] is None


def test_fixed_lock_invert_reset():
    b = HistogramBaseline()
    fits = [_fit(0.002), _fit(0.152)]
    assert b.lock(fits) and b.mode == 'fixed' and b.value == 0.002
    # 拟合变了（换到没有基线的区段），固定值不变
    assert b.resolve([_fit(0.152), _fit(0.302)])[0] == 0.002
    b.on_invert_toggled()
    assert b.value == -0.002
    b.reset()
    assert b.mode == 'auto' and b.value is None
    with pytest.raises(ValueError):
        b.set_fixed(float('nan'))


def test_estimate_level_from_window():
    rng = np.random.default_rng(0)
    x = 0.003 + 0.01 * rng.standard_normal(5000)
    mu, se, sigma, n = estimate_level(x)
    assert abs(mu - 0.003) < 4 * se
    assert sigma == pytest.approx(0.01, rel=0.1)
    assert n == 5000
    with pytest.raises(ValueError):
        estimate_level([1.0, 2.0])


# ---------------------------------------------------------------- 对话框
@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _pump(app, sec=0.3):
    t = time.time()
    while time.time() - t < sec:
        app.processEvents()
        time.sleep(0.01)


def _items(d):
    lst = d.fit_info_panel.fit_list
    return [lst.item(i).data(0x0100) for i in range(lst.count())]   # Qt.UserRole


@pytest.fixture
def dialog(app):
    from gui.components.histogram.histogram_dialog import HistogramDialog
    rng = np.random.default_rng(1)
    fs, n = 10000, 40000
    t = np.arange(n) / fs
    lv = np.zeros(n)
    lv[(t >= 0.5) & (t < 1.0)] = 0.15
    lv[(t >= 1.0) & (t < 1.5)] = 0.30
    lv[(t >= 1.5) & (t < 2.0)] = 0.15
    seg = t >= 2.0
    lv[seg] = np.where(((t[seg] * 4).astype(int) % 2) == 0, 0.15, 0.30)
    d = HistogramDialog()
    d.resize(1400, 900)
    d.show()
    d.set_data(DataContext({"Current (nA)": lv + 0.01 * rng.standard_normal(n) + 0.003}, fs))
    _pump(app)
    d.fs, d.n = fs, n
    yield d
    d.close()


def _fit_levels(app, d, ranges):
    d.tab_widget.setCurrentIndex(1)
    _pump(app, 0.5)
    for lo, hi in ranges:
        d.subplot3_canvas.fitting_manager.fit_gaussian_to_selected_region(lo, hi)
        _pump(app, 0.15)
    _pump(app)


def test_dialog_auto_lock_window_flow(app, dialog):
    d = dialog
    d.plot_canvas._update_span(0, int(2.0 * d.fs))
    _pump(app)
    _fit_levels(app, d, [(-0.03, 0.04), (0.11, 0.19), (0.26, 0.34)])
    items = _items(d)
    assert items[0]['is_baseline'] and not items[1]['is_baseline']
    assert items[1]['delta'] == pytest.approx(0.15, abs=0.005)
    assert items[2]['delta'] == pytest.approx(0.30, abs=0.005)
    assert "[I₀]" in d.subplot3_canvas.fitting_manager.gaussian_fits[0]['text'].get_text()

    # Lock，再换到没有基线的区段
    d.on_baseline_lock()
    _pump(app)
    d.plot_canvas._update_span(int(2.0 * d.fs), d.n - 1)
    _pump(app)
    _fit_levels(app, d, [(0.11, 0.19), (0.26, 0.34)])
    items = _items(d)
    assert [it['delta'] for it in items] == pytest.approx([0.15, 0.30], abs=0.005)

    # 从另一段时间窗测基线：高亮区不变
    d.on_baseline_window()
    _pump(app)
    hl = (d.plot_canvas.highlight_min, d.plot_canvas.highlight_max)
    d.plot_canvas.on_select_span(0.05, 0.45)
    _pump(app)
    assert (d.plot_canvas.highlight_min, d.plot_canvas.highlight_max) == hl
    assert d.baseline.mode == 'fixed' and d.baseline.window == pytest.approx((0.05, 0.45))
    assert d.baseline.value == pytest.approx(0.003, abs=0.001)
    # 切换标签页后列表被重建，Δμ 仍在
    d.tab_widget.setCurrentIndex(0)
    _pump(app)
    d.tab_widget.setCurrentIndex(1)
    _pump(app, 0.5)
    assert all(it['delta'] is not None and it['mu_se'] is not None for it in _items(d))


def test_relative_axis_does_not_change_limits(app, dialog):
    d = dialog
    d.plot_canvas._update_span(0, int(2.0 * d.fs))
    _pump(app)
    _fit_levels(app, d, [(0.11, 0.19)])
    d.on_baseline_value(0.003)
    _pump(app)
    ax = d.subplot3_canvas.ax
    before = ax.get_xlim()
    d.baseline.set_relative_axis(True)
    _pump(app)
    assert ax.get_xlim() == before
    assert ax.get_xlabel().endswith("− I₀")
    d.subplot3_canvas.draw()
    pairs = [(t.get_position()[0], float(t.get_text().replace("−", "-")))
             for t in ax.get_xticklabels() if t.get_text()]
    assert len(pairs) >= 2
    for x, label in pairs:
        assert label == pytest.approx(x - 0.003, abs=1e-9)     # 读数 = x − I₀
    # 刻度落在相对坐标的整齐值上
    steps = np.diff([label for _, label in pairs])
    assert np.allclose(steps, steps[0])
    d.baseline.set_relative_axis(False)
    _pump(app)
    assert not ax.get_xlabel().endswith("− I₀")


def test_invert_negates_fixed_baseline_and_new_data_resets(app, dialog):
    d = dialog
    d.on_baseline_value(0.01)
    _pump(app)
    d.histogram_control.invert_data_check.setChecked(True)
    _pump(app, 0.5)
    assert d.baseline.value == pytest.approx(-0.01)
    d.histogram_control.invert_data_check.setChecked(False)
    _pump(app, 0.5)
    assert d.baseline.value == pytest.approx(0.01)
    d.set_data(DataContext({"Current (nA)": np.zeros(1000)}, 1000))
    _pump(app)
    assert d.baseline.mode == 'auto'


def test_export_contains_baseline(app, dialog, tmp_path):
    d = dialog
    d.plot_canvas._update_span(0, int(2.0 * d.fs))
    _pump(app)
    _fit_levels(app, d, [(0.11, 0.19)])
    d.on_baseline_value(0.003)
    _pump(app)
    path = tmp_path / "fits.csv"
    assert d.integrated_exporter._export_fit_data(str(path))
    import pandas as pd
    text = path.read_text(encoding="utf-8")
    assert "# Baseline I0: 0.003" in text and "# Baseline source: manual" in text
    df = pd.read_csv(path, comment="#")
    assert "delta_mu" in df.columns
    assert df["delta_mu"].iloc[0] == pytest.approx(df["mu"].iloc[0] - 0.003)


def test_delta_std_and_sigma0_sources():
    assert HistogramBaseline.delta_std(0.0096, 0.0081) == pytest.approx(np.hypot(0.0096, 0.0081))
    assert HistogramBaseline.delta_std(0.0096, None) is None
    b = HistogramBaseline()
    assert b.lock([_fit(0.12, sigma=0.0081), _fit(0.19, sigma=0.0096)])
    assert b.resolve([]).sigma == pytest.approx(0.0081)       # Lock 保留 σ₀
    b.set_fixed(0.1, None, "cursor")
    assert b.resolve([]).sigma is None


def test_parse_value_sigma():
    assert parse_value_sigma("0.12") == (0.12, None)
    assert parse_value_sigma("0.12 ± 0.008") == (0.12, 0.008)
    assert parse_value_sigma("0.12, 0.008") == (0.12, 0.008)
    assert parse_value_sigma("-3e-10 +- 2e-12") == (-3e-10, 2e-12)
    with pytest.raises(ValueError):
        parse_value_sigma("abc")


def test_table_copy_settings(app, dialog):
    d = dialog
    d.plot_canvas._update_span(0, int(2.0 * d.fs))
    _pump(app)
    _fit_levels(app, d, [(-0.03, 0.04), (0.11, 0.19), (0.26, 0.34)])
    p = d.fit_info_panel
    # 表格：G# / μ / σ / Δ / Δ std
    assert p.table.rowCount() == 3
    assert p.table.item(0, 3).text() == "I₀"
    r1 = p.rows[1]
    assert r1['delta_std'] == pytest.approx(np.hypot(r1['sigma'], p.rows[0]['sigma']))
    assert float(p.table.item(1, 4).text()) == pytest.approx(r1['delta_std'], abs=6e-5)
    # 默认复制 μ σ Δ Δstd，无表头，含基线行
    p.copy_settings = dict(fields=["mu", "sigma", "delta", "delta_std"], header=False,
                           baseline_row=True, selected_only=False)
    lines = p.copy_text().splitlines()
    assert len(lines) == 3 and len(lines[1].split("\t")) == 4
    assert lines[0].split("\t")[2] == "0" and lines[0].split("\t")[3] == ""
    # 选择列、表头、去掉基线行、只复制选中
    p.copy_settings = dict(fields=["fit_index", "delta", "range"], header=True,
                           baseline_row=False, selected_only=True)
    p.table.selectRow(2)
    lines = p.copy_text().splitlines()
    assert lines[0].split("\t") == ["Fit", "delta", "range min", "range max"]
    assert len(lines) == 2 and lines[1].startswith("G3\t")


def test_region_controls(app, dialog):
    d = dialog
    pc, hc = d.plot_canvas, d.histogram_control
    # Start / End 输入框
    hc.region_start_spin.setValue(1.20)
    hc.region_end_spin.setValue(1.30)
    _pump(app)
    assert pc.highlight_min == int(1.20 * d.fs) and pc.highlight_max == int(1.30 * d.fs)
    # Highlighted Region 显示选区两侧的上下文
    x0, x1 = pc.ax2.get_xlim()
    assert x0 < 1.20 and x1 > 1.30
    # 在 Highlighted Region 中拖选：收紧选区，输入框同步
    pc._on_drag_select(1.22, 1.25)
    _pump(app)
    assert (pc.highlight_min, pc.highlight_max) == (int(1.22 * d.fs), int(1.25 * d.fs))
    assert hc.region_start_spin.value() == pytest.approx(1.22)
    # 零宽度回调（单击）不改变选区
    pc.on_select_span(2.0, 2.0)
    _pump(app)
    assert (pc.highlight_min, pc.highlight_max) == (int(1.22 * d.fs), int(1.25 * d.fs))
    # Full Data 缩放到选区 / 全图
    pc.zoom_to_region()
    lo, hi = pc.ax1.get_xlim()
    assert lo < 1.22 and hi > 1.25 and hi - lo < 0.2
    pc.full_view()
    assert pc.ax1.get_xlim()[1] == pytest.approx((d.n - 1) / d.fs)



# ---------------------------------------------------------------- 鼠标交互（主界面式）
def _mouse(pc, name, ax, t, y=None, button=None, key=None, dbl=False, step=0):
    from matplotlib.backend_bases import MouseEvent
    if y is None:
        y = sum(ax.get_ylim()) / 2
    px, py = ax.transData.transform((t, y))
    ev = MouseEvent(name, pc, px, py, button=button, key=key, dblclick=dbl, step=step)
    pc.callbacks.process(name, ev)


def _drag(app, pc, ax, t0, t1, button, key=None):
    _mouse(pc, 'button_press_event', ax, t0, button=button, key=key)
    for k in range(1, 6):
        _mouse(pc, 'motion_notify_event', ax, t0 + (t1 - t0) * k / 5, button=button, key=key)
    _mouse(pc, 'button_release_event', ax, t1, button=button, key=key)
    _pump(app, 0.2)


def test_mouse_interaction_like_main_window(app, dialog):
    d = dialog
    pc = d.plot_canvas
    pc.draw()
    _pump(app)
    ax1, ax2 = pc.ax1, pc.ax2
    full = ax1.get_xlim()
    # 滚轮：X 缩放（以鼠标处为中心）
    for _ in range(10):
        _mouse(pc, 'scroll_event', ax1, 1.0, button='up', step=1)
    _pump(app)
    z = ax1.get_xlim()
    assert z == pytest.approx(tuple(1.0 + (edge - 1.0) * .98 ** 10 for edge in full))
    assert z[0] < 1.0 < z[1]
    # 左键拖拽：平移，Y 自动贴合可见数据
    _drag(app, pc, ax1, 1.0, 0.8, button=1)
    p = ax1.get_xlim()
    assert p[0] > z[0] and (p[1] - p[0]) == pytest.approx(z[1] - z[0])
    # 右键单击：撤销（回到平移前）
    _mouse(pc, 'button_press_event', ax1, 1.0, button=3)
    _mouse(pc, 'button_release_event', ax1, 1.0, button=3)
    _pump(app)
    assert ax1.get_xlim() == pytest.approx(z)
    # Shift+左键拖拽：选定高亮区域，视图不变
    _drag(app, pc, ax1, 0.6, 0.9, button=1, key='shift')
    assert pc.highlight_min == pytest.approx(0.6 * d.fs, abs=0.01 * d.fs)
    assert pc.highlight_max == pytest.approx(0.9 * d.fs, abs=0.01 * d.fs)
    assert ax1.get_xlim() == pytest.approx(z)
    # Highlighted Region 中 Shift+左键拖拽：收紧选区
    _drag(app, pc, ax2, 0.70, 0.80, button=1, key='shift')
    assert pc.highlight_min == pytest.approx(0.70 * d.fs, abs=0.005 * d.fs)
    assert pc.highlight_max == pytest.approx(0.80 * d.fs, abs=0.005 * d.fs)
    # 双击：恢复全图
    _mouse(pc, 'button_press_event', ax1, 1.0, button=1, dbl=True)
    _pump(app)
    assert ax1.get_xlim()[1] == pytest.approx((d.n - 1) / d.fs)


def test_baseline_window_by_shift_drag(app, dialog):
    d = dialog
    pc = d.plot_canvas
    pc.draw()
    _pump(app)
    hl = (pc.highlight_min, pc.highlight_max)
    d.on_baseline_window()
    _pump(app)
    _drag(app, pc, pc.ax1, 0.05, 0.45, button=1, key='shift')
    assert (pc.highlight_min, pc.highlight_max) == hl
    assert d.baseline.mode == 'fixed' and d.baseline.value == pytest.approx(0.003, abs=0.001)
    assert not pc._baseline_pick


def test_full_data_is_decimated(app, dialog):
    """长记录在 Full Data 中用 min-max 降采样绘制（超过 5 万点时），缩放/平移流畅"""
    from core.plot_decimation import DecimatedLine
    d = dialog
    d.set_data(DataContext({"Current (nA)": np.random.default_rng(0).standard_normal(300000)}, 50000))
    _pump(app)
    assert any(isinstance(l, DecimatedLine) for l in d.plot_canvas.ax1.get_lines())


def test_fit_label_stays_inside_after_resize(app, dialog):
    dialog.plot_canvas._update_span(0, int(2.0 * dialog.fs))
    _pump(app)
    _fit_levels(app, dialog, [(.26, .35)])
    canvas = dialog.subplot3_canvas
    label = canvas.fitting_manager.gaussian_fits[0]['text']
    for width in (1200, 1000):
        dialog.resize(width, 850)
        _pump(app)
        canvas.draw()
        bounds = label.get_bbox_patch().get_window_extent()
        assert bounds.x1 <= canvas.figure.bbox.x1
        assert bounds.x0 >= canvas.figure.bbox.x0
