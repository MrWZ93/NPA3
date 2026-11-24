#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
显微镜图像预览组件与主窗口集成的无头 UI 测试。
运行: QT_QPA_PLATFORM=offscreen pytest --import-mode=importlib tests/test_image_preview_ui.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.image_loader import ImageData  # noqa: E402
from gui.components.image_viewer import ImageViewerWidget  # noqa: E402


_APP = None


def _app():
    global _APP
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return _APP


def test_image_viewer_zoom_adjustments_and_pixel_readout():
    _app()
    viewer = ImageViewerWidget()
    viewer.resize(640, 480)
    viewer.show()
    QApplication.processEvents()

    arr = np.full((100, 200), 60, dtype=np.uint8)
    arr[20, 40] = 210
    img = ImageData(
        array=arr,
        mode="L",
        width=200,
        height=100,
        bit_depth=8,
        n_frames=1,
        default_window=(0.0, 255.0),
    )

    viewer.set_image(img, title="lipid_edge.tif")
    QApplication.processEvents()

    assert "lipid_edge.tif" in viewer.info_label.text()
    assert "200 × 100 px" in viewer.info_label.text()
    assert viewer.format_pixel_readout(40, 20) == "x=40, y=20  |  val=210"
    assert viewer.format_pixel_readout(5, 5) == "x=5, y=5  |  val=60"
    assert viewer.format_pixel_readout(-1, 5) == ""

    viewer.zoom_actual_size()
    assert viewer.zoom_label.text() == "100%"

    viewer.fit_to_window()
    assert viewer._fit_mode is True

    viewer.brightness_slider.setValue(30)
    viewer.contrast_slider.setValue(40)
    viewer.apply_auto_contrast()
    assert viewer.brightness_slider.value() == 0
    assert viewer.contrast_slider.value() == 0

    viewer.brightness_slider.setValue(-25)
    viewer.reset_adjustments()
    assert viewer.brightness_slider.value() == 0
    assert viewer.contrast_slider.value() == 0
    assert (viewer._vmin, viewer._vmax) == (0.0, 255.0)
    assert viewer.format_pixel_readout(40, 20) == "x=40, y=20  |  val=210"

    # RGB pixel readout
    rgb = np.zeros((20, 20, 3), dtype=np.uint8)
    rgb[3, 7] = [10, 20, 30]
    viewer.set_image(
        ImageData(
            array=rgb,
            mode="RGB",
            width=20,
            height=20,
            bit_depth=8,
            n_frames=1,
            default_window=(0.0, 255.0),
        ),
        title="color.png",
    )
    assert viewer.format_pixel_readout(7, 3) == "x=7, y=3  |  RGB=(10, 20, 30)"

    viewer.close()


