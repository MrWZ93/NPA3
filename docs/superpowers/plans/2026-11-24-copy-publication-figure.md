# Copy Publication Figure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable one-click copying of publication/PPT-ready electrophysiology trace figures (and adjusted microscopy images) from NPA3's main window to the system clipboard, with an optional live-preview configuration & vector export dialog.

**Architecture:** Extract visible raw/high-resolution slices from `DataVisualizer` (reusing `MinMaxDecimator.select_visible` for large traces), render onto an independent offscreen Matplotlib `Figure` in `core/figure_exporter.py` with `Classic Open Axes` (default) or `Scale Bar` styling, and expose `Copy Figure` (`Ctrl+Shift+C`) + `Figure Style` (`CopyFigureDialog`) in `gui/main_window.py`.

**Tech Stack:** Python 3.13, Matplotlib 3.10.1, NumPy 2.2.3, Pillow 11.1.0, PyQt6 6.8.1, pytest 8.3.4 (`QT_QPA_PLATFORM=offscreen`, `--import-mode=importlib`).

**Spec:** `docs/superpowers/specs/2026-11-24-copy-publication-figure-design.md`

## Global Constraints

- Never alter `self.visualizer` screen state (`xlim`, `ylim`, line widths, grid, `suptitle`, or `DecimatedLine`) during figure export.
- Never alter underlying `FileDataProcessor.current_data` or `ImageData.array` when applying label/unit overrides or brightness/contrast.
- Always render within `matplotlib.rc_context(...)` or per-figure attributes rather than mutating global `plt.rcParams`.
- Run all tests via `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib`.

---

### Task 1: Visible-Only Selection in `MinMaxDecimator` + Slice Extraction & Label/Time Helpers

**Files:**
- Modify: `core/plot_decimation.py:215-240`
- Create: `core/figure_exporter.py`
- Create: `tests/test_figure_exporter.py`

**Interfaces:**
- Produces:
  - `MinMaxDecimator.select_visible(x0: float, x1: float, width_px: int) -> tuple[np.ndarray, np.ndarray]`
  - `ChannelViewSlice`, `ChannelOverride`, `FigureExportConfig`
  - `clean_channel_label(raw_name: str) -> str`
  - `scale_time_axis(x: np.ndarray, xlim: tuple[float, float], zero_time: bool, unit: str) -> tuple[np.ndarray, tuple[float, float], str]`
  - `extract_visible_slices(visualizer, target_width_px: int = 2400) -> list[ChannelViewSlice]`

- [ ] **Step 1: Write failing tests in `tests/test_figure_exporter.py`**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
出版/PPT 级视图导出核心 (core/figure_exporter.py) 测试。
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import numpy as np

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
        channel_overrides={"Dev1/Current (nA)": ChannelOverride(visible=True, label="I (pA)", scale_factor=1000.0)},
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

    x_us, lim_us, lbl_us = scale_time_axis(np.array([0.5, 0.5005]), (0.5, 0.5005), True, "auto")
    assert lbl_us == "Time (µs)"
    assert np.allclose(lim_us, [0.0, 500.0])

    x_s, lim_s, lbl_s = scale_time_axis(np.array([2.0, 4.5]), (2.0, 4.5), False, "auto")
    assert lbl_s == "Time (s)"
    assert np.allclose(lim_s, [2.0, 4.5])


