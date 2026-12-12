#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Fit Info Panel - 拟合结果面板

结构（从上到下）：
- 标题行：Copy（按设置复制表格，可直接粘贴到 Excel）+ ⚙（选择复制哪些列、是否带表头等，设置会保存）
- Baseline：I₀ 与 σ₀、来源；Auto / Window… / Cursor / Lock；手动输入 "I₀" 或 "I₀ ± σ₀"；相对坐标开关
- 拟合表格：G# / μ / σ / Δ / Δ std（Δ = μ − I₀，Δ std = √(σ² + σ₀²)）
- Delete Selected / Hide Labels
- Details：所选拟合的全部数值（含 μ 与 Δ 的标准误差）

为兼容其它模块，保留 fit_list（count / item(i).data(UserRole) / clear）、info_label、stats_label。
"""

import logging
from gui.export_tools import copy_text_to_clipboard
from gui.styles import button_css
from gui.styles import ANALYSIS_CSS
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QGridLayout,
                            QPushButton, QAbstractItemView, QMenu, QDialog, QFormLayout,
                            QDoubleSpinBox, QGroupBox, QFrame, QToolButton, QLineEdit,
                            QApplication, QTableWidget, QTableWidgetItem, QHeaderView,
                            QCheckBox, QWidgetAction, QSizePolicy)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QBrush, QFont, QAction

from .baseline import HistogramBaseline, fit_mu_se

logger = logging.getLogger(__name__)

USER_ROLE = Qt.ItemDataRole.UserRole

# 可复制的列：键 → (表头, 取值函数)
COPY_FIELDS = [
    ("fit_index", "Fit"),
    ("amp", "Amplitude"),
    ("mu", "mu"),
    ("mu_se", "mu SE"),
    ("sigma", "sigma"),
    ("fwhm", "FWHM"),
    ("delta", "delta"),
    ("delta_std", "delta std"),
    ("delta_se", "delta SE"),
    ("range", "range"),
]
COPY_FIELD_LABELS = {
    "fit_index": "Fit #",
    "amp": "Amplitude",
    "mu": "μ",
    "mu_se": "SE of μ",
    "sigma": "σ",
    "fwhm": "FWHM",
    "delta": "Δ (μ − I₀)",
    "delta_std": "Δ std  √(σ²+σ₀²)",
    "delta_se": "SE of Δ",
    "range": "Fit range (min, max)",
}
DEFAULT_COPY_SETTINGS = {
    "fields": ["mu", "sigma", "delta", "delta_std"],
    "header": False,
    "baseline_row": True,
    "selected_only": False,
}
SETTINGS_KEY = "histogram_copy"


def _num(v, fmt="{:.4f}"):
    return "—" if v is None else fmt.format(v)


class _Row:
    """兼容旧 QListWidgetItem 接口：item.data(UserRole) 返回该拟合的数据字典"""

    def __init__(self, data):
        self._data = data

    def data(self, role=USER_ROLE):
        return self._data if role == USER_ROLE else None

    def setData(self, role, value):
        if role == USER_ROLE:
            self._data = value


class _FitListAdapter:
    """兼容旧代码中的 fit_info_panel.fit_list（count / item / clear）"""

    def __init__(self, panel):
        self._panel = panel

    def count(self):
        return len(self._panel.rows)

    def item(self, i):
        return _Row(self._panel.rows[i]) if 0 <= i < len(self._panel.rows) else None

    def clear(self):
        self._panel.clear_all_fits()


class FitEditDialog(QDialog):
    """拟合参数编辑对话框"""
    
    def __init__(self, fit_data, parent=None):
        super(FitEditDialog, self).__init__(parent)
        self.setWindowTitle("Edit Fit Parameters")
        self.resize(350, 200)
        
        # 存储初始数据
        self.fit_data = fit_data
        
        # 创建布局
        layout = QVBoxLayout(self)
        
        # 参数编辑区
        param_group = QGroupBox("Parameters")
        form_layout = QFormLayout(param_group)
        
        # 振幅
        self.amp_spin = QDoubleSpinBox()
        self.amp_spin.setRange(0.1, 1000000)
        self.amp_spin.setDecimals(2)
        self.amp_spin.setValue(fit_data['amp'])
        form_layout.addRow("Amplitude:", self.amp_spin)
        
        # 峰位置
        self.mu_spin = QDoubleSpinBox()
        self.mu_spin.setRange(-1000000, 1000000)
        self.mu_spin.setDecimals(4)
        self.mu_spin.setValue(fit_data['mu'])
        form_layout.addRow("Peak position (μ):", self.mu_spin)
        
        # Sigma
        self.sigma_spin = QDoubleSpinBox()
        self.sigma_spin.setRange(0.0001, 1000000)
        self.sigma_spin.setDecimals(4)
        self.sigma_spin.setValue(fit_data['sigma'])
        form_layout.addRow("Sigma (σ):", self.sigma_spin)
        
        # FWHM（只读，自动计算）
        self.fwhm_label = QLineEdit()
        self.fwhm_label.setReadOnly(True)
        self.fwhm_label.setText(f"{fit_data['fwhm']:.4f}")
        form_layout.addRow("FWHM:", self.fwhm_label)
        
        # Sigma 改变时更新 FWHM
        self.sigma_spin.valueChanged.connect(self.update_fwhm)
        
        # 添加表单到布局
        layout.addWidget(param_group)
        
        # 按钮区域
        button_layout = QHBoxLayout()
        self.ok_btn = QPushButton("OK")
        self.cancel_btn = QPushButton("Cancel")
        
        button_layout.addWidget(self.ok_btn)
        button_layout.addWidget(self.cancel_btn)
        
        layout.addLayout(button_layout)
        
        # 连接信号
        self.ok_btn.clicked.connect(self.accept)
        self.cancel_btn.clicked.connect(self.reject)
    
    def update_fwhm(self):
        """更新 FWHM 值"""
        sigma = self.sigma_spin.value()
        fwhm = 2.355 * sigma
        self.fwhm_label.setText(f"{fwhm:.4f}")
    
    def get_edited_data(self):
        """获取编辑后的数据"""
        # 复制原始数据
        data = self.fit_data.copy()
        
        # 更新编辑的值
        data['amp'] = self.amp_spin.value()
        data['mu'] = self.mu_spin.value()
        data['sigma'] = self.sigma_spin.value()
        data['fwhm'] = 2.355 * data['sigma']
        
        return data


class FitInfoPanel(QWidget):
    """拟合结果面板"""

    fit_selected = pyqtSignal(int)        # 选中拟合项时发送序号（-1 表示无）
    fit_deleted = pyqtSignal(int)
    fits_deleted = pyqtSignal(list)
    fit_edited = pyqtSignal(int, dict)
    export_all_fits = pyqtSignal()
    copy_all_fits = pyqtSignal()          # 复制文字报告
    toggle_fit_labels = pyqtSignal(bool)
    # 基线 I₀
    baseline_auto_requested = pyqtSignal()
    baseline_window_requested = pyqtSignal()
    baseline_cursor_requested = pyqtSignal()
    baseline_lock_requested = pyqtSignal()
    baseline_value_entered = pyqtSignal(float, object)   # (I₀, σ₀ 或 None)
    baseline_relative_toggled = pyqtSignal(bool)
    baseline_from_fit_requested = pyqtSignal(int)
    items_changed = pyqtSignal()          # 行被增删/重建（需要重新计算 Δμ）

    COLUMNS = ["", "μ", "σ", "Δ", "Δ std"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []                    # 每个拟合的数据字典（按序号）
        self._has_baseline = False
        self._baseline_info = None        # Resolved 或 None
        self.fit_list = _FitListAdapter(self)
        self.copy_settings = self._load_copy_settings()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(6)

        # ---- 标题行 ----
        head = QHBoxLayout()
        head.setSpacing(4)
        # 标题已在外面的分组框上（Gaussian Fit Results），这里只放按钮
        head.addStretch(1)
        self.copy_btn = QToolButton()
        self.copy_btn.setText("Copy")
        self.copy_btn.setToolTip("Copy the fit table (tab-separated, paste into Excel).\n"
                                 "Choose the columns with ⚙.")
        self.copy_settings_btn = QToolButton()
        self.copy_settings_btn.setText("⚙")
        self.copy_settings_btn.setToolTip("Choose columns, rows and headers for Copy.")
        self.copy_settings_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.copy_settings_btn.setMenu(self._build_copy_menu())
        for b in (self.copy_btn, self.copy_settings_btn):
            b.setStyleSheet(ANALYSIS_CSS["copy"])
            head.addWidget(b)
        layout.addLayout(head)
        # 旧名称：μσ 按钮已合并到 Copy
        self.copy_mu_sigma_btn = self.copy_btn

        # ---- 基线 ----
        layout.addWidget(self._build_baseline_box())

        # ---- 拟合表格 ----
        self.info_label = QLabel("No fits yet. Shift+drag over a peak in either histogram to fit a level.")
        self.info_label.setStyleSheet(ANALYSIS_CSS["empty"])
        self.info_label.setWordWrap(True)
        self.info_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.info_label)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setToolTip("Right-click a fit to set the baseline, edit or delete it. Use ⚙ to customize Copy.")
        self.table.setStyleSheet(ANALYSIS_CSS["fit_table"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for c in range(1, len(self.COLUMNS)):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.verticalHeader().setDefaultSectionSize(20)
        self.table.setMinimumHeight(100)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self.table, 1)

        # ---- 操作按钮 ----
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        style = button_css("normal")
        self.delete_selected_btn = QPushButton("Delete Selected")
        self.delete_selected_btn.setEnabled(False)
        self.delete_selected_btn.setStyleSheet(style)
        self.toggle_labels_btn = QPushButton("Hide Labels")
        self.toggle_labels_btn.setToolTip("Show or hide fit labels and mean lines on both traces")
        self.toggle_labels_btn.setCheckable(True)
        self.toggle_labels_btn.setStyleSheet(style)
        buttons.addWidget(self.delete_selected_btn)
        buttons.addWidget(self.toggle_labels_btn)
        layout.addLayout(buttons)

        # ---- 详情 ----
        self.stats_group = QGroupBox("Details")
        self.stats_group.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.stats_group.setStyleSheet(ANALYSIS_CSS["compact_group"])
        sl = QVBoxLayout(self.stats_group)
        sl.setContentsMargins(6, 4, 6, 4)
        self.stats_label = QLabel("Select a fit to see all values")
        self.stats_label.setWordWrap(True)
        self.stats_label.setStyleSheet(ANALYSIS_CSS["small"])
        self.stats_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sl.addWidget(self.stats_label)
        layout.addWidget(self.stats_group)

        # ---- 信号 ----
        self.table.itemSelectionChanged.connect(self.on_selection_changed)
        self.table.customContextMenuRequested.connect(self.show_context_menu)
        self.copy_btn.clicked.connect(self.copy_table)
        self.delete_selected_btn.clicked.connect(self.delete_selected_fits)
        self.toggle_labels_btn.clicked.connect(self.on_toggle_labels)
        self._refresh_empty_state()

    # ==================================================================
    # 行数据
    # ==================================================================
    def add_fit(self, fit_index, amp, mu, sigma, x_range, color):
        self.rows.append({
            'fit_index': fit_index, 'amp': amp, 'mu': mu, 'sigma': abs(sigma),
            'fwhm': 2.355 * abs(sigma), 'x_range': tuple(x_range), 'color': color,
            'mu_se': None, 'delta': None, 'delta_std': None, 'delta_se': None, 'is_baseline': False,
        })
        self.rows.sort(key=lambda r: r['fit_index'])
        self._rebuild_table()
        self.items_changed.emit()

    def update_fit(self, fit_index, amp, mu, sigma, x_range, color):
        for r in self.rows:
            if r['fit_index'] == fit_index:
                r.update({'amp': amp, 'mu': mu, 'sigma': abs(sigma), 'fwhm': 2.355 * abs(sigma),
                          'x_range': tuple(x_range), 'color': color})
        self._rebuild_table()
        self.items_changed.emit()

    def remove_fit(self, fit_index):
        n = len(self.rows)
        self.rows = [r for r in self.rows if r['fit_index'] != fit_index]
        self._rebuild_table()
        self.items_changed.emit()
        return len(self.rows) != n

    def clear_all_fits(self):
        self.rows = []
        self._rebuild_table()
        self.fit_selected.emit(-1)
        self.items_changed.emit()

    def _refresh_empty_state(self):
        empty = not self.rows
        self.info_label.setVisible(empty)
        if empty:
            self.stats_label.setText("Select a fit to see all values")

    def _rebuild_table(self):
        selected = set(self._selected_indices())
        blocked = self.table.blockSignals(True)
        self.table.setRowCount(len(self.rows))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for i, r in enumerate(self.rows):
            name = QTableWidgetItem(f"G{r['fit_index']}")
            name.setForeground(QBrush(QColor(r['color'])))
            f = QFont()
            f.setBold(True)
            name.setFont(f)
            name.setData(USER_ROLE, r['fit_index'])
            if r['is_baseline']:
                delta_txt, std_txt = "I₀", ""
            else:
                delta_txt, std_txt = _num(r['delta']), _num(r['delta_std'])
            cells = [name, QTableWidgetItem(_num(r['mu'])), QTableWidgetItem(_num(r['sigma'])),
                     QTableWidgetItem(delta_txt), QTableWidgetItem(std_txt)]
            tip = self._tooltip(r) + "\nRight-click to set the baseline, edit or delete this fit."
            for c, it in enumerate(cells):
                if c > 0:
                    it.setTextAlignment(right)
                it.setToolTip(tip)
                self.table.setItem(i, c, it)
        self.table.clearSelection()
        for i, r in enumerate(self.rows):
            if r['fit_index'] in selected:
                self.table.selectRow(i)
        self.table.blockSignals(blocked)
        self._refresh_empty_state()
        self._update_details()

    @staticmethod
    def _tooltip(r):
        lines = [f"G{r['fit_index']}",
                 f"μ = {r['mu']:.6g}" + (f"  (SE {r['mu_se']:.2g})" if r['mu_se'] is not None else ""),
                 f"σ = {r['sigma']:.6g},  FWHM = {r['fwhm']:.6g}",
                 f"Amplitude = {r['amp']:.4g}",
                 f"Fit range: {r['x_range'][0]:.4g} – {r['x_range'][1]:.4g}"]
        if r['is_baseline']:
            lines.append("This fit is the baseline I₀")
        elif r['delta'] is not None:
            lines.append(f"Δ = μ − I₀ = {r['delta']:.6g}")
            lines.append("Δ std = √(σ² + σ₀²) = " + (_num(r['delta_std'], "{:.4g}") if r['delta_std'] is not None
                                                     else "— (σ₀ unknown)"))
            if r['delta_se'] is not None:
                lines.append(f"SE of Δ = {r['delta_se']:.2g}")
        return "\n".join(lines)

    # ==================================================================
    # 选择 / 详情 / 右键菜单
    # ==================================================================
    def _selected_indices(self):
        out = []
        for idx in self.table.selectionModel().selectedRows() if self.table.selectionModel() else []:
            it = self.table.item(idx.row(), 0)
            if it is not None:
                out.append(it.data(USER_ROLE))
        return out

    def _row_by_index(self, fit_index):
        return next((r for r in self.rows if r['fit_index'] == fit_index), None)

    def on_selection_changed(self):
        sel = self._selected_indices()
        self.delete_selected_btn.setEnabled(bool(sel))
        self._update_details()
        self.fit_selected.emit(sel[0] if len(sel) == 1 else -1)

    def _update_details(self):
        sel = self._selected_indices()
        if len(sel) != 1:
            if not self.rows:
                self.stats_label.setText("Select a fit to see all values")
            elif sel:
                self.stats_label.setText(f"{len(sel)} fits selected")
            else:
                self.stats_label.setText("Select a fit to see all values")
            return
        self.update_stats_info(self._row_by_index(sel[0]))

    def update_stats_info(self, r):
        if r is None:
            return
        se = f" <span style='color:#6b7480'>(SE {r['mu_se']:.2g})</span>" if r.get('mu_se') is not None else ""
        html = (f"<b>G{r['fit_index']}</b> &nbsp; μ = {r['mu']:.6g}{se}<br>"
                f"σ = {r['sigma']:.6g} &nbsp; FWHM = {r['fwhm']:.6g}<br>"
                f"Amplitude = {r['amp']:.4g} &nbsp; range {r['x_range'][0]:.4g} – {r['x_range'][1]:.4g}")
        if r.get('is_baseline'):
            html += "<br><b>Baseline I₀</b>"
        elif r.get('delta') is not None:
            std = f" ± {r['delta_std']:.4g} (std)" if r.get('delta_std') is not None else " (σ₀ unknown, no std)"
            html += f"<br><b>Δ = {r['delta']:.6g}</b>{std}"
            if r.get('delta_se') is not None:
                html += f"<br><span style='color:#6b7480'>SE of Δ = {r['delta_se']:.2g}</span>"
        self.stats_label.setText(html)

    def show_context_menu(self, pos):
        it = self.table.itemAt(pos)
        if it is None:
            return
        fit_index = self.table.item(it.row(), 0).data(USER_ROLE)
        menu = QMenu(self)
        a_base = menu.addAction("Set as Baseline (I₀)")
        menu.addSeparator()
        a_edit = menu.addAction("Edit Parameters")
        a_del = menu.addAction("Delete Fit")
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen is a_base:
            self.baseline_from_fit_requested.emit(fit_index)
        elif chosen is a_edit:
            self.edit_fit_parameters(fit_index)
        elif chosen is a_del:
            self.fit_deleted.emit(fit_index)

    def edit_fit_parameters(self, fit_index):
        r = self._row_by_index(fit_index)
        if r is None:
            return
        dialog = FitEditDialog(r, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.fit_edited.emit(fit_index, dialog.get_edited_data())

    def delete_selected_fits(self):
        sel = self._selected_indices()
        if len(sel) == 1:
            self.fit_deleted.emit(sel[0])
        elif sel:
            self.fits_deleted.emit(sel)

    def on_toggle_labels(self, checked):
        self.toggle_labels_btn.setText("Show Labels" if checked else "Hide Labels")
        self.toggle_fit_labels.emit(not checked)

    # ==================================================================
    # 复制
    # ==================================================================
    @staticmethod
    def _load_copy_settings():
        settings = dict(DEFAULT_COPY_SETTINGS)
        try:
            from .settings_manager import SettingsManager
            saved = SettingsManager().load_settings(SETTINGS_KEY) or {}
            valid = {k for k, _ in COPY_FIELDS}
            if isinstance(saved.get("fields"), list):
                fields = [f for f in saved["fields"] if f in valid]
                settings["fields"] = fields or list(DEFAULT_COPY_SETTINGS["fields"])
            for k in ("header", "baseline_row", "selected_only"):
                if isinstance(saved.get(k), bool):
                    settings[k] = saved[k]
        except Exception as exc:
            logger.warning("Could not load fit copy settings (%s)", type(exc).__name__)
        return settings

    def _save_copy_settings(self):
        try:
            from .settings_manager import SettingsManager
            SettingsManager().save_settings(SETTINGS_KEY, self.copy_settings)
        except Exception as exc:
            logger.warning("Could not save fit copy settings (%s)", type(exc).__name__)

    def _build_copy_menu(self):
        menu = QMenu(self)
        box = QWidget()
        g = QVBoxLayout(box)
        g.setContentsMargins(10, 6, 10, 6)
        g.setSpacing(2)
        head = QLabel("Copy these columns:")
        head.setStyleSheet(ANALYSIS_CSS["heading"])
        g.addWidget(head)
        self._copy_field_checks = {}
        for key, _ in COPY_FIELDS:
            cb = QCheckBox(COPY_FIELD_LABELS[key])
            cb.setChecked(key in self.copy_settings["fields"])
            cb.toggled.connect(self._on_copy_settings_changed)
            g.addWidget(cb)
            self._copy_field_checks[key] = cb
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(ANALYSIS_CSS["divider"])
        g.addWidget(line)
        self._copy_header_check = QCheckBox("Include header row")
        self._copy_baseline_check = QCheckBox("Include the baseline fit (I₀) row")
        self._copy_selected_check = QCheckBox("Only selected fits")
        for cb, key in ((self._copy_header_check, "header"), (self._copy_baseline_check, "baseline_row"),
                        (self._copy_selected_check, "selected_only")):
            cb.setChecked(bool(self.copy_settings[key]))
            cb.toggled.connect(self._on_copy_settings_changed)
            g.addWidget(cb)
        wa = QWidgetAction(menu)
        wa.setDefaultWidget(box)
        menu.addAction(wa)
        menu.addSeparator()
        report = menu.addAction("Copy text report (all values)")
        report.triggered.connect(self.copy_all_fits.emit)
        return menu

    def _on_copy_settings_changed(self):
        fields = [k for k, _ in COPY_FIELDS if self._copy_field_checks[k].isChecked()]
        self.copy_settings = {
            "fields": fields,
            "header": self._copy_header_check.isChecked(),
            "baseline_row": self._copy_baseline_check.isChecked(),
            "selected_only": self._copy_selected_check.isChecked(),
        }
        self._save_copy_settings()

    def copy_text(self):
        """按复制设置生成制表符分隔的文本（每个拟合一行）"""
        s = self.copy_settings
        fields = s["fields"]
        if not fields:
            return ""
        rows = self.rows
        if s["selected_only"]:
            sel = set(self._selected_indices())
            if sel:
                rows = [r for r in rows if r['fit_index'] in sel]
        if not s["baseline_row"]:
            rows = [r for r in rows if not r['is_baseline']]

        def cell(r, key):
            if key == "range":
                return [f"{r['x_range'][0]:.6g}", f"{r['x_range'][1]:.6g}"]
            if key == "fit_index":
                return [f"G{r['fit_index']}"]
            v = r.get(key)
            if r['is_baseline'] and key in ("delta",):
                v = 0.0
            if r['is_baseline'] and key in ("delta_std", "delta_se"):
                v = None
            return ["" if v is None else f"{v:.6g}"]

        lines = []
        if s["header"]:
            head = []
            for key, name in COPY_FIELDS:
                if key in fields:
                    head += ["range min", "range max"] if key == "range" else [name]
            lines.append("\t".join(head))
        for r in rows:
            vals = []
            for key, _ in COPY_FIELDS:
                if key in fields:
                    vals += cell(r, key)
            lines.append("\t".join(vals))
        return "\n".join(lines)

    def copy_table(self):
        text = self.copy_text()
        if text:
            copy_text_to_clipboard(text)
        return text

    # 旧接口
    def copy_mu_sigma_values(self):
        return self.copy_table()

    # ==================================================================
    # 基线 I₀
    # ==================================================================
    def _build_baseline_box(self):
        # 与下方 Details 相同的分组框外观（不另设底色）
        box = QGroupBox("Baseline I₀")
        box.setStyleSheet(ANALYSIS_CSS["compact_group"])
        v = QVBoxLayout(box)
        v.setContentsMargins(6, 4, 6, 6)
        v.setSpacing(4)

        box.setToolTip(
            "Δ = μ − I₀ for every fit; Δ std = √(σ² + σ₀²). Data and fits are not changed.\n"
            "Auto: the fit whose μ is closest to 0 (closed state).\n"
            "If the highlighted region has no baseline: Lock it beforehand, take it from\n"
            "another stretch (Window…), a cursor, or type 'I₀ ± σ₀'.\n"
            "Switching file or channel returns to Auto.")
        self.baseline_label = QLabel("I₀: — (no fits yet)")
        self.baseline_label.setStyleSheet(ANALYSIS_CSS["baseline"])
        self.baseline_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.baseline_label)
        self.baseline_source_label = QLabel("")
        self.baseline_source_label.setStyleSheet(ANALYSIS_CSS["note"])
        v.addWidget(self.baseline_source_label)

        def tool(text, tip):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.setStyleSheet(ANALYSIS_CSS["tool"])
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            return b

        row = QHBoxLayout()
        row.setSpacing(3)
        self.baseline_auto_btn = tool("Auto", "Use the fit whose μ is closest to 0 (closed state)")
        self.baseline_auto_btn.setCheckable(True)
        self.baseline_auto_btn.setChecked(True)
        self.baseline_window_btn = tool("Window…",
                                        "Drag on the Full Data plot (Main View) over a stretch that is\n"
                                        "baseline only; I₀ and σ₀ come from a Gaussian fit of that stretch.")
        self.baseline_window_btn.setCheckable(True)
        self.baseline_cursor_btn = tool("Cursor", "Use the selected cursor's amplitude as I₀ (σ₀ unknown)")
        self.baseline_lock_btn = tool("Lock", "Keep the current automatic I₀ and σ₀ fixed\n"
                                              "(do this before moving to a region without baseline)")
        for b in (self.baseline_auto_btn, self.baseline_window_btn, self.baseline_cursor_btn, self.baseline_lock_btn):
            row.addWidget(b)
        v.addLayout(row)

        self.baseline_value_edit = QLineEdit()
        self.baseline_value_edit.setPlaceholderText("Type I₀ or I₀ ± σ₀, Enter")
        self.baseline_value_edit.setToolTip("Same units and sign as the histogram.\n"
                                            "Examples: 0.12   or   0.12 ± 0.008   or   0.12, 0.008")
        self.baseline_value_edit.setStyleSheet(ANALYSIS_CSS["small"])
        v.addWidget(self.baseline_value_edit)

        self.baseline_relative_check = QCheckBox("Axis relative to I₀ (x − I₀)")
        self.baseline_relative_check.setStyleSheet(ANALYSIS_CSS["small"])
        self.baseline_relative_check.setToolTip("Show amplitude tick labels as x − I₀. Data, fits and cursors are unchanged.")
        v.addWidget(self.baseline_relative_check)

        self.baseline_auto_btn.clicked.connect(lambda: self.baseline_auto_requested.emit())
        self.baseline_window_btn.clicked.connect(lambda: self.baseline_window_requested.emit())
        self.baseline_cursor_btn.clicked.connect(lambda: self.baseline_cursor_requested.emit())
        self.baseline_lock_btn.clicked.connect(lambda: self.baseline_lock_requested.emit())
        self.baseline_value_edit.returnPressed.connect(self._on_baseline_value_entered)
        self.baseline_relative_check.toggled.connect(self.baseline_relative_toggled.emit)
        # 高度固定为内容所需：空间不够时压缩下面的表格，而不是把这里的按钮挤扁
        box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        return box

    def _on_baseline_value_entered(self):
        from .baseline import parse_value_sigma
        try:
            value, sigma = parse_value_sigma(self.baseline_value_edit.text())
        except ValueError:
            self.baseline_value_edit.setStyleSheet(ANALYSIS_CSS["invalid"])
            return
        self.baseline_value_edit.setStyleSheet(ANALYSIS_CSS["small"])
        self.baseline_value_edit.clear()
        self.baseline_value_entered.emit(value, sigma)

    def set_baseline_pick_active(self, active):
        self.baseline_window_btn.setChecked(bool(active))
        self.baseline_window_btn.setText("Cancel" if active else "Window…")

    def apply_baseline(self, description, mode, relative, resolved, fits):
        """刷新基线显示和每个拟合的 Δ、Δ std。resolved 为 baseline.Resolved 或 None"""
        self._baseline_info = resolved
        self._has_baseline = resolved is not None
        self.baseline_label.setText(description)
        self.baseline_source_label.setText(f"source: {resolved.label}" if resolved is not None else
                                           ("source: auto (fit closest to 0)" if mode == 'auto' else ""))
        self.baseline_auto_btn.setChecked(mode == 'auto')
        self.baseline_lock_btn.setEnabled(mode == 'auto' and resolved is not None)
        blocked = self.baseline_relative_check.blockSignals(True)
        self.baseline_relative_check.setChecked(bool(relative))
        self.baseline_relative_check.blockSignals(blocked)

        for r in self.rows:
            k = r['fit_index'] - 1
            fit = fits[k] if 0 <= k < len(fits) else {}
            r['mu_se'] = fit_mu_se(fit) if fit else None
            r['is_baseline'] = bool(resolved is not None and resolved.fit_index is not None
                                    and resolved.fit_index == k)
            if resolved is None:
                r['delta'] = r['delta_std'] = r['delta_se'] = None
            elif r['is_baseline']:
                r['delta'], r['delta_std'], r['delta_se'] = 0.0, None, None
            else:
                d, d_se = HistogramBaseline.delta(r['mu'], r['mu_se'], resolved.value, resolved.se)
                r['delta'], r['delta_se'] = d, d_se
                r['delta_std'] = HistogramBaseline.delta_std(r['sigma'], resolved.sigma)
        self._rebuild_table()
