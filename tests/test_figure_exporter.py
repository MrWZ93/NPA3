#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
出版/PPT 级视图导出核心 (core/figure_exporter.py) 测试。
运行: QT_QPA_PLATFORM=offscreen pytest --import-mode=importlib tests/test_figure_exporter.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import matplotlib
matplotlib.use("Agg")
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.figure_exporter import (  # noqa: E402
    ChannelOverride,
    FigureExportConfig,
    clean_channel_label,
    extract_visible_slices,
    scale_time_axis,
)
from core.plot_decimation import MIN_POINTS_FOR_DECIMATION, MinMaxDecimator  # noqa: E402

_APP = None


def _visualizer():
    from PyQt6.QtWidgets import QApplication
    from core.data_visualizer import DataVisualizer

    global _APP
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return DataVisualizer()


def test_min_max_decimator_select_visible_excludes_outside_coarse_points():
    n = MIN_POINTS_FOR_DECIMATION + 20_000
    fs = 10_000.0
    y = np.sin(np.linspace(0, 50, n))
    y[25_000] = 42.0  # narrow spike inside [2.0, 3.0] s
    dec = MinMaxDecimator(y, sampling_rate=fs)
    xs, ys = dec.select_visible(2.0, 3.0, width_px=500)
    assert xs.min() >= 1.99
    assert xs.max() <= 3.01
    assert np.isclose(ys.max(), 42.0)


def test_clean_channel_label_and_config_roundtrip():
    assert clean_channel_label("Dev1/Current (nA)") == "Current (nA)"
    assert clean_channel_label("GroupA/Voltage (V)") == "Voltage (V)"
    assert clean_channel_label("Untitled/Untitled") == "Channel 1"
    assert clean_channel_label("Untitled/Untitled 1") == "Channel 2"
    assert clean_channel_label("Current (pA)") == "Current (pA)"

    cfg = FigureExportConfig(
        style="scalebar",
        preset="paper_single",
        dpi=600,
        zero_time=False,
        time_unit="ms",
        channel_overrides={
            "Dev1/Current (nA)": ChannelOverride(
                visible=True, label="I (pA)", scale_factor=1000.0
            )
        },
    )
    restored = FigureExportConfig.from_dict(cfg.to_dict())
    assert restored.style == "scalebar"
    assert restored.preset == "paper_single"
    assert restored.dpi == 600
    assert restored.zero_time is False
    assert restored.channel_overrides["Dev1/Current (nA)"].scale_factor == 1000.0


def test_scale_time_axis_units_and_zeroing():
    t = np.array([1.200, 1.210, 1.225])
    x_ms, lim_ms, lbl_ms = scale_time_axis(t, (1.200, 1.225), zero_time=True, unit="auto")
    assert lbl_ms == "Time (ms)"
    assert np.allclose(x_ms, [0.0, 10.0, 25.0])
    assert np.allclose(lim_ms, [0.0, 25.0])

    x_us, lim_us, lbl_us = scale_time_axis(
        np.array([0.5, 0.5005]), (0.5, 0.5005), True, "auto"
    )
    assert lbl_us == "Time (µs)"
    assert np.allclose(lim_us, [0.0, 500.0])

    x_s, lim_s, lbl_s = scale_time_axis(np.array([2.0, 4.5]), (2.0, 4.5), False, "auto")
    assert lbl_s == "Time (s)"
    assert np.allclose(lim_s, [2.0, 4.5])


def test_extract_visible_slices_from_visualizer_dict_and_zoom():
    viz = _visualizer()
    fs = 1000.0
    t = np.arange(2000) / fs
    data = {
        "Time": t,
        "Dev1/Current (nA)": np.sin(2 * np.pi * 5 * t),
        "Dev1/Voltage (V)": np.full_like(t, 0.2),
    }
    viz.plot_data(data, title="raw_001.tdms", sampling_rate=fs)
    viz.axes[0].set_xlim(0.50, 0.75)
    viz.axes[0].set_ylim(-1.5, 1.5)
    viz.axes[1].set_ylim(-0.1, 0.5)

    slices = extract_visible_slices(viz)
    assert len(slices) == 2
    assert slices[0].raw_name == "Dev1/Current (nA)"
    assert slices[0].xlim == (0.50, 0.75)
    assert slices[0].ylim == (-1.5, 1.5)
    assert slices[0].x[0] <= 0.50 and slices[0].x[-1] >= 0.75
    assert len(slices[0].x) < 300


