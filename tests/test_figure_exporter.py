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
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.data_visualizer import DataVisualizer  # noqa: E402
from core.figure_exporter import (  # noqa: E402
    ChannelOverride,
    FigureExportConfig,
    clean_channel_label,
    extract_visible_slices,
    scale_time_axis,
)
from core.plot_decimation import MIN_POINTS_FOR_DECIMATION, MinMaxDecimator  # noqa: E402

_APP = None


def _app():
    global _APP
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return _APP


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
    _app()
    viz = DataVisualizer()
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
    assert ax1.get_ylabel() == "Voltage (V)"
    assert ax1.get_xlabel() == "Time (ms)"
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
