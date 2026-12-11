#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Event Detector - 自动事件检测界面（替代旧的 AutoSpikeDetector）

算法在 core/event_detection.py（参考 Nanoscope 的双阈值 / CUSUM 检测）。
本模块只负责参数界面、后台计算、绘图和表格。

与 SpikesDetectorDialog / SegmentDataManager 的接口保持旧检测器的约定:
  set_plot_canvas(canvas, toolbar), set_time_offset(offset), reset_detection(),
  get_detection_results() -> {'peaks': [...], ...}, load_detection_results(results),
  信号 detection_finished(list)。
"""

import json
import os

import numpy as np
from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox,
                             QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView,
                             QLabel, QMessageBox, QPushButton, QScrollArea, QSplitter,
                             QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
                             QWidget)

from core.event_detection import DetectionParams, DetectionResult, detect_events, events_to_rows
from core.plot_decimation import plot_line
from gui.styles import UI, button_css, trace_color

from .help_dialog import EVENT_DETECTION_HELP, help_button
from .trace_interaction import (TraceInteractionController, TraceView, padded_ylim,
                                visible_range)

EVENT_COLOR = "#d0794a"
BASELINE_COLOR = "#1c7d57"
THRESH_COLOR = "#a9423f"
MAX_OVERLAY_POINTS = 20000

TABLE_COLUMNS = ["#", "Start (s)", "Dwell (ms)", "Depth", "Max dev", "SNR", "Levels", "Flag"]


class _DetectionThread(QThread):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, data, fs, params, parent=None):
        super().__init__(parent)
        self.data, self.fs, self.params = data, fs, params

    def run(self):
        try:
            self.done.emit(detect_events(self.data, self.fs, self.params))
        except Exception as exc:  # 报告给界面，不让线程崩溃
            self.failed.emit(str(exc))


def _spin(lo, hi, val, decimals=2, step=None, suffix=""):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(decimals)
    s.setValue(val)
    if step is not None:
        s.setSingleStep(step)
    if suffix:
        s.setSuffix(suffix)
    # 大范围的数字框默认最小宽度很宽，会把左侧面板撑出边界
    s.setMinimumWidth(70)
    return s


class EventDetector(QWidget):
    """自动事件检测：双阈值 (Schmitt) / CUSUM。"""

    detection_finished = pyqtSignal(list)
    peak_selected = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.plot_canvas = None
        self.toolbar = None
        self.time_offset = 0.0
        self.result: DetectionResult | None = None
        self.events: list[dict] = []
        self._baseline = None          # 当前数据的基线数组（从段结果恢复时为 None）
        self._thread = None
        self._current_row = -1
        self._controller = None        # trace 子图的缩放/平移控制器
        self._trace_key = None         # 当前画的是哪份数据（用于判断能否保留视图）
        self._marker_artists = []
        self._click_px = None
        self._view = None              # 最近一次 trace 的 (xlim, ylim)
        self.setup_ui()
        self._apply_method_defaults()

    # ------------------------------------------------------------------ UI
    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        # 左: 参数（整个高度）| 右: 上图 / 下表
        h_split = QSplitter(Qt.Orientation.Horizontal)
        h_split.setChildrenCollapsible(False)
        h_split.addWidget(self._build_controls())

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        self.plot_widget = QWidget()
        self.plot_widget.setMinimumSize(560, 320)
        pl = QVBoxLayout(self.plot_widget)
        pl.setContentsMargins(0, 0, 0, 0)
        top = self.plot_widget

        # ================= 下: 结果摘要 + 表格 =================
        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(4, 4, 4, 4)
        bl.setSpacing(6)

        self.summary_label = QLabel("Set the parameters and click Detect Events.")
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextFormat(Qt.TextFormat.RichText)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary_label.setStyleSheet(
            f"QLabel {{ background: {UI['surface']}; border: 1px solid {UI['border']};"
            f" border-radius: 6px; padding: 6px 10px; color: {UI['text']}; font-size: 12px; }}")
        bl.addWidget(self.summary_label)

        header = QHBoxLayout()
        header.setSpacing(6)
        self.events_title = QLabel("Events")
        self.events_title.setStyleSheet("font-weight: bold; font-size: 12px;")
        self.prev_btn = QPushButton("◀ Previous")
        self.next_btn = QPushButton("Next ▶")
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.setToolTip("Remove the selected events from the list")
        self.save_btn = QPushButton("Export CSV…")
        for b, kind in ((self.prev_btn, "normal"), (self.next_btn, "normal"),
                        (self.remove_btn, "danger"), (self.save_btn, "normal")):
            b.setStyleSheet(button_css(kind))
        header.addWidget(self.events_title)
        header.addStretch(1)
        header.addWidget(self.prev_btn)
        header.addWidget(self.next_btn)
        header.addSpacing(12)
        header.addWidget(self.remove_btn)
        header.addWidget(self.save_btn)
        bl.addLayout(header)

        self.table = QTableWidget(0, len(TABLE_COLUMNS))
        self.table.setHorizontalHeaderLabels(TABLE_COLUMNS)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(len(TABLE_COLUMNS) - 1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(24)
        bl.addWidget(self.table, 1)

        splitter.addWidget(top)
        splitter.addWidget(bottom)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([520, 300])
        h_split.addWidget(splitter)
        h_split.setStretchFactor(0, 0)
        h_split.setStretchFactor(1, 1)
        main_layout.addWidget(h_split)

        # 信号
        self.method_combo.currentIndexChanged.connect(self._on_method_changed)
        self.baseline_combo.currentIndexChanged.connect(self._update_baseline_widgets)
        self.noise_combo.currentIndexChanged.connect(self._update_baseline_widgets)
        self.defaults_btn.clicked.connect(self._apply_method_defaults)
        self.detect_btn.clicked.connect(self.run_detection)
        self.save_btn.clicked.connect(self.save_events)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        self.prev_btn.clicked.connect(lambda: self._step(-1))
        self.next_btn.clicked.connect(lambda: self._step(1))
        self.remove_btn.clicked.connect(self.remove_selected)
        self._update_baseline_widgets()
        self._update_table_buttons()

    LABEL_WIDTH = 92

    def _form(self, group):
        f = QFormLayout(group)
        self._forms = getattr(self, "_forms", []) + [f]
        f.setContentsMargins(8, 6, 8, 6)
        f.setHorizontalSpacing(8)
        f.setVerticalSpacing(5)
        f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        return f

    def _build_controls(self):
        """左侧参数面板：可滚动的参数区 + 固定在底部的按钮。"""
        panel = QWidget()
        panel.setMinimumWidth(270)
        panel.setMaximumWidth(340)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.setSpacing(6)

        controls = QWidget()
        cl = QVBoxLayout(controls)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)

        # ---- 检测器 ----
        det_group = QGroupBox("Detector")
        df = self._form(det_group)
        self.method_combo = QComboBox()
        self.method_combo.addItem("Threshold", "schmitt")
        self.method_combo.addItem("CUSUM", "cusum")
        self.method_combo.setToolTip(
            "Threshold: enter when the deviation exceeds k_in·σ, leave when it falls below k_out·σ.\n"
            "CUSUM: accumulates (deviation/σ − k); an event starts when the sum reaches h.\n"
            "More sensitive to shallow, sustained events; very short events may be missed.")
        df.addRow("Method", self.method_combo)

        self.param_stack = QStackedWidget()
        sch = QWidget()
        sf = self._form(sch)
        sf.setContentsMargins(0, 0, 0, 0)
        self.k_in_spin = _spin(0.5, 100, 5.0, 2, 0.5, " σ")
        self.k_out_spin = _spin(0.1, 100, 2.0, 2, 0.5, " σ")
        self.k_in_spin.setToolTip("Enter threshold. The peak of a run must exceed this.")
        self.k_out_spin.setToolTip("Exit threshold (event boundary). Must be < k_in.")
        sf.addRow("Enter (k_in)", self.k_in_spin)
        sf.addRow("Exit (k_out)", self.k_out_spin)
        cus = QWidget()
        cf = self._form(cus)
        cf.setContentsMargins(0, 0, 0, 0)
        self.cusum_k_spin = _spin(0.05, 20, 0.75, 2, 0.05, " σ")
        self.cusum_h_spin = _spin(1, 1000, 28.0, 1, 1.0)
        self.cusum_k_spin.setToolTip("Drift. Deviations shallower than k·σ never accumulate.")
        self.cusum_h_spin.setToolTip("Decision threshold, in accumulated σ. Larger = fewer false alarms, longer delay.")
        cf.addRow("Drift (k)", self.cusum_k_spin)
        cf.addRow("Threshold (h)", self.cusum_h_spin)
        self.param_stack.addWidget(sch)
        self.param_stack.addWidget(cus)
        df.addRow(self.param_stack)

        self.direction_combo = QComboBox()
        self.direction_combo.addItem("Auto", None)
        self.direction_combo.addItem("Down", -1)
        self.direction_combo.addItem("Up", 1)
        self.direction_combo.setToolTip("Which way the current moves during an event. Auto measures it from the data.")
        df.addRow("Direction", self.direction_combo)
        cl.addWidget(det_group)

        # ---- 基线 ----
        base_group = QGroupBox("Baseline")
        self.base_form = bf = self._form(base_group)
        self.baseline_combo = QComboBox()
        self.baseline_combo.addItem("Adaptive", "masked_median")
        self.baseline_combo.addItem("Global median", "global_median")
        self.baseline_combo.addItem("Fixed value", "fixed")
        self.baseline_combo.setToolTip(
            "Adaptive: median over a long window → mask events → median over a short window.\n"
            "The short window must be shorter than real level changes you want kept as events.")
        bf.addRow("Mode", self.baseline_combo)
        self.rough_spin = _spin(1, 100000, 500, 0, 50, " ms")
        self.base_spin = _spin(1, 100000, 100, 0, 10, " ms")
        self.fixed_spin = _spin(-1e9, 1e9, 0.0, 4, 0.1)
        self.rough_spin.setToolTip("Long window. Should be ≥ 4× the longest event.")
        self.base_spin.setToolTip("Short window. Sets how fast the baseline may follow drift.")
        self.rough_label, self.base_label, self.fixed_label = QLabel("Long window"), QLabel("Short window"), QLabel("Value")
        bf.addRow(self.rough_label, self.rough_spin)
        bf.addRow(self.base_label, self.base_spin)
        bf.addRow(self.fixed_label, self.fixed_spin)
        cl.addWidget(base_group)

        # ---- 噪声 ----
        noise_group = QGroupBox("Noise σ")
        nl = QVBoxLayout(noise_group)
        nl.setContentsMargins(8, 6, 8, 6)
        nl.setSpacing(5)
        self.noise_combo = QComboBox()
        self.noise_combo.addItem("Quiet stretches", "quiet")
        self.noise_combo.addItem("Whole trace (MAD)", "mad")
        self.noise_combo.addItem("Region", "region")
        self.noise_combo.setToolTip(
            "Quiet stretches (default): 1.4826 × MAD in every 10 ms window, the 10th percentile.\n"
            "  Not inflated by events, so it works when events are frequent.\n"
            "Whole trace (MAD): one MAD over everything; inflated when events cover > ~20% of the trace.\n"
            "Region: MAD on the time range below (pick a stretch with no events).")
        nrow = QHBoxLayout()
        nlab = QLabel("From")
        nlab.setFixedWidth(self.LABEL_WIDTH)
        nrow.addWidget(nlab)
        nrow.addWidget(self.noise_combo, 1)
        nl.addLayout(nrow)
        self.noise_start_spin = _spin(-1e6, 1e6, 0.0, 3, 0.01, " s")
        self.noise_end_spin = _spin(-1e6, 1e6, 0.1, 3, 0.01, " s")
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(self.noise_start_spin, 1)
        row.addWidget(QLabel("to"))
        row.addWidget(self.noise_end_spin, 1)
        nl.addLayout(row)
        cl.addWidget(noise_group)

        # ---- 筛选 ----
        filt_group = QGroupBox("Event filters")
        ff = self._form(filt_group)
        self.min_dwell_spin = _spin(0, 1e6, 0.02, 3, 0.01, " ms")
        self.max_dwell_spin = _spin(0, 1e7, 0.0, 1, 10, " ms")
        self.max_dwell_spin.setSpecialValueText("off")
        self.max_dwell_spin.setToolTip("Longer events are kept but marked as not accepted (grey).")
        self.merge_spin = _spin(0, 1e6, 0.0, 3, 0.1, " ms")
        self.merge_spin.setSpecialValueText("off")
        self.merge_spin.setToolTip("Merge events separated by ≤ this gap (refused if the merged span is mostly baseline).")
        self.min_dwell_spin.setToolTip("Shorter events are dropped.")
        ff.addRow("Min dwell", self.min_dwell_spin)
        ff.addRow("Max dwell", self.max_dwell_spin)
        ff.addRow("Merge gap", self.merge_spin)
        cl.addWidget(filt_group)
        cl.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(controls)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        for combo in (self.method_combo, self.direction_combo, self.baseline_combo):
            combo.setMinimumWidth(90)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
        outer.addWidget(scroll, 1)
        # 各组标签同宽，输入框左边对齐
        for f in self._forms:
            for r in range(f.rowCount()):
                item = f.itemAt(r, QFormLayout.ItemRole.LabelRole)
                if item is not None and item.widget() is not None:
                    item.widget().setFixedWidth(self.LABEL_WIDTH)

        # ---- 固定在底部的按钮 ----
        btns = QHBoxLayout()
        btns.setSpacing(6)
        self.defaults_btn = QPushButton("Reset")
        self.defaults_btn.setToolTip("Restore the default parameters of the selected method")
        self.defaults_btn.setStyleSheet(button_css("normal"))
        self.detect_btn = QPushButton("Detect Events")
        self.detect_btn.setStyleSheet(button_css("primary"))
        self.detect_btn.setMinimumHeight(30)
        self.help_btn = help_button(panel, EVENT_DETECTION_HELP)
        btns.addWidget(self.help_btn)
        btns.addWidget(self.defaults_btn)
        btns.addWidget(self.detect_btn, 1)
        outer.addLayout(btns)
        return panel

    def _update_table_buttons(self):
        has = bool(self.events)
        for b in (self.prev_btn, self.next_btn, self.remove_btn, self.save_btn):
            b.setEnabled(has)
        self.events_title.setText(f"Events ({len(self.events)})" if has else "Events")

    def _on_method_changed(self):
        self.param_stack.setCurrentIndex(self.method_combo.currentIndex())
        self._apply_method_defaults(filters_only=True)

    def _apply_method_defaults(self, filters_only=False):
        method = self.method_combo.currentData()
        d = DetectionParams.defaults_for(method)
        self.min_dwell_spin.setValue(d.min_dwell_s * 1e3)
        self.merge_spin.setValue((d.merge_gap_s or 0) * 1e3)
        self.max_dwell_spin.setValue(0)
        if filters_only:
            return
        self.k_in_spin.setValue(d.k_in)
        self.k_out_spin.setValue(d.k_out)
        self.cusum_k_spin.setValue(d.cusum_k)
        self.cusum_h_spin.setValue(d.cusum_h)
        self.rough_spin.setValue(d.rough_s * 1e3)
        self.base_spin.setValue(d.base_s * 1e3)
        self.direction_combo.setCurrentIndex(0)
        self.baseline_combo.setCurrentIndex(0)
        self.noise_combo.setCurrentIndex(0)

    def _update_baseline_widgets(self):
        mode = self.baseline_combo.currentData()
        adaptive, fixed = mode == "masked_median", mode == "fixed"
        self.base_form.setRowVisible(self.rough_spin, adaptive)
        self.base_form.setRowVisible(self.base_spin, adaptive)
        self.base_form.setRowVisible(self.fixed_spin, fixed)
        on = self.noise_combo.currentData() == "region"
        self.noise_start_spin.setEnabled(on)
        self.noise_end_spin.setEnabled(on)

    # ------------------------------------------------------------ 接口
    def set_plot_canvas(self, canvas, toolbar):
        self.plot_canvas = canvas
        self.toolbar = toolbar
        layout = self.plot_widget.layout()
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().setParent(None)
        layout.addWidget(toolbar)
        layout.addWidget(canvas)
        if self._controller is None or self._controller.fig is not canvas.fig:
            if self._controller is not None:
                self._controller.disconnect()
            view = TraceView(canvas, canvas.ax_trace)
            self._controller = TraceInteractionController(view)
            view.controller = self._controller
            self._controller.set_toolbar(toolbar)
            canvas.mpl_connect("button_press_event", self._on_canvas_press)
            canvas.mpl_connect("button_release_event", self._on_canvas_release)
        return True

    def set_time_offset(self, offset):
        self.time_offset = float(offset)

    def reset_detection(self):
        self.result = None
        self.events = []
        self._baseline = None
        self._current_row = -1
        self.table.setRowCount(0)
        self._update_table_buttons()
        self.summary_label.setText("Set the parameters and click Detect Events.")
        if self.plot_canvas is not None:
            self.plot_canvas.current_peak_idx = -1
            self._trace_key = None      # 数据可能已换：下次重画不保留视图
            self._refresh_plot()

    def get_detection_results(self):
        if not self.events or self.plot_canvas is None:
            return None
        fs = self._fs()
        off = self._offset()
        peaks = []
        for e in self.events:
            peaks.append({
                "id": e["id"],
                "index": e["start_idx"],
                "time": e["start_idx"] / fs + off,
                "amplitude": e["depth"],
                "duration": e["dwell_s"],
                "start_idx": e["start_idx"],
                "end_idx": e["end_idx"],
                "event": dict(e),
            })
        out = {"peaks": peaks, "detector": "event_detection"}
        if self.result is not None:
            out.update(detection_params=self.result.params.to_dict(), noise=self.result.noise,
                       polarity=self.result.polarity, warnings=list(self.result.warnings))
        return out

    def load_detection_results(self, results):
        if not results or self.plot_canvas is None:
            return
        evs = [p["event"] for p in results.get("peaks", []) if "event" in p]
        if not evs:
            return
        self.result = None
        self._baseline = None
        self.events = [dict(e) for e in evs]
        self._refresh_plot()
        self._fill_table()
        self.summary_label.setText(f"{len(self.events)} events (restored for this segment). "
                                   "Run detection again to see the baseline and thresholds.")

    # ------------------------------------------------------------ 检测
    def _fs(self):
        return float(getattr(self.plot_canvas, "sampling_rate", 1000.0) or 1000.0)

    def _offset(self):
        t = getattr(self.plot_canvas, "time_axis", None)
        return float(t[0]) if t is not None and len(t) else self.time_offset

    def _collect_params(self) -> DetectionParams:
        fs = self._fs()
        method = self.method_combo.currentData()
        p = DetectionParams(method=method)
        p.k_in, p.k_out = self.k_in_spin.value(), self.k_out_spin.value()
        p.cusum_k, p.cusum_h = self.cusum_k_spin.value(), self.cusum_h_spin.value()
        p.polarity = self.direction_combo.currentData()
        p.baseline_mode = self.baseline_combo.currentData()
        p.rough_s, p.base_s = self.rough_spin.value() / 1e3, self.base_spin.value() / 1e3
        p.fixed_baseline = self.fixed_spin.value()
        p.noise_mode = "mad" if self.noise_combo.currentData() == "mad" else "quiet"
        if self.noise_combo.currentData() == "region":
            off = self._offset()
            a = int(round((self.noise_start_spin.value() - off) * fs))
            b = int(round((self.noise_end_spin.value() - off) * fs))
            p.noise_region = (min(a, b), max(a, b))
        p.min_dwell_s = self.min_dwell_spin.value() / 1e3
        p.max_dwell_s = self.max_dwell_spin.value() / 1e3 or None
        p.merge_gap_s = self.merge_spin.value() / 1e3 or None
        return p

    def run_detection(self):
        canvas = self.plot_canvas
        if canvas is None or getattr(canvas, "current_channel_data", None) is None:
            QMessageBox.warning(self, "Warning", "No data available for detection")
            return
        if self._thread is not None and self._thread.isRunning():
            return
        params = self._collect_params()
        if params.method == "schmitt" and params.k_out >= params.k_in:
            QMessageBox.warning(self, "Warning", "k_out must be smaller than k_in.")
            return
        data = np.asarray(canvas.current_channel_data, dtype=np.float64).copy()
        self.detect_btn.setEnabled(False)
        self.detect_btn.setText("Detecting…")
        self._thread = _DetectionThread(data, self._fs(), params, self)
        self._thread.done.connect(self._on_done)
        self._thread.failed.connect(self._on_failed)
        self._thread.finished.connect(self._on_thread_finished)
        self._thread.start()

    def _on_thread_finished(self):
        self.detect_btn.setEnabled(True)
        self.detect_btn.setText("Detect Events")

    def _on_failed(self, msg):
        QMessageBox.warning(self, "Detection failed", msg)

    def _on_done(self, result: DetectionResult):
        self.result = result
        self.events = list(result.events)
        self._baseline = result.baseline
        self._current_row = -1
        self._update_summary()
        self._refresh_plot()
        self._fill_table()
        self.detection_finished.emit(self.events)

    def _update_summary(self):
        r = self.result
        if r is None:
            return
        p, c = r.params, r.counts
        direction = "down" if r.polarity < 0 else "up"
        src = "auto" if r.polarity_evidence.get("source") == "measured" else "set manually"
        muted = UI["muted"]
        if p.method == "schmitt":
            rule = (f"enter {p.k_in:g}σ = {p.k_in * r.noise:.4g}, exit {p.k_out:g}σ = {p.k_out * r.noise:.4g}")
            detail = (f"{c.get('candidate_runs', 0)} runs crossed exit, "
                      f"{c.get('rejected_below_enter', 0)} never reached enter")
        else:
            rule = f"CUSUM k = {p.cusum_k:g}σ, h = {p.cusum_h:g}"
            detail = f"{c.get('raw_regions', 0)} regions found"
        detail += (f" · {c.get('merged', 0)} merged ({c.get('merge_refused', 0)} refused)"
                   f" · {c.get('rejected_short', 0)} too short · events cover {r.duty_cycle:.1%} of the trace")
        nsrc = {"quiet": "quiet stretches", "mad": "whole-trace MAD", "region": "region"}.get(
            r.polarity_evidence.get("noise_source", ""), "")
        lines = [f"<b>{len(self.events)} events</b> &nbsp;·&nbsp; σ = {r.noise:.4g} ({nsrc}) &nbsp;·&nbsp; "
                 f"direction {direction} ({src}) &nbsp;·&nbsp; {rule}",
                 f"<span style='color:{muted}'>{detail}</span>"]
        for w in r.warnings:
            lines.append(f"<span style='color:{THRESH_COLOR}'>⚠ {w}</span>")
        self.summary_label.setText("<br>".join(lines))

    # ------------------------------------------------------------ 绘图
    def _ylabel(self):
        ch = getattr(self.window(), "selected_channel", None)
        return str(ch) if ch else "Current"

    def _trace_color(self):
        """曲线颜色跟随所选通道：电流蓝、电压橙（与主界面一致）"""
        return trace_color(getattr(self.window(), "selected_channel", None))

    def _refresh_plot(self):
        """重画 trace（降采样）+ 基线/阈值/事件区间，并重画选中事件的放大图。

        同一份数据重画时（重新检测、删除事件、切换标签页）保留当前的缩放范围；
        换了数据或分段时恢复全图。
        """
        canvas = self.plot_canvas
        if canvas is None or getattr(canvas, "current_channel_data", None) is None:
            return
        x = np.asarray(canvas.current_channel_data)
        fs = self._fs()
        off = self._offset()
        n = len(x)
        if n == 0:
            return
        key = (id(canvas.current_channel_data), n, fs, off)
        ax = canvas.ax_trace
        keep = key == self._trace_key and self._view is not None
        # 不能直接读 ax 的范围：对话框切换标签页时会先用自己的 plot_data 重画一遍（范围已变）
        prev_xlim, prev_ylim = self._view if keep else (None, None)
        manual_y = keep and self._controller is not None and ax in self._controller.manual_y_axes
        self._trace_key = key

        # SpikesDataPlot 的其它代码（手动游标等）用到 time_axis / data
        t = np.arange(n, dtype=np.float64) / fs + off
        canvas.time_axis = t
        canvas.data = x
        canvas.peaks_data = {}
        canvas.cursor_active = False

        ax.clear()
        self._marker_artists = []
        plot_line(ax, x, time_data=t, sampling_rate=fs, color=self._trace_color(), linewidth=0.6)
        step = max(1, n // MAX_OVERLAY_POINTS)
        if self._baseline is not None and len(self._baseline) == n:
            ax.plot(t[::step], self._baseline[::step], color=BASELINE_COLOR, lw=1.0, label="baseline")
            r = self.result
            if r is not None and r.params.method == "schmitt":
                b = self._baseline[::step]
                ax.plot(t[::step], b + r.polarity * r.params.k_in * r.noise, color=THRESH_COLOR,
                        lw=0.8, ls="--", label="enter")
                ax.plot(t[::step], b + r.polarity * r.params.k_out * r.noise, color=THRESH_COLOR,
                        lw=0.8, ls="-.", label="exit")
            ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=3, fontsize=8,
                      frameon=False, borderaxespad=0.1)
        if self.events:
            spans = [(off + e["start_idx"] / fs, (e["end_idx"] - e["start_idx"]) / fs) for e in self.events]
            # 坐标范围在下面显式设定，事件区间不影响范围
            coll = ax.broken_barh(spans, (0, 1), transform=ax.get_xaxis_transform(),
                                  facecolors=EVENT_COLOR, alpha=0.3, linewidth=0)
            coll.set_zorder(0.5)
        ax.set_title("I-t Trace", fontsize=10, fontweight="bold", loc="left")
        ax.set_xlabel("Time (s)", fontsize=9)
        ax.set_ylabel(self._ylabel(), fontsize=9)
        ax.grid(True, linestyle="-", linewidth=0.6, alpha=0.4)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)

        ax.set_xlim(prev_xlim if keep else (t[0], t[-1]))
        if manual_y:
            ax.set_ylim(prev_ylim)
        ax.callbacks.connect("xlim_changed", self._on_trace_xlim_changed)
        ax.callbacks.connect("ylim_changed", lambda a: setattr(self, "_view", (a.get_xlim(), a.get_ylim())))
        if self._controller is not None:
            self._controller.rebind_axes(ax, t[0], t[-1])
            if manual_y:
                self._controller.manual_y_axes.add(ax)
        self._apply_auto_y()
        self._view = (ax.get_xlim(), ax.get_ylim())
        if self.toolbar is not None:
            self.toolbar.update()       # 清空工具栏的视图历史，Home 回到当前数据的全图

        if 0 <= self._current_row < len(self.events):
            self._plot_event(self._current_row, draw=False)
        else:
            self._clear_event_view()
        self._layout()
        canvas.draw_idle()

    def _apply_auto_y(self):
        """Y 自动时，贴合当前可见范围内的数据（含基线和阈值线），与主界面一致。"""
        canvas = self.plot_canvas
        if canvas is None or self._controller is None:
            return
        ax = canvas.ax_trace
        if not self._controller.visualizer.is_auto_y(ax):
            return
        x = getattr(canvas, "data", None)
        if x is None or len(x) == 0:
            return
        x0, x1 = ax.get_xlim()
        rng = visible_range(x, self._fs(), self._offset(), x0, x1)
        if rng is None:
            return
        lo, hi = rng
        for line in ax.get_lines():
            if line.get_animated() or not line.get_visible() or line.get_label() not in ("baseline", "enter", "exit"):
                continue
            xd, yd = np.asarray(line.get_xdata(), float), np.asarray(line.get_ydata(), float)
            yv = yd[(xd >= min(x0, x1)) & (xd <= max(x0, x1))]
            if yv.size:
                lo, hi = min(lo, float(yv.min())), max(hi, float(yv.max()))
        ax.set_ylim(padded_ylim(lo, hi))

    def _on_trace_xlim_changed(self, ax):
        try:
            self._apply_auto_y()
        except Exception as exc:   # 自动 Y 出错不影响缩放本身
            print(f"Auto Y failed: {exc}")
        self._view = (ax.get_xlim(), ax.get_ylim())

    def _layout(self):
        try:
            self.plot_canvas.fig.tight_layout(pad=1.2, h_pad=1.5)
        except Exception:
            pass

    def _clear_event_view(self):
        ax = self.plot_canvas.ax_peak
        ax.clear()
        ax.set_xticks([])
        ax.set_yticks([])
        for side in ("top", "right", "left", "bottom"):
            ax.spines[side].set_visible(False)
        msg = "Select an event in the table, or click one on the trace" if self.events else ""
        ax.text(0.5, 0.5, msg, transform=ax.transAxes, ha="center", va="center",
                color=UI["muted"], fontsize=9)

    def _plot_event(self, row, draw=True):
        canvas = self.plot_canvas
        if canvas is None or not (0 <= row < len(self.events)):
            return
        e = self.events[row]
        x = canvas.current_channel_data
        t = canvas.time_axis
        if x is None or t is None or len(t) != len(x):
            return
        fs = self._fs()
        s, end = e["start_idx"], min(e["end_idx"], len(x))
        pad = max(end - s, int(0.002 * fs))
        a, b = max(0, s - pad), min(len(x), end + pad)
        t_end = t[end - 1] + 1.0 / fs
        ax = canvas.ax_peak
        ax.clear()
        ax.plot(t[a:b], x[a:b], color=self._trace_color(), lw=0.8)
        if self._baseline is not None and len(self._baseline) == len(x):
            ax.plot(t[a:b], self._baseline[a:b], color=BASELINE_COLOR, lw=1.0)
        else:
            ax.axhline(e["baseline"], color=BASELINE_COLOR, lw=1.0)
        ax.axvspan(t[s], t_end, color=EVENT_COLOR, alpha=0.2, lw=0)
        ax.hlines(e["level"], t[s], t_end, colors=EVENT_COLOR, lw=1.5, ls="--")
        ax.set_title(f"Event {e['id'] + 1}: dwell {e['dwell_s'] * 1e3:.3f} ms, depth {e['depth']:.4g}, "
                     f"levels {e['n_levels']}", fontsize=10, loc="left")
        ax.set_xlabel("Time (s)", fontsize=9)
        ax.grid(True, linestyle="-", linewidth=0.6, alpha=0.4)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        # 在上方 trace 标记选中事件（不参与坐标范围计算）
        for art in self._marker_artists:
            try:
                art.remove()
            except Exception:
                pass
        tr = canvas.ax_trace
        self._marker_artists = [tr.axvspan(t[s], t_end, color=THRESH_COLOR, alpha=0.35, lw=0),
                                tr.axvline(t[s], color=THRESH_COLOR, lw=1.0, alpha=0.8)]
        if draw:
            self._layout()
            canvas.draw_idle()

    def _on_canvas_press(self, event):
        if event.button == 1 and not getattr(event, "dblclick", False) \
                and event.inaxes is self.plot_canvas.ax_trace:
            self._click_px = (event.x, event.y)
        else:
            self._click_px = None

    def _on_canvas_release(self, event):
        """在 trace 上左键单击（没有拖动）选中所点位置的事件。"""
        press, self._click_px = self._click_px, None
        if press is None or event.button != 1 or event.xdata is None or not self.events:
            return
        if self._controller is not None and self._controller.is_toolbar_active():
            return
        if abs(event.x - press[0]) > 3 or abs(event.y - press[1]) > 3:
            return
        fs, off = self._fs(), self._offset()
        idx = (event.xdata - off) * fs
        x0, x1 = self.plot_canvas.ax_trace.get_xlim()
        tol = abs(x1 - x0) * 0.005 * fs        # 0.5% 视图宽度以内算点中
        best, best_d = -1, None
        for r, e in enumerate(self.events):
            d = 0.0 if e["start_idx"] <= idx < e["end_idx"] else min(abs(idx - e["start_idx"]),
                                                                      abs(idx - e["end_idx"]))
            if d <= tol and (best_d is None or d < best_d):
                best, best_d = r, d
        if best >= 0:
            self.table.selectRow(best)
            self.table.scrollToItem(self.table.item(best, 0))

    # ------------------------------------------------------------ 表格
    def _fill_table(self):
        self._update_table_buttons()
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.setRowCount(len(self.events))
        fs, off = self._fs(), self._offset()
        for r, e in enumerate(self.events):
            vals = [str(e["id"] + 1), f"{e['start_idx'] / fs + off:.5f}", f"{e['dwell_s'] * 1e3:.3f}",
                    f"{e['depth']:.4g}", f"{e['max_dev']:.4g}", f"{e['snr']:.1f}", str(e["n_levels"]),
                    e["flag"]]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if not e["accepted"]:
                    item.setForeground(Qt.GlobalColor.gray)
                self.table.setItem(r, c, item)
        self.table.blockSignals(False)

    def _on_row_selected(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        self._current_row = rows[0].row()
        self._plot_event(self._current_row)
        self.peak_selected.emit(self.events[self._current_row]["id"])

    def _step(self, d):
        if not self.events:
            return
        row = self._current_row + d if self._current_row >= 0 else 0
        row = max(0, min(len(self.events) - 1, row))
        self.table.selectRow(row)

    def remove_selected(self):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()}, reverse=True)
        if not rows:
            return
        for r in rows:
            del self.events[r]
        self._current_row = -1
        self._refresh_plot()
        self._fill_table()
        if self.result is not None:
            self.summary_label.setText(self.summary_label.text() +
                                       f"<br>{len(rows)} event(s) removed by hand; {len(self.events)} left.")

    # ------------------------------------------------------------ 保存
    def save_events(self):
        if not self.events:
            QMessageBox.information(self, "Save", "No events to save.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Events", "events.csv", "CSV (*.csv)")
        if not path:
            return
        import pandas as pd
        if self.result is not None:
            r = self.result
            fake = DetectionResult(events=self.events, baseline=r.baseline, noise=r.noise,
                                   polarity=r.polarity, polarity_evidence=r.polarity_evidence,
                                   params=r.params, fs=r.fs, n_samples=r.n_samples)
            rows = events_to_rows(fake, self._offset())
            meta = {"sampling_rate_hz": r.fs, "noise_sigma": r.noise, "polarity": r.polarity,
                    "params": r.params.to_dict(), "warnings": r.warnings}
        else:
            fs = self._fs()
            fake = DetectionResult(events=self.events, baseline=np.empty(0), noise=float("nan"),
                                   polarity=0, polarity_evidence={}, params=DetectionParams(),
                                   fs=fs, n_samples=0)
            rows = events_to_rows(fake, self._offset())
            meta = {"sampling_rate_hz": fs, "note": "restored segment result; parameters not available"}
        try:
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write("# NPA3 event detection\n")
                for line in json.dumps(meta, ensure_ascii=False, indent=1).splitlines():
                    fh.write(f"# {line}\n")
                pd.DataFrame(rows).to_csv(fh, index=False)
        except OSError as exc:
            QMessageBox.warning(self, "Save failed", str(exc))
            return
        QMessageBox.information(self, "Saved", f"{len(rows)} events saved to {os.path.basename(path)}\n"
                                "(header lines start with '#'; read with pandas.read_csv(path, comment='#'))")

    # ------------------------------------------------------------ 对话框调用
    def redraw(self):
        """数据未变时重画已有结果（切换标签页后画布会被重绘）。"""
        self._refresh_plot()

    def wait_for_thread(self, ms=3000):
        if self._thread is not None and self._thread.isRunning():
            self._thread.wait(ms)