def test_render_classic_axes_style_and_multiplier_non_destructive(tmp_path):
    from io import BytesIO
    from PIL import Image
    from core.figure_exporter import (
        ChannelViewSlice,
        render_figure_to_png_bytes,
        render_publication_figure,
        save_figure_to_file,
    )

    x = np.linspace(1.0, 1.05, 500)
    y_i = np.sin(np.linspace(0, 4 * np.pi, 500)) * 0.5
    y_snap = y_i.copy()
    slices = [
        ChannelViewSlice("Dev1/Current (nA)", x, y_i, (1.0, 1.05), (-0.6, 0.6), 1.0),
        ChannelViewSlice("Dev1/Voltage (V)", x, np.full_like(x, 0.2), (1.0, 1.05), (0.0, 0.4), 1.0),
    ]
    cfg = FigureExportConfig(
        style="axes",
        preset="ppt",
        dpi=300,
        zero_time=True,
        show_grid=False,
        show_title=False,
        channel_overrides={
            "Dev1/Current (nA)": ChannelOverride(visible=True, label="Current (pA)", scale_factor=1000.0)
        },
    )

    fig = render_publication_figure(slices, cfg)
    assert len(fig.axes) == 2
    ax0, ax1 = fig.axes
    assert ax0.spines["top"].get_visible() is False
    assert ax0.spines["right"].get_visible() is False
    assert ax0.spines["left"].get_visible() is True
    assert ax0.get_ylabel() == "Current (pA)"
    assert ax1.get_ylabel() == "V (V)"
    assert ax1.get_xlabel() == "t (ms)"
    assert ax0.get_ylim() == (-600.0, 600.0)
    assert fig._suptitle is None
    assert np.array_equal(y_i, y_snap)

    png_bytes = render_figure_to_png_bytes(fig, dpi=300)
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    with Image.open(BytesIO(png_bytes)) as im:
        assert im.size[0] > 1200
        dpi_info = im.info.get("dpi")
        assert dpi_info is not None and abs(dpi_info[0] - 300) < 2

    svg_path = tmp_path / "trace.svg"
    pdf_path = tmp_path / "trace.pdf"
    save_figure_to_file(fig, str(svg_path), dpi=300)
    save_figure_to_file(fig, str(pdf_path), dpi=300)
    assert "<svg" in svg_path.read_text(encoding="utf-8")
    assert pdf_path.read_bytes().startswith(b"%PDF-")


def test_render_scalebar_style():
    from core.figure_exporter import ChannelViewSlice, render_publication_figure

    x = np.linspace(0.0, 0.04, 400)
    y = np.linspace(0.0, 1.0, 400)
    slices = [ChannelViewSlice("Current (nA)", x, y, (0.0, 0.04), (-0.1, 1.1), 1.0)]
    cfg = FigureExportConfig(style="scalebar", preset="paper_single", dpi=600)

    fig = render_publication_figure(slices, cfg)
    assert len(fig.axes) == 1
    ax = fig.axes[0]
    for side in ("top", "right", "left", "bottom"):
        assert ax.spines[side].get_visible() is False
    texts = [t.get_text() for t in ax.texts]
    assert any("ms" in t for t in texts)
    assert any("nA" in t for t in texts)
    assert len(ax.lines) >= 3  # signal line + horizontal + vertical scale bars


def test_unit_guess_conversion_and_resolve():
    from core.figure_exporter import (
        guess_channel_quantity,
        normalize_unit,
        resolve_channel,
        unit_conversion_factor,
    )

    assert normalize_unit("uA") == "µA"
    assert normalize_unit("MOhm") == "MΩ"
    assert guess_channel_quantity("Untitled/Current") == ("current", "nA")
    assert guess_channel_quantity("Untitled/Voltage") == ("voltage", "V")
    assert guess_channel_quantity("Dev1/Current (pA)") == ("current", "pA")
    assert guess_channel_quantity("Conductance (nS)") == ("conductance", "nS")
    assert guess_channel_quantity("Untitled/Untitled 3")[0] == "other"

    assert np.isclose(unit_conversion_factor("current", "nA", "pA"), 1000.0)
    assert np.isclose(unit_conversion_factor("voltage", "V", "mV"), 1000.0)
    assert unit_conversion_factor("other", "a", "b") == 1.0

    # 未覆盖: 自动标签 "I (nA)"，倍数 1
    r0 = resolve_channel("Untitled/Current", None)
    assert (r0.label, r0.factor) == ("I (nA)", 1.0)

    # 放大器 ×10 电压监视: 数据 V → 显示 mV，额外 ×0.1 → 总倍数 100
    ov = ChannelOverride(quantity="voltage", data_unit="V", display_unit="mV", scale_factor=0.1)
    r1 = resolve_channel("Untitled/Voltage", ov)
    assert np.isclose(r1.factor, 100.0)
    assert r1.label == "V (mV)"

    # 自定义符号与完整标签
    r2 = resolve_channel("Untitled/Untitled 3", ChannelOverride(quantity="current", symbol="ΔI",
                                                               data_unit="nA", display_unit="pA"))
    assert r2.label == "ΔI (pA)" and np.isclose(r2.factor, 1000.0)
    r3 = resolve_channel("Untitled/Current", ChannelOverride(label="Ionic current (pA)", display_unit="pA"))
    assert r3.label == "Ionic current (pA)"


