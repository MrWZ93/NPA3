#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CopyFigureDialog 与主窗口一键复制视图的无头 UI 测试。
运行: QT_QPA_PLATFORM=offscreen pytest --import-mode=importlib tests/test_copy_figure_ui.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.figure_exporter import ChannelViewSlice, FigureExportConfig  # noqa: E402
from core.image_loader import ImageData  # noqa: E402
from gui.components.copy_figure_dialog import (  # noqa: E402
    CopyFigureDialog,
    copy_array_to_clipboard,
    copy_png_bytes_to_clipboard,
)
from gui.components.image_viewer import ImageViewerWidget  # noqa: E402

_APP = None


def _app():
    global _APP
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return _APP


def test_image_viewer_render_adjusted_array_reflects_brightness():
    _app()
    viewer = ImageViewerWidget()
    assert viewer.render_adjusted_array() is None

    arr = np.full((12, 16), 80, dtype=np.uint8)
    viewer.set_image(
        ImageData(
            array=arr,
            mode="L",
            width=16,
            height=12,
            bit_depth=8,
            n_frames=1,
            default_window=(0.0, 255.0),
        ),
        title="img.tif",
    )
    viewer.brightness_slider.setValue(50)
    adjusted = viewer.render_adjusted_array()
    assert adjusted is not None
    assert adjusted.shape == (12, 16)
    assert adjusted[0, 0] > 80
    assert arr[0, 0] == 80
    viewer.close()


def test_clipboard_helpers_set_image_and_png_mime(tmp_path):
    app = _app()
    arr = np.full((24, 32, 3), 150, dtype=np.uint8)
    w, h = copy_array_to_clipboard(arr)
    assert (w, h) == (32, 24)
    mime = app.clipboard().mimeData()
    assert mime.hasImage()
    assert mime.hasFormat("image/png")
    assert bytes(mime.data("image/png"))[:8] == b"\x89PNG\r\n\x1a\n"


def test_copy_figure_dialog_preview_export_and_copy(tmp_path, monkeypatch):
    app = _app()
    x = np.linspace(1.0, 1.05, 200)
    slices = [
        ChannelViewSlice("Dev1/Current (nA)", x, np.sin(np.linspace(0, 6, 200)), (1.0, 1.05), (-1.2, 1.2), 1.0),
        ChannelViewSlice("Dev1/Voltage (V)", x, np.full_like(x, 0.2), (1.0, 1.05), (0.0, 0.4), 1.0),
    ]
    dlg = CopyFigureDialog(slices, FigureExportConfig())
    assert dlg.preview_label.pixmap() is not None
    assert not dlg.preview_label.pixmap().isNull()

    # Switch to scalebar + paper_single
    dlg.style_combo.setCurrentIndex(dlg.style_combo.findData("scalebar"))
    dlg.preset_combo.setCurrentIndex(dlg.preset_combo.findData("paper_single"))
    dlg.refresh_preview()
    cfg = dlg.get_config()
    assert cfg.style == "scalebar"
    assert cfg.preset == "paper_single"
    assert cfg.dpi == 600

    # Export SVG via dialog helper
    out_svg = tmp_path / "preview.svg"
    from PyQt6.QtWidgets import QFileDialog
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(out_svg), "SVG (*.svg)"))
    dlg.export_file()
    assert out_svg.exists() and "<svg" in out_svg.read_text(encoding="utf-8")

    # Unit / multiplier editor: nA -> pA and extra ×2 => total ×2000, label "I (pA)"
    ed = dlg._channel_editors["Dev1/Current (nA)"]
    assert ed.quantity_combo.currentData() == "current"
    assert ed.data_unit_combo.currentText() == "nA"
    ed.display_unit_combo.setCurrentText("pA")
    ed.gain_edit.setText("2")
    ov = dlg.get_config().channel_overrides["Dev1/Current (nA)"]
    assert (ov.data_unit, ov.display_unit, ov.scale_factor) == ("nA", "pA", 2.0)
    assert "×2000" in ed.summary_label.text() and "I (pA)" in ed.summary_label.text()
    from core.figure_exporter import render_publication_figure
    fig = render_publication_figure(slices, dlg.get_config())
    assert fig.axes[0].get_ylabel() == "I (pA)"
    assert np.allclose(fig.axes[0].get_ylim(), (-2400.0, 2400.0))

    # Quantity switch resets units to the family default; unchecking hides the channel
    ved = dlg._channel_editors["Dev1/Voltage (V)"]
    ved.quantity_combo.setCurrentIndex(ved.quantity_combo.findData("conductance"))
    assert ved.data_unit_combo.currentText() == "nS"
    assert ved.symbol_edit.text() == "G"
    ved.setChecked(False)
    assert len(render_publication_figure(slices, dlg.get_config()).axes) == 1
    ved.setChecked(True)

    # Settings round-trip into a fresh dialog
    dlg2 = CopyFigureDialog(slices, dlg.get_config())
    ed2 = dlg2._channel_editors["Dev1/Current (nA)"]
    assert ed2.display_unit_combo.currentText() == "pA" and ed2.gain() == 2.0
    dlg2.close()

    # Size / layout toggles map into the config
    dlg.width_spin.setValue(120)
    dlg.histogram_check.setChecked(True)
    dlg.offset_axes_check.setChecked(False)
    dlg.hist_bins_spin.setValue(120)
    dlg.hist_scale_combo.setCurrentIndex(dlg.hist_scale_combo.findData("log"))
    c = dlg.get_config()
    assert (c.width_mm, c.histogram, c.offset_axes) == (120.0, True, False)
    assert (c.hist_bins, c.hist_scale) == (120, "log")
    dlg.histogram_check.setChecked(False)
    assert dlg.hist_bins_spin.isEnabled() is False

    # Copy & Close writes clipboard
    dlg.copy_and_close()
    assert dlg.copied_to_clipboard is True
    assert dlg.config_saved is True
    mime = app.clipboard().mimeData()
    assert mime.hasImage() and mime.hasFormat("image/png")
    dlg.close()


