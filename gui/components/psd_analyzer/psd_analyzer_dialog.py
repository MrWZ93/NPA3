#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PSD Analyzer (v3.6 单窗口版)

布局：左 设置 / 读数 / 对比列表 | 右 上方时域预览（拖动选择分析的时间段）+ 下方 PSD 图
流程：打开后自动计算；改通道、采样率、分辨率等任一设置后自动重新计算。
      在 PSD 图上拖动选择频带，显示该频带内的 RMS 噪声。
PSD 为单边功率谱密度，单位 (数据单位)²/Hz，始终是绝对值（除非勾选 Normalize to peak）。
"""

from gui.export_tools import choose_export_file
import os
from core import result_events
import numpy as np

from gui.styles import ANALYSIS_CSS
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QComboBox,
    QPushButton, QWidget, QSplitter, QCheckBox, QFrame,
    QListWidget, QListWidgetItem, QMenu
)
from PyQt6.QtCore import Qt, QSize, QTimer
from PyQt6.QtGui import QColor

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar
from matplotlib.figure import Figure
from gui.plot_interaction import bind_navigation
from gui.analysis_window import AnalysisSourceTitle

from core.units import UNIT_SCALES, normalize_unit
from core.plot_decimation import plot_line
from utils.config_manager import ConfigManager
from gui.styles import UI, MAIN_PLOT_GRID_COLOR, COMPARE_PALETTE, trace_color, dialog_style, GESTURE_HINT_STYLE

from core.analysis.psd import (WINDOWS, band_rms, default_nperseg, segment_count)
from .psd_worker import (PSDWorker, export_psd_to_csv, export_psd_to_json,
                         export_psd_to_npy)

NPERSEG_CHOICES = [2 ** k for k in range(10, 23)]     # 1024 … 4194304 点
# 当前曲线颜色跟随所选通道（电流蓝 / 电压橙，与主界面一致），见 _curve_color()；
# 保留的对比曲线用不含蓝、橙的颜色，避免被误认为电流或电压。
KEPT_COLORS = list(COMPARE_PALETTE)
SPAN_COLOR = "#f2b84b"
_SETTINGS_KEY = "psd_settings"


_PSD_UNITS = {unit: (quantity, scale)
              for quantity, scales in UNIT_SCALES.items()
              for unit, scale in scales.items()}


def _psd_factor(source, target, *, custom=False):
    """Scale power density, or return None when absolute levels cannot be compared."""
    if source == target:  # Includes the legacy case of two unlabelled signals.
        return 1.0
    if custom:  # A suffix outside the physical unit list is an exact-match label.
        return None
    src = _PSD_UNITS.get(normalize_unit(source))
    dst = _PSD_UNITS.get(normalize_unit(target))
    if src is None or dst is None or src[0] != dst[0]:
        return None
    return (src[1] / dst[1]) ** 2


def _style_axes(ax):
    ax.grid(True, which="major", linestyle="-", linewidth=0.6, color=MAIN_PLOT_GRID_COLOR)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(UI["border_strong"])
    ax.tick_params(labelsize=9, colors=UI["muted"], length=3)


def _format_hz(value):
    if value >= 1000:
        return f"{value / 1000:.4g} kHz"
    return f"{value:.4g} Hz"


class _SpectrumCanvas(FigureCanvas):
    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Agg truncates fractional pixels. 937 / 100 * 100 is 936.999…,
        # leaving the last Qt column unpainted. Correct only roundoff.
        inches = self.figure.get_size_inches()
        pixels = inches * self.figure.dpi
        short = (pixels < np.rint(pixels)) & (np.rint(pixels) - pixels < 1e-8)
        if short.any():
            inches[short] = np.nextafter(inches[short], np.inf)
            self.figure.set_size_inches(inches, forward=False)


class PSDAnalyzerDialog(AnalysisSourceTitle, QDialog):
    """PSD Analyzer — 单窗口，自动计算。"""

    analysis_title = 'PSD Analyzer'

    def __init__(self, parent=None, title=None):
        super().__init__(parent)
        self.set_source_name('No file loaded')
        if title:
            self._source_title = title
            self.setWindowTitle(title)
        self._closing = False
        self.resize(1280, 800)
        self.setStyleSheet(dialog_style())

        self._data = {}                 # {通道名: 一维数组}，始终是完整的原始数据
        self._source_name = "Current data"
        self._folder = os.path.expanduser("~")
        self._time_range = None         # (t0, t1) 秒；None 表示整段
        self._result = None             # 最近一次计算结果
        self._band = None               # (f_low, f_high)
        self._kept = []                 # 用于对比的曲线
        self._worker = None
        self._rerun = False
        self._loading = True
        self._user_nperseg = None       # 用户明确选过的分段长度；None 表示按数据自动选
        self._config = ConfigManager()

        self._compute_timer = QTimer(self)
        self._compute_timer.setSingleShot(True)
        self._compute_timer.setInterval(120)
        self._compute_timer.timeout.connect(self._start_compute)

        self._build_ui()
        self._load_settings()
        self._loading = False

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setHandleWidth(9)
        splitter.addWidget(self._build_side_panel())
        splitter.addWidget(self._build_plots())
        splitter.setSizes([300, 960])
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter)

    @staticmethod
    def _section(text):
        lbl = QLabel(text)
        lbl.setProperty("role", "section")
        lbl.setContentsMargins(2, 4, 0, 0)
        return lbl

    @staticmethod
    def _card():
        card = QFrame()
        card.setObjectName("plotCard")
        return card

    def _build_side_panel(self):
        side = QWidget()
        side.setMinimumWidth(270)
        side.setMaximumWidth(360)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # ---- 数据 ----
        lay.addWidget(self._section("DATA"))
        card = self._card()
        form = QFormLayout(card)
        form.setContentsMargins(12, 10, 12, 10)
        form.setSpacing(6)
        self._source_lbl = QLabel("Load data in the main window, then reopen PSD.")
        self._source_lbl.setProperty("role", "hint")
        self._source_lbl.setWordWrap(True)
        form.addRow(self._source_lbl)
        self._channel_combo = QComboBox()
        form.addRow("Channel", self._channel_combo)
        self.channel_hint = QLabel()
        self.channel_hint.setProperty("role", "hint")
        form.addRow(self.channel_hint)
        self.rate_label = QLabel()
        form.addRow(self.rate_label)
        lay.addWidget(card)

        # ---- 谱估计设置 ----
        lay.addWidget(self._section("SPECTRUM"))
        card = self._card()
        form = QFormLayout(card)
        form.setContentsMargins(12, 10, 12, 10)
        form.setSpacing(6)
        self._res_combo = QComboBox()
        self._res_combo.setToolTip("Frequency resolution = sampling rate ÷ segment length.\n"
                                   "Finer resolution means fewer segments to average, so a noisier curve.")
        form.addRow("Resolution", self._res_combo)
        self._window_combo = QComboBox()
        self._window_combo.addItems(list(WINDOWS.keys()))
        form.addRow("Window", self._window_combo)
        self._overlap_combo = QComboBox()
        for text, value in (("None", 0.0), ("50%", 0.5), ("75%", 0.75)):
            self._overlap_combo.addItem(text, value)
        self._overlap_combo.setCurrentIndex(1)
        form.addRow("Overlap", self._overlap_combo)
        self._detrend_combo = QComboBox()
        for text, value in (("Remove mean", "constant"), ("Remove linear trend", "linear"), ("None", False)):
            self._detrend_combo.addItem(text, value)
        form.addRow("Detrend", self._detrend_combo)
        lay.addWidget(card)

        # ---- 显示 ----
        lay.addWidget(self._section("DISPLAY"))
        card = self._card()
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(6)
        row = QHBoxLayout()
        row.addWidget(QLabel("Y axis"))
        self._y_combo = QComboBox()
        self._y_combo.addItem("Log scale", "log")
        self._y_combo.addItem("dB  (10·log10)", "db")
        self._y_combo.addItem("Linear", "linear")
        row.addWidget(self._y_combo, 1)
        v.addLayout(row)
        self._logx_check = QCheckBox("Log frequency axis")
        self._logx_check.setChecked(True)
        v.addWidget(self._logx_check)
        self._normalize_check = QCheckBox("Normalize to peak")
        self._normalize_check.setToolTip("Divide each curve by its own maximum.\n"
                                         "Absolute levels are lost, so curves can no longer be compared in magnitude.")
        v.addWidget(self._normalize_check)
        lay.addWidget(card)

        # ---- 读数 ----
        lay.addWidget(self._section("READOUT"))
        card = self._card()
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(4)
        self._info_lbl = QLabel("—")
        self._info_lbl.setWordWrap(True)
        self._info_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self._info_lbl)
        self._band_lbl = QLabel("Drag on the spectrum to measure the RMS in a frequency band.")
        self._band_lbl.setProperty("role", "hint")
        self._band_lbl.setWordWrap(True)
        self._band_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self._band_lbl)
        lay.addWidget(card)

        # ---- 对比 ----
        lay.addWidget(self._section("COMPARISON"))
        card = self._card()
        comparison = QVBoxLayout(card)
        comparison.setContentsMargins(10, 8, 10, 10)
        self._empty_comparison = QLabel("Keep a curve to compare it with the next spectrum.")
        self._empty_comparison.setProperty("role", "hint")
        self._empty_comparison.setWordWrap(True)
        self._empty_comparison.setAlignment(Qt.AlignmentFlag.AlignCenter)
        comparison.addWidget(self._empty_comparison, 1)
        self._kept_list = QListWidget()
        self._kept_list.setToolTip("Compatible spectra use the current axis units.\n"
                                   "Untick a curve to hide it. Right-click to export.")
        self._kept_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._kept_list.customContextMenuRequested.connect(self._kept_menu)
        self._kept_list.itemChanged.connect(lambda _: self._redraw_psd())
        comparison.addWidget(self._kept_list, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        self._keep_btn = QPushButton("Keep Curve")
        self._keep_btn.setProperty("variant", "primary")
        self._keep_btn.setToolTip("Keep the current spectrum for comparison")
        self._keep_btn.clicked.connect(self._keep_current)
        self._remove_btn = QPushButton("Remove")
        self._remove_btn.clicked.connect(self._remove_selected)
        self._export_btn = QPushButton("Export…")
        self._export_btn.setToolTip("Export the current spectrum (CSV, JSON or NPY)")
        self._export_btn.clicked.connect(self.export_psd)
        for btn in (self._keep_btn, self._remove_btn, self._export_btn):
            btn.setAutoDefault(False)
            row.addWidget(btn)
        self._keep_btn.setEnabled(False)
        self._export_btn.setEnabled(False)
        comparison.addLayout(row)
        lay.addWidget(card, 1)
        self._sync_comparison()

        # 信号
        self._channel_combo.currentIndexChanged.connect(lambda _: self._on_channel_changed())
        self._res_combo.activated.connect(lambda _: self._on_resolution_chosen())
        for combo in (self._window_combo, self._overlap_combo, self._detrend_combo):
            combo.currentIndexChanged.connect(lambda _: self._on_compute_setting_changed())
        self._y_combo.currentIndexChanged.connect(lambda _: self._on_display_changed())
        self._logx_check.toggled.connect(lambda _: self._on_display_changed())
        self._normalize_check.toggled.connect(lambda _: self._on_display_changed())
        return side

    def _build_plots(self):
        right = QWidget()
        lay = QVBoxLayout(right)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # 时域预览
        trace_card = self._card()
        tl = QVBoxLayout(trace_card)
        tl.setContentsMargins(6, 4, 6, 6)
        tl.setSpacing(2)
        head = QHBoxLayout()
        self._range_lbl = QLabel("Analyzing: —")
        self._range_lbl.setProperty("role", "hint")
        head.addWidget(self._range_lbl, 1)
        self._whole_btn = QPushButton("Whole Trace")
        self._whole_btn.setProperty("variant", "tool")
        self._whole_btn.setAutoDefault(False)
        self._whole_btn.setEnabled(False)
        self._whole_btn.clicked.connect(self._use_whole_trace)
        head.addWidget(self._whole_btn)
        tl.addLayout(head)
        self._trace_fig = Figure(figsize=(8, 1.8), dpi=100)
        self._trace_fig.patch.set_facecolor(UI["surface"])
        self._trace_ax = self._trace_fig.add_subplot(111)
        self._trace_canvas = _SpectrumCanvas(self._trace_fig)
        self._trace_canvas.setMinimumHeight(130)
        self._trace_canvas.setMaximumHeight(190)
        tl.addWidget(self._trace_canvas)
        hint = QLabel("Shift+drag: select time | Right-drag: zoom | Double-click: reset")
        hint.setObjectName("trace_gesture_hint")
        hint.setStyleSheet(GESTURE_HINT_STYLE)
        hint.setWordWrap(True)
        tl.addWidget(hint)
        lay.addWidget(trace_card)

        # PSD
        psd_card = self._card()
        pl = QVBoxLayout(psd_card)
        pl.setContentsMargins(6, 4, 6, 6)
        pl.setSpacing(0)
        self._psd_fig = Figure(figsize=(8, 5), dpi=100)
        self._psd_fig.patch.set_facecolor(UI["surface"])
        self._psd_ax = self._psd_fig.add_subplot(111)
        self._psd_canvas = _SpectrumCanvas(self._psd_fig)
        self._toolbar = NavigationToolbar(self._psd_canvas, self)
        self._toolbar.setIconSize(QSize(16, 16))
        self._toolbar.setStyleSheet(ANALYSIS_CSS["toolbar"])
        head = QHBoxLayout()
        head.addWidget(self._toolbar, 1)
        self._status_lbl = QLabel("")
        self._status_lbl.setProperty("role", "hint")
        head.addWidget(self._status_lbl)
        pl.addLayout(head)
        self._unit_hint = QLabel()
        self._unit_hint.setProperty("role", "hint")
        self._unit_hint.setWordWrap(True)
        self._unit_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._unit_hint.hide()
        pl.addWidget(self._unit_hint)
        pl.addWidget(self._psd_canvas, 1)
        hint = QLabel("Shift+drag: select band | Right-drag: zoom | Double-click: reset")
        hint.setObjectName("psd_gesture_hint")
        hint.setStyleSheet(GESTURE_HINT_STYLE)
        hint.setWordWrap(True)
        pl.addWidget(hint)
        lay.addWidget(psd_card, 1)

        self._trace_span = None
        self._psd_span = None
        self._draw_empty()
        return right

    def _draw_empty(self):
        for ax, text in ((self._trace_ax, ""), (self._psd_ax, "Load data in the main window, then reopen PSD.")):
            ax.clear()
            _style_axes(ax)
            if text:
                ax.text(0.5, 0.5, text, ha="center", va="center",
                        transform=ax.transAxes, color=UI["muted"])
        self._trace_span = bind_navigation(self._trace_canvas, self._trace_ax, self._on_time_span, previous=self._trace_span, color=SPAN_COLOR)
        self._psd_span = bind_navigation(self._psd_canvas, self._psd_ax, self._on_band_selected, previous=self._psd_span, color=SPAN_COLOR)
        self._trace_canvas.draw_idle()
        self._psd_canvas.draw_idle()

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------
    def set_data(self, context):
        channels = {str(k): v for k, v in context.data.items()
                    if isinstance(v, np.ndarray) and v.ndim == 1 and v.dtype.kind in "iuf"}
        if not channels:
            return False

        if self._data:
            if self._worker is not None:
                self._worker.cancel()
            # Kept spectra belong to the window. Only the live result expires.
            self._result = None
            self._info_lbl.setText("—")
            self._band_lbl.clear()
            self._sync_comparison()
            self._keep_btn.setEnabled(False)
            self._export_btn.setEnabled(False)
            self._status_lbl.clear()
            self._redraw_psd()
        self.context = context
        source_name = context.source_name
        self._data = channels
        self._source_name = source_name
        self._time_range = None
        self._band = None

        self._loading = True
        self.rate_label.setText(context.rate_text)
        self._channel_combo.clear()
        self._channel_combo.addItems(list(channels.keys()))
        # 默认选电流通道（如果能从名字判断）
        self.describe_channels(self._channel_combo)
        choices = context.defaults(channels)
        selected = next((c for c in choices if "curr" in (context.channels[c].display_name or c).lower()), choices[0])
        self._channel_combo.setCurrentIndex(self._channel_combo.findData(selected))
        self._loading = False

        self._source_lbl.setText(source_name)
        self.set_source_name(source_name)
        self._on_channel_changed()
        return True

    def _channel(self):
        return self._data.get(self._channel_combo.currentData())

    def _curve_color(self):
        return trace_color(self._channel_combo.currentText())

    def _unit(self):
        info = self.context.channels[self._channel_combo.currentData()]
        return info.unit or info.custom_label

    def _analysis_slice(self):
        """当前要分析的数据（整段或所选时间段），返回 (数据, 起始下标, 结束下标)"""
        data = self._channel()
        if data is None:
            return None, 0, 0
        n = len(data)
        if self._time_range is None:
            return data, 0, n
        fs = self.context.sampling_rate
        i0 = max(0, int(np.floor(self._time_range[0] * fs)))
        i1 = min(n, int(np.ceil(self._time_range[1] * fs)))
        if i1 - i0 < NPERSEG_CHOICES[0]:
            return data, 0, n
        return data[i0:i1], i0, i1

    # ------------------------------------------------------------------
    # Settings changes
    # ------------------------------------------------------------------
    def _on_channel_changed(self):
        if self._loading:
            return
        self._band = None
        self._plot_trace()
        self._refresh_resolution_choices()
        self._schedule_compute()

    def _on_resolution_chosen(self):
        self._user_nperseg = self._res_combo.currentData()
        self._save_settings()
        self._schedule_compute()

    def _on_compute_setting_changed(self):
        if self._loading:
            return
        self._save_settings()
        self._refresh_resolution_choices()
        self._schedule_compute()

    def _on_display_changed(self):
        if self._loading:
            return
        self._save_settings()
        self._redraw_psd()

    def _refresh_resolution_choices(self):
        """按当前数据长度和采样率重建分辨率选项，并保持/选出合适的分段长度"""
        data, _, _ = self._analysis_slice()
        self._res_combo.blockSignals(True)
        self._res_combo.clear()
        if data is not None:
            n = len(data)
            fs = self.context.sampling_rate
            overlap = self._overlap_combo.currentData()
            usable = [c for c in NPERSEG_CHOICES if c <= n]
            for c in usable:
                segs = segment_count(n, c, overlap)
                self._res_combo.addItem(f"{_format_hz(fs / c)}  ·  {segs} avg", c)
            wanted = self._user_nperseg if self._user_nperseg in usable else default_nperseg(n, usable)
            index = self._res_combo.findData(wanted)
            if index >= 0:
                self._res_combo.setCurrentIndex(index)
        self._res_combo.blockSignals(False)

    # ------------------------------------------------------------------
    # Time trace
    # ------------------------------------------------------------------
    def _plot_trace(self):
        data = self._channel()
        ax = self._trace_ax
        ax.clear()
        _style_axes(ax)
        if data is None:
            self._trace_span = bind_navigation(
                self._trace_canvas, ax, self._on_time_span, previous=self._trace_span, color=SPAN_COLOR)
            self._trace_canvas.draw_idle()
            return
        fs = self.context.sampling_rate
        plot_line(ax, data, sampling_rate=fs, linewidth=0.7, color=self._curve_color())
        ax.set_xlim(0, len(data) / fs)
        ax.margins(y=0.05)
        ax.set_xlabel("Time (s)", fontsize=9, color=UI["muted"])
        unit = self._unit()
        ax.set_ylabel(unit or "Amplitude", fontsize=9, color=UI["muted"])
        self._trace_fig.subplots_adjust(left=0.08, right=0.96, top=0.95, bottom=0.30)
        self._range_patch = None
        self._show_time_range()

        if self._trace_span is not None:
            self._trace_span.disconnect_events()
        self._trace_span = bind_navigation(self._trace_canvas, ax, self._on_time_span, color=SPAN_COLOR)
        self._trace_canvas.draw_idle()

    def _show_time_range(self):
        data = self._channel()
        if data is None:
            return
        patch = getattr(self, "_range_patch", None)
        if patch is not None:
            try:
                patch.remove()
            except Exception:
                pass
            self._range_patch = None
        fs = self.context.sampling_rate
        if self._time_range is None:
            self._range_lbl.setText(f"Analyzing: whole trace  ({len(data) / fs:.4g} s, {len(data):,} points)")
        else:
            t0, t1 = self._time_range
            self._range_patch = self._trace_ax.axvspan(t0, t1, color=SPAN_COLOR, alpha=0.20, zorder=0)
            self._range_lbl.setText(f"Analyzing: {t0:.4g} – {t1:.4g} s  ({t1 - t0:.4g} s)")
        self._whole_btn.setEnabled(self._time_range is not None)
        self._trace_canvas.draw_idle()

    def _on_time_span(self, t0, t1):
        data = self._channel()
        if data is None:
            return
        fs = self.context.sampling_rate
        t0, t1 = max(0.0, min(t0, t1)), min(len(data) / fs, max(t0, t1))
        if (t1 - t0) * fs < NPERSEG_CHOICES[0]:
            self._status_lbl.setText(f"Selection too short (needs at least {NPERSEG_CHOICES[0]} points)")
            return
        self._time_range = (t0, t1)
        self._show_time_range()
        self._refresh_resolution_choices()
        self._schedule_compute()

    def _use_whole_trace(self):
        self._time_range = None
        self._show_time_range()
        self._refresh_resolution_choices()
        self._schedule_compute()

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------
    def _schedule_compute(self):
        if not self._loading and not self._closing:
            self._compute_timer.start()

    def _start_compute(self):
        if self._closing:
            return
        if self._worker is not None and self._worker.isRunning():
            # 上一次还没算完：让它停下，结束后再按最新设置算一次
            self._worker.cancel()
            self._rerun = True
            return
        data, i0, i1 = self._analysis_slice()
        nperseg = self._res_combo.currentData()
        if data is None or nperseg is None:
            self._result = None
            self._keep_btn.setEnabled(False)
            self._export_btn.setEnabled(False)
            if data is not None:
                self._info_lbl.setText(
                    f"<span style='color:#b3372f'>Too few points for a spectrum: {len(data)} "
                    f"(needs at least {NPERSEG_CHOICES[0]}).</span>")
            self._redraw_psd(keep_message=data is not None)
            return
        fs = self.context.sampling_rate
        job = {
            "channel": self._channel_combo.currentText(),
            "event_source": result_events.snapshot(self.context),
            "event_channels": result_events.channels(self.context, self._channel_combo.currentData()),
            "unit": self._unit(),
            "custom": bool(self.context.channels[self._channel_combo.currentData()].custom_label),
            "fs": fs,
            "nperseg": int(nperseg),
            "window": self._window_combo.currentText(),
            "overlap": self._overlap_combo.currentData(),
            "detrend": self._detrend_combo.currentText(),
            "time_range": (i0 / fs, i1 / fs),
            "whole": self._time_range is None,
            "source": self._source_name,
        }
        self._status_lbl.setText("Computing…")
        self._worker = PSDWorker(data, fs, int(nperseg), WINDOWS[job["window"]],
                                 job["overlap"], self._detrend_combo.currentData(), job=job)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_ok.connect(self._on_computed)
        self._worker.error.connect(self._on_error)
        self._worker.finished.connect(self._on_worker_done)
        self._worker.start()

    def _on_worker_done(self):
        if self._closing:
            self.close()
            return
        if self._rerun:
            self._rerun = False
            self._schedule_compute()

    def _current_job(self):
        return self._worker is not None and self.sender() is self._worker and not self._worker._cancel

    def _on_progress(self, progress):
        if self._current_job():
            self._status_lbl.setText(f"Computing… {progress}%")

    def _on_computed(self, result):
        # A queued completion can arrive after a refresh cancelled the old job.
        if not self._current_job():
            return
        frequencies, psd, n_segments, job = result
        self._result = {"f": frequencies, "psd": psd, "n_segments": n_segments, **job}
        self._status_lbl.setText("")
        self._keep_btn.setEnabled(True)
        self._export_btn.setEnabled(True)
        self._redraw_psd()

    def _on_error(self, message):
        if not self._current_job():
            return
        self._result = None
        self._status_lbl.setText("")
        self._info_lbl.setText(f"<span style='color:#b3372f'>Could not compute: {message}</span>")
        self._keep_btn.setEnabled(False)
        self._export_btn.setEnabled(False)
        self._redraw_psd(keep_message=True)

    # ------------------------------------------------------------------
    # PSD plot
    # ------------------------------------------------------------------
    def _display_values(self, psd):
        """按当前显示设置换算要画的 Y 值"""
        values = np.maximum(psd, np.finfo(float).tiny)
        if self._normalize_check.isChecked():
            values = values / values.max()
        if self._y_combo.currentData() == "db":
            values = 10.0 * np.log10(values)
        return values

    def _y_label(self, unit):
        density = f"{unit}²/Hz" if unit else "unit²/Hz"
        normalized = self._normalize_check.isChecked()
        if self._y_combo.currentData() == "db":
            return "PSD (dB re peak)" if normalized else f"PSD (dB re 1 {density})"
        return "PSD (normalized to peak)" if normalized else f"PSD ({density})"

    def _comparison_curves(self):
        """Use the first checked spectrum as the reference while a new job is pending."""
        reference = self._result
        entries = []
        for row in range(self._kept_list.count()):
            item = self._kept_list.item(row)
            curve = item.data(Qt.ItemDataRole.UserRole)
            checked = item.checkState() == Qt.CheckState.Checked
            if reference is None and checked:  # An empty unit is itself a valid reference.
                reference = curve
            entries.append((item, curve, checked))
        unit = reference["unit"] if reference is not None else None
        normalized = self._normalize_check.isChecked()
        curves = []
        hidden = False
        # Changing the foreground or tooltip also emits itemChanged.
        blocked = self._kept_list.blockSignals(True)
        try:
            for item, curve, show in entries:
                source = curve["unit"]
                factor = 1.0
                if not normalized and reference is not None:
                    factor = _psd_factor(source, unit, custom=curve.get("custom") or reference.get("custom"))
                tooltip = curve["name"]
                if factor is None:
                    hidden = hidden or show
                    tooltip += (f"\nCannot compare {source or 'unspecified units'} with "
                                f"{unit or 'unspecified units'}. Use Normalize to peak to compare shapes.")
                elif show:
                    curves.append((curve, factor))
                if not normalized and not source and unit == "":
                    tooltip += "\nunspecified units"
                item.setForeground(QColor(UI["muted"] if factor is None else curve["color"]))
                item.setToolTip(tooltip)
        finally:
            self._kept_list.blockSignals(blocked)
        hints = []
        if hidden:
            hints.append("Some spectra are hidden due to incompatible units. Use Normalize to peak to compare shapes.")
        if not normalized and unit == "" and len(curves) + int(self._result is not None) >= 2:
            hints.append("Units unspecified on both spectra; absolute levels may not be comparable.")
        self._unit_hint.setText(" ".join(hints))
        self._unit_hint.setVisible(bool(hints))
        return unit, curves

    def _redraw_psd(self, keep_message=False):
        ax = self._psd_ax
        ax.clear()
        _style_axes(ax)
        result = self._result
        unit, kept = self._comparison_curves()

        if result is None and not kept:
            ax.text(0.5, 0.5, "No spectrum", ha="center", va="center",
                    transform=ax.transAxes, color=UI["muted"])
            if not keep_message:
                self._info_lbl.setText("—")
            self._psd_span = bind_navigation(
                self._psd_canvas, ax, self._on_band_selected, previous=self._psd_span, color=SPAN_COLOR)
            self._psd_canvas.draw_idle()
            return

        log_x = self._logx_check.isChecked()

        for curve, factor in kept:
            # Convert before dB. Keep native power untouched for future axes and exports.
            power = curve["psd"] if factor == 1.0 else curve["psd"] * factor
            ax.plot(curve["f"][1:], self._display_values(power)[1:],
                    color=curve["color"], linewidth=0.9, alpha=0.9, label=curve["name"])
        if result is not None:
            ax.plot(result["f"][1:], self._display_values(result["psd"])[1:],
                    color=self._curve_color(), linewidth=1.0, label="Current", zorder=5)

        # 坐标轴类型在画完曲线之后设置（此时轴上已有正值数据）
        ax.set_xscale("log" if log_x else "linear")
        ax.set_yscale("log" if self._y_combo.currentData() == "log" else "linear")
        if log_x:
            ax.grid(True, which="minor", axis="x", linestyle="-", linewidth=0.4,
                    color=MAIN_PLOT_GRID_COLOR, alpha=0.7)

        if self._band is not None and result is not None:
            ax.axvspan(self._band[0], self._band[1], color=SPAN_COLOR, alpha=0.18, zorder=0)

        ax.set_xlabel("Frequency (Hz)", fontsize=10, color=UI["muted"])
        ax.set_ylabel(self._y_label(unit), fontsize=10, color=UI["muted"])
        if kept:
            ax.legend(fontsize=8, loc="best", frameon=False)
        self._psd_fig.subplots_adjust(left=0.09, right=0.985, top=0.97, bottom=0.11)

        if self._psd_span is not None:
            self._psd_span.disconnect_events()
        self._psd_span = bind_navigation(self._psd_canvas, ax, self._on_band_selected, color=SPAN_COLOR)

        if result is not None:
            self._update_readout()
        self._psd_canvas.draw_idle()

    def _on_band_selected(self, f0, f1):
        if self._result is None:
            return
        f = self._result["f"]
        f0, f1 = max(min(f0, f1), f[1]), min(max(f0, f1), f[-1])
        if f1 <= f0:
            self._band = None
        else:
            self._band = (f0, f1)
        self._redraw_psd()

    def _update_readout(self):
        r = self._result
        unit = r["unit"] or "units"
        f, psd = r["f"], r["psd"]
        df = f[1] - f[0]
        total = band_rms(f, psd, f[1], None)
        peak = int(np.argmax(psd[1:])) + 1
        t0, t1 = r["time_range"]
        self._info_lbl.setText(
            f"<b>{r['channel']}</b><br>"
            f"Resolution {_format_hz(df)} · {r['n_segments']} segments averaged<br>"
            f"Range {_format_hz(df)} – {_format_hz(f[-1])}<br>"
            f"Total RMS (without DC): <b>{total:.4g} {unit}</b><br>"
            f"Largest peak at {_format_hz(f[peak])}")
        if self._band is not None:
            b0, b1 = self._band
            rms = band_rms(f, psd, b0, b1)
            self._band_lbl.setText(
                f"Band {_format_hz(b0)} – {_format_hz(b1)}:  RMS = <b>{rms:.4g} {unit}</b>")
        else:
            self._band_lbl.setText("Drag on the spectrum to measure the RMS in a frequency band.")

    # ------------------------------------------------------------------
    # Comparison / export
    # ------------------------------------------------------------------
    def _sync_comparison(self):
        present = bool(self._kept)
        self._empty_comparison.setVisible(not present)
        self._kept_list.setVisible(present)
        self._remove_btn.setEnabled(present)

    def _keep_current(self):
        r = self._result
        if r is None:
            return
        t0, t1 = r["time_range"]
        name = f"{r['source']} · {r['channel']}"
        if not r["whole"]:
            name += f" · {t0:.3g}–{t1:.3g} s"
        names = {self._kept_list.item(i).text() for i in range(self._kept_list.count())}
        base, n = name, 2
        while name in names:
            name = f"{base} ({n})"
            n += 1
        color = KEPT_COLORS[len(self._kept) % len(KEPT_COLORS)]
        curve = {**r, "name": name, "color": color}
        self._kept.append(curve)
        item = QListWidgetItem(name)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setData(Qt.ItemDataRole.UserRole, curve)
        item.setForeground(QColor(color))
        item.setToolTip(name)
        self._kept_list.blockSignals(True)
        item.setCheckState(Qt.CheckState.Checked)
        self._kept_list.addItem(item)
        self._kept_list.blockSignals(False)
        self._sync_comparison()
        self._redraw_psd()

    def _remove_selected(self):
        rows = sorted({self._kept_list.row(i) for i in self._kept_list.selectedItems()}, reverse=True)
        if not rows and self._kept_list.count():
            rows = [self._kept_list.count() - 1]
        for row in rows:
            item = self._kept_list.takeItem(row)
            curve = item.data(Qt.ItemDataRole.UserRole)
            if curve in self._kept:
                self._kept.remove(curve)
        self._sync_comparison()
        self._redraw_psd()

    def _kept_menu(self, point):
        item = self._kept_list.itemAt(point)
        if item:
            menu = QMenu(self)
            export = menu.addAction("Export kept spectrum…")
            if menu.exec(self._kept_list.viewport().mapToGlobal(point)) == export:
                self._export_spectrum(item.data(Qt.ItemDataRole.UserRole))
            menu.deleteLater()

    def export_psd(self):
        if self._result is not None:
            self._export_spectrum(self._result)

    def _export_spectrum(self, r):
        base = os.path.splitext(r["source"])[0].replace(" ", "_") or "psd"
        file_path, selected = choose_export_file(
            self, "Export PSD", os.path.join(self._folder, f"{base}_psd.csv"),
            "CSV (*.csv);;JSON (*.json);;NumPy (*.npy)")
        if not file_path:
            return
        f = r["f"]
        params = {
            "source": r["source"], "channel": r["channel"], "unit": r["unit"],
            "sampling_rate": r["fs"], "window_type": r["window"], "nperseg": r["nperseg"],
            "overlap": r["overlap"], "detrend": r["detrend"], "n_segments": int(r["n_segments"]),
            "frequency_resolution": float(f[1] - f[0]),
            "time_range": f"{r['time_range'][0]:.6g}-{r['time_range'][1]:.6g} s",
        }
        ext = os.path.splitext(file_path)[1].lower()
        if ext not in (".json", ".npy", ".csv"):
            file_path += ".csv"
        outputs = [result_events.output(file_path)]
        if ext == ".json":
            success = export_psd_to_json(file_path, f, r["psd"], False, False, params, parent=self)
        elif ext == ".npy":
            outputs.append(result_events.output(os.path.splitext(file_path)[0] + "_metadata.json", "metadata"))
            success = export_psd_to_npy(file_path, f, r["psd"], params, parent=self)
        else:
            success = export_psd_to_csv(file_path, f, r["psd"], False, False, params, parent=self)
        if success and result_events.enabled():
            result_events.emit(
                "result.psd_exported", "Export spectrum",
                lambda: r.get("event_source") or result_events.snapshot(self.context), outputs=outputs,
                channels=lambda: r.get("event_channels") or result_events.channels(self.context, r["channel"]),
                parameters=dict(window=r["window"], nperseg=r["nperseg"], overlap=r["overlap"],
                                detrend=r["detrend"], time_range_s=r["time_range"]))

    # ------------------------------------------------------------------
    # Settings persistence（修改即保存）
    # ------------------------------------------------------------------
    def _save_settings(self):
        if self._loading:
            return
        self._config.update_config(_SETTINGS_KEY, {
            "nperseg": self._user_nperseg,
            "window": self._window_combo.currentText(),
            "overlap": self._overlap_combo.currentData(),
            "detrend": self._detrend_combo.currentData(),
            "y_axis": self._y_combo.currentData(),
            "log_x": self._logx_check.isChecked(),
            "normalize": self._normalize_check.isChecked(),
        })

    def _load_settings(self):
        s = self._config.config.get(_SETTINGS_KEY) or {}
        self._user_nperseg = s.get("nperseg") if s.get("nperseg") in NPERSEG_CHOICES else None
        if s.get("window") in WINDOWS:
            self._window_combo.setCurrentText(s["window"])
        for combo, key in ((self._overlap_combo, "overlap"), (self._detrend_combo, "detrend"),
                           (self._y_combo, "y_axis")):
            if key in s:
                index = combo.findData(s[key])
                if index >= 0:
                    combo.setCurrentIndex(index)
        self._logx_check.setChecked(bool(s.get("log_x", True)))
        self._normalize_check.setChecked(bool(s.get("normalize", False)))

    # ------------------------------------------------------------------
    def closeEvent(self, event):
        if not self._stop_worker():
            event.ignore()
            return
        super().closeEvent(event)

    def reject(self):
        if not self._stop_worker():
            return
        super().reject()

    def done(self, result):
        if not self._stop_worker():
            return
        super().done(result)

    def _stop_worker(self):
        self._closing = True
        self._compute_timer.stop()
        self._rerun = False
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            # Keep the window and worker alive until cancellation completes.
            return False
        return True