def test_config_roundtrip_new_fields_and_legacy_dict():
    cfg = FigureExportConfig(
        font_pt=8.5,
        linewidth=0.0,
        time_symbol="Time",
        panel_letters=True,
        shade_negative_voltage=True,
        color_scheme="figure4_accent",
        channel_overrides={
            "Untitled/Voltage": ChannelOverride(
                quantity="voltage", data_unit="V", display_unit="mV", scale_factor=0.1, height_ratio=0.3
            )
        },
    )
    restored = FigureExportConfig.from_dict(cfg.to_dict())
    assert restored.font_pt == 8.5 and restored.linewidth == 0.0
    assert restored.time_symbol == "Time"
    assert restored.panel_letters and restored.shade_negative_voltage
    assert restored.color_scheme == "figure4_accent"
    ov = restored.channel_overrides["Untitled/Voltage"]
    assert (ov.quantity, ov.data_unit, ov.display_unit, ov.scale_factor, ov.height_ratio) == (
        "voltage", "V", "mV", 0.1, 0.3
    )

    # 旧版配置 (仅 visible/label/scale_factor, color_scheme=npa_blue, linewidth=1.1)
    legacy = FigureExportConfig.from_dict({
        "style": "axes", "linewidth": 1.1, "color_scheme": "npa_blue",
        "channel_overrides": {"Dev1/Current (nA)": {"visible": True, "label": "", "scale_factor": 1000.0}},
    })
    assert legacy.color_scheme == "npa_blue" and legacy.linewidth == 1.1
    assert legacy.channel_overrides["Dev1/Current (nA)"].quantity == ""


def test_render_figure4_units_levels_and_shading():
    from core.figure_exporter import ChannelViewSlice, FIG4_NEG_BG, render_publication_figure
    import matplotlib.colors as mcolors

    t = np.linspace(10.0, 12.0, 2000)
    v = np.where((t > 10.6) & (t < 11.2), -1.5, 1.5)    # ×10 monitor, V
    i = 0.05 * np.sin(np.linspace(0, 30, t.size))       # nA
    slices = [
        ChannelViewSlice("Untitled/Voltage", t, v, (10.0, 12.0), (-2.0, 2.0), 1.0),
        ChannelViewSlice("Untitled/Current", t, i, (10.0, 12.0), (-0.1, 0.1), 1.0),
    ]
    cfg = FigureExportConfig(
        preset="paper_double",
        panel_letters=True,
        shade_negative_voltage=True,
        channel_overrides={
            "Untitled/Voltage": ChannelOverride(quantity="voltage", data_unit="V", display_unit="mV",
                                                scale_factor=0.1, height_ratio=0.3),
            "Untitled/Current": ChannelOverride(quantity="current", data_unit="nA", display_unit="pA"),
        },
    )
    fig = render_publication_figure(slices, cfg)
    ax_v, ax_i = fig.axes
    assert ax_v.get_ylabel() == "V (mV)"
    assert ax_i.get_ylabel() == "I (pA)"
    assert ax_i.get_xlabel() == "t (s)"
    assert np.allclose(ax_v.get_ylim(), (-217.5, 217.5))   # 电平 ±150 mV 外留 45%（Figure 4e: ±0.22 V）
    assert np.allclose(ax_i.get_ylim(), (-100.0, 100.0))
    assert np.allclose(sorted(ax_v.get_yticks()), [-150.0, 150.0])
    assert np.isclose(ax_v.lines[0].get_ydata().max(), 150.0)
    # 高度比: 电压条带明显矮于电流面板
    assert ax_v.get_position().height < 0.5 * ax_i.get_position().height
    # -V 区间背景与 a/b 面板字母
    neg_patches = [p for p in ax_i.patches if mcolors.to_hex(p.get_facecolor()) == FIG4_NEG_BG.lower()]
    assert len(neg_patches) == 1
    letters = [t.get_text() for ax in fig.axes for t in ax.texts]
    assert letters == ["a", "b"]
    # Figure 4 线宽规范 (7.2 pt 基准: 轴线 0.55 pt)
    assert np.isclose(ax_i.spines["left"].get_linewidth(), 0.55)