def test_main_window_copy_figure_integration(tmp_path, monkeypatch):
    import io
    from PIL import Image
    from PyQt6.QtGui import QShortcut
    from PyQt6.QtWidgets import QMessageBox

    from gui.main_window import FileExplorerApp
    from utils.config_manager import ConfigManager
    from utils.notes_manager import NotesManager

    app = _app()

    cfg_dir = tmp_path / ".npa"
    cfg_dir.mkdir()

    def fake_cfg_init(self, config_file="config.json"):
        self.config_dir = str(cfg_dir)
        self.config_file = str(cfg_dir / config_file)
        self.config = self.load_config()

    monkeypatch.setattr(ConfigManager, "__init__", fake_cfg_init)

    orig_notes_init = NotesManager.__init__
    monkeypatch.setattr(
        NotesManager,
        "__init__",
        lambda self, notes_dir=str(tmp_path / "notes"): orig_notes_init(self, str(tmp_path / "notes")),
    )

    t = np.linspace(0.0, 0.5, 500)
    lines = ["Time,Current (nA),Voltage (V)\n"]
    for ti in t:
        lines.append(f"{ti:.6f},{np.sin(20 * ti):.6f},0.200000\n")
    csv_path = tmp_path / "trace.csv"
    csv_path.write_text("".join(lines), encoding="utf-8")

    img_arr = np.full((24, 32), 80, dtype=np.uint8)
    tif_path = tmp_path / "cell.tif"
    Image.fromarray(img_arr, mode="L").save(tif_path)

    infos = []
    warnings = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: infos.append(args))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))

    window = FileExplorerApp()
    window.current_folder = str(tmp_path)
    window.folder_path.setText(str(tmp_path))
    window.load_folder_contents(str(tmp_path))
    window.scan_processed_files()

    assert hasattr(window, "copy_figure_btn")
    assert hasattr(window, "figure_style_btn")
    assert isinstance(window.copy_figure_shortcut, QShortcut)

    # 1. Empty state -> returns False without writing PNG
    app.clipboard().clear()
    assert window.copy_current_view() is False
    assert len(infos) == 1
    mime0 = app.clipboard().mimeData()
    assert mime0 is None or not mime0.hasFormat("image/png")

    # 2. Time-series zoomed view -> copies 300 DPI PNG without mutating live axes
    csv_item = next(
        window.file_list.item(i)
        for i in range(window.file_list.count())
        if window.file_list.item(i).text() == "trace.csv"
    )
    window.on_file_selected(csv_item)
    assert window.figure_style_btn.isEnabled() is True
    assert window.copy_figure_btn.isEnabled() is True

    ax0 = window.visualizer.axes[0]
    ax0.set_xlim(0.1, 0.25)
    ax0.set_ylim(-0.5, 1.5)
    app.clipboard().clear()
    assert window.copy_current_view() is True

    mime = app.clipboard().mimeData()
    assert mime.hasImage() and mime.hasFormat("image/png")
    png_bytes = bytes(mime.data("image/png"))
    with Image.open(io.BytesIO(png_bytes)) as im:
        dpi_x, _ = im.info.get("dpi", (0, 0))
        assert dpi_x >= 299
    assert ax0.get_xlim() == (0.1, 0.25)
    assert ax0.get_ylim() == (-0.5, 1.5)

    # 3. Image mode -> disables Figure Style, copies adjusted full-resolution array
    tif_item = next(
        window.file_list.item(i)
        for i in range(window.file_list.count())
        if window.file_list.item(i).text() == "cell.tif"
    )
    window.on_file_selected(tif_item)
    assert window.figure_style_btn.isEnabled() is False
    assert window.copy_figure_btn.isEnabled() is True
    assert "curve" in window.figure_style_btn.toolTip().lower()

    window.image_viewer.brightness_slider.setValue(50)
    app.clipboard().clear()
    assert window.copy_current_view() is True

    img_mime = app.clipboard().mimeData()
    assert img_mime.hasImage() and img_mime.hasFormat("image/png")
    with Image.open(io.BytesIO(bytes(img_mime.data("image/png")))) as im:
        assert im.size == (32, 24)
        arr_out = np.asarray(im)
        assert int(arr_out.max()) > 80

    # 4. Switching back to timeseries re-enables Figure Style and dialog persists settings
    window.on_file_selected(csv_item)
    assert window.figure_style_btn.isEnabled() is True

    def fake_exec(dlg_self):
        dlg_self.style_combo.setCurrentIndex(dlg_self.style_combo.findData("scalebar"))
        dlg_self.save_settings()
        return dlg_self.result()

    monkeypatch.setattr(CopyFigureDialog, "exec", fake_exec)
    window.open_copy_figure_dialog()
    assert window.config_manager.config["figure_export"]["style"] == "scalebar"
    assert window._get_figure_export_config().style == "scalebar"
    assert window.copy_current_view() is True
    assert warnings == []
    window.close()
