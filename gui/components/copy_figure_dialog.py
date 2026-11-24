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
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.figure_exporter import (
    PRESET_SPECS,
    ChannelOverride,
    ChannelViewSlice,
    FigureExportConfig,
    clean_channel_label,
    render_figure_to_png_bytes,
    render_publication_figure,
    save_figure_to_file,
)
from gui.styles import UI, button_css, dialog_style


def copy_png_bytes_to_clipboard(png_bytes: bytes) -> tuple[int, int]:
    """将高 DPI PNG 字节流与位图同时写入系统剪切板，返回 (width, height)。"""
    qimg = QImage.fromData(png_bytes)
    if qimg.isNull():
        raise ValueError("Failed to decode rendered PNG bytes into QImage")

    mime = QMimeData()
    mime.setData("image/png", QByteArray(png_bytes))
    mime.setImageData(qimg)
    QApplication.clipboard().setMimeData(mime)
    return qimg.width(), qimg.height()


def copy_array_to_clipboard(arr_u8: np.ndarray) -> tuple[int, int]:
    """将连续 uint8 图像数组编码为 PNG 后写入剪切板，返回 (width, height)。"""
    buf = BytesIO()
    Image.fromarray(np.ascontiguousarray(arr_u8, dtype=np.uint8)).save(buf, format="PNG")
    return copy_png_bytes_to_clipboard(buf.getvalue())