def test_render_histogram_offset_axes_and_custom_size():
    from core.figure_exporter import ChannelViewSlice, render_publication_figure

    rng = np.random.default_rng(0)
    t = np.linspace(0.0, 1.0, 20_000)
    steps = np.repeat(rng.integers(0, 3, 40), 500) * 0.3
    raw = steps + rng.normal(0, 0.01, t.size)
    v = np.full_like(t, 1.5)
    slices = [
        ChannelViewSlice("Untitled/Voltage", t[::10], v[::10], (0.0, 1.0), (-2.0, 2.0), 0.3),
        # y 为降采样后的轨迹，raw_y 为原始采样（直方图使用）
        ChannelViewSlice("Untitled/Current", t[::10], raw[::10], (0.0, 1.0), (-0.1, 0.8), 1.0, raw_y=raw),
    ]
    cfg = FigureExportConfig(
        preset="paper_double", histogram=True, zero_line=True, width_mm=120, height_mm=60,
        offset_axes=True, hide_upper_xaxis=True,
        channel_overrides={"Untitled/Current": ChannelOverride(display_unit="pA")},
    )
    fig = render_publication_figure(slices, cfg)
    assert np.allclose(fig.get_size_inches() * 25.4, (120.0, 60.0))
    ax_v, ax_i, ax_h = fig.axes            # 电压行无直方图
    assert ax_h.get_shared_y_axes().joined(ax_h, ax_i)
    assert ax_h.get_xlabel() == "Count"
    assert ax_h.spines["left"].get_visible() is True     # Figure 4b 风格: 保留左轴与计数刻度
    # 直方图的峰值应落在三个台阶电平 (0, 300, 600 pA) 附近
    yh = ax_h.lines[0].get_ydata()
    xh = ax_h.lines[0].get_xdata()
    peak_y = yh[np.nanargmax(xh)]
    assert min(abs(peak_y - lv) for lv in (0.0, 300.0, 600.0)) < 30.0
    # 上方面板隐藏时间轴；坐标轴外移并裁剪到首末刻度
    assert ax_v.spines["bottom"].get_visible() is False
    assert ax_i.spines["left"].get_position() == ("outward", 3.0)
    lo, hi = ax_i.spines["left"].get_bounds()
    ticks = [t for t in ax_i.get_yticks() if ax_i.get_ylim()[0] <= t <= ax_i.get_ylim()[1]]
    assert np.isclose(lo, min(ticks)) and np.isclose(hi, max(ticks))
    assert hi < ax_i.get_ylim()[1]
    # 零电平虚线
    assert any(np.allclose(ln.get_ydata(), 0.0) for ln in ax_i.lines[1:])

    # 默认值: 不外移；电压条带仍隐藏时间轴（Figure 4e）
    assert FigureExportConfig().offset_axes is False
    assert FigureExportConfig().hide_upper_xaxis is False

    # 关闭外移/仅底部时间轴
    cfg2 = FigureExportConfig.from_dict({**cfg.to_dict(), "offset_axes": False, "hide_upper_xaxis": False,
                                         "histogram": False})
    fig2 = render_publication_figure(slices, cfg2)
    assert len(fig2.axes) == 2
    assert fig2.axes[0].spines["bottom"].get_visible() is False   # 电压条带
    assert fig2.axes[0].spines["left"].get_position() != ("outward", 3.0)


def test_extract_visible_slices_includes_raw_window():
    viz = _visualizer()
    fs = 10_000.0
    t = np.arange(200_000) / fs
    y = np.sin(t)
    viz.plot_data({"Time": t, "Current (nA)": y}, title="x.h5", sampling_rate=fs)
    viz.axes[0].set_xlim(2.0, 3.0)
    sl = extract_visible_slices(viz)[0]
    assert sl.raw_y is not None
    assert abs(len(sl.raw_y) - 10_001) <= 2       # 原始采样数，未经 min-max 降采样


