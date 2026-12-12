#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Nanopipette IV-Curve Fitter (v3.4 单窗口版)

布局：左 通道设置 + 原始数据 + I-V 图 | 右 结果 / 参数 / 曲线对比
流程：从主界面带入数据后自动对全范围做线性拟合；
      在原始数据图上拖动选择区间后自动对该区间重新拟合。
拟合 I = G·V + b，孔径估算默认使用 Perry 2016 式 3，也可使用小孔经验式。
"""

from gui.export_tools import choose_export_directory, export_array_csv, copy_text_to_clipboard
import os
from typing import Callable, NamedTuple
import numpy as np
from scipy import optimize

from gui.styles import ANALYSIS_CSS
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QComboBox, QPushButton, QWidget, QSplitter,
    QMessageBox, QCheckBox, QFormLayout, QFrame,
    QDoubleSpinBox, QListWidget, QListWidgetItem,
)
from PyQt6.QtCore import Qt, QSize

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar
from matplotlib.figure import Figure
from gui.plot_interaction import bind_navigation
from gui.analysis_window import AnalysisSourceTitle

from utils.config_manager import ConfigManager, get_voltage_gain, set_voltage_gain
from core.lda_recording import LdaRecording
from core.units import UNIT_SCALES, normalize_unit
from gui.channel_units import UnitChoice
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
    """Estimate tip inner diameter D = 2r_i (nm) for a truncated cone.

    Perry, Momotenko, Lazenby, Kang & Unwin, Characterization of Nanopipettes,
    Anal. Chem. 88 (2016), 5523–5530, DOI 10.1021/acs.analchem.6b01095,
    Method 2, Eq. (3): R = 1/(κπr_i tanθ) + 1/(4κr_i). The second term is
    one-sided access resistance (Hall, J. Gen. Physiol. 66 (1975), 531,
    DOI 10.1085/jgp.66.4.531).

    R_GOhm is resistance R in GΩ (1/G for conductance G in nS), kappa_Sm
    is solution conductivity κ in S/m, and cone_half_angle_deg is the inner
    half-angle θ in degrees. With R in Ω, tip inner radius r_i and D are in m.
    In D = (2/(κR))·(1/(π tanθ) + 1/4), the factor 1e9 converting GΩ to Ω
    in the denominator cancels the factor 1e9 converting m to nm.

    This geometric estimate is not a measurement. It is highly sensitive to θ
    and may be inaccurate if θ varies along the cone or at low ionic strength,
    where the long Debye length makes surface charge effects important.
    Invalid inputs return NaN.
    """
    if (not np.isfinite(R_GOhm) or R_GOhm <= 0 or
            not np.isfinite(kappa_Sm) or kappa_Sm <= 0 or
            not 0 < cone_half_angle_deg < 90):
        return np.nan
    theta = np.radians(cone_half_angle_deg)
    return 2.0 / (kappa_Sm * R_GOhm) * (1.0 / (np.pi * np.tan(theta)) + 0.25)


def calculate_empirical_pore_diameter(R_GOhm: float,
                                      kappa_Sm: float,
                                      cone_half_angle_deg: float) -> float:
    """Estimate D in nm from R in GΩ, κ in S/m and inner half-angle θ in degrees.

    The coefficient 4 is empirical for small pores and has no theoretical
    derivation. The ratio D_Perry / D_empirical = 1/2 + π tanθ / 8 depends
    only on θ. At 5°, the Perry estimate is about 53.4% of this estimate.
    Invalid inputs return NaN.
    """
    if (not np.isfinite(R_GOhm) or R_GOhm <= 0 or
            not np.isfinite(kappa_Sm) or kappa_Sm <= 0 or
            not 0 < cone_half_angle_deg < 90):
        return np.nan
    theta = np.radians(cone_half_angle_deg)
    return 4.0 / (kappa_Sm * R_GOhm * np.pi * np.tan(theta))


class _PoreModel(NamedTuple):
    name: str
    formula: str
    note: str
    calculate: Callable[[float, float, float], float]


_PORE_MODELS = {
    "perry": _PoreModel(
        "Perry 2016 (truncated cone + access)",
        "D = (2/(κR))·(1/(π tanθ) + 1/4)",
        "Perry 2016 Eq. 3. Geometric estimate only. Highly sensitive to θ and may be inaccurate "
        "if θ varies or at low ionic strength (long Debye length, surface charge effects).",
        calculate_pore_diameter,
    ),
    "empirical": _PoreModel(
        "Empirical (small pores)",
        "D = 4/(κRπ tanθ)",
        "Estimate using an empirical coefficient for small pores. The coefficient has no theoretical derivation.",
        calculate_empirical_pore_diameter,
    ),
}


def _pore_report(model, diameter_nm, reason=""):
    valid = np.isfinite(diameter_nm)
    diameter = f"{diameter_nm:.2f} nm" if valid else "n/a"
    radius = f"{diameter_nm / 2:.2f} nm" if valid else "n/a"
    explanation = f"  {reason}; diameter undefined.\n" if reason else ""
    return (
        f"  Diameter (estimate): {diameter}\n"
        f"  Radius (estimate): {radius}\n"
        f"{explanation}"
        f"  {model.note}\n"
    )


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
    def _fit_line(data, axis_data):
        """由拟合结果生成用于显示的拟合直线（显示单位）。"""
        v_fit = data["v_fit"]
        fit_v = np.array([v_fit.min(), v_fit.max()])
        G_nS, offset_nA = data["popt"]
        return fit_v / axis_data["v_scale"], (G_nS * fit_v + offset_nA) / axis_data["i_scale"]

    def show_curves(self, current, pinned):
        """
        current: {"name", "data"} 或 None —— 当前拟合（灰色数据点 + 橙色拟合线）
        pinned : [{"name", "data"}, ...]   —— 用于对比的已固定曲线（只画拟合线）
        """
        self.ax.clear()
        _style_axes(self.ax)
        # All saved fits use V and nA internally. A single pair of display scales
        # must apply to the live fit, every dashed line, and the axis labels.
        reference = current or (pinned[0] if pinned else None)
        axis_data = reference["data"] if reference else None
        v_unit = axis_data["v_unit"] if axis_data else "V"
        i_unit = axis_data["i_unit"] if axis_data else "nA"

        if current is not None:
            data = current["data"]
            idx = _thin(len(data["v_fit"]))
            self.ax.plot(data["v_fit"][idx] / data["v_scale"],
                         data["i_fit"][idx] / data["i_scale"],
                         linestyle="", marker="o", markersize=2.5,
                         markeredgecolor="none", color=DATA_POINT_COLOR,
                         alpha=0.55, label="Data")
            fv, fi = self._fit_line(data, axis_data)
            self.ax.plot(fv, fi, color=FIT_COLOR, linewidth=1.8, label="Fit", zorder=5)

        for k, curve in enumerate(pinned):
            fv, fi = self._fit_line(curve["data"], axis_data)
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
# Main dialog
# ---------------------------------------------------------------------------

class SimpleFitterDialog(AnalysisSourceTitle, QDialog):
    """Nanopipette IV-Curve Fitter — 单窗口，自动拟合。"""

    # unit -> scale factor to convert TO the working unit (V and nA)
    V_UNITS = {"V": 1.0, "mV": 1e-3}
    I_UNITS = {"nA": 1.0, "pA": 1e-3, "μA": 1e3,
               "fA": UNIT_SCALES["current"]["fA"] / UNIT_SCALES["current"]["nA"]}

    _SETTINGS_KEY = "fitter_settings"
    analysis_title = 'I-V Curve Fit'

    def __init__(self, parent=None, initial_folder=None):
        super().__init__(parent)
        self.set_source_name('No file loaded')
        self.resize(1220, 800)
        self.setStyleSheet(dialog_style())

        self._raw_data = None
        self._voltage_data = None  # always stored in V
        self._current_data = None  # always stored in nA
        self._selected_imin = None
        self._selected_imax = None
        self._current_folder = initial_folder or os.path.expanduser("~")
        self._current_title = "Data"
        self._config = ConfigManager()
        self._last_result_text = ""
        self._last_fit_data = None
        self._pinned_curves = []
        self._loading = True   # 构建界面 / 载入设置期间不触发自动保存和重绘

        self._build_ui()
        self._load_settings()
        self._update_pore_hint()
        self._loading = False

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setHandleWidth(9)

        splitter.addWidget(self._build_center())
        splitter.addWidget(self._build_side_panel())
        splitter.setSizes([880, 300])
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        root.addWidget(splitter)

    # ── Center: channels + plots + range ─────────────────────────────
    def _build_center(self):
        center = QWidget()
        lay = QVBoxLayout(center)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # 通道设置（一行，修改后自动保存为默认值）
        setup = QFrame()
        setup.setObjectName("plotCard")
        row = QHBoxLayout(setup)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(6)

        def separator():
            line = QFrame()
            line.setFrameShape(QFrame.Shape.VLine)
            row.addWidget(line)

        row.addWidget(QLabel("Voltage"))
        self._v_combo = QComboBox(); self._v_combo.setMinimumWidth(100)
        row.addWidget(self._v_combo, 1)
        self._v_unit = QComboBox()
        self._v_unit.addItems(list(self.V_UNITS.keys()))
        row.addWidget(self._v_unit)
        self._v_hint = QLabel()
        self._v_hint.hide()
        row.addWidget(self._v_hint)
        separator()
        row.addWidget(QLabel("Current"))
        self._i_combo = QComboBox(); self._i_combo.setMinimumWidth(100)
        row.addWidget(self._i_combo, 1)
        self._i_unit = QComboBox()
        self._i_unit.addItems(list(self.I_UNITS.keys()))
        row.addWidget(self._i_unit)
        self._i_hint = QLabel()
        self._i_hint.hide()
        row.addWidget(self._i_hint)
        separator()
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
        self._inv_v = QCheckBox("Invert V")
        self._inv_i = QCheckBox("Invert I")
        row.addWidget(self._inv_v)
        row.addWidget(self._inv_i)
        lay.addWidget(setup)
        self.channel_hint = QLabel()
        self.channel_hint.setProperty("role", "hint")
        lay.addWidget(self.channel_hint)

        self._v_choice = UnitChoice("V")
        self._i_choice = UnitChoice("nA")
        self._v_choice.bind(self._v_unit)
        self._i_choice.bind(self._i_unit)
        for combo in (self._v_combo, self._i_combo, self._v_unit, self._i_unit):
            combo.currentIndexChanged.connect(lambda _, c=combo: self._on_setup_changed(c))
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
        self._toolbar.setStyleSheet(ANALYSIS_CSS["toolbar"])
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
        side.setMinimumWidth(300)  # Keep the model name and inner half-cone label visible.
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
            name_lbl.setStyleSheet(ANALYSIS_CSS["muted"])
            value_lbl = QLabel("—")
            value_lbl.setStyleSheet(ANALYSIS_CSS["value"])
            value_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            value_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            unit_lbl = QLabel(unit)
            unit_lbl.setStyleSheet(ANALYSIS_CSS["muted"])
            grid.addWidget(name_lbl, r, 0)
            grid.addWidget(value_lbl, r, 1)
            grid.addWidget(unit_lbl, r, 2)
            self._value_labels[key] = value_lbl
        grid.setColumnStretch(1, 1)
        self._quality_lbl = QLabel("Load data in the main window, then reopen Curve Fit.")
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
        self._pore_model = QComboBox()
        self._pore_model.setAccessibleName("Pore diameter model")
        for key, model in _PORE_MODELS.items():
            self._pore_model.addItem(model.name, key)
        f.addRow(self._pore_model)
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
        f.addRow("Inner half-cone angle θ", self._theta)
        self._pore_formula = QLabel()
        self._pore_formula.setProperty("role", "hint")
        f.addRow(self._pore_formula)
        self._pore_model.currentIndexChanged.connect(self._update_pore_hint)
        self._pore_model.currentIndexChanged.connect(self._on_params_changed)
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
        self._remove_btn.setEnabled(False)
        self._export_btn.setEnabled(False)
        cmp_row.addWidget(self._remove_btn)
        cmp_row.addWidget(self._export_btn)
        lay.addLayout(cmp_row)
        return side

    # ------------------------------------------------------------------
    # Data loading
    # ------------------------------------------------------------------
    def set_data(self, context):
        if self._raw_data is not None:
            self._voltage_data = self._current_data = None
            self._selected_imin = self._selected_imax = None
            self._reset_results()
            self._range_lbl.clear()
            self._full_btn.setEnabled(False)
            # Keep comparison selections even if the new data cannot be fitted.
            self._refresh_iv_plot()
            self._canvas.ax_v.clear()
            self._canvas.ax_i.clear()
            self._canvas.draw_idle()
        self.context = context
        self.set_source_name(context.source_name)
        self._raw_data = context.data
        self._populate_combos(context.data)
        self._auto_plot()

    def _populate_combos(self, data):
        self._v_combo.blockSignals(True)
        self._i_combo.blockSignals(True)
        self._v_combo.clear()
        self._i_combo.clear()

        calibrated = isinstance(data, LdaRecording)
        s = self._config.config.get(self._SETTINGS_KEY, {})
        visible = self.context.defaults(data)
        voltage = next((c for c in visible if "volt" in c.lower()), visible[0]) if visible else None
        fallback = 1 if len(visible) > 1 and voltage == visible[0] else 0
        current = next((c for c in visible if "curr" in c.lower()), visible[fallback]) if visible else None
        for combo, units, guess, key in (
            (self._v_combo, self.V_UNITS, voltage, "v_channel"),
            (self._i_combo, self.I_UNITS, current, "i_channel"),
        ):
            combo.addItems(list(data))
            eligible = []
            for index, name in enumerate(data):
                if calibrated and self._known_unit(name) not in units:
                    combo.model().item(index).setEnabled(False)
                else:
                    eligible.append(name)
            choices = self.context.defaults(eligible)
            if s.get(key) in choices:
                guess = s[key]
            if choices:
                combo.setCurrentText(guess if guess in choices else choices[0])
            else:
                combo.setCurrentIndex(-1)
        self.describe_channels(self._v_combo, self._i_combo)
        self._v_combo.blockSignals(False)
        self._i_combo.blockSignals(False)
        self._loading = True
        if calibrated:
            self._v_gain.setValue(1.0)
        elif not self._v_gain.isEnabled():
            self._v_gain.setValue(get_voltage_gain())
        self._sync_units()
        for widget in (self._v_gain, self._v_unit, self._i_unit):
            widget.setEnabled(not calibrated)
        self._loading = False

    def _known_unit(self, name):
        info = self.context.channels.get(name)
        return normalize_unit(info.unit).replace("µ", "μ") if info else ""

    def _sync_units(self, changed=None):
        for channel, selector, hint, choice in (
            (self._i_combo, self._i_unit, self._i_hint, self._i_choice),
            (self._v_combo, self._v_unit, self._v_hint, self._v_choice),
        ):
            name = channel.currentText()
            unit = self._known_unit(name)
            known = selector.findText(unit) >= 0
            if changed is None or changed is channel:
                choice.show(selector, name, unit if known else "")
            mismatch = known and unit != selector.currentText()
            if mismatch:
                source = "Your" if self.context.channels[name].unit_source == "user" else "File"
                hint.setText(f"{source} unit: {unit}")
            hint.setVisible(mismatch)

    def _get_channel(self, data, combo):
        ch = combo.currentText()
        if isinstance(data, dict) and ch in data:
            return np.asarray(data[ch], dtype=float)
        if isinstance(data, np.ndarray):
            idx = int(ch.split(" ")[1]) - 1
            return (data[:, idx] if data.ndim > 1 else data).astype(float)
        return None

    def _on_setup_changed(self, changed=None):
        if self._loading:
            return
        if self._raw_data is not None:
            self._loading = True
            if isinstance(self._raw_data, LdaRecording):
                self._v_gain.setValue(1.0)
                self._sync_units()
            elif changed is not None:
                self._sync_units(changed)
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
            if not np.isfinite(G_nS):
                self._show_fit_problem("Fitted conductance is non-finite.")
                for label in self._value_labels.values():
                    label.setText("n/a")
                return
            G_err, b_err = np.sqrt(np.diag(pcov))

            residuals = i_fit - (G_nS * v_fit + offset_nA)
            ss_res = np.sum(residuals ** 2)
            ss_tot = np.sum((i_fit - i_fit.mean()) ** 2)
            r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
            rmse = np.sqrt((residuals ** 2).mean())
        except Exception as e:
            self._show_fit_problem(f"Fit failed: {e}")
            return
        if G_nS == 0:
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

    def _update_pore_hint(self):
        """模型说明在尚未载入数据时也要可见。"""
        key = self._pore_model.currentData()
        model = _PORE_MODELS[key]
        self._pore_formula.setText(model.formula)
        tooltip = f"{model.name}\n{model.formula}\n{model.note}"
        for widget in (self._pore_model, self._pore_formula, self._value_labels["d"]):
            widget.setToolTip(tooltip)
        source = " (Perry 2016)" if key == "perry" else ""
        self._theta.setToolTip(
            f"Enter the inner half-cone angle θ because using the outer angle is a major source of error{source}."
        )

    def _update_results(self):
        """按最近一次拟合结果、模型和当前的 κ、θ 重算孔径。"""
        d = self._last_fit_data
        if not d:
            return
        model = _PORE_MODELS[self._pore_model.currentData()]
        G_nS, offset_nA = d["popt"]
        i_scale, i_unit = d["i_scale"], d["i_unit"]

        R_GOhm = 1.0 / G_nS              # nS⁻¹ = GΩ
        kappa = self._kappa.value()      # S/m
        theta = self._theta.value()      # degrees
        D_nm = model.calculate(R_GOhm, kappa, theta)
        resistance = f"{R_GOhm:.4g}" if np.isfinite(R_GOhm) else "n/a"

        self._value_labels["g"].setText(f"{G_nS:.4g}")
        self._value_labels["r"].setText(resistance)
        self._value_labels["d"].setText(f"{D_nm:.2f}" if np.isfinite(D_nm) else "n/a")
        self._quality_lbl.setStyleSheet("")
        self._quality_lbl.setText(
            f"R² {d['r2']:.5f}   ·   RMSE {d['rmse'] / i_scale:.4g} {i_unit}   ·   "
            f"offset {offset_nA / i_scale:.4g} {i_unit}")

        det  = f"Linear Fit   I = G·V + b\n{'─'*42}\n"
        det += f"  Region    : {d['region']}\n"
        if d.get("v_gain", 1.0) != 1.0:
            det += f"  V gain    : recorded ÷ {d['v_gain']:g}\n"
        det += f"  G         : {G_nS:.5g} ± {d['G_err']:.2g} nS\n"
        det += f"  b         : {offset_nA/i_scale:.5g} ± {d['b_err']/i_scale:.2g} {i_unit}\n"
        det += f"  R²        : {d['r2']:.6f}\n"
        det += f"  RMSE      : {d['rmse']/i_scale:.4g} {i_unit}\n"
        det += f"\nPore Size   {model.name}\n  {model.formula}\n{'─'*42}\n"
        det += f"  R         : {resistance} GΩ\n"
        det += f"  κ         : {kappa:.3f} S/m\n"
        det += f"  θ         : {theta:.2f}°\n"
        det += _pore_report(model, D_nm, "negative conductance" if G_nS < 0 else "")
        self._last_result_text = det

    def _show_fit_problem(self, message):
        """拟合无法进行时，在结果区说明原因（不弹窗打断操作）。"""
        self._reset_results()
        self._quality_lbl.setStyleSheet(ANALYSIS_CSS["error"])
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
            "v_unit":       self._v_choice.fallback,
            "i_unit":       self._i_choice.fallback,
            "v_channel":    self._v_combo.currentText(),
            "i_channel":    self._i_combo.currentText(),
            "invert_v":     self._inv_v.isChecked(),
            "invert_i":     self._inv_i.isChecked(),
            "kappa":        self._kappa.value(),
            "theta":        self._theta.value(),
            "pore_model":   self._pore_model.currentData(),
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
        self._pore_model.setCurrentIndex(max(0, self._pore_model.findData(s.get("pore_model"))))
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
        selected = self._selected_pinned()
        self._remove_btn.setEnabled(bool(selected))
        self._export_btn.setEnabled(bool(selected))
        self._iv_canvas.show_curves(current, selected)

    def _pin_iv_curve(self):
        if not self._last_fit_data:
            return
        source = self.context.source_name if self.context.source_path else self._current_title
        base_name = os.path.splitext(source)[0]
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
        item.setToolTip(f"{self.context.source_path or source}\n{curve['text']}")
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