def test_extract_visible_slices_from_visualizer_dict_and_zoom():
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])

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
    app.processEvents()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/test_figure_exporter.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'core.figure_exporter'`)

- [ ] **Step 3: Implement `MinMaxDecimator.select_visible` and slice/label/time core in `core/figure_exporter.py`**

Implement `select_visible` in `core/plot_decimation.py` and the config + extraction helpers in `core/figure_exporter.py`.

- [ ] **Step 4: Run tests and verify PASS**

Run: `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/test_figure_exporter.py -v`
Expected: PASS (4 passed)

---

### Task 2: Offscreen Rendering (`Classic Open Axes` & `Scale Bar`) and File/PNG Export

**Files:**
- Modify: `core/figure_exporter.py`
- Modify: `tests/test_figure_exporter.py`

**Interfaces:**
- Produces:
  - `render_publication_figure(slices: list[ChannelViewSlice], config: FigureExportConfig, target_size_in: tuple[float, float] | None = None) -> matplotlib.figure.Figure`
  - `render_figure_to_png_bytes(fig: matplotlib.figure.Figure, dpi: int) -> bytes`
  - `save_figure_to_file(fig: matplotlib.figure.Figure, path: str, dpi: int) -> None`

- [ ] **Step 1: Add failing rendering & export tests to `tests/test_figure_exporter.py`**

Test:
1. `Classic Open Axes`: white background, top/right spines hidden, left/bottom visible, no grid by default, no suptitle by default, scaled units and multiplier override (`×1000` does not mutate input `ChannelViewSlice.y`).
2. `Scale Bar`: all 4 spines hidden, ticks hidden, L-bracket scale bars drawn (`len(ax.lines) > 1`, text labels contain time unit & amplitude label).
3. `render_figure_to_png_bytes`: valid PNG header, Pillow opens it with `dpi` close to `300` / `600`.
4. `save_figure_to_file`: writes non-empty `.svg` (`<svg`) and `.pdf` (`%PDF-`) files.

- [ ] **Step 2: Run test to verify it fails**

- [ ] **Step 3: Implement `render_publication_figure`, `_nice_scale_length`, `_draw_scale_bars`, `render_figure_to_png_bytes`, and `save_figure_to_file` in `core/figure_exporter.py`**

- [ ] **Step 4: Run test to verify PASS**

---

### Task 3: Clipboard Helpers, `ImageViewerWidget.render_adjusted_array`, and `CopyFigureDialog`

**Files:**
- Modify: `gui/components/image_viewer.py` (add `render_adjusted_array()`)
- Create: `gui/components/copy_figure_dialog.py`
- Create: `tests/test_copy_figure_ui.py`

**Interfaces:**
- Produces:
  - `ImageViewerWidget.render_adjusted_array() -> np.ndarray | None`
  - `copy_png_bytes_to_clipboard(png_bytes: bytes) -> tuple[int, int]`
  - `copy_array_to_clipboard(arr_u8: np.ndarray) -> tuple[int, int]`
  - `CopyFigureDialog(slices, config, parent=None)` with `get_config()`, `copied_to_clipboard` / `config_saved` state

- [ ] **Step 1: Write failing `CopyFigureDialog` & clipboard tests in `tests/test_copy_figure_ui.py`**

- [ ] **Step 2: Run test to verify it fails**

- [ ] **Step 3: Add `render_adjusted_array` to `gui/components/image_viewer.py` and implement `gui/components/copy_figure_dialog.py`**

- [ ] **Step 4: Run test to verify PASS**

---

### Task 4: Main Window Toolbar, Shortcut, Mode Integration, and Full Regression

**Files:**
- Modify: `gui/main_window.py`
- Modify: `tests/test_copy_figure_ui.py`
- Modify: `Claude.md`

**Interfaces:**
- Produces:
  - `FileExplorerApp.copy_figure_btn: QPushButton`
  - `FileExplorerApp.figure_style_btn: QPushButton`
  - `FileExplorerApp.copy_figure_shortcut: QShortcut`
  - `FileExplorerApp.copy_current_view() -> bool`
  - `FileExplorerApp.open_copy_figure_dialog() -> None`

- [ ] **Step 1: Add failing `FileExplorerApp` integration tests to `tests/test_copy_figure_ui.py`**

Test:
1. Empty state safe handling (warns/informs without clipboard corruption).
2. Time-series zoomed view -> `copy_current_view()` writes valid high-DPI `QImage` + `image/png` to `QApplication.clipboard()` without altering `visualizer` `xlim`/`ylim`/grid/title.
3. `Figure Style` enabled in `"timeseries"`, disabled in `"image"`, re-enabled on switch back.
4. Image mode after `Auto` / `Brightness` adjustment -> `copy_current_view()` writes adjusted `uint8` image matching `ImageData` dimensions to clipboard.

- [ ] **Step 2: Run test to verify it fails**

- [ ] **Step 3: Update `gui/main_window.py` and `Claude.md`**

- [ ] **Step 4: Run full suite `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/ -v`**

- [ ] **Step 5: Commit clean work on `event_detection`**