def _noisy_v_and_i():
    from core.figure_exporter import ChannelViewSlice

    rng = np.random.default_rng(5)
    t = np.linspace(0.0, 0.58, 30_000)
    v = 0.13 + rng.normal(0, 0.004, t.size)                 # 恒定 +130 mV 指令 + 噪声
    i = 0.022 + rng.normal(0, 0.002, t.size)
    i[10_000:11_000] += 0.075
    return [
        ChannelViewSlice("Dev1/Voltage (V)", t, v, (0.0, 0.58), (0.115, 0.145), 1.0),
        ChannelViewSlice("Dev1/Current (nA)", t, i, (0.0, 0.58), (-0.01, 0.2), 1.0, raw_y=i),
    ]


def test_global_rcparams_do_not_leak_grid_into_export():
    import matplotlib.pyplot as plt
    from core.figure_exporter import render_publication_figure

    with plt.rc_context({"axes.grid": True, "axes.facecolor": "#222222"}):
        fig = render_publication_figure(_noisy_v_and_i(), FigureExportConfig(histogram=True))
    for ax in fig.axes:
        assert not any(gl.get_visible() for gl in ax.get_xgridlines() + ax.get_ygridlines())
        assert ax.get_facecolor()[:3] == (1.0, 1.0, 1.0)


def test_noisy_constant_voltage_strip_levels_limits_and_height():
    from core.figure_exporter import render_publication_figure

    fig = render_publication_figure(_noisy_v_and_i(), FigureExportConfig())
    ax_v, ax_i = fig.axes
    assert np.allclose(ax_v.get_yticks(), [0.13])
    lo, hi = ax_v.get_ylim()
    assert lo < 0.0 and hi > 0.18                       # 含 0、上下留白，噪声不再撑满
    assert ax_v.get_position().height < 0.5 * ax_i.get_position().height   # 默认矮条带


def test_ppt_voltage_strip_ylabel_is_vertical_and_aligned_with_current():
    from core.figure_exporter import render_publication_figure

    slices = _noisy_v_and_i()
    cfg = FigureExportConfig(channel_overrides={
        slices[0].raw_name: ChannelOverride(display_unit="mV"),
        slices[1].raw_name: ChannelOverride(display_unit="pA"),
    })
    fig = render_publication_figure(slices, cfg)
    fig.canvas.draw()
    voltage, current = fig.axes
    assert voltage.get_ylabel() == "V (mV)"
    v_label = voltage.yaxis.label.get_window_extent()
    i_label = current.yaxis.label.get_window_extent()
    assert v_label.height > v_label.width
    assert np.isclose(v_label.x0, i_label.x0)
    assert fig.bbox.ymax >= v_label.ymax > v_label.ymin > i_label.ymax


def test_histogram_bins_and_log_count_axis():
    from core.figure_exporter import render_publication_figure

    cfg = FigureExportConfig(histogram=True, hist_bins=80, hist_scale="log")
    fig = render_publication_figure(_noisy_v_and_i(), cfg)
    ax_h = fig.axes[-1]
    assert ax_h.get_xscale() == "log"
    assert len(ax_h.lines[0].get_ydata()) == 80
    assert ax_h.get_xlim()[0] > 0

    fig2 = render_publication_figure(_noisy_v_and_i(), FigureExportConfig(histogram=True, hist_bins=300))
    assert fig2.axes[-1].get_xscale() == "linear"
    assert len(fig2.axes[-1].lines[0].get_ydata()) == 300

    restored = FigureExportConfig.from_dict(cfg.to_dict())
    assert (restored.hist_bins, restored.hist_scale) == (80, "log")
    assert FigureExportConfig.from_dict({"hist_bins": 5, "hist_scale": "bad"}).hist_bins == 10


def test_legacy_saved_layout_flags_are_migrated():
    old = {"offset_axes": True, "hide_upper_xaxis": True, "histogram": True}   # 无 style_version
    cfg = FigureExportConfig.from_dict(old)
    assert cfg.offset_axes is False and cfg.hide_upper_xaxis is False and cfg.histogram is True
    new = FigureExportConfig(offset_axes=True).to_dict()
    assert FigureExportConfig.from_dict(new).offset_axes is True