def test_main_window_image_and_timeseries_mode_switching(tmp_path, monkeypatch):
    import h5py
    from PIL import Image, TiffImagePlugin
    from PyQt6.QtWidgets import QMessageBox

    from gui.main_window import FileExplorerApp
    from utils.config_manager import ConfigManager
    from utils.notes_manager import NotesManager

    _app()

    cfg_dir = tmp_path / ".npa"
    cfg_dir.mkdir()

    def fake_cfg_init(self, config_file="config.json"):
        self.config_dir = str(cfg_dir)
        self.config_file = str(cfg_dir / config_file)
        self.config = self.load_config()

    monkeypatch.setattr(ConfigManager, "__init__", fake_cfg_init)

    notes_dir = tmp_path / "notes"
    orig_notes_init = NotesManager.__init__
    monkeypatch.setattr(
        NotesManager,
        "__init__",
        lambda self, notes_dir=str(notes_dir): orig_notes_init(self, str(tmp_path / "notes")),
    )

    ome_xml = """<?xml version="1.0" encoding="UTF-8"?>
<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2015-01">
   <Instrument ID="Instrument:1">
      <Objective ID="Objective:1" Model="20x"/>
   </Instrument>
   <Image ID="Image:0" Name="lipid.tif">
      <AcquisitionDate>2026-11-18T18:39:03</AcquisitionDate>
      <Description>Camera Name: DS-Qi1Mc-U2
Modality: Widefield Fluorescence
Exposure: AE 1.5 s
Gain: 1.20x</Description>
      <Pixels DimensionOrder="XYCZT" ID="Pixels:0" SizeC="1" SizeT="1" SizeX="32" SizeY="24" SizeZ="1" Type="uint8"/>
   </Image>
</OME>
"""

    csv_path = tmp_path / "trace.csv"
    csv_path.write_text("Time,Current\n0.0,1.0\n0.001,1.5\n0.002,1.2\n", encoding="utf-8")

    h5_path = tmp_path / "proc_trace.h5"
    with h5py.File(h5_path, "w") as f:
        f.create_dataset("Current", data=np.array([1.0, 1.5, 1.2]))

    tif_path = tmp_path / "lipid.tif"
    info = TiffImagePlugin.ImageFileDirectory_v2()
    info[270] = ome_xml
    Image.fromarray(np.full((24, 32), 120, dtype=np.uint8), mode="L").save(
        tif_path, tiffinfo=info
    )

    bad_png = tmp_path / "broken.png"
    bad_png.write_bytes(b"corrupted")

    warnings = []
    infos = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: infos.append(args))

    window = FileExplorerApp()
    window.current_folder = str(tmp_path)
    window.folder_path.setText(str(tmp_path))
    window.load_folder_contents(str(tmp_path))
    window.scan_processed_files()

    names = [window.file_list.item(i).text() for i in range(window.file_list.count())]
    assert "lipid.tif" in names
    assert "trace.csv" in names
    assert "broken.png" in names

    # 1. Load CSV -> timeseries mode
    csv_item = next(
        window.file_list.item(i)
        for i in range(window.file_list.count())
        if window.file_list.item(i).text() == "trace.csv"
    )
    window.on_file_selected(csv_item)
    assert window.center_stack.currentIndex() == 0
    assert window.header_stack.currentIndex() == 0
    assert window.tabs.isTabEnabled(1) is True
    assert window.tabs.isTabEnabled(2) is True
    assert all(btn.isEnabled() for btn in window._timeseries_toolbar_buttons)

    # 2. Load TIF -> switches to image mode and disables timeseries tabs/tools
    window.tabs.setCurrentIndex(1)
    tif_item = next(
        window.file_list.item(i)
        for i in range(window.file_list.count())
        if window.file_list.item(i).text() == "lipid.tif"
    )
    window.on_file_selected(tif_item)
    assert window.center_stack.currentIndex() == 1
    assert window.header_stack.currentIndex() == 1
    assert window.tabs.currentIndex() == 0
    assert window.tabs.isTabEnabled(1) is False
    assert window.tabs.isTabEnabled(2) is False
    assert all(not btn.isEnabled() for btn in window._timeseries_toolbar_buttons)
    assert "DS-Qi1Mc-U2" in window.details_tab.info_label.toPlainText()
    assert "lipid.tif" in window.notes_tab.info_label.text()

    # Notes save/reload works for image files
    window.notes_tab.notes_edit.setPlainText("Lipid vesicle on pore edge")
    window.notes_tab.save_note()
    assert window.notes_manager.load_note(str(tif_path)) == "Lipid vesicle on pore edge"

    # 3. Selecting broken image shows warning and preserves current valid image view
    bad_item = next(
        window.file_list.item(i)
        for i in range(window.file_list.count())
        if window.file_list.item(i).text() == "broken.png"
    )
    window.on_file_selected(bad_item)
    assert len(warnings) == 1
    assert window.current_file_path == str(tif_path)
    assert window.center_stack.currentIndex() == 1

    # 4. Selecting processed H5 from right list restores timeseries mode
    proc_item = window.processed_files_widget.files_list.item(0)
    window.processed_files_widget.files_list.setCurrentItem(proc_item)
    window.on_processed_file_selected(proc_item)
    assert window.center_stack.currentIndex() == 0
    assert window.header_stack.currentIndex() == 0
    assert window.tabs.isTabEnabled(1) is True
    assert window.tabs.isTabEnabled(2) is True
    assert all(btn.isEnabled() for btn in window._timeseries_toolbar_buttons)

    window.close()
