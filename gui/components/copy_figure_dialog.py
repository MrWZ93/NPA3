#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
剪切板写入工具与出版/PPT 级视图预览设置窗口。
"""

from io import BytesIO
import os

import numpy as np
from PIL import Image
from PyQt6.QtCore import QByteArray, QMimeData, Qt, QTimer
from PyQt6.QtGui import QDoubleValidator, QImage, QPixmap, QResizeEvent
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.figure_exporter import (
    COLOR_SCHEMES,
    PRESET_SPECS,
    QUANTITY_SPECS,
    ChannelOverride,
    ChannelViewSlice,
    FigureExportConfig,
    clean_channel_label,
    compose_axis_label,
    normalize_unit,
    render_figure_to_png_bytes,
    render_publication_figure,
    resolve_channel,
    save_figure_to_file,
    unit_conversion_factor,
)
from gui.styles import button_css, dialog_style


def copy_png_bytes_to_clipboard(png_bytes: bytes) -> tuple[int, int]:
    """将高 DPI PNG 字节流与位图同时写入系统剪切板，返回 (width, height)。"""
    qimg = QImage.fromData(png_bytes)
    if qimg.isNull():
        raise ValueError("Failed to decode rendered PNG bytes into QImage")

    mime = QMimeData()
    mime.setData("image/png", QByteArray(png_bytes))
    mime.setImageData(qimg)
    clipboard = QApplication.clipboard()
    if clipboard is None:
        raise RuntimeError("System clipboard is not available")
    clipboard.setMimeData(mime)
    return qimg.width(), qimg.height()


def copy_array_to_clipboard(arr_u8: np.ndarray) -> tuple[int, int]:
    """将连续 uint8 图像数组编码为 PNG 后写入剪切板，返回 (width, height)。"""
    buf = BytesIO()
    Image.fromarray(np.ascontiguousarray(arr_u8, dtype=np.uint8)).save(buf, format="PNG")
    return copy_png_bytes_to_clipboard(buf.getvalue())


def _fmt_factor(val: float) -> str:
    """把倍数格式化为简洁字符串：1000, 0.1, 1e-06。"""
    if val == 0 or not np.isfinite(val):
        return "1"
    if 1e-3 <= abs(val) < 1e6:
        return f"{val:.6f}".rstrip("0").rstrip(".")
    return f"{val:.3g}"


class ChannelUnitEditor(QGroupBox):
    """单通道导出设置：显示开关、物理量、数据单位 → 显示单位、额外倍数、轴标签、相对高度。"""

    def __init__(self, raw_name: str, on_change, parent=None):
        super().__init__(clean_channel_label(raw_name), parent)
        self.raw_name = raw_name
        self._on_change = on_change
        self._loading = False
        self.setCheckable(True)
        self.setChecked(True)
        self.setToolTip(f"Original channel: {raw_name}")
        self.toggled.connect(self._emit)

        grid = QGridLayout(self)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(5)
        grid.setContentsMargins(8, 6, 8, 6)

        self.quantity_combo = QComboBox()
        for key, spec in QUANTITY_SPECS.items():
            self.quantity_combo.addItem(spec["label"], key)
        self.quantity_combo.currentIndexChanged.connect(self._on_quantity_changed)

        self.symbol_edit = QLineEdit()
        self.symbol_edit.setMaximumWidth(70)
        self.symbol_edit.setToolTip("Axis symbol, e.g. I, V, G, ΔG")
        self.symbol_edit.textChanged.connect(self._emit)

        self.data_unit_combo = QComboBox()
        self.data_unit_combo.setEditable(True)
        self.data_unit_combo.setMinimumContentsLength(4)
        self.data_unit_combo.setToolTip("Unit the raw data is stored in")
        self.data_unit_combo.currentTextChanged.connect(self._emit)

        self.display_unit_combo = QComboBox()
        self.display_unit_combo.setEditable(True)
        self.display_unit_combo.setMinimumContentsLength(4)
        self.display_unit_combo.setToolTip("Unit shown on the exported axis (values are converted)")
        self.display_unit_combo.currentTextChanged.connect(self._emit)

        self.gain_edit = QLineEdit("1")
        validator = QDoubleValidator(-1e12, 1e12, 9, self.gain_edit)
        validator.setNotation(QDoubleValidator.Notation.ScientificNotation)
        self.gain_edit.setValidator(validator)
        self.gain_edit.setMaximumWidth(80)
        self.gain_edit.setToolTip(
            "Extra multiplier applied on top of the unit conversion\n"
            "(e.g. 0.1 for a ×10 amplifier voltage monitor, −1 to invert polarity)"
        )
        self.gain_edit.textChanged.connect(self._emit)

        self.height_spin = QDoubleSpinBox()
        self.height_spin.setRange(0.0, 5.0)
        self.height_spin.setSingleStep(0.1)
        self.height_spin.setDecimals(2)
        self.height_spin.setSpecialValueText("Auto")
        self.height_spin.setToolTip("Relative panel height (Auto = same as main view; e.g. 0.3 for a voltage strip)")
        self.height_spin.valueChanged.connect(self._emit)

        self.label_edit = QLineEdit()
        self.label_edit.setToolTip("Full custom axis label (leave empty for 'symbol (unit)')")
        self.label_edit.textChanged.connect(self._emit)

        self.summary_label = QLabel("")
        self.summary_label.setProperty("role", "hint")
        self.summary_label.setWordWrap(True)

        arrow = QLabel("→")
        arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)

        grid.addWidget(QLabel("Quantity:"), 0, 0)
        grid.addWidget(self.quantity_combo, 0, 1, 1, 2)
        grid.addWidget(QLabel("Symbol:"), 0, 3)
        grid.addWidget(self.symbol_edit, 0, 4)

        grid.addWidget(QLabel("Unit:"), 1, 0)
        grid.addWidget(self.data_unit_combo, 1, 1)
        grid.addWidget(arrow, 1, 2)
        grid.addWidget(self.display_unit_combo, 1, 3, 1, 2)

        grid.addWidget(QLabel("Multiply ×"), 2, 0)
        grid.addWidget(self.gain_edit, 2, 1)
        grid.addWidget(QLabel("Height:"), 2, 3)
        grid.addWidget(self.height_spin, 2, 4)

        grid.addWidget(QLabel("Label:"), 3, 0)
        grid.addWidget(self.label_edit, 3, 1, 1, 4)
        grid.addWidget(self.summary_label, 4, 0, 1, 5)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

    # ---------- 状态 <-> 控件 ----------
    def _fill_units(self, quantity: str, data_unit: str, display_unit: str) -> None:
        units = list(QUANTITY_SPECS.get(quantity, QUANTITY_SPECS["other"])["units"].keys())
        for combo, val in ((self.data_unit_combo, data_unit), (self.display_unit_combo, display_unit)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(units)
            if val and val not in units:
                combo.addItem(val)
            combo.setCurrentText(val)
            combo.blockSignals(False)

    def load(self, ov: ChannelOverride | None) -> None:
        self._loading = True
        res = resolve_channel(self.raw_name, ov)
        self.setChecked(True if ov is None else bool(ov.visible))
        self.quantity_combo.blockSignals(True)
        self.quantity_combo.setCurrentIndex(max(0, self.quantity_combo.findData(res.quantity)))
        self.quantity_combo.blockSignals(False)
        self._fill_units(res.quantity, res.data_unit, res.display_unit)
        self.symbol_edit.setText(res.symbol)
        self.gain_edit.setText(_fmt_factor(ov.scale_factor) if ov is not None else "1")
        self.height_spin.setValue(ov.height_ratio if ov is not None else 0.0)
        self.label_edit.setText(ov.label if ov is not None else "")
        self._loading = False
        self._update_summary()

    def gain(self) -> float:
        try:
            val = float(self.gain_edit.text().strip().replace("×", ""))
        except ValueError:
            return 1.0
        return val if (np.isfinite(val) and val != 0.0) else 1.0

    def get_override(self) -> ChannelOverride:
        return ChannelOverride(
            visible=self.isChecked(),
            label=self.label_edit.text().strip(),
            scale_factor=self.gain(),
            quantity=str(self.quantity_combo.currentData()),
            symbol=self.symbol_edit.text().strip(),
            data_unit=normalize_unit(self.data_unit_combo.currentText()),
            display_unit=normalize_unit(self.display_unit_combo.currentText()),
            height_ratio=float(self.height_spin.value()),
        )

    def _on_quantity_changed(self) -> None:
        q = str(self.quantity_combo.currentData())
        spec = QUANTITY_SPECS.get(q, QUANTITY_SPECS["other"])
        self._fill_units(q, spec["default_unit"], spec["default_unit"])
        self.symbol_edit.blockSignals(True)
        self.symbol_edit.setText(spec["symbol"] or clean_channel_label(self.raw_name))
        self.symbol_edit.blockSignals(False)
        self._emit()

    def _update_summary(self) -> None:
        ov = self.get_override()
        res = resolve_channel(self.raw_name, ov)
        conv = unit_conversion_factor(res.quantity, res.data_unit, res.display_unit)
        parts = []
        if res.data_unit and res.display_unit and res.data_unit != res.display_unit:
            parts.append(f"{res.data_unit}→{res.display_unit} ×{_fmt_factor(conv)}")
        if ov.scale_factor != 1.0:
            parts.append(f"user ×{_fmt_factor(ov.scale_factor)}")
        total = f"total ×{_fmt_factor(res.factor)}"
        self.summary_label.setText(
            ("  ·  ".join(parts + [total]) if parts else "no scaling") + f"   →   axis: “{res.label}”"
        )
        self.label_edit.setPlaceholderText(compose_axis_label(res.symbol, res.display_unit) or "auto")

    def _emit(self, *_args) -> None:
        if self._loading:
            return
        self._update_summary()
        self._on_change()


class CopyFigureDialog(QDialog):
    """论文/PPT 级视图排版设置与实时预览窗口（Figure 4 风格）。"""

    def __init__(
        self,
        slices: list[ChannelViewSlice],
        config: FigureExportConfig,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Figure Export & Style Settings")
        self.setStyleSheet(dialog_style())
        self.resize(1120, 720)

        self._slices = list(slices)
        self._initial_config = FigureExportConfig.from_dict(config.to_dict())
        self._channel_editors: dict[str, ChannelUnitEditor] = {}
        self._preview_pixmap: QPixmap | None = None

        self.copied_to_clipboard = False
        self.config_saved = False
        self.last_copied_size: tuple[int, int] | None = None

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(150)
        self._debounce_timer.timeout.connect(self.refresh_preview)

        self._build_ui()
        self._apply_config_to_widgets(self._initial_config)
        self.refresh_preview()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        body = QHBoxLayout()
        body.setSpacing(12)

        left_content = QWidget()
        left_layout = QVBoxLayout(left_content)
        left_layout.setContentsMargins(0, 0, 4, 0)
        left_layout.setSpacing(10)

        # 1. 版式与外观
        layout_group = QGroupBox("Layout & Style")
        layout_form = QFormLayout(layout_group)
        layout_form.setSpacing(7)

        self.preset_combo = QComboBox()
        for key, spec in PRESET_SPECS.items():
            self.preset_combo.addItem(spec["label"], key)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)

        self.style_combo = QComboBox()
        self.style_combo.addItem("Open Axes (Figure 4)", "axes")
        self.style_combo.addItem("Scale Bar", "scalebar")
        self.style_combo.currentIndexChanged.connect(self._schedule_preview)

        self.color_combo = QComboBox()
        for key, label in COLOR_SCHEMES.items():
            self.color_combo.addItem(label, key)
        self.color_combo.currentIndexChanged.connect(self._schedule_preview)

        self.linewidth_spin = QDoubleSpinBox()
        self.linewidth_spin.setRange(0.0, 3.5)
        self.linewidth_spin.setSingleStep(0.05)
        self.linewidth_spin.setDecimals(2)
        self.linewidth_spin.setSpecialValueText("Auto")
        self.linewidth_spin.setSuffix(" pt")
        self.linewidth_spin.valueChanged.connect(self._schedule_preview)

        self.font_spin = QDoubleSpinBox()
        self.font_spin.setRange(0.0, 24.0)
        self.font_spin.setSingleStep(0.2)
        self.font_spin.setDecimals(1)
        self.font_spin.setSpecialValueText("Auto")
        self.font_spin.setSuffix(" pt")
        self.font_spin.setToolTip("Base font size (Auto: 7.2 pt for paper, 11 pt for PPT)")
        self.font_spin.valueChanged.connect(self._schedule_preview)

        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(0.0, 500.0)
        self.width_spin.setDecimals(0)
        self.width_spin.setSingleStep(5.0)
        self.width_spin.setSpecialValueText("Auto")
        self.width_spin.setSuffix(" mm")
        self.width_spin.setToolTip("Figure width (Auto = preset; Nature: 88 mm single / 180 mm double column)")
        self.width_spin.valueChanged.connect(self._schedule_preview)

        self.height_spin = QDoubleSpinBox()
        self.height_spin.setRange(0.0, 500.0)
        self.height_spin.setDecimals(0)
        self.height_spin.setSingleStep(5.0)
        self.height_spin.setSpecialValueText("Auto")
        self.height_spin.setSuffix(" mm")
        self.height_spin.valueChanged.connect(self._schedule_preview)

        size_row = QHBoxLayout()
        size_row.addWidget(self.width_spin, 1)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.height_spin, 1)

        self.dpi_combo = QComboBox()
        self.dpi_combo.addItem("300 DPI (PPT / Print)", 300)
        self.dpi_combo.addItem("600 DPI (High-Res Paper)", 600)
        self.dpi_combo.currentIndexChanged.connect(self._schedule_preview)

        layout_form.addRow("Preset:", self.preset_combo)
        layout_form.addRow("Style:", self.style_combo)
        layout_form.addRow("Color:", self.color_combo)
        layout_form.addRow("Line Width:", self.linewidth_spin)
        layout_form.addRow("Font Size:", self.font_spin)
        layout_form.addRow("Size (W × H):", size_row)
        layout_form.addRow("Resolution:", self.dpi_combo)
        left_layout.addWidget(layout_group)

        # 2. 时间轴与注释
        axis_group = QGroupBox("Time Axis & Annotations")
        axis_layout = QVBoxLayout(axis_group)
        axis_layout.setSpacing(6)

        self.zero_time_check = QCheckBox("Zero-start visible time (0 .. Δt)")
        self.zero_time_check.toggled.connect(self._schedule_preview)
        axis_layout.addWidget(self.zero_time_check)

        unit_row = QHBoxLayout()
        unit_row.addWidget(QLabel("Symbol:"))
        self.time_symbol_edit = QLineEdit()
        self.time_symbol_edit.setMaximumWidth(60)
        self.time_symbol_edit.setToolTip("Time axis symbol, e.g. t or Time")
        self.time_symbol_edit.textChanged.connect(self._schedule_preview)
        unit_row.addWidget(self.time_symbol_edit)
        unit_row.addWidget(QLabel("Unit:"))
        self.time_unit_combo = QComboBox()
        self.time_unit_combo.addItem("Auto (µs / ms / s)", "auto")
        self.time_unit_combo.addItem("µs", "us")
        self.time_unit_combo.addItem("ms", "ms")
        self.time_unit_combo.addItem("s", "s")
        self.time_unit_combo.currentIndexChanged.connect(self._schedule_preview)
        unit_row.addWidget(self.time_unit_combo, 1)
        axis_layout.addLayout(unit_row)

        self.offset_axes_check = QCheckBox("Offset && trim axes to ticks")
        self.offset_axes_check.setToolTip("Spines detached from the data and clipped to the first/last tick")
        self.offset_axes_check.toggled.connect(self._schedule_preview)
        axis_layout.addWidget(self.offset_axes_check)

        self.hide_upper_x_check = QCheckBox("Time axis on bottom panel only")
        self.hide_upper_x_check.toggled.connect(self._schedule_preview)
        axis_layout.addWidget(self.hide_upper_x_check)

        self.histogram_check = QCheckBox("All-points histogram on the right")
        self.histogram_check.setToolTip("Smoothed all-points histogram of the visible window (Figure 4b/c style)")
        self.histogram_check.toggled.connect(self._schedule_preview)
        axis_layout.addWidget(self.histogram_check)

        hist_row = QHBoxLayout()
        hist_row.setContentsMargins(22, 0, 0, 0)
        hist_row.addWidget(QLabel("Bins:"))
        self.hist_bins_spin = QSpinBox()
        self.hist_bins_spin.setRange(10, 2000)
        self.hist_bins_spin.setSingleStep(10)
        self.hist_bins_spin.setToolTip("Number of histogram bins across the visible y-range")
        self.hist_bins_spin.valueChanged.connect(self._schedule_preview)
        hist_row.addWidget(self.hist_bins_spin)
        hist_row.addWidget(QLabel("Count axis:"))
        self.hist_scale_combo = QComboBox()
        self.hist_scale_combo.addItem("Linear", "linear")
        self.hist_scale_combo.addItem("Log", "log")
        self.hist_scale_combo.currentIndexChanged.connect(self._schedule_preview)
        hist_row.addWidget(self.hist_scale_combo, 1)
        axis_layout.addLayout(hist_row)
        self.histogram_check.toggled.connect(self._update_hist_controls)

        self.zero_line_check = QCheckBox("Dashed zero-level line")
        self.zero_line_check.toggled.connect(self._schedule_preview)
        axis_layout.addWidget(self.zero_line_check)

        self.panel_letters_check = QCheckBox("Panel letters (a, b, c …)")
        self.panel_letters_check.toggled.connect(self._schedule_preview)
        axis_layout.addWidget(self.panel_letters_check)

        self.shade_neg_check = QCheckBox("Shade negative-voltage intervals")
        self.shade_neg_check.setToolTip("Grey background where the Voltage channel is negative (Figure 4e style)")
        self.shade_neg_check.toggled.connect(self._schedule_preview)
        axis_layout.addWidget(self.shade_neg_check)

        self.show_grid_check = QCheckBox("Show subtle background grid")
        self.show_grid_check.toggled.connect(self._schedule_preview)
        axis_layout.addWidget(self.show_grid_check)

        title_row = QHBoxLayout()
        self.show_title_check = QCheckBox("Title:")
        self.show_title_check.toggled.connect(self._on_title_toggled)
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Optional figure title")
        self.title_edit.textChanged.connect(self._schedule_preview)
        title_row.addWidget(self.show_title_check)
        title_row.addWidget(self.title_edit, 1)
        axis_layout.addLayout(title_row)
        left_layout.addWidget(axis_group)

        # 3. 通道单位与倍数
        channels_title = QLabel("Channels — units & scaling")
        channels_title.setStyleSheet("font-weight: 600;")
        left_layout.addWidget(channels_title)
        for sl in self._slices:
            editor = ChannelUnitEditor(sl.raw_name, self._schedule_preview)
            left_layout.addWidget(editor)
            self._channel_editors[sl.raw_name] = editor

        left_layout.addStretch(1)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setWidget(left_content)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setMinimumWidth(420)
        left_scroll.setMaximumWidth(460)

        # 右侧预览卡片
        preview_card = QFrame()
        preview_card.setObjectName("plotCard")
        preview_layout = QVBoxLayout(preview_card)
        preview_layout.setContentsMargins(10, 10, 10, 10)
        preview_layout.setSpacing(6)

        self.preview_meta_label = QLabel("")
        self.preview_meta_label.setProperty("role", "hint")
        self.preview_label = QLabel("Rendering preview…")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setStyleSheet("background-color: white;")
        self.preview_label.setMinimumSize(420, 320)

        preview_layout.addWidget(self.preview_meta_label)
        preview_layout.addWidget(self.preview_label, 1)

        body.addWidget(left_scroll)
        body.addWidget(preview_card, 1)
        root.addLayout(body, 1)

        # 底部操作栏
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.reset_btn = QPushButton("Reset Defaults")
        self.reset_btn.clicked.connect(self.reset_defaults)
        self.export_btn = QPushButton("Export File…")
        self.export_btn.clicked.connect(self.export_file)
        self.save_btn = QPushButton("Save Settings")
        self.save_btn.clicked.connect(self.save_settings)
        self.copy_btn = QPushButton("Copy & Close")
        self.copy_btn.setStyleSheet(button_css("primary"))
        self.copy_btn.clicked.connect(self.copy_and_close)

        footer.addWidget(self.reset_btn)
        footer.addWidget(self.export_btn)
        footer.addStretch(1)
        footer.addWidget(self.save_btn)
        footer.addWidget(self.copy_btn)
        root.addLayout(footer)

    def _global_widgets(self) -> tuple:
        return (
            self.preset_combo,
            self.style_combo,
            self.color_combo,
            self.linewidth_spin,
            self.font_spin,
            self.width_spin,
            self.height_spin,
            self.dpi_combo,
            self.zero_time_check,
            self.time_symbol_edit,
            self.time_unit_combo,
            self.offset_axes_check,
            self.hide_upper_x_check,
            self.histogram_check,
            self.hist_bins_spin,
            self.hist_scale_combo,
            self.zero_line_check,
            self.panel_letters_check,
            self.shade_neg_check,
            self.show_grid_check,
            self.show_title_check,
            self.title_edit,
        )

    def _apply_config_to_widgets(self, cfg: FigureExportConfig) -> None:
        for w in self._global_widgets():
            w.blockSignals(True)

        self.preset_combo.setCurrentIndex(max(0, self.preset_combo.findData(cfg.preset)))
        self.style_combo.setCurrentIndex(max(0, self.style_combo.findData(cfg.style)))
        self.color_combo.setCurrentIndex(max(0, self.color_combo.findData(cfg.color_scheme)))
        self.linewidth_spin.setValue(cfg.linewidth)
        self.font_spin.setValue(cfg.font_pt)
        self.width_spin.setValue(cfg.width_mm)
        self.height_spin.setValue(cfg.height_mm)
        self.offset_axes_check.setChecked(cfg.offset_axes)
        self.hide_upper_x_check.setChecked(cfg.hide_upper_xaxis)
        self.histogram_check.setChecked(cfg.histogram)
        self.hist_bins_spin.setValue(int(cfg.hist_bins))
        self.hist_scale_combo.setCurrentIndex(max(0, self.hist_scale_combo.findData(cfg.hist_scale)))
        self._update_hist_controls()
        self.zero_line_check.setChecked(cfg.zero_line)
        dpi_idx = self.dpi_combo.findData(cfg.dpi)
        self.dpi_combo.setCurrentIndex(dpi_idx if dpi_idx >= 0 else 0)
        self.zero_time_check.setChecked(cfg.zero_time)
        self.time_symbol_edit.setText(cfg.time_symbol)
        self.time_unit_combo.setCurrentIndex(max(0, self.time_unit_combo.findData(cfg.time_unit)))
        self.panel_letters_check.setChecked(cfg.panel_letters)
        self.shade_neg_check.setChecked(cfg.shade_negative_voltage)
        self.show_grid_check.setChecked(cfg.show_grid)
        self.show_title_check.setChecked(cfg.show_title)
        self.title_edit.setText(cfg.custom_title)
        self.title_edit.setEnabled(cfg.show_title)

        for w in self._global_widgets():
            w.blockSignals(False)

        for raw_name, editor in self._channel_editors.items():
            editor.load(cfg.channel_overrides.get(raw_name))

    def get_config(self) -> FigureExportConfig:
        overrides = dict(self._initial_config.channel_overrides)
        for raw_name, editor in self._channel_editors.items():
            overrides[raw_name] = editor.get_override()
        return FigureExportConfig(
            style=self.style_combo.currentData(),
            preset=self.preset_combo.currentData(),
            dpi=int(self.dpi_combo.currentData()),
            zero_time=self.zero_time_check.isChecked(),
            time_unit=self.time_unit_combo.currentData(),
            time_symbol=self.time_symbol_edit.text().strip() or "t",
            linewidth=float(self.linewidth_spin.value()),
            font_pt=float(self.font_spin.value()),
            color_scheme=self.color_combo.currentData(),
            show_grid=self.show_grid_check.isChecked(),
            show_title=self.show_title_check.isChecked(),
            custom_title=self.title_edit.text().strip(),
            panel_letters=self.panel_letters_check.isChecked(),
            shade_negative_voltage=self.shade_neg_check.isChecked(),
            width_mm=float(self.width_spin.value()),
            height_mm=float(self.height_spin.value()),
            offset_axes=self.offset_axes_check.isChecked(),
            hide_upper_xaxis=self.hide_upper_x_check.isChecked(),
            zero_line=self.zero_line_check.isChecked(),
            histogram=self.histogram_check.isChecked(),
            hist_bins=int(self.hist_bins_spin.value()),
            hist_scale=self.hist_scale_combo.currentData(),
            channel_overrides=overrides,
        )

    def _update_hist_controls(self, *_args) -> None:
        on = self.histogram_check.isChecked()
        self.hist_bins_spin.setEnabled(on)
        self.hist_scale_combo.setEnabled(on)

    def _on_preset_changed(self) -> None:
        preset = self.preset_combo.currentData()
        rec_dpi = PRESET_SPECS.get(preset, PRESET_SPECS["ppt"])["default_dpi"]
        idx = self.dpi_combo.findData(rec_dpi)
        if idx >= 0:
            self.dpi_combo.blockSignals(True)
            self.dpi_combo.setCurrentIndex(idx)
            self.dpi_combo.blockSignals(False)
        self._schedule_preview()

    def _on_title_toggled(self, checked: bool) -> None:
        self.title_edit.setEnabled(checked)
        self._schedule_preview()

    def _schedule_preview(self) -> None:
        self._debounce_timer.start()

    def refresh_preview(self) -> None:
        self._debounce_timer.stop()
        cfg = self.get_config()
        try:
            fig = render_publication_figure(self._slices, cfg)
            png_bytes = render_figure_to_png_bytes(fig, dpi=150)
            qimg = QImage.fromData(png_bytes)
            self._preview_pixmap = QPixmap.fromImage(qimg)
            self._update_preview_pixmap()
            spec = PRESET_SPECS[cfg.preset]
            w_mm = fig.get_figwidth() * 25.4
            h_mm = fig.get_figheight() * 25.4
            self.preview_meta_label.setText(
                f"Preview: {spec['label']}  |  {w_mm:.0f} × {h_mm:.0f} mm  |  Export {cfg.dpi} DPI"
            )
        except Exception as exc:
            self._preview_pixmap = None
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText(str(exc))
            self.preview_meta_label.setText("Preview unavailable")

    def _update_preview_pixmap(self) -> None:
        if self._preview_pixmap is None or self._preview_pixmap.isNull():
            return
        scaled = self._preview_pixmap.scaled(
            self.preview_label.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.preview_label.setPixmap(scaled)

    def resizeEvent(self, a0: QResizeEvent | None) -> None:
        super().resizeEvent(a0)
        self._update_preview_pixmap()

    def reset_defaults(self) -> None:
        default_cfg = FigureExportConfig()
        self._apply_config_to_widgets(default_cfg)
        self.refresh_preview()

    def export_file(self) -> None:
        cfg = self.get_config()
        try:
            fig = render_publication_figure(self._slices, cfg)
        except Exception as exc:
            QMessageBox.warning(self, "Export Error", str(exc))
            return

        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export Figure",
            "figure.png",
            "PNG Image (*.png);;SVG Vector (*.svg);;PDF Vector (*.pdf)",
        )
        if not path:
            return
        if not os.path.splitext(path)[1]:
            if "SVG" in selected_filter:
                path += ".svg"
            elif "PDF" in selected_filter:
                path += ".pdf"
            else:
                path += ".png"

        try:
            save_figure_to_file(fig, path, cfg.dpi)
        except Exception as exc:
            QMessageBox.warning(self, "Export Error", f"Failed to save figure:\n{exc}")

    def save_settings(self) -> None:
        self.config_saved = True
        self.accept()

    def copy_and_close(self) -> None:
        cfg = self.get_config()
        try:
            fig = render_publication_figure(self._slices, cfg)
            png_bytes = render_figure_to_png_bytes(fig, dpi=cfg.dpi)
            self.last_copied_size = copy_png_bytes_to_clipboard(png_bytes)
        except Exception as exc:
            QMessageBox.warning(self, "Copy Failed", str(exc))
            return
        self.copied_to_clipboard = True
        self.config_saved = True
        self.accept()
