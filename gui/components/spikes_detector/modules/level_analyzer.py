#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Levels - 事件内的电流台阶识别界面（Spikes Detector 的第 4 个标签页）

数据来自 Event Detection 页的检测结果；算法在 core/level_analysis.py。
流程: Fit Levels（全点直方图 + 高斯混合）→ 可手动修改电平 → Idealize（半幅阈值穿越 +
最短时长）→ 电平统计、逐段表、跳转矩阵 → 导出 CSV。
"""

import json

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar
from matplotlib.figure import Figure
from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QDoubleSpinBox, QFileDialog,
                             QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                             QMessageBox, QPushButton, QScrollArea, QSpinBox, QSplitter,
                             QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from core.level_analysis import (event_deviation, event_windows, fit_levels, idealize_events,
                                 level_summary, transition_counts)
from core.plot_decimation import plot_line
from gui.styles import UI, button_css, trace_color

from .trace_interaction import (TraceInteractionController, TraceView, padded_ylim,
                                visible_range)

# 电平颜色（有含义的分类色，与电流/电压配色无关，保持原值）
_LEVEL_PALETTE = ["#2181a8", "#d0794a", "#5a68b5", "#a8861c", "#1c7d57", "#c56d9a", "#a9423f"]
LEVEL_COLORS = ["#6b7480"] + _LEVEL_PALETTE[1:] + _LEVEL_PALETTE
IDEAL_COLOR = "#a9423f"
EVENT_COLOR = "#d0794a"
BASELINE_COLOR = "#1c7d57"
MAX_OVERLAY_POINTS = 20000
LABEL_WIDTH = 92


def level_color(i):
    return LEVEL_COLORS[i % len(LEVEL_COLORS)]


class _FitThread(QThread):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, dev, kwargs, parent=None):
        super().__init__(parent)
        self.dev, self.kwargs = dev, kwargs

    def run(self):
        try:
            self.done.emit(fit_levels(self.dev, **self.kwargs))
        except Exception as exc:
            self.failed.emit(str(exc))


def _dspin(lo, hi, val, decimals=3, step=None, suffix=""):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(decimals)
    s.setValue(val)
    if step is not None:
        s.setSingleStep(step)
    if suffix:
        s.setSuffix(suffix)
    s.setMinimumWidth(70)
    return s


def _table(headers, stretch=True):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(
        QHeaderView.ResizeMode.Stretch if stretch else QHeaderView.ResizeMode.ResizeToContents)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setAlternatingRowColors(True)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(24)
    return t


def _item(text, align_right=True):
    it = QTableWidgetItem(text)
    if align_right:
        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return it


class LevelAnalyzer(QWidget):
    """事件内台阶识别。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.detector = None           # EventDetector
        self.fit = None                # LevelFit
        self.levels = np.empty(0)      # 当前使用的电平（可能被手动修改）
        self.rows = []                 # 逐段表
        self._dev = None               # 拟合用的全部样本
        self._source_sig = None        # 数据来源签名（检测结果变了就作废）
        self._thread = None
        self._event_pos = 0
        self._trace_key = None         # 上方 trace 画的是哪份数据（判断能否保留缩放）
        self._view = None              # 上方 trace 最近的 (xlim, ylim)
        self._t = None                 # 上方 trace 的时间轴
        self._marker_artists = []
        self._click_px = None
        self._setup_ui()

    # ------------------------------------------------------------------ UI
    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        h = QSplitter(Qt.Orientation.Horizontal)
        h.setChildrenCollapsible(False)
        h.addWidget(self._build_controls())

        right = QSplitter(Qt.Orientation.Vertical)
        right.setChildrenCollapsible(False)

        # ---- 图: 直方图（可收起）/ 事件 ----
        self.plot_split = QSplitter(Qt.Orientation.Vertical)
        self.plot_split.setChildrenCollapsible(False)

        self.hist_panel = QWidget()
        hp = QVBoxLayout(self.hist_panel)
        hp.setContentsMargins(0, 0, 0, 0)
        hp.setSpacing(2)
        hh = QHBoxLayout()
        hist_title = QLabel("All-points histogram")
        hist_title.setStyleSheet("font-weight: bold;")
        hist_hint = QLabel("dashed: levels · dotted: half-amplitude thresholds")
        hist_hint.setStyleSheet(f"color: {UI['muted']}; font-size: 11px;")
        self.log_check = QCheckBox("Log counts")
        self.log_check.toggled.connect(self._draw_hist)
        hh.addWidget(hist_title)
        hh.addWidget(hist_hint)
        hh.addStretch(1)
        hh.addWidget(self.log_check)
        hp.addLayout(hh)
        self.hist_fig = Figure(figsize=(8, 2.5), dpi=100)
        self.hist_canvas = FigureCanvas(self.hist_fig)
        self.hist_canvas.setMinimumHeight(140)
        self.ax_hist = self.hist_fig.add_subplot(111)
        hp.addWidget(self.hist_canvas, 1)
        self.plot_split.addWidget(self.hist_panel)

        event_panel = QWidget()
        ep = QVBoxLayout(event_panel)
        ep.setContentsMargins(0, 0, 0, 0)
        ep.setSpacing(2)
        # 与 Event Detection 相同的两行：上为原始 trace（可缩放/平移），下为所选事件
        self.ev_fig = Figure(figsize=(8, 5), dpi=100)
        self.ev_canvas = FigureCanvas(self.ev_fig)
        self.ev_canvas.fig = self.ev_fig          # TraceView 需要 .fig
        self.ev_canvas.setMinimumHeight(320)
        gs = self.ev_fig.add_gridspec(2, 1, height_ratios=[1, 1])
        self.ax_trace = self.ev_fig.add_subplot(gs[0])
        self.ax_event = self.ev_fig.add_subplot(gs[1])
        self.toolbar = NavigationToolbar(self.ev_canvas, self)
        view = TraceView(self.ev_canvas, self.ax_trace)
        self._controller = TraceInteractionController(view)
        view.controller = self._controller
        self._controller.set_toolbar(self.toolbar)
        self.ev_canvas.mpl_connect("button_press_event", self._on_canvas_press)
        self.ev_canvas.mpl_connect("button_release_event", self._on_canvas_release)
        eh = QHBoxLayout()
        eh.setSpacing(6)
        self.hist_btn = QPushButton("Histogram")
        self.hist_btn.setCheckable(True)
        self.hist_btn.setChecked(True)
        self.hist_btn.setToolTip("Show or hide the all-points histogram.\n"
                                 "It is hidden after Idealize and shown again after Fit Levels.")
        self.hist_btn.setStyleSheet(button_css("normal"))
        self.hist_btn.toggled.connect(self._set_hist_visible)
        self.prev_btn = QPushButton("◀ Previous")
        self.next_btn = QPushButton("Next ▶")
        for b in (self.prev_btn, self.next_btn):
            b.setStyleSheet(button_css("normal"))
        self.event_label = QLabel("")
        self.event_label.setStyleSheet(f"color: {UI['muted']};")
        eh.addWidget(self.hist_btn)
        eh.addWidget(self.toolbar, 1)
        eh.addWidget(self.event_label)
        eh.addWidget(self.prev_btn)
        eh.addWidget(self.next_btn)
        ep.addLayout(eh)
        ep.addWidget(self.ev_canvas, 1)
        self.plot_split.addWidget(event_panel)
        self.plot_split.setStretchFactor(0, 1)
        self.plot_split.setStretchFactor(1, 2)
        right.addWidget(self.plot_split)

        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(4, 4, 4, 4)
        bl.setSpacing(6)
        self.status_label = QLabel("Run Event Detection first, then Fit Levels.")
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.TextFormat.RichText)
        self.status_label.setStyleSheet(
            f"QLabel {{ background: {UI['surface']}; border: 1px solid {UI['border']};"
            f" border-radius: 6px; padding: 6px 10px; color: {UI['text']}; font-size: 12px; }}")
        bl.addWidget(self.status_label)

        self.export_btn = QPushButton("Export CSV…")
        self.export_btn.setStyleSheet(button_css("normal"))

        self.result_tabs = QTabWidget()
        self.summary_table = _table(["Level", "Value", "Segments", "Complete", "Mean dwell (ms)",
                                     "Median dwell (ms)", "Occupancy", "Mean amplitude"])
        self.segments_table = _table(["Event", "Seg", "Level", "Amplitude", "Start (s)",
                                      "Dwell (ms)", "Prev", "Next", "Censored"])
        self.trans_table = _table([], stretch=True)
        self.result_tabs.addTab(self.summary_table, "Levels")
        self.result_tabs.addTab(self.segments_table, "Segments")
        self.result_tabs.addTab(self.trans_table, "Transitions")
        self.result_tabs.setCornerWidget(self.export_btn, Qt.Corner.TopRightCorner)
        bl.addWidget(self.result_tabs, 1)
        right.addWidget(bottom)
        right.setStretchFactor(0, 3)
        right.setStretchFactor(1, 1)
        right.setSizes([600, 260])
        h.addWidget(right)
        h.setStretchFactor(1, 1)
        root.addWidget(h)

        self.fit_btn.clicked.connect(self.run_fit)
        self.ideal_btn.clicked.connect(self.run_idealize)
        self.add_level_btn.clicked.connect(self._add_level)
        self.del_level_btn.clicked.connect(self._remove_level)
        self.levels_table.itemChanged.connect(self._on_level_edited)
        self.auto_k_check.toggled.connect(lambda on: self.k_spin.setEnabled(not on))
        self.prev_btn.clicked.connect(lambda: self._show_event(self._event_pos - 1))
        self.next_btn.clicked.connect(lambda: self._show_event(self._event_pos + 1))
        self.segments_table.itemSelectionChanged.connect(self._on_segment_selected)
        self.export_btn.clicked.connect(self.export_csv)
        self.k_spin.setEnabled(False)
        self._update_buttons()
        self._draw_empty()

    def _form(self, group):
        f = QFormLayout(group)
        f.setContentsMargins(8, 6, 8, 6)
        f.setHorizontalSpacing(8)
        f.setVerticalSpacing(5)
        f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        return f

    def _label(self, text, tip=""):
        lab = QLabel(text)
        lab.setFixedWidth(LABEL_WIDTH)
        if tip:
            lab.setToolTip(tip)
        return lab

    def _build_controls(self):
        panel = QWidget()
        panel.setMinimumWidth(270)
        panel.setMaximumWidth(340)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.setSpacing(6)
        inner = QWidget()
        cl = QVBoxLayout(inner)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)

        src = QGroupBox("Source")
        sf = self._form(src)
        self.source_label = QLabel("No events")
        self.source_label.setWordWrap(True)
        self.source_label.setStyleSheet(f"color: {UI['muted']};")
        sf.addRow(self.source_label)
        self.accepted_check = QCheckBox("Accepted events only")
        self.accepted_check.setChecked(True)
        self.accepted_check.setToolTip("Skip events marked as not accepted (too long, clipped at the edge).")
        sf.addRow(self.accepted_check)
        self.margin_spin = _dspin(0, 1000, 0.5, 2, 0.1, " ms")
        self.margin_spin.setToolTip(
            "Include this much signal on both sides of every event (never overlapping a neighbour).\n"
            "Threshold events start at k_out·σ, so shallower levels are cut off without a margin.")
        sf.addRow(self._label("Margin"), self.margin_spin)
        cl.addWidget(src)

        lv = QGroupBox("Levels")
        lf = QVBoxLayout(lv)
        lf.setContentsMargins(8, 6, 8, 6)
        lf.setSpacing(5)
        form = QFormLayout()
        form.setHorizontalSpacing(8)
        self.zero_check = QCheckBox("Baseline (0) is a level")
        self.zero_check.setChecked(True)
        self.zero_check.setToolTip("Keep a level fixed at the baseline, for returns to baseline inside events.")
        form.addRow(self.zero_check)
        self.auto_k_check = QCheckBox("Choose number by BIC")
        self.auto_k_check.setChecked(True)
        self.auto_k_check.setToolTip(
            "BIC assumes independent samples; filtered data, open-channel noise and transition\n"
            "points push it towards too many levels. Check the histogram and fix the number if needed.")
        form.addRow(self.auto_k_check)
        self.k_spin = QSpinBox()
        self.k_spin.setRange(1, 12)
        self.k_spin.setValue(4)
        self.k_spin.setToolTip("Number of levels, including the baseline level if it is used.")
        self.kmax_spin = QSpinBox()
        self.kmax_spin.setRange(2, 12)
        self.kmax_spin.setValue(7)
        form.addRow(self._label("Number"), self.k_spin)
        form.addRow(self._label("Max (BIC)"), self.kmax_spin)
        lf.addLayout(form)
        self.fit_btn = QPushButton("Fit Levels")
        self.fit_btn.setStyleSheet(button_css("primary"))
        lf.addWidget(self.fit_btn)
        self.levels_table = QTableWidget(0, 3)
        self.levels_table.setHorizontalHeaderLabels(["Value", "σ", "Weight"])
        self.levels_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.levels_table.verticalHeader().setDefaultSectionSize(22)
        self.levels_table.setMinimumHeight(150)
        self.levels_table.setToolTip("Double-click a value to edit it. Idealize again after editing.")
        lf.addWidget(self.levels_table)
        row = QHBoxLayout()
        self.add_level_btn = QPushButton("Add")
        self.del_level_btn = QPushButton("Remove")
        self.add_level_btn.setStyleSheet(button_css("normal"))
        self.del_level_btn.setStyleSheet(button_css("danger"))
        row.addWidget(self.add_level_btn)
        row.addWidget(self.del_level_btn)
        lf.addLayout(row)
        cl.addWidget(lv)

        idl = QGroupBox("Idealization")
        idf = self._form(idl)
        self.min_dwell_spin = _dspin(0, 1000, 0.1, 3, 0.01, " ms")
        self.min_dwell_spin.setToolTip(
            "Segments shorter than this are merged into a neighbour (dead time).\n"
            "Use at least ~2× the filter rise time (10 kHz low-pass: ≥ 0.07 ms).")
        idf.addRow(self._label("Min dwell"), self.min_dwell_spin)
        cl.addWidget(idl)
        cl.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(inner)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        outer.addWidget(scroll, 1)
        self.ideal_btn = QPushButton("Idealize")
        self.ideal_btn.setStyleSheet(button_css("primary"))
        self.ideal_btn.setMinimumHeight(30)
        outer.addWidget(self.ideal_btn)
        return panel

    # ------------------------------------------------------------------ 数据来源
    def set_detector(self, detector):
        self.detector = detector

    def _source(self):
        """(x, baseline, events, polarity, fs, offset, method) 或 None。"""
        d = self.detector
        if d is None or not d.events or d.plot_canvas is None:
            return None
        x = getattr(d.plot_canvas, "current_channel_data", None)
        if x is None:
            return None
        events = [e for e in d.events if e["accepted"] or not self.accepted_check.isChecked()]
        r = d.result
        polarity = r.polarity if r is not None else (1 if events and events[0]["level"] > events[0]["baseline"] else -1)
        baseline = d._baseline if d._baseline is not None and len(d._baseline) == len(x) else None
        method = r.params.method if r is not None else None
        return np.asarray(x), baseline, events, polarity, d._fs(), d._offset(), method

    def refresh_source(self):
        """进入标签页 / 检测结果变化时调用：来源变了就清空旧结果。"""
        src = self._source()
        sig = None
        if src is not None:
            x, _b, events, pol, fs, off, method = src
            sig = (id(x), len(events), tuple((e["start_idx"], e["end_idx"]) for e in events[:3]),
                   pol, fs, off, method, self.accepted_check.isChecked())
        if sig != self._source_sig:
            self._source_sig = sig
            self.fit, self.levels, self.rows, self._dev = None, np.empty(0), [], None
            self._fill_levels_table()
            self._fill_results()
            self._draw_empty()
        if src is not None and self._trace_key is None:
            self._event_pos = 0
            self._draw_trace()
            self._draw_event()
        if src is None:
            self.source_label.setText("No events. Run Event Detection first.")
            self.status_label.setText("Run Event Detection first, then Fit Levels.")
        else:
            x, _b, events, pol, fs, off, method = src
            name = {"schmitt": "Threshold", "cusum": "CUSUM"}.get(method, "restored")
            self.source_label.setText(f"{len(events)} events ({name}), direction "
                                      f"{'down' if pol < 0 else 'up'}")
            if self.fit is None:
                note = ""
                if method == "schmitt" and self.margin_spin.value() == 0:
                    note = (f"<br><span style='color:{IDEAL_COLOR}'>⚠ Threshold events start at "
                            "k_out·σ; levels shallower than that are cut off. Use a margin or CUSUM events."
                            "</span>")
                self.status_label.setText("Click Fit Levels to find the current levels from the "
                                          "all-points histogram of the events." + note)
        self._update_buttons()

    def _collect_dev(self, src):
        x, base, events, pol, fs, off, method = src
        wins = event_windows(events, len(x), int(round(self.margin_spin.value() * 1e-3 * fs)))
        return np.concatenate([event_deviation(x, base, e, pol, w) for e, w in zip(events, wins)])

    # ------------------------------------------------------------------ 拟合
    def run_fit(self):
        self.refresh_source()
        src = self._source()
        if src is None:
            QMessageBox.warning(self, "Levels", "No events. Run Event Detection first.")
            return
        if self._thread is not None and self._thread.isRunning():
            return
        self._dev = self._collect_dev(src)
        r = self.detector.result
        kwargs = dict(fixed_zero=self.zero_check.isChecked(),
                      noise=r.noise if r is not None else None)
        if self.auto_k_check.isChecked():
            kwargs.update(k=None, k_max=self.kmax_spin.value())
        else:
            kwargs.update(k=self.k_spin.value())
        self.fit_btn.setEnabled(False)
        self.fit_btn.setText("Fitting…")
        self._thread = _FitThread(self._dev, kwargs, self)
        self._thread.done.connect(self._on_fit_done)
        self._thread.failed.connect(lambda m: QMessageBox.warning(self, "Fit failed", m))
        self._thread.finished.connect(self._on_fit_thread_finished)
        self._thread.start()

    def _on_fit_thread_finished(self):
        self.fit_btn.setEnabled(True)
        self.fit_btn.setText("Fit Levels")

    def _on_fit_done(self, fit):
        self.fit = fit
        self.levels = fit.means.copy()
        self.k_spin.setValue(fit.k)
        self.rows = []
        self._fill_levels_table()
        self._fill_results()
        self._set_hist_visible(True)
        self._draw_hist()
        self._draw_trace()
        self._draw_event()
        bic = ", ".join(f"{k}: {v:,.0f}" for k, v in sorted(fit.bic_by_k.items()))
        how = "chosen by BIC" if len(fit.bic_by_k) > 1 else "fixed"
        lines = [f"<b>{fit.k} levels</b> ({how}) from {fit.n_samples:,} samples. "
                 f"<span style='color:{UI['muted']}'>BIC by number of levels: {bic}</span>"]
        muted = UI["muted"]
        if fit.background_weight > 0:
            lines.append(f"<span style='color:{muted}'>{fit.background_weight:.1%} of the samples belong to no "
                         "level (transitions between levels, brief flickers, rare levels); they are modelled "
                         "as a flat background so they do not distort the level fit.</span>")
        if fit.unresolved_k:
            lines.append(f"<span style='color:{muted}'>Skipped {', '.join(map(str, fit.unresolved_k))} "
                         "levels: some adjacent levels would be closer than their own σ (not separable).</span>")
        if getattr(fit, "sparse_k", None):
            lines.append(f"<span style='color:{muted}'>Skipped {', '.join(map(str, fit.sparse_k))} "
                         "levels: some level would have almost no samples.</span>")
        pairs = fit.unresolved_pairs()
        if pairs:
            txt = ", ".join(f"{self.levels[i]:.4g} / {self.levels[j]:.4g}" for i, j in pairs)
            lines.append(f"<span style='color:{IDEAL_COLOR}'>⚠ Levels closer than their σ: {txt}. "
                         "They are probably one level; use fewer levels.</span>")
        lines.append("Check the fit against the histogram, edit the values if needed, then Idealize.")
        self.status_label.setText("<br>".join(lines))
        self._update_buttons()

    # ------------------------------------------------------------------ 电平表
    def _fill_levels_table(self):
        t = self.levels_table
        t.blockSignals(True)
        t.setRowCount(len(self.levels))
        fit = self.fit
        for i, v in enumerate(self.levels):
            val = QTableWidgetItem(f"{v:.6g}")
            val.setForeground(Qt.GlobalColor.black)
            t.setItem(i, 0, val)
            sig = w = ""
            if fit is not None:
                j = np.flatnonzero(np.isclose(fit.means, v))
                if j.size:
                    sig, w = f"{fit.sigmas[j[0]]:.3g}", f"{fit.weights[j[0]]:.3f}"
            for c, txt in ((1, sig), (2, w)):
                it = QTableWidgetItem(txt)
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                t.setItem(i, c, it)
            t.setVerticalHeaderItem(i, QTableWidgetItem(str(i)))
        t.blockSignals(False)

    def _on_level_edited(self, item):
        if item.column() != 0:
            return
        try:
            v = float(item.text())
        except ValueError:
            self._fill_levels_table()
            return
        self.levels[item.row()] = v
        self._levels_changed()

    def _add_level(self):
        new = float(self.levels.max() * 1.5) if self.levels.size and self.levels.max() > 0 else 1.0
        self.levels = np.r_[self.levels, new]
        self._levels_changed()

    def _remove_level(self):
        rows = sorted({i.row() for i in self.levels_table.selectedIndexes()}, reverse=True)
        if not rows:
            return
        self.levels = np.delete(self.levels, rows)
        self._levels_changed()

    def _levels_changed(self):
        self.levels = np.sort(self.levels)
        self.rows = []
        self._fill_levels_table()
        self._fill_results()
        self._draw_hist()
        self._draw_trace()
        self._draw_event()
        self.status_label.setText("Levels edited by hand. Click Idealize to apply them.")
        self._update_buttons()

    # ------------------------------------------------------------------ 理想化
    def run_idealize(self):
        src = self._source()
        if src is None or self.levels.size == 0:
            QMessageBox.warning(self, "Levels", "Fit or enter levels first.")
            return
        x, base, events, pol, fs, off, method = src
        try:      # 重新理想化后仍显示当前事件
            keep_id = self._current_event(src)[0]["id"]
        except Exception:
            keep_id = None
        self.rows = idealize_events(x, base, events, pol, self.levels, fs,
                                    self.min_dwell_spin.value() * 1e-3, time_offset=off,
                                    margin_s=self.margin_spin.value() * 1e-3)
        self._fill_results()
        ids = self._event_ids()
        self._event_pos = ids.index(keep_id) if keep_id in ids else 0
        self._set_hist_visible(False)      # 电平已确认，把空间留给事件图
        self._draw_trace()
        self._draw_event()
        n_full = sum(1 for r in self.rows if not r["censored"])
        self.status_label.setText(
            f"<b>{len(self.rows):,} segments</b> in {len(events)} events · {n_full:,} complete "
            f"(first and last segment of each event are cut by the event window and excluded from "
            f"dwell statistics) · min dwell {self.min_dwell_spin.value():g} ms")
        self._update_buttons()

    def _fill_results(self):
        lv = self.levels
        summ = level_summary(self.rows, lv) if self.rows else []
        t = self.summary_table
        t.setRowCount(len(summ))
        for r, s in enumerate(summ):
            vals = [str(s["level"]), f"{s['level_value']:.4g}", str(s["n_segments"]), str(s["n_complete"]),
                    f"{s['mean_dwell_ms']:.3f}", f"{s['median_dwell_ms']:.3f}", f"{s['occupancy']:.1%}",
                    f"{s['mean_amplitude']:.4g}"]
            for c, v in enumerate(vals):
                t.setItem(r, c, _item(v))
            t.item(r, 0).setForeground(Qt.GlobalColor.black)
        st = self.segments_table
        st.blockSignals(True)
        st.setRowCount(len(self.rows))
        for r, row in enumerate(self.rows):
            vals = [str(row["event_id"] + 1), str(row["seg"]), str(row["level"]), f"{row['amplitude']:.4g}",
                    f"{row['start_s']:.5f}", f"{row['dwell_s'] * 1e3:.3f}",
                    "" if row["prev_level"] < 0 else str(row["prev_level"]),
                    "" if row["next_level"] < 0 else str(row["next_level"]),
                    "yes" if row["censored"] else ""]
            for c, v in enumerate(vals):
                it = _item(v)
                if row["censored"]:
                    it.setForeground(Qt.GlobalColor.gray)
                st.setItem(r, c, it)
        st.blockSignals(False)
        tt = self.trans_table
        k = len(lv)
        if self.rows and k:
            m = transition_counts(self.rows, k)
            tt.setColumnCount(k)
            tt.setRowCount(k)
            tt.setHorizontalHeaderLabels([f"→ {j}" for j in range(k)])
            tt.setVerticalHeaderLabels([f"{i} →" for i in range(k)])
            tt.verticalHeader().setVisible(True)
            for i in range(k):
                for j in range(k):
                    tt.setItem(i, j, _item(str(m[i, j]) if i != j else "–"))
        else:
            tt.setRowCount(0)
            tt.setColumnCount(0)

    # ------------------------------------------------------------------ 绘图
    def _draw_empty(self):
        for ax in (self.ax_hist, self.ax_trace, self.ax_event):
            ax.clear()
            ax.set_title("")
            ax.set_xticks([])
            ax.set_yticks([])
            for side in ax.spines.values():
                side.set_visible(False)
        self.ax_hist.text(0.5, 0.5, "The all-points histogram of the events appears here after Fit Levels",
                          transform=self.ax_hist.transAxes, ha="center", va="center",
                          color=UI["muted"], fontsize=9)
        self.event_label.setText("")
        self._trace_key = None
        self._set_hist_visible(True)
        self.hist_canvas.draw_idle()
        self.ev_canvas.draw_idle()

    def _style(self, ax):
        ax.grid(True, linestyle="-", linewidth=0.6, alpha=0.4)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_visible(True)

    def _draw_hist(self):
        if self._dev is None:
            return
        ax = self.ax_hist
        ax.clear()
        dev = self._dev
        lo, hi = np.percentile(dev, [0.1, 99.9])
        if self.levels.size:
            lo, hi = min(lo, self.levels.min()), max(hi, self.levels.max())
        span = hi - lo or 1.0
        lo, hi = lo - 0.05 * span, hi + 0.05 * span
        bins = int(np.clip(np.sqrt(dev.size), 50, 300))
        counts, edges, _ = ax.hist(dev, bins=bins, range=(lo, hi), color=self._trace_color(), alpha=0.55,
                                   linewidth=0)
        width = edges[1] - edges[0]
        xs = np.linspace(lo, hi, 800)
        fit = self.fit
        if fit is not None:
            comp, total = fit.density(xs)
            scale = dev.size * width
            for i in range(fit.k):
                ax.plot(xs, comp[i] * scale, color=level_color(i), lw=1.0)
            ax.plot(xs, total * scale, color="#1f2933", lw=1.2, label="fit")
        for i, v in enumerate(self.levels):
            ax.axvline(v, color=level_color(i), lw=1.0, ls="--")
            ax.text(v, 1.0, f" {i}", transform=ax.get_xaxis_transform(), color=level_color(i),
                    fontsize=8, va="bottom")
        if self.levels.size > 1:
            for th in 0.5 * (self.levels[1:] + self.levels[:-1]):
                ax.axvline(th, color=UI["muted"], lw=0.6, ls=":")
        ax.set_yscale("log" if self.log_check.isChecked() else "linear")
        if self.log_check.isChecked():
            ax.set_ylim(bottom=0.5)
        ax.set_xlim(lo, hi)
        ax.set_xlabel("Deviation from baseline (data units)", fontsize=9)
        ax.set_ylabel("Samples", fontsize=9)
        self._style(ax)
        self._layout(self.hist_fig)
        self.hist_canvas.draw_idle()

    def _event_ids(self):
        return sorted({r["event_id"] for r in self.rows}) if self.rows else []

    def _show_event(self, pos):
        ids = self._event_ids()
        if not ids:
            src = self._source()
            n = len(src[2]) if src else 0
            if n == 0:
                return
            self._event_pos = max(0, min(n - 1, pos))
        else:
            self._event_pos = max(0, min(len(ids) - 1, pos))
        self._draw_event()

    def _step_xy(self, segs, ev, base, pol, fs, off, scale=1.0):
        """事件内的台阶折线（原始数据坐标），只画在检测到的事件区间 [start, end) 内。"""
        s0, e0 = int(ev["start_idx"]), int(ev["end_idx"])
        xs, ys = [], []
        for r in segs:
            a, b = max(r["start_idx"], s0), min(r["end_idx"], e0)
            if b <= a:
                continue
            b_level = float(np.mean(base[a:b])) if base is not None else float(ev["baseline"])
            y = b_level + pol * r["level_value"]
            xs += [(a / fs + off) * scale, (b / fs + off) * scale]
            ys += [y, y]
        return xs, ys

    def _current_event(self, src):
        x, base, events, pol, fs, off, method = src
        ids = self._event_ids()
        by_id = {e["id"]: e for e in events}
        if ids:
            pos = min(self._event_pos, len(ids) - 1)
            return by_id[ids[pos]], pos, len(ids)
        pos = min(self._event_pos, len(events) - 1)
        return events[pos], pos, len(events)

    def _draw_trace(self):
        """上方原始 trace：降采样曲线 + 基线 + 事件区间 + 事件内的台阶。同一份数据重画时保留缩放。"""
        src = self._source()
        ax = self.ax_trace
        if src is None:
            return
        x, base, events, pol, fs, off, method = src
        n = len(x)
        key = (id(x), n, fs, off)
        keep = key == self._trace_key and self._view is not None
        prev_xlim, prev_ylim = self._view if keep else (None, None)
        manual_y = keep and ax in self._controller.manual_y_axes
        self._trace_key = key

        t = np.arange(n, dtype=np.float64) / fs + off
        self._t = t
        ax.clear()
        for side in ("left", "bottom"):
            ax.spines[side].set_visible(True)
        self._marker_artists = []
        plot_line(ax, x, time_data=t, sampling_rate=fs, color=self._trace_color(), linewidth=0.6)
        step = max(1, n // MAX_OVERLAY_POINTS)
        if base is not None:
            ax.plot(t[::step], base[::step], color=BASELINE_COLOR, lw=0.9, label="baseline")
        spans = [(off + e["start_idx"] / fs, (e["end_idx"] - e["start_idx"]) / fs) for e in events]
        coll = ax.broken_barh(spans, (0, 1), transform=ax.get_xaxis_transform(),
                              facecolors=EVENT_COLOR, alpha=0.25, linewidth=0)
        coll.set_zorder(0.5)
        if self.rows:
            by_event = {}
            for r in self.rows:
                by_event.setdefault(r["event_id"], []).append(r)
            xs, ys = [], []
            for e in events:
                segs = by_event.get(e["id"])
                if segs:
                    a, b = self._step_xy(segs, e, base, pol, fs, off)
                    xs += a + [np.nan]
                    ys += b + [np.nan]
            if xs:
                ax.plot(xs, ys, color=IDEAL_COLOR, lw=1.2, label="steps")
        if base is not None or self.rows:
            ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=2, fontsize=8,
                      frameon=False, borderaxespad=0.1)
        ax.set_title("Trace", fontsize=10, loc="left")
        ax.set_xlabel("Time (s)", fontsize=9)
        ax.set_ylabel(self._ylabel(), fontsize=9)
        self._style(ax)

        ax.set_xlim(prev_xlim if keep else (t[0], t[-1]))
        if manual_y:
            ax.set_ylim(prev_ylim)
        ax.callbacks.connect("xlim_changed", self._on_trace_xlim_changed)
        ax.callbacks.connect("ylim_changed", lambda a: setattr(self, "_view", (a.get_xlim(), a.get_ylim())))
        self._controller.rebind_axes(ax, t[0], t[-1])
        if manual_y:
            self._controller.manual_y_axes.add(ax)
        self._apply_auto_y()
        self._view = (ax.get_xlim(), ax.get_ylim())
        self.toolbar.update()

    def _ylabel(self):
        d = self.detector
        ch = getattr(d.window(), "selected_channel", None) if d is not None else None
        return str(ch) if ch else "Current"

    def _trace_color(self):
        """曲线颜色跟随所选通道：电流蓝、电压橙（与主界面一致）"""
        d = self.detector
        return trace_color(getattr(d.window(), "selected_channel", None) if d is not None else None)

    def _apply_auto_y(self):
        ax = self.ax_trace
        if self._t is None or not self._controller.visualizer.is_auto_y(ax):
            return
        src = self._source()
        if src is None:
            return
        x, base, events, pol, fs, off, method = src
        x0, x1 = ax.get_xlim()
        rng = visible_range(x, fs, off, x0, x1)
        if rng is None:
            return
        lo, hi = rng
        for line in ax.get_lines():
            if line.get_label() not in ("baseline", "steps"):
                continue
            xd, yd = np.asarray(line.get_xdata(), float), np.asarray(line.get_ydata(), float)
            ok = np.isfinite(yd) & (xd >= min(x0, x1)) & (xd <= max(x0, x1))
            if ok.any():
                lo, hi = min(lo, float(yd[ok].min())), max(hi, float(yd[ok].max()))
        ax.set_ylim(padded_ylim(lo, hi))

    def _on_trace_xlim_changed(self, ax):
        try:
            self._apply_auto_y()
        except Exception as exc:
            print(f"Auto Y failed: {exc}")
        self._view = (ax.get_xlim(), ax.get_ylim())

    def _draw_event(self):
        """下方所选事件（原始数据坐标）+ 台阶；并在上方 trace 标出该事件。"""
        src = self._source()
        ax = self.ax_event
        ax.clear()
        for side in ("left", "bottom"):
            ax.spines[side].set_visible(True)
        if src is None:
            self.ev_canvas.draw_idle()
            return
        x, base, events, pol, fs, off, method = src
        if not events:
            return
        e, pos, n_ev = self._current_event(src)
        wins = event_windows(events, len(x), int(round(self.margin_spin.value() * 1e-3 * fs)))
        w = wins[events.index(e)]
        pad = max(w[1] - w[0], int(0.002 * fs)) // 2
        a, b = max(0, w[0] - pad), min(len(x), w[1] + pad)
        t = (np.arange(a, b) / fs + off) * 1e3
        ax.plot(t, x[a:b], color=self._trace_color(), lw=0.8)
        b_ref = float(np.median(base[w[0]:w[1]])) if base is not None else float(e["baseline"])
        if base is not None:
            ax.plot(t, base[a:b], color=BASELINE_COLOR, lw=0.9)
        for i, v in enumerate(self.levels):
            ax.axhline(b_ref + pol * v, color=level_color(i), lw=0.6, ls="--", alpha=0.7)
        t_s, t_e = (e["start_idx"] / fs + off) * 1e3, (e["end_idx"] / fs + off) * 1e3
        ax.axvspan(t_s, t_e, color=EVENT_COLOR, alpha=0.15, lw=0)
        segs = [r for r in self.rows if r["event_id"] == e["id"]]
        n_in = 0
        if segs:
            xs, ys = self._step_xy(segs, e, base, pol, fs, off, scale=1e3)
            n_in = len(xs) // 2
            ax.plot(xs, ys, color=IDEAL_COLOR, lw=1.6)
        ax.set_xlim(t[0], t[-1])
        ax.set_xlabel("Time (ms)", fontsize=9)
        ax.set_ylabel(self._ylabel(), fontsize=9)
        ax.set_title(f"Event {e['id'] + 1}" + (f": {n_in} steps" if segs else ""), fontsize=10, loc="left")
        self._style(ax)
        self.event_label.setText(f"Event {pos + 1} of {n_ev}")
        self.prev_btn.setEnabled(pos > 0)
        self.next_btn.setEnabled(pos < n_ev - 1)

        # 上方 trace：标出所选事件；不在当前视图内时平移过去（保持缩放宽度）
        for art in self._marker_artists:
            try:
                art.remove()
            except Exception:
                pass
        tr = self.ax_trace
        ts, te = e["start_idx"] / fs + off, e["end_idx"] / fs + off
        self._marker_artists = [tr.axvspan(ts, te, color=IDEAL_COLOR, alpha=0.35, lw=0),
                                tr.axvline(ts, color=IDEAL_COLOR, lw=1.0, alpha=0.8)]
        x0, x1 = tr.get_xlim()
        if te < x0 or ts > x1:
            half = (x1 - x0) / 2
            mid = (ts + te) / 2
            tr.set_xlim(mid - half, mid + half)
        self._layout(self.ev_fig)
        self.ev_canvas.draw_idle()

    def _on_canvas_press(self, event):
        if event.button == 1 and not getattr(event, "dblclick", False) and event.inaxes is self.ax_trace:
            self._click_px = (event.x, event.y)
        else:
            self._click_px = None

    def _on_canvas_release(self, event):
        """在上方 trace 左键单击（不拖动）选中所点位置的事件。"""
        press, self._click_px = self._click_px, None
        if press is None or event.button != 1 or event.xdata is None:
            return
        if self._controller.is_toolbar_active():
            return
        if abs(event.x - press[0]) > 3 or abs(event.y - press[1]) > 3:
            return
        src = self._source()
        if src is None:
            return
        x, base, events, pol, fs, off, method = src
        ids = self._event_ids()
        cands = [e for e in events if e["id"] in ids] if ids else events
        idx = (event.xdata - off) * fs
        x0, x1 = self.ax_trace.get_xlim()
        tol = abs(x1 - x0) * 0.005 * fs
        best, best_d = -1, None
        for k, e in enumerate(cands):
            d = 0.0 if e["start_idx"] <= idx < e["end_idx"] else min(abs(idx - e["start_idx"]),
                                                                      abs(idx - e["end_idx"]))
            if d <= tol and (best_d is None or d < best_d):
                best, best_d = k, d
        if best >= 0:
            self._event_pos = best
            self._draw_event()

    def _on_segment_selected(self):
        rows = self.segments_table.selectionModel().selectedRows()
        if not rows or not self.rows:
            return
        eid = self.rows[rows[0].row()]["event_id"]
        ids = self._event_ids()
        if eid in ids:
            self._event_pos = ids.index(eid)
            self._draw_event()

    def _layout(self, fig):
        try:
            fig.tight_layout(pad=1.0)
        except Exception:
            pass

    def _set_hist_visible(self, on):
        """收起 / 展开直方图；事件图占用剩下的空间。"""
        if self.hist_btn.isChecked() != on:
            self.hist_btn.blockSignals(True)
            self.hist_btn.setChecked(on)
            self.hist_btn.blockSignals(False)
        self.hist_panel.setVisible(on)
        self.hist_btn.setText("Hide histogram" if on else "Show histogram")
        if on:
            total = sum(self.plot_split.sizes()) or 600
            self.plot_split.setSizes([int(total * 0.4), total - int(total * 0.4)])

    def _update_buttons(self):
        has_src = self._source() is not None
        self.fit_btn.setEnabled(has_src and not (self._thread is not None and self._thread.isRunning()))
        self.ideal_btn.setEnabled(has_src and self.levels.size > 0)
        self.export_btn.setEnabled(bool(self.rows))
        self.del_level_btn.setEnabled(self.levels.size > 0)
        self.add_level_btn.setEnabled(has_src)

    # ------------------------------------------------------------------ 导出
    def export_csv(self):
        if not self.rows:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export segments", "segments.csv", "CSV (*.csv)")
        if not path:
            return
        import pandas as pd
        summ = level_summary(self.rows, self.levels)
        meta = {
            "levels": [float(v) for v in self.levels],
            "level_fit": None if self.fit is None else {
                "means": self.fit.means.tolist(), "sigmas": self.fit.sigmas.tolist(),
                "weights": self.fit.weights.tolist(), "bic_by_k": self.fit.bic_by_k},
            "min_dwell_ms": self.min_dwell_spin.value(),
            "margin_ms": self.margin_spin.value(),
            "accepted_only": self.accepted_check.isChecked(),
            "baseline_level": self.zero_check.isChecked(),
            "summary": summ,
            "transitions": transition_counts(self.rows, len(self.levels)).tolist(),
        }
        try:
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write("# NPA3 level analysis (segments). Amplitudes are deviations from baseline, data units.\n")
                fh.write("# censored = first/last segment of an event window; its dwell is incomplete.\n")
                for line in json.dumps(meta, ensure_ascii=False, indent=1).splitlines():
                    fh.write(f"# {line}\n")
                cols = ["event_id", "seg", "level", "level_value", "amplitude", "start_s", "dwell_s",
                        "prev_level", "next_level", "censored"]
                df = pd.DataFrame(self.rows)[cols]
                df["event_id"] += 1
                df.to_csv(fh, index=False)
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        QMessageBox.information(self, "Exported", f"{len(self.rows)} segments saved.\n"
                                "Header lines start with '#' (levels, fit, summary, transitions);\n"
                                "read with pandas.read_csv(path, comment='#').")

    def wait_for_thread(self, ms=5000):
        if self._thread is not None and self._thread.isRunning():
            self._thread.wait(ms)
