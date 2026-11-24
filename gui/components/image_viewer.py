#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
显微镜与位图图像预览组件（QGraphicsView）。
"""

import numpy as np
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core.image_loader import (
    ImageData,
    apply_display_adjustments,
    compute_auto_window,
)
from gui.styles import UI

MIN_SCALE = 0.05
MAX_SCALE = 32.0
FAST_TRANSFORM_THRESHOLD = 3.0


def _contrast_from_slider(slider_value: int) -> float:
    """将 [-100, 100] 滑块值对称映射为 [0.25, 4.0] 对比度倍率（0 -> 1.0）。"""
    return float(2.0 ** (slider_value / 50.0))


def _array_to_qpixmap(arr_u8: np.ndarray) -> QPixmap:
    """将连续 uint8 数组拷贝转换为 QPixmap，避免悬空缓冲区。"""
    arr = np.ascontiguousarray(arr_u8, dtype=np.uint8)
    h, w = arr.shape[:2]
    if arr.ndim == 2:
        qimg = QImage(arr.data, w, h, w, QImage.Format.Format_Grayscale8)
    elif arr.ndim == 3 and arr.shape[2] == 3:
        qimg = QImage(arr.data, w, h, w * 3, QImage.Format.Format_RGB888)
    elif arr.ndim == 3 and arr.shape[2] == 4:
        qimg = QImage(arr.data, w, h, w * 4, QImage.Format.Format_RGBA8888)
    else:
        raise ValueError(f"Unsupported display array shape: {arr.shape}")
    return QPixmap.fromImage(qimg.copy())


class _ImageGraphicsView(QGraphicsView):
    """支持光标中心缩放、左键平移、双击切换及像素坐标悬停的画布。"""

    zoom_changed = pyqtSignal(float)
    pixel_hovered = pyqtSignal(int, int)
    double_clicked = pyqtSignal()
    resized = pyqtSignal()

    def __init__(self, scene: QGraphicsScene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setBackgroundBrush(QColor(UI["surface"]))
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

    def current_scale(self) -> float:
        return float(self.transform().m11())

    def set_scale(self, factor: float) -> None:
        clamped = max(MIN_SCALE, min(MAX_SCALE, float(factor)))
        self.resetTransform()
        self.scale(clamped, clamped)
        self._emit_scale()

    def _emit_scale(self) -> None:
        scale = self.current_scale()
        self.setRenderHint(
            QPainter.RenderHint.SmoothPixmapTransform,
            scale < FAST_TRANSFORM_THRESHOLD,
        )
        self.zoom_changed.emit(scale)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta == 0:
            super().wheelEvent(event)
            return
        step = 1.15 if delta > 0 else (1.0 / 1.15)
        cur = self.current_scale()
        target = max(MIN_SCALE, min(MAX_SCALE, cur * step))
        actual_factor = target / cur if cur > 0 else 1.0
        self.scale(actual_factor, actual_factor)
        self._emit_scale()
        event.accept()

    def mouseMoveEvent(self, event):
        scene_pt = self.mapToScene(event.position().toPoint())
        self.pixel_hovered.emit(int(np.floor(scene_pt.x())), int(np.floor(scene_pt.y())))
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.pixel_hovered.emit(-1, -1)
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()


class ImageViewerWidget(QWidget):
    """显微镜图像预览控件（含外部控制栏与中央画布）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._image_data: ImageData | None = None
        self._title = ""
        self._vmin = 0.0
        self._vmax = 255.0
        self._fit_mode = True

        self.toolbar = self._build_toolbar()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._scene = QGraphicsScene(self)
        self._pixmap_item = QGraphicsPixmapItem()
        self._scene.addItem(self._pixmap_item)

        self.view = _ImageGraphicsView(self._scene, self)
        self.view.zoom_changed.connect(self._on_view_zoom_changed)
        self.view.pixel_hovered.connect(self._on_pixel_hovered)
        self.view.double_clicked.connect(self._toggle_fit_actual)
        self.view.resized.connect(self._on_view_resized)

        bottom_bar = QWidget()
        bottom_layout = QHBoxLayout(bottom_bar)
        bottom_layout.setContentsMargins(6, 2, 6, 2)
        bottom_layout.setSpacing(10)

        self.info_label = QLabel("No image loaded")
        self.info_label.setProperty("role", "hint")
        self.pixel_readout_label = QLabel("")
        self.pixel_readout_label.setProperty("role", "hint")

        bottom_layout.addWidget(self.info_label, 1)
        bottom_layout.addWidget(self.pixel_readout_label)

        layout.addWidget(self.view, 1)
        layout.addWidget(bottom_bar)

    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setStyleSheet(
            f"""
            QSlider::groove:horizontal {{
                height: 4px;
                background: {UI["border"]};
                border-radius: 2px;
            }}
            QSlider::sub-page:horizontal {{
                background: {UI["accent"]};
                border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                background: {UI["surface"]};
                border: 1px solid {UI["border_strong"]};
                width: 12px;
                height: 12px;
                margin: -4px 0;
                border-radius: 6px;
            }}
            """
        )
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(2, 0, 2, 0)
        hl.setSpacing(4)

        self.fit_button = QPushButton("Fit")
        self.fit_button.setProperty("variant", "tool")
        self.fit_button.setToolTip("Fit image to window")
        self.fit_button.clicked.connect(self.fit_to_window)

        self.actual_size_button = QPushButton("1:1")
        self.actual_size_button.setProperty("variant", "tool")
        self.actual_size_button.setToolTip("Show at 100% original pixel size")
        self.actual_size_button.clicked.connect(self.zoom_actual_size)

        self.zoom_label = QLabel("100%")
        self.zoom_label.setProperty("role", "hint")
        self.zoom_label.setMinimumWidth(44)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFixedSize(1, 16)
        sep.setStyleSheet(f"background-color: {UI['border']}; border: none;")

        self.auto_contrast_button = QPushButton("Auto")
        self.auto_contrast_button.setProperty("variant", "tool")
        self.auto_contrast_button.setToolTip("Auto contrast (0.5% - 99.5% percentile stretch)")
        self.auto_contrast_button.clicked.connect(self.apply_auto_contrast)

        bright_lbl = QLabel("Bright")
        bright_lbl.setProperty("role", "hint")
        self.brightness_slider = QSlider(Qt.Orientation.Horizontal)
        self.brightness_slider.setRange(-100, 100)
        self.brightness_slider.setValue(0)
        self.brightness_slider.setFixedWidth(84)
        self.brightness_slider.setToolTip("Preview brightness offset (-100 to +100)")
        self.brightness_slider.valueChanged.connect(self._on_adjustments_changed)

        contrast_lbl = QLabel("Contrast")
        contrast_lbl.setProperty("role", "hint")
        self.contrast_slider = QSlider(Qt.Orientation.Horizontal)
        self.contrast_slider.setRange(-100, 100)
        self.contrast_slider.setValue(0)
        self.contrast_slider.setFixedWidth(84)
        self.contrast_slider.setToolTip("Preview contrast gain (0.25x to 4.0x)")
        self.contrast_slider.valueChanged.connect(self._on_adjustments_changed)

        self.reset_button = QPushButton("Reset")
        self.reset_button.setProperty("variant", "tool")
        self.reset_button.setToolTip("Reset brightness and contrast")
        self.reset_button.clicked.connect(self.reset_adjustments)

        hl.addWidget(self.fit_button)
        hl.addWidget(self.actual_size_button)
        hl.addWidget(self.zoom_label)
        hl.addSpacing(4)
        hl.addWidget(sep)
        hl.addSpacing(4)
        hl.addWidget(self.auto_contrast_button)
        hl.addWidget(bright_lbl)
        hl.addWidget(self.brightness_slider)
        hl.addWidget(contrast_lbl)
        hl.addWidget(self.contrast_slider)
        hl.addWidget(self.reset_button)
        hl.addStretch(1)
        return bar

    def set_image(self, image_data: ImageData, title: str = "") -> None:
        self._image_data = image_data
        self._title = title
        self._vmin, self._vmax = image_data.default_window
        self._reset_sliders_silently()
        self._render_pixmap()
        self._scene.setSceneRect(0, 0, image_data.width, image_data.height)
        self.info_label.setText(
            f"{title}  |  {image_data.width} × {image_data.height} px  |  "
            f"{image_data.bit_depth}-bit {image_data.mode}"
        )
        self.pixel_readout_label.setText("")
        self.fit_to_window()

    def clear(self) -> None:
        self._image_data = None
        self._title = ""
        self._pixmap_item.setPixmap(QPixmap())
        self.info_label.setText("No image loaded")
        self.pixel_readout_label.setText("")

    def fit_to_window(self) -> None:
        self._fit_mode = True
        if self._image_data is None or self._pixmap_item.pixmap().isNull():
            return
        self.view.resetTransform()
        self.view.fitInView(self._pixmap_item, Qt.AspectRatioMode.KeepAspectRatio)
        scale = self.view.current_scale()
        self._apply_transform_mode(scale)
        self._update_zoom_label(scale)

    def zoom_actual_size(self) -> None:
        self._fit_mode = False
        if self._image_data is None:
            return
        self.view.set_scale(1.0)

    def apply_auto_contrast(self) -> None:
        if self._image_data is None:
            return
        self._vmin, self._vmax = compute_auto_window(self._image_data.array)
        self._reset_sliders_silently()
        self._render_pixmap()

    def reset_adjustments(self) -> None:
        if self._image_data is None:
            return
        self._vmin, self._vmax = self._image_data.default_window
        self._reset_sliders_silently()
        self._render_pixmap()

    def format_pixel_readout(self, ix: int, iy: int) -> str:
        if self._image_data is None:
            return ""
        if not (0 <= ix < self._image_data.width and 0 <= iy < self._image_data.height):
            return ""
        val = self._image_data.array[iy, ix]
        if np.ndim(val) == 0:
            formatted = (
                f"{int(val)}"
                if np.issubdtype(self._image_data.array.dtype, np.integer)
                else f"{float(val):.4g}"
            )
            return f"x={ix}, y={iy}  |  val={formatted}"
        if len(val) == 3:
            return f"x={ix}, y={iy}  |  RGB=({int(val[0])}, {int(val[1])}, {int(val[2])})"
        if len(val) >= 4:
            return (
                f"x={ix}, y={iy}  |  "
                f"RGBA=({int(val[0])}, {int(val[1])}, {int(val[2])}, {int(val[3])})"
            )
        return ""

    def _reset_sliders_silently(self) -> None:
        self.brightness_slider.blockSignals(True)
        self.contrast_slider.blockSignals(True)
        self.brightness_slider.setValue(0)
        self.contrast_slider.setValue(0)
        self.brightness_slider.blockSignals(False)
        self.contrast_slider.blockSignals(False)

    def _on_adjustments_changed(self) -> None:
        self._render_pixmap()

    def _apply_transform_mode(self, scale: float) -> None:
        mode = (
            Qt.TransformationMode.FastTransformation
            if scale >= FAST_TRANSFORM_THRESHOLD
            else Qt.TransformationMode.SmoothTransformation
        )
        self._pixmap_item.setTransformationMode(mode)

    def render_adjusted_array(self) -> np.ndarray | None:
        """返回当前显示参数（Auto/Brightness/Contrast）映射后的 uint8 图像数组。"""
        if self._image_data is None:
            return None
        return apply_display_adjustments(
            self._image_data.array,
            self._vmin,
            self._vmax,
            brightness=float(self.brightness_slider.value()),
            contrast=_contrast_from_slider(self.contrast_slider.value()),
        )

    def _render_pixmap(self) -> None:
        arr_u8 = self.render_adjusted_array()
        if arr_u8 is None:
            return
        pixmap = _array_to_qpixmap(arr_u8)
        self._apply_transform_mode(self.view.current_scale())
        self._pixmap_item.setPixmap(pixmap)

    def _toggle_fit_actual(self) -> None:
        if self._fit_mode:
            self.zoom_actual_size()
        else:
            self.fit_to_window()

    def _on_view_zoom_changed(self, scale: float) -> None:
        self._fit_mode = False
        self._apply_transform_mode(scale)
        self._update_zoom_label(scale)

    def _on_view_resized(self) -> None:
        if self._fit_mode and self._image_data is not None:
            self.fit_to_window()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._fit_mode and self._image_data is not None:
            self.fit_to_window()

    def _on_pixel_hovered(self, ix: int, iy: int) -> None:
        self.pixel_readout_label.setText(self.format_pixel_readout(ix, iy))

    def _update_zoom_label(self, scale: float) -> None:
        self.zoom_label.setText(f"{round(scale * 100):.0f}%")
