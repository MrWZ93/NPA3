#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Nanopipette IV-Curve Fitter (v3.4 单窗口版)

布局：左 文件浏览 | 中 通道设置 + 原始数据 + I-V 图 | 右 结果 / 参数 / 曲线对比
流程：选文件（或从主界面带入数据）后自动对全范围做线性拟合；
      在原始数据图上拖动选择区间后自动对该区间重新拟合。
公式：I = G·V + b,  D = (4/κ) × (1 / (R·π·tanθ))
"""

from gui.export_tools import choose_export_directory, export_array_csv, copy_text_to_clipboard
import os
import numpy as np
from scipy import optimize

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QComboBox, QPushButton, QWidget, QSplitter,
    QMessageBox, QCheckBox, QFormLayout, QFrame,
    QDoubleSpinBox, QListWidget, QListWidgetItem,
    QLineEdit, QFileDialog, QApplication, QFileIconProvider, QStyle
)
from PyQt6.QtCore import Qt, QSize

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar
from matplotlib.figure import Figure
from gui.plot_interaction import bind_navigation
from gui.analysis_window import AnalysisSourceTitle

from core.data_processor import FileDataProcessor
from utils.config_manager import ConfigManager, get_voltage_gain, set_voltage_gain
from core.lda_recording import LdaRecording, channel_unit
from gui.styles import (UI, MAIN_PLOT_GRID_COLOR, CURRENT_COLOR as _CURRENT, VOLTAGE_COLOR as _VOLTAGE,
                        COMPARE_PALETTE, dialog_style, GESTURE_HINT_STYLE)

# 图上显示用的颜色
VOLTAGE_COLOR = _VOLTAGE                 # 橙（与主界面电压一致）
CURRENT_COLOR = _CURRENT                 # 蓝（与主界面电流一致）
FIT_COLOR = COMPARE_PALETTE[1]           # 紫：拟合线不用蓝/橙，避免与电流/电压混淆
DATA_POINT_COLOR = "#9aa3ad"
SPAN_COLOR = "#f2b84b"
PINNED_COLORS = [c for c in COMPARE_PALETTE if c != FIT_COLOR]

# I-V 散点图最多显示的点数（只影响显示，拟合始终使用全部数据点）
MAX_SCATTER_POINTS = 4000


# ---------------------------------------------------------------------------
# Pore size formula
# ---------------------------------------------------------------------------

def calculate_pore_diameter(R_GOhm: float,
                             kappa_Sm: float,
                             cone_half_angle_deg: float) -> float:
    """
    D = (4/κ) × (1 / (R·π·tanθ))
    R_GOhm   : resistance in GΩ  (= 1/G where G is in nS)
    kappa_Sm : solution conductivity in S/m
    cone_half_angle_deg: half cone angle in degrees
    With R in GΩ and κ in S/m the formula returns D directly in nm.
    """
    theta = np.radians(cone_half_angle_deg)
    return (4.0 / kappa_Sm) * (1.0 / (R_GOhm * np.pi * np.tan(theta)))


def _style_axes(ax):
    ax.grid(True, linestyle="-", linewidth=0.6, color=MAIN_PLOT_GRID_COLOR)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(UI["border_strong"])
    ax.tick_params(labelsize=9, colors=UI["muted"], length=3)


def _thin(n, limit=MAX_SCATTER_POINTS):
    """返回用于显示的等间隔下标（最多 limit 个）。"""
    if n <= limit:
        return np.arange(n)
    return np.linspace(0, n - 1, limit).astype(int)


# ---------------------------------------------------------------------------
# I-V canvas：当前拟合 + 已固定的对比曲线
# ---------------------------------------------------------------------------

class IVPlotCanvas(FigureCanvas):
    def __init__(self, parent=None):
        self.fig = Figure(figsize=(5, 4), dpi=100, tight_layout=True)
        self.fig.patch.set_facecolor(UI["surface"])
        self.ax = self.fig.add_subplot(111)
        super().__init__(self.fig)
        self.setParent(parent)
        self.interaction = None
        self.show_curves(None, [])

    @staticmethod
    def _fit_line(data):
        """由拟合结果生成用于显示的拟合直线（显示单位）。"""
        v_fit = data["v_fit"]
        fit_v = np.array([v_fit.min(), v_fit.max()])
        G_nS, offset_nA = data["popt"]
        return fit_v / data["v_scale"], (G_nS * fit_v + offset_nA) / data["i_scale"]

    def show_curves(self, current, pinned):
        """
        current: {"name", "data"} 或 None —— 当前拟合（灰色数据点 + 橙色拟合线）
        pinned : [{"name", "data"}, ...]   —— 用于对比的已固定曲线（只画拟合线）
        """
        self.ax.clear()
        _style_axes(self.ax)
        v_unit, i_unit = "V", "nA"

        if current is not None:
            data = current["data"]
            v_unit, i_unit = data["v_unit"], data["i_unit"]
            idx = _thin(len(data["v_fit"]))
            self.ax.plot(data["v_fit"][idx] / data["v_scale"],
                         data["i_fit"][idx] / data["i_scale"],
                         linestyle="", marker="o", markersize=2.5,
                         markeredgecolor="none", color=DATA_POINT_COLOR,
                         alpha=0.55, label="Data")
            fv, fi = self._fit_line(data)
            self.ax.plot(fv, fi, color=FIT_COLOR, linewidth=1.8, label="Fit", zorder=5)

        for k, curve in enumerate(pinned):
            data = curve["data"]
            if current is None:
                v_unit, i_unit = data["v_unit"], data["i_unit"]
            fv, fi = self._fit_line(data)
            self.ax.plot(fv, fi, color=PINNED_COLORS[k % len(PINNED_COLORS)],
                         linewidth=1.4, linestyle="--", label=curve["name"][:22], zorder=4)

        if current is None and not pinned:
            self.ax.text(0.5, 0.5, "No fit yet", ha="center", va="center",
                         transform=self.ax.transAxes, color=UI["muted"], fontsize=10)
        else:
            self.ax.legend(fontsize=8, loc="best", frameon=False)

        self.ax.set_xlabel(f"Voltage ({v_unit})", fontsize=10, color=UI["muted"])
        self.ax.set_ylabel(f"Current ({i_unit})", fontsize=10, color=UI["muted"])
        self.ax.set_title("I-V", fontsize=10, color=UI["text"], loc="left")
        self.interaction = bind_navigation(self, self.ax, previous=self.interaction)
        self.draw_idle()


# ---------------------------------------------------------------------------
# 原始数据 canvas（电压、电流随采样点序号），拖动选择拟合区间
# ---------------------------------------------------------------------------

class DataPlotCanvas(FigureCanvas):
    def __init__(self, parent=None, on_region_selected=None):
        self.fig = Figure(figsize=(6, 4), dpi=100, tight_layout=True)
        self.fig.patch.set_facecolor(UI["surface"])
        self.ax_v = self.fig.add_subplot(211)
        self.ax_i = self.fig.add_subplot(212, sharex=self.ax_v)
        super().__init__(self.fig)
        self.setParent(parent)
        self._spans = []
        self._region_patches = []
        self._on_region_selected = on_region_selected
        for ax in (self.ax_v, self.ax_i):
            _style_axes(ax)
        self.draw()

    def plot_data(self, voltage, current, v_label="Voltage (V)", i_label="Current (nA)", title="Data"):
        self.ax_v.clear()
        self.ax_i.clear()
        self._region_patches = []
        for ax in (self.ax_v, self.ax_i):
            _style_axes(ax)

        indices = np.arange(len(voltage))
        self.ax_v.plot(indices, voltage, color=VOLTAGE_COLOR, linewidth=0.9)
        self.ax_v.set_ylabel(v_label, fontsize=10, color=UI["muted"])
        self.ax_v.set_title(title, fontsize=10, color=UI["text"], loc="left")
        self.ax_v.tick_params(labelbottom=False)

        self.ax_i.plot(indices, current, color=CURRENT_COLOR, linewidth=0.9)
        self.ax_i.set_ylabel(i_label, fontsize=10, color=UI["muted"])
        self.ax_i.set_xlabel("Sample index  (Shift+drag to choose the fit range)",
                             fontsize=9, color=UI["muted"])
        self.draw()
        self._install_spans()

    def show_region(self, imin=None, imax=None):
        """在两个子图上标出当前拟合区间；传 None 表示全范围（不标）。"""
        for patch in self._region_patches:
            try:
                patch.remove()
            except Exception:
                pass
        self._region_patches = []
        if imin is not None and imax is not None:
            for ax in (self.ax_v, self.ax_i):
                self._region_patches.append(
                    ax.axvspan(imin, imax, color=SPAN_COLOR, alpha=0.18, zorder=0))
        self.draw_idle()

    def _install_spans(self):
        for controller in self._spans:
            controller.disconnect_events()
        # Shared X axes must undo together, including each axis's independent Y limits.
        self._spans = [bind_navigation(self, [self.ax_v, self.ax_i], self._on_region_selected,
                                      color=SPAN_COLOR, minspan=1)]


# ---------------------------------------------------------------------------
# File browser
# ---------------------------------------------------------------------------

class FileBrowserPanel(QWidget):
    SUPPORTED_EXTS = {".tdms", ".h5", ".hdf5", ".abf", ".csv"}

    def __init__(self, parent=None, on_file_selected=None, initial_folder=None):
        super().__init__(parent)
        self._on_file_selected = on_file_selected
        self._current_folder = initial_folder or os.path.expanduser("~")
        self._nav_history = {}
        self._processor = FileDataProcessor()

        provider = QFileIconProvider()
        self._folder_icon = provider.icon(QFileIconProvider.IconType.Folder)
        self._file_icon = provider.icon(QFileIconProvider.IconType.File)
        if self._folder_icon.isNull():
            self._folder_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        if self._file_icon.isNull():
            self._file_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon)

        self._build_ui()
        self._load_folder(self._current_folder)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 0, 0)
        title = QLabel("FILES")
        title.setProperty("role", "section")
        browse_btn = QPushButton("Browse…")
        browse_btn.setProperty("variant", "tool")
        browse_btn.clicked.connect(self._browse)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(browse_btn)
        layout.addLayout(header)

        self._folder_edit = QLineEdit()
        self._folder_edit.setReadOnly(True)
        layout.addWidget(self._folder_edit)

        self._list = QListWidget()
        self._list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._list.setIconSize(QSize(16, 16))
        self._list.itemClicked.connect(self._on_click)
        layout.addWidget(self._list, 1)

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Select Folder", self._current_folder)
        if folder:
            self._load_folder(folder)

    def _load_folder(self, path, highlight=None):
        self._current_folder = path
        self._folder_edit.setText(path)
        self._folder_edit.setToolTip(path)
        self._folder_edit.setCursorPosition(len(path))
        self._list.clear()

        parent = os.path.dirname(path)
        if parent != path:
            li = QListWidgetItem(self._folder_icon, "..")
            li.setData(Qt.ItemDataRole.UserRole, parent)
            li.setData(Qt.ItemDataRole.UserRole + 1, "parent")
            self._list.addItem(li)

        if highlight is None:
            highlight = self._nav_history.get(path)

        try:
            dirs, files = [], []
            for name in os.listdir(path):
                full = os.path.join(path, name)
                if os.path.isdir(full):
                    dirs.append((name, full))
                elif os.path.splitext(name)[1].lower() in self.SUPPORTED_EXTS:
                    files.append((name, full))

            for icon, entries in ((self._folder_icon, dirs), (self._file_icon, files)):
                for name, fp in sorted(entries, key=lambda x: x[0].lower()):
                    li = QListWidgetItem(icon, name)
                    li.setData(Qt.ItemDataRole.UserRole, fp)
                    li.setToolTip(fp)
                    self._list.addItem(li)
                    if highlight and fp == highlight:
                        self._list.setCurrentItem(li)
        except Exception as e:
            QMessageBox.warning(self, "Error", str(e))

    def _on_click(self, item):
        path = item.data(Qt.ItemDataRole.UserRole)
        if os.path.isdir(path):
            if item.data(Qt.ItemDataRole.UserRole + 1) != "parent":
                self._nav_history[self._current_folder] = path
            self._load_folder(path)
        elif os.path.isfile(path):
            if self._on_file_selected:
                self._on_file_selected(path, self._processor)


# ---------------------------------------------------------------------------
# Main dialog
# ---------------------------------------------------------------------------

class SimpleFitterDialog(AnalysisSourceTitle, QDialog):
    """Nanopipette IV-Curve Fitter — 单窗口，自动拟合。"""

    # unit -> scale factor to convert TO the working unit (V and nA)
    V_UNITS = {"V": 1.0, "mV": 1e-3}
    I_UNITS = {"nA": 1.0, "pA": 1e-3, "μA": 1e3}

    _SETTINGS_KEY = "fitter_settings"
    analysis_title = 'I-V Curve Fit'

    def __init__(self, parent=None, initial_folder=None):
        super().__init__(parent)
        self.set_source_name('No file loaded')
        self.resize(1320, 780)
        self.setStyleSheet(dialog_style())

        self._raw_data = None
        self._voltage_data = None  # always stored in V
        self._current_data = None  # always stored in nA
        self._selected_imin = None
        self._selected_imax = None
        self._initial_folder = initial_folder
        self._current_folder = initial_folder or os.path.expanduser("~")
        self._current_title = "Data"
        self._config = ConfigManager()
        self._last_result_text = ""
        self._last_fit_data = None
        self._pinned_curves = []
        self._loading = True   # 构建界面 / 载入设置期间不触发自动保存和重绘

        self._build_ui()
        self._load_settings()
        self._loading = False

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setHandleWidth(9)

        self._browser = FileBrowserPanel(
            parent=self,
            on_file_selected=self._on_file_selected,
            initial_folder=self._initial_folder)
        self._browser.setMinimumWidth(180)
        self._browser.setMaximumWidth(300)
        splitter.addWidget(self._browser)

        splitter.addWidget(self._build_center())
        splitter.addWidget(self._build_side_panel())
        splitter.setSizes([220, 800, 300])
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        root.addWidget(splitter)

    # ── Center: channels + plots + range ─────────────────────────────
    def _build_center(self):
        center = QWidget()
        lay = QVBoxLayout(center)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # 通道设置（一行，修改后自动保存为默认值）
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel("Voltage"))
        self._v_combo = QComboBox(); self._v_combo.setMinimumWidth(130)
        row.addWidget(self._v_combo, 1)
        self._v_unit = QComboBox()
        self._v_unit.addItems(list(self.V_UNITS.keys()))
        row.addWidget(self._v_unit)
        # 电压倍数因子：实际电压 = 记录值 ÷ 因子（与 Conductance 换算共用同一个设置）
        gain_lbl = QLabel("Gain ÷")
        gain_lbl.setToolTip("Voltage gain")
        row.addWidget(gain_lbl)
        self._v_gain = QDoubleSpinBox()
        self._v_gain.setRange(0.0001, 100000.0)
        self._v_gain.setDecimals(4)
        self._v_gain.setValue(1.0)
        self._v_gain.setMinimumWidth(96)
        self._v_gain.setToolTip("Voltage gain: actual voltage = recorded value ÷ this factor.\n"
                                "Example: Axopatch 200B 10 Vm output → 10.\n"
                                "Shared with the Conductance operation.")
        row.addWidget(self._v_gain)
        row.addSpacing(10)
        row.addWidget(QLabel("Current"))
        self._i_combo = QComboBox(); self._i_combo.setMinimumWidth(130)
        row.addWidget(self._i_combo, 1)
        self._i_unit = QComboBox()
        self._i_unit.addItems(list(self.I_UNITS.keys()))
        row.addWidget(self._i_unit)
        row.addSpacing(10)
        self._inv_v = QCheckBox("Invert V")
        self._inv_i = QCheckBox("Invert I")
        row.addWidget(self._inv_v)
        row.addWidget(self._inv_i)
        lay.addLayout(row)

        for combo in (self._v_combo, self._i_combo, self._v_unit, self._i_unit):
            combo.currentIndexChanged.connect(lambda _: self._on_setup_changed())
        self._v_gain.valueChanged.connect(lambda _: self._on_setup_changed())
        self._inv_v.toggled.connect(lambda _: self._on_setup_changed())
        self._inv_i.toggled.connect(lambda _: self._on_setup_changed())

        # 图：左 原始数据，右 I-V
        card = QFrame()
        card.setObjectName("plotCard")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(6, 4, 6, 6)
        card_lay.setSpacing(0)

        self._canvas = DataPlotCanvas(parent=self, on_region_selected=self._on_span)
        self._iv_canvas = IVPlotCanvas(parent=self)
        self._toolbar = NavigationToolbar(self._canvas, self)
        self._toolbar.setIconSize(QSize(16, 16))
        self._toolbar.setStyleSheet(f"QToolBar {{ background-color: {UI['surface']}; }}")
        card_lay.addWidget(self._toolbar)

        plots = QSplitter(Qt.Orientation.Horizontal)
        plots.setHandleWidth(7)
        plots.addWidget(self._canvas)
        plots.addWidget(self._iv_canvas)
        plots.setSizes([520, 380])
        card_lay.addWidget(plots, 1)
        hint = QLabel("Raw data - Shift+drag: select fit range | Right-drag: zoom | Double-click: reset")
        hint.setObjectName("raw_data_gesture_hint")
        hint.setStyleSheet(GESTURE_HINT_STYLE)
        hint.setWordWrap(True)
        card_lay.addWidget(hint)
        lay.addWidget(card, 1)

        # 拟合区间
        range_row = QHBoxLayout()
        range_row.setSpacing(8)
        self._range_lbl = QLabel("Fit range: —")
        self._range_lbl.setProperty("role", "hint")
        range_row.addWidget(self._range_lbl, 1)
        self._full_btn = QPushButton("Use Full Range")
        self._full_btn.setToolTip("Clear the selected range and fit all data points")
        self._full_btn.setEnabled(False)
        self._full_btn.clicked.connect(self._use_full_range)
        range_row.addWidget(self._full_btn)
        lay.addLayout(range_row)
        return center

    # ── Right: results, parameters, comparison ───────────────────────
    def _build_side_panel(self):
        side = QWidget()
        side.setMinimumWidth(270)
        side.setMaximumWidth(360)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        def section(text):
            lbl = QLabel(text)
            lbl.setProperty("role", "section")
            lbl.setContentsMargins(2, 4, 0, 0)
            return lbl

        # 结果
        lay.addWidget(section("RESULT"))
        result_card = QFrame()
        result_card.setObjectName("plotCard")
        grid = QGridLayout(result_card)
        grid.setContentsMargins(12, 10, 12, 10)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        self._value_labels = {}
        for r, (key, name, unit) in enumerate([
                ("g", "Conductance", "nS"),
                ("r", "Resistance", "GΩ"),
                ("d", "Pore diameter", "nm")]):
            name_lbl = QLabel(name)
            name_lbl.setStyleSheet(f"color: {UI['muted']};")
            value_lbl = QLabel("—")
            value_lbl.setStyleSheet("font-size: 18px; font-weight: 600;")
            value_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            value_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            unit_lbl = QLabel(unit)
            unit_lbl.setStyleSheet(f"color: {UI['muted']};")
            grid.addWidget(name_lbl, r, 0)
            grid.addWidget(value_lbl, r, 1)
            grid.addWidget(unit_lbl, r, 2)
            self._value_labels[key] = value_lbl
        grid.setColumnStretch(1, 1)
        self._quality_lbl = QLabel("Load a file to fit.")
        self._quality_lbl.setProperty("role", "hint")
        self._quality_lbl.setWordWrap(True)
        self._quality_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(self._quality_lbl, 3, 0, 1, 3)
        lay.addWidget(result_card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self._copy_btn = QPushButton("Copy Results")
        self._copy_btn.setToolTip("Copy the full fit report to the clipboard")
        self._copy_btn.setEnabled(False)
        self._copy_btn.clicked.connect(self._copy_results)
        self._pin_btn = QPushButton("Pin for Comparison")
        self._pin_btn.setProperty("variant", "primary")
        self._pin_btn.setToolTip("Keep this fit in the comparison list below")
        self._pin_btn.setEnabled(False)
        self._pin_btn.clicked.connect(self._pin_iv_curve)
        btn_row.addWidget(self._copy_btn)
        btn_row.addWidget(self._pin_btn)
        lay.addLayout(btn_row)

        # 纳米孔参数（修改后立即重新计算孔径，并自动保存）
        lay.addWidget(section("NANOPORE PARAMETERS"))
        form_card = QFrame()
        form_card.setObjectName("plotCard")
        f = QFormLayout(form_card)
        f.setContentsMargins(12, 10, 12, 10)
        f.setSpacing(6)
        self._kappa = QDoubleSpinBox()
        self._kappa.setRange(0.001, 200)
        self._kappa.setValue(10.5)
        self._kappa.setDecimals(3)
        self._kappa.setSuffix(" S/m")
        f.addRow("Conductivity κ", self._kappa)
        self._theta = QDoubleSpinBox()
        self._theta.setRange(0.1, 89.9)
        self._theta.setValue(5.0)
        self._theta.setDecimals(2)
        self._theta.setSuffix(" °")
        f.addRow("Half cone angle θ", self._theta)
        note = QLabel("D = (4/κ) · 1/(R·π·tan θ)")
        note.setProperty("role", "hint")
        f.addRow(note)
        self._kappa.valueChanged.connect(lambda _: self._on_params_changed())
        self._theta.valueChanged.connect(lambda _: self._on_params_changed())
        lay.addWidget(form_card)

        # 对比
        lay.addWidget(section("COMPARISON"))
        self._list = QListWidget()
        self._list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self._list.setToolTip("Selected curves are drawn on the I-V plot (dashed lines)")
        self._list.itemSelectionChanged.connect(self._refresh_iv_plot)
        lay.addWidget(self._list, 1)

        cmp_row = QHBoxLayout()
        cmp_row.setSpacing(6)
        self._remove_btn = QPushButton("Remove")
        self._remove_btn.clicked.connect(self._delete_selected)
        self._export_btn = QPushButton("Export CSV…")
        self._export_btn.setToolTip("Export the data points of the selected curves")
        self._export_btn.clicked.connect(self._export_data)
        cmp_row.addWidget(self._remove_btn)
        cmp_row.addWidget(self._export_btn)
        lay.addLayout(cmp_row)
        return side

    # ------------------------------------------------------------------
    # Data loading
    # ------------------------------------------------------------------
    def set_data(self, data):
        """Called by main window on open."""
        self._raw_data = data
        self._populate_combos(data)
        self._auto_plot()

    def _populate_combos(self, data):
        self._v_combo.blockSignals(True)
        self._i_combo.blockSignals(True)
        self._v_combo.clear()
        self._i_combo.clear()

        if data is None:
            self._v_combo.blockSignals(False)
            self._i_combo.blockSignals(False)
            return

        if isinstance(data, dict):
            # "Time" 是时间轴，不是电压/电流通道
            channels = [k for k in data.keys() if str(k).lower() != "time"] or list(data.keys())
        else:
            channels = [f"Channel {i+1}"
                        for i in range(data.shape[1] if
                                       isinstance(data, np.ndarray) and
                                       data.ndim > 1 else 1)]

        calibrated = isinstance(data, LdaRecording)
        if calibrated:
            self._v_combo.addItems([c for c in channels if channel_unit(c) in self.V_UNITS])
            self._i_combo.addItems([c for c in channels if channel_unit(c) in self.I_UNITS])
        else:
            self._v_combo.addItems(channels)
            self._i_combo.addItems(channels)

        # 默认按通道名猜测，否则按顺序取前两个
        lowered = [str(c).lower() for c in channels]
        v_guess = next((i for i, c in enumerate(lowered) if "volt" in c), 0)
        i_guess = next((i for i, c in enumerate(lowered) if "curr" in c),
                       1 if len(channels) >= 2 and v_guess == 0 else 0)
        self._v_combo.setCurrentIndex(0 if calibrated else v_guess)
        self._i_combo.setCurrentIndex(0 if calibrated else i_guess)

        # 上次保存的通道选择优先
        s = self._config.config.get(self._SETTINGS_KEY, {})
        if s.get("v_channel") in channels:
            self._v_combo.setCurrentText(s["v_channel"])
        if s.get("i_channel") in channels:
            self._i_combo.setCurrentText(s["i_channel"])

        self._v_combo.blockSignals(False)
        self._i_combo.blockSignals(False)
        self._loading = True
        if calibrated:
            self._set_calibrated_units()
        elif not self._v_gain.isEnabled():
            self._v_gain.setValue(get_voltage_gain())
            self._v_unit.setCurrentText(s.get("v_unit", "V"))
            self._i_unit.setCurrentText(s.get("i_unit", "nA"))
        for widget in (self._v_gain, self._v_unit, self._i_unit):
            widget.setEnabled(not calibrated)
        self._loading = False

    def _set_calibrated_units(self):
        self._v_unit.setCurrentText(channel_unit(self._v_combo.currentText()))
        self._i_unit.setCurrentText(channel_unit(self._i_combo.currentText()))
        self._v_gain.setValue(1.0)

    def _get_channel(self, data, combo):
        ch = combo.currentText()
        if isinstance(data, dict) and ch in data:
            return np.asarray(data[ch], dtype=float)
        if isinstance(data, np.ndarray):
            idx = int(ch.split(" ")[1]) - 1
            return (data[:, idx] if data.ndim > 1 else data).astype(float)
        return None

    def _on_file_selected(self, file_path, processor):
        ok, data, info = processor.load_file(file_path)
        if ok:
            self._raw_data = data
            self._current_folder = os.path.dirname(file_path)
            self._populate_combos(data)
            self._auto_plot(title=os.path.basename(file_path))
            self.set_source_name(os.path.basename(file_path))
        else:
            QMessageBox.warning(self, "Load Error",
                                info.get("Error", "Unknown error"))

    def _on_setup_changed(self):
        if self._loading:
            return
        if isinstance(self._raw_data, LdaRecording):
            self._loading = True
            self._set_calibrated_units()
            self._loading = False
        self._save_settings()
        self._auto_plot()

    def _auto_plot(self, title=None):
        """按当前通道/单位设置重画原始数据，并对全范围自动拟合。"""
        if self._raw_data is None:
            return
        if title is not None:
            self._current_title = title

        v = self._get_channel(self._raw_data, self._v_combo)
        i = self._get_channel(self._raw_data, self._i_combo)
        if v is None or i is None:
            return
        if len(v) != len(i):
            self._show_fit_problem("Voltage and current channels have different lengths.")
            return

        if self._inv_v.isChecked(): v = -v
        if self._inv_i.isChecked(): i = -i

        # Apply unit scaling → always store V and nA internally
        v_scale = self.V_UNITS.get(self._v_unit.currentText(), 1.0)
        i_scale = self.I_UNITS.get(self._i_unit.currentText(), 1.0)
        v = v * v_scale / self._v_gain.value()  # convert to V, 并除以倍数因子得到实际电压
        i = i * i_scale  # convert to nA

        self._voltage_data = v
        self._current_data = i
        self._selected_imin = self._selected_imax = None

        self._canvas.plot_data(
            v / v_scale, i / i_scale,
            v_label=f"Voltage ({self._v_unit.currentText()})",
            i_label=f"Current ({self._i_unit.currentText()})",
            title=self._current_title)
        self._perform_fit()

    # ------------------------------------------------------------------
    # Fit range
    # ------------------------------------------------------------------
    def _on_span(self, imin, imax):
        if self._voltage_data is None:
            return
        idx_min = max(0, int(np.ceil(imin)))
        idx_max = min(len(self._voltage_data) - 1, int(np.floor(imax)))
        if idx_max - idx_min + 1 < 3:
            return
        self._selected_imin = idx_min
        self._selected_imax = idx_max
        self._perform_fit()

    def _use_full_range(self):
        self._selected_imin = self._selected_imax = None
        self._perform_fit()

    # ------------------------------------------------------------------
    # Fitting
    # ------------------------------------------------------------------
    def _perform_fit(self):
        """对当前区间（未选择时为全范围）做线性拟合 I = G·V + b。"""
        if self._voltage_data is None:
            return

        v, i = self._voltage_data, self._current_data  # V and nA
        use_selection = self._selected_imin is not None

        if use_selection:
            v_fit = v[self._selected_imin: self._selected_imax + 1]
            i_fit = i[self._selected_imin: self._selected_imax + 1]
            region_str = f"Indices [{self._selected_imin} → {self._selected_imax}]"
            self._range_lbl.setText(
                f"Fit range: samples {self._selected_imin} → {self._selected_imax} "
                f"({len(v_fit)} points)")
            self._canvas.show_region(self._selected_imin, self._selected_imax)
        else:
            v_fit, i_fit = v, i
            region_str = "full range"
            self._range_lbl.setText(f"Fit range: all {len(v)} points")
            self._canvas.show_region(None, None)
        self._full_btn.setEnabled(use_selection)

        finite = np.isfinite(v_fit) & np.isfinite(i_fit)
        v_fit, i_fit = v_fit[finite], i_fit[finite]
        if len(v_fit) < 3:
            self._show_fit_problem("Fewer than 3 valid points in the fit range.")
            return
        if np.ptp(v_fit) == 0:
            self._show_fit_problem(
                "Voltage is constant in the fit range, so a slope cannot be fitted. "
                "Check the Voltage channel or choose a range where the voltage is swept.")
            return

        try:
            popt, pcov = optimize.curve_fit(
                lambda x, g, b: g * x + b, v_fit, i_fit)
            G_nS, offset_nA = popt  # G in nS (I[nA]/V[V])
            G_err, b_err = np.sqrt(np.diag(pcov))

            residuals = i_fit - (G_nS * v_fit + offset_nA)
            ss_res = np.sum(residuals ** 2)
            ss_tot = np.sum((i_fit - i_fit.mean()) ** 2)
            r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
            rmse = np.sqrt((residuals ** 2).mean())
        except Exception as e:
            self._show_fit_problem(f"Fit failed: {e}")
            return
        if G_nS == 0 or not np.isfinite(G_nS):
            self._show_fit_problem("Fitted conductance is zero; resistance is undefined.")
            return

        self._last_fit_data = {
            "v_fit": v_fit,
            "i_fit": i_fit,
            "popt": popt,
            "v_unit": self._v_unit.currentText(),
            "i_unit": self._i_unit.currentText(),
            "v_scale": self.V_UNITS.get(self._v_unit.currentText(), 1.0),
            "i_scale": self.I_UNITS.get(self._i_unit.currentText(), 1.0),
            # 以下用于参数改变时重新生成报告，不参与绘图/导出
            "G_err": G_err, "b_err": b_err, "r2": r2, "rmse": rmse,
            "region": region_str, "v_gain": self._v_gain.value(),
        }
        self._update_results()
        self._copy_btn.setEnabled(True)
        self._pin_btn.setEnabled(True)
        self._refresh_iv_plot()

    def _update_results(self):
        """由最近一次拟合结果和当前的 κ、θ 更新数值显示和报告文本。"""
        d = self._last_fit_data
        if not d:
            return
        G_nS, offset_nA = d["popt"]
        i_scale, i_unit = d["i_scale"], d["i_unit"]

        R_GOhm = 1.0 / G_nS              # nS⁻¹ = GΩ
        kappa = self._kappa.value()      # S/m
        theta = self._theta.value()      # degrees
        # D = (4/κ) (1/(R·π·tanθ))  → nm when R in GΩ, κ in S/m
        D_nm = calculate_pore_diameter(R_GOhm, kappa, theta)

        self._value_labels["g"].setText(f"{G_nS:.4g}")
        self._value_labels["r"].setText(f"{R_GOhm:.4g}")
        self._value_labels["d"].setText(f"{D_nm:.2f}")
        self._quality_lbl.setStyleSheet("")
        self._quality_lbl.setText(
            f"R² {d['r2']:.5f}   ·   RMSE {d['rmse'] / i_scale:.4g} {i_unit}   ·   "
            f"offset {offset_nA / i_scale:.4g} {i_unit}")

        det  = f"Linear Fit   I = G·V + b\n{'─'*42}\n"
        det += f"  Region    : {d['region']}\n"
        if d.get("v_gain", 1.0) != 1.0:
            det += f"  V gain    : recorded ÷ {d['v_gain']:g}\n"
        det += f"  G         : {G_nS:.5g} ± {d['G_err']:.2g} nS  ({i_unit}/V)\n"
        det += f"  b         : {offset_nA/i_scale:.5g} ± {d['b_err']/i_scale:.2g} {i_unit}\n"
        det += f"  R²        : {d['r2']:.6f}\n"
        det += f"  RMSE      : {d['rmse']/i_scale:.4g} {i_unit}\n"
        det += f"\nPore Size   D = (4/κ) (1/(R·π·tanθ))\n{'─'*42}\n"
        det += f"  R         : {R_GOhm:.4g} GΩ\n"
        det += f"  κ         : {kappa:.3f} S/m\n"
        det += f"  θ         : {theta:.2f}°\n"
        det += f"  Diameter  : {D_nm:.2f} nm\n"
        det += f"  Radius    : {D_nm/2:.2f} nm\n"
        self._last_result_text = det

    def _show_fit_problem(self, message):
        """拟合无法进行时，在结果区说明原因（不弹窗打断操作）。"""
        self._reset_results()
        self._quality_lbl.setStyleSheet("color: #b3372f;")
        self._quality_lbl.setText(message)
        self._refresh_iv_plot()

    def _on_params_changed(self):
        if self._loading:
            return
        self._save_settings()
        self._update_results()

    # ------------------------------------------------------------------
    # Settings persistence（修改即保存，不需要手动点保存）
    # ------------------------------------------------------------------
    def _settings_dict(self) -> dict:
        return {
            "v_unit":       self._v_unit.currentText(),
            "i_unit":       self._i_unit.currentText(),
            "v_channel":    self._v_combo.currentText(),
            "i_channel":    self._i_combo.currentText(),
            "invert_v":     self._inv_v.isChecked(),
            "invert_i":     self._inv_i.isChecked(),
            "kappa":        self._kappa.value(),
            "theta":        self._theta.value(),
        }

    def _save_settings(self):
        settings = self._settings_dict()
        previous = self._config.config.get(self._SETTINGS_KEY, {})
        # 还没有载入数据时通道下拉框是空的，不要用空值覆盖已保存的通道
        for key in ("v_channel", "i_channel"):
            if not settings[key] and previous.get(key):
                settings[key] = previous[key]
        if isinstance(self._raw_data, LdaRecording):
            for key in ("v_unit", "i_unit", "v_channel", "i_channel"):
                settings.pop(key)
                if key in previous:
                    settings[key] = previous[key]
        else:
            set_voltage_gain(self._v_gain.value())
        self._config.update_config(self._SETTINGS_KEY, settings)

    def _load_settings(self):
        self._v_gain.setValue(get_voltage_gain())
        s = self._config.config.get(self._SETTINGS_KEY)
        if not s:
            return
        if s.get("v_unit") in self.V_UNITS:
            self._v_unit.setCurrentText(s["v_unit"])
        if s.get("i_unit") in self.I_UNITS:
            self._i_unit.setCurrentText(s["i_unit"])
        if "kappa" in s:
            self._kappa.setValue(s["kappa"])
        if "theta" in s:
            self._theta.setValue(s["theta"])
        if "invert_v" in s:
            self._inv_v.setChecked(s["invert_v"])
        if "invert_i" in s:
            self._inv_i.setChecked(s["invert_i"])

    # ------------------------------------------------------------------
    # Results / comparison
    # ------------------------------------------------------------------
    def _reset_results(self):
        for lbl in self._value_labels.values():
            lbl.setText("—")
        self._quality_lbl.setStyleSheet("")
        self._quality_lbl.setText("")
        self._last_result_text = ""
        self._last_fit_data = None
        self._copy_btn.setEnabled(False)
        self._pin_btn.setEnabled(False)

    def _copy_results(self):
        if self._last_result_text:
            copy_text_to_clipboard(self._last_result_text)
            self._quality_lbl.setToolTip("Copied to clipboard")
            self._copy_btn.setText("Copied")
            from PyQt6.QtCore import QTimer
            if not hasattr(self, '_copy_feedback_timer'):
                # The button owns the timer, so deleting the dialog cancels feedback.
                self._copy_feedback_timer = QTimer(self._copy_btn)
                self._copy_feedback_timer.setSingleShot(True)
                self._copy_feedback_timer.timeout.connect(
                    lambda: self._copy_btn.setText("Copy Results"))
            self._copy_feedback_timer.start(1200)

    def _selected_pinned(self):
        return [item.data(Qt.ItemDataRole.UserRole) for item in self._list.selectedItems()]

    def _refresh_iv_plot(self):
        current = None
        if self._last_fit_data:
            current = {"name": self._current_title, "data": self._last_fit_data}
        self._iv_canvas.show_curves(current, self._selected_pinned())

    def _pin_iv_curve(self):
        if not self._last_fit_data:
            return
        base_name = os.path.splitext(self._current_title)[0]
        existing = {c["name"] for c in self._pinned_curves}
        idx = 1
        while f"{base_name}_{idx}" in existing:
            idx += 1
        G_nS = self._last_fit_data["popt"][0]
        curve = {"name": f"{base_name}_{idx}",
                 "text": self._last_result_text,
                 "data": dict(self._last_fit_data)}
        self._pinned_curves.append(curve)
        item = QListWidgetItem(f"{curve['name']}   ·   {G_nS:.4g} nS")
        item.setToolTip(curve["text"])
        item.setData(Qt.ItemDataRole.UserRole, curve)
        self._list.addItem(item)
        item.setSelected(True)

    def _delete_selected(self):
        for item in self._list.selectedItems():
            curve = item.data(Qt.ItemDataRole.UserRole)
            if curve in self._pinned_curves:
                self._pinned_curves.remove(curve)
            self._list.takeItem(self._list.row(item))
        self._refresh_iv_plot()

    def _export_data(self):
        selected_items = self._list.selectedItems()
        if not selected_items:
            QMessageBox.information(
                self, "Nothing Selected",
                "Pin a fit first, then select it in the comparison list to export.")
            return

        folder = choose_export_directory(self, "Select Export Folder", self._current_folder)
        if not folder:
            return

        exported = 0
        for item in selected_items:
            curve = item.data(Qt.ItemDataRole.UserRole)
            name = curve["name"]
            data = curve["data"]
            fname = os.path.join(folder, f"{name}.csv")
            try:
                # 按表头标注的单位导出（内部以 V / nA 存储）
                arr = np.column_stack((data["v_fit"] / data["v_scale"],
                                       data["i_fit"] / data["i_scale"]))
                header = f"Voltage ({data['v_unit']}),Current ({data['i_unit']})"
                export_array_csv(fname, arr, header=header)
                exported += 1
            except Exception as e:
                QMessageBox.warning(self, "Export Error", f"Failed to export {name}:\n{e}")

        QMessageBox.information(self, "Export Complete", f"Exported {exported} curves to {folder}")