class CopyFigureDialog(QDialog):
    """论文/PPT 级视图排版设置与实时预览窗口。"""

    def __init__(
        self,
        slices: list[ChannelViewSlice],
        config: FigureExportConfig,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Figure Export & Style Settings")
        self.setStyleSheet(dialog_style())
        self.resize(980, 620)

        self._slices = list(slices)
        self._initial_config = FigureExportConfig.from_dict(config.to_dict())
        self._channel_rows: dict[str, tuple[QCheckBox, QLineEdit, QComboBox]] = {}
        self._preview_pixmap: QPixmap | None = None

        self.copied_to_clipboard = False
        self.config_saved = False
        self.last_copied_size: tuple[int, int] | None = None

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(120)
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

        # 左侧参数滚动区
        left_content = QWidget()
        left_layout = QVBoxLayout(left_content)
        left_layout.setContentsMargins(0, 0, 4, 0)
        left_layout.setSpacing(10)

        # 1. 版式与外观
        layout_group = QGroupBox("Layout & Style")
        layout_form = QFormLayout(layout_group)
        layout_form.setSpacing(8)

        self.preset_combo = QComboBox()
        for key, spec in PRESET_SPECS.items():
            self.preset_combo.addItem(spec["label"], key)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)

        self.style_combo = QComboBox()
        self.style_combo.addItem("Classic Open Axes", "axes")
        self.style_combo.addItem("Scale Bar", "scalebar")
        self.style_combo.currentIndexChanged.connect(self._schedule_preview)

        self.color_combo = QComboBox()
        self.color_combo.addItem("NPA Blue (#2181a8)", "npa_blue")
        self.color_combo.addItem("Ink Black (#111827)", "black")
        self.color_combo.addItem("Multi-color Palette", "palette")
        self.color_combo.currentIndexChanged.connect(self._schedule_preview)

        self.linewidth_spin = QDoubleSpinBox()
        self.linewidth_spin.setRange(0.4, 3.5)
        self.linewidth_spin.setSingleStep(0.1)
        self.linewidth_spin.setDecimals(1)
        self.linewidth_spin.valueChanged.connect(self._schedule_preview)

        self.dpi_combo = QComboBox()
        self.dpi_combo.addItem("300 DPI (PPT / Print)", 300)
        self.dpi_combo.addItem("600 DPI (High-Res Paper)", 600)
        self.dpi_combo.currentIndexChanged.connect(self._schedule_preview)

        layout_form.addRow("Preset:", self.preset_combo)
        layout_form.addRow("Style:", self.style_combo)
        layout_form.addRow("Color:", self.color_combo)
        layout_form.addRow("Line Width:", self.linewidth_spin)
        layout_form.addRow("Resolution:", self.dpi_combo)
        left_layout.addWidget(layout_group)

        # 2. 坐标轴与标题
        axis_group = QGroupBox("Time & Annotations")
        axis_layout = QVBoxLayout(axis_group)
        axis_layout.setSpacing(6)

        self.zero_time_check = QCheckBox("Zero-start visible time (0 .. Δt)")
        self.zero_time_check.toggled.connect(self._schedule_preview)
        axis_layout.addWidget(self.zero_time_check)

        unit_row = QHBoxLayout()
        unit_row.addWidget(QLabel("Time Unit:"))
        self.time_unit_combo = QComboBox()
        self.time_unit_combo.addItem("Auto (µs / ms / s)", "auto")
        self.time_unit_combo.addItem("µs", "us")
        self.time_unit_combo.addItem("ms", "ms")
        self.time_unit_combo.addItem("s", "s")
        self.time_unit_combo.currentIndexChanged.connect(self._schedule_preview)
        unit_row.addWidget(self.time_unit_combo, 1)
        axis_layout.addLayout(unit_row)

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

        # 3. 通道微调
        channels_group = QGroupBox("Channels & Units")
        channels_layout = QVBoxLayout(channels_group)
        channels_layout.setSpacing(6)
        for sl in self._slices:
            row = QHBoxLayout()
            row.setSpacing(6)
            chk = QCheckBox()
            chk.setChecked(True)
            chk.toggled.connect(self._schedule_preview)

            edit = QLineEdit(clean_channel_label(sl.raw_name))
            edit.setToolTip(f"Original: {sl.raw_name}")
            edit.textChanged.connect(self._schedule_preview)

            scale_combo = QComboBox()
            scale_combo.addItem("×1", 1.0)
            scale_combo.addItem("×1000", 1000.0)
            scale_combo.addItem("×0.001", 0.001)
            scale_combo.setToolTip("Unit multiplier for exported figure only")
            scale_combo.currentIndexChanged.connect(self._schedule_preview)

            row.addWidget(chk)
            row.addWidget(edit, 1)
            row.addWidget(scale_combo)
            channels_layout.addLayout(row)
            self._channel_rows[sl.raw_name] = (chk, edit, scale_combo)

        left_layout.addWidget(channels_group)
        left_layout.addStretch(1)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setWidget(left_content)
        left_scroll.setMinimumWidth(330)
        left_scroll.setMaximumWidth(370)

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
        self.preview_label.setStyleSheet(f"background-color: {UI['surface']};")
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

    def _apply_config_to_widgets(self, cfg: FigureExportConfig) -> None:
        for w in (
            self.preset_combo,
            self.style_combo,
            self.color_combo,
            self.linewidth_spin,
            self.dpi_combo,
            self.zero_time_check,
            self.time_unit_combo,
            self.show_grid_check,
            self.show_title_check,
            self.title_edit,
        ):
            w.blockSignals(True)

        self.preset_combo.setCurrentIndex(max(0, self.preset_combo.findData(cfg.preset)))
        self.style_combo.setCurrentIndex(max(0, self.style_combo.findData(cfg.style)))
        self.color_combo.setCurrentIndex(max(0, self.color_combo.findData(cfg.color_scheme)))
        self.linewidth_spin.setValue(cfg.linewidth)
        dpi_idx = self.dpi_combo.findData(cfg.dpi)
        self.dpi_combo.setCurrentIndex(dpi_idx if dpi_idx >= 0 else 0)
        self.zero_time_check.setChecked(cfg.zero_time)
        self.time_unit_combo.setCurrentIndex(max(0, self.time_unit_combo.findData(cfg.time_unit)))
        self.show_grid_check.setChecked(cfg.show_grid)
        self.show_title_check.setChecked(cfg.show_title)
        self.title_edit.setText(cfg.custom_title)
        self.title_edit.setEnabled(cfg.show_title)

        for raw_name, (chk, edit, scale_combo) in self._channel_rows.items():
            chk.blockSignals(True)
            edit.blockSignals(True)
            scale_combo.blockSignals(True)
            ov = cfg.channel_overrides.get(raw_name)
            if ov is not None:
                chk.setChecked(ov.visible)
                edit.setText(ov.label.strip() or clean_channel_label(raw_name))
                s_idx = scale_combo.findData(ov.scale_factor)
                scale_combo.setCurrentIndex(s_idx if s_idx >= 0 else 0)
            else:
                chk.setChecked(True)
                edit.setText(clean_channel_label(raw_name))
                scale_combo.setCurrentIndex(0)
            chk.blockSignals(False)
            edit.blockSignals(False)
            scale_combo.blockSignals(False)

        for w in (
            self.preset_combo,
            self.style_combo,
            self.color_combo,
            self.linewidth_spin,
            self.dpi_combo,
            self.zero_time_check,
            self.time_unit_combo,
            self.show_grid_check,
            self.show_title_check,
            self.title_edit,
        ):
            w.blockSignals(False)

    def get_config(self) -> FigureExportConfig:
        overrides = dict(self._initial_config.channel_overrides)
        for raw_name, (chk, edit, scale_combo) in self._channel_rows.items():
            text = edit.text().strip()
            default_lbl = clean_channel_label(raw_name)
            label_val = "" if text == default_lbl else text
            overrides[raw_name] = ChannelOverride(
                visible=chk.isChecked(),
                label=label_val,
                scale_factor=float(scale_combo.currentData()),
            )
        return FigureExportConfig(
            style=self.style_combo.currentData(),
            preset=self.preset_combo.currentData(),
            dpi=int(self.dpi_combo.currentData()),
            zero_time=self.zero_time_check.isChecked(),
            time_unit=self.time_unit_combo.currentData(),
            linewidth=float(self.linewidth_spin.value()),
            color_scheme=self.color_combo.currentData(),
            show_grid=self.show_grid_check.isChecked(),
            show_title=self.show_title_check.isChecked(),
            custom_title=self.title_edit.text().strip(),
            channel_overrides=overrides,
        )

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
            w_mm = spec["width_in"] * 25.4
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

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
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
