#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
默认只读取前两个非时间数据通道（保留 Time 轴）的单元测试与 UI 测试。
运行: QT_QPA_PLATFORM=offscreen pytest --import-mode=importlib tests/test_channel_limit.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import h5py
import nptdms
from nptdms import ChannelObject, TdmsWriter
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.data_processor import FileDataProcessor  # noqa: E402


def test_tdms_loads_only_first_two_data_channels_plus_time_by_default(tmp_path):
    path = str(tmp_path / "four_ch.tdms")
    with TdmsWriter(path) as writer:
        writer.write_segment([
            ChannelObject("G", "Time", np.array([0.0, 0.1, 0.2])),
            ChannelObject("G", "Current", np.array([1.0, 2.0, 3.0]), properties={"wf_increment": 1e-4}),
            ChannelObject("G", "Voltage", np.array([0.5, 0.5, 0.5]), properties={"wf_increment": 1e-4}),
            ChannelObject("G", "Aux1", np.array([9.0, 9.0, 9.0]), properties={"wf_increment": 1e-4}),
            ChannelObject("G", "Aux2", np.array([8.0, 8.0, 8.0]), properties={"wf_increment": 1e-4}),
        ])

    proc = FileDataProcessor()
    assert proc.max_data_channels == 2
    ok, data, info = proc.load_file(path)
    assert ok is True
    assert list(data.keys()) == ["G/Time", "G/Current", "G/Voltage"]
    assert info["Channels"] == 5

    ok_all, data_all, _ = proc.load_file(path, max_data_channels=None)
    assert ok_all is True
    assert len(data_all) == 5


def test_h5_keeps_time_and_first_two_data_channels(tmp_path):
    path = str(tmp_path / "with_time.h5")
    with h5py.File(path, "w") as f:
        f.create_dataset("Current", data=np.array([1.0, 2.0, 3.0]))
        f.create_dataset("Time", data=np.array([0.0, 0.01, 0.02]))
        f.create_dataset("Voltage", data=np.array([0.1, 0.1, 0.1]))
        f.create_dataset("Z_Extra", data=np.array([9.0, 9.0, 9.0]))

    proc = FileDataProcessor()
    ok, data, info = proc.load_file(path)
    assert ok is True
    assert set(data.keys()) == {"Time", "Current", "Voltage"}
    assert "Z_Extra" not in data

    ok_all, data_all, _ = proc.load_file(path, max_data_channels=None)
    assert ok_all is True
    assert set(data_all.keys()) == {"Time", "Current", "Voltage", "Z_Extra"}


def test_csv_keeps_time_and_first_two_data_columns(tmp_path):
    path = tmp_path / "multi.csv"
    path.write_text(
        "Time,Voltage,Current,Aux1,Aux2\n0.0,0.1,1.0,5.0,6.0\n0.1,0.1,1.2,5.1,6.1\n",
        encoding="utf-8",
    )

    proc = FileDataProcessor()
    ok, data, _ = proc.load_file(str(path))
    assert ok is True
    assert list(data.keys()) == ["Time", "Voltage", "Current"]

    ok_all, data_all, _ = proc.load_file(str(path), max_data_channels=None)
    assert ok_all is True
    assert list(data_all.keys()) == ["Time", "Voltage", "Current", "Aux1", "Aux2"]


def test_abf_loads_only_first_two_channels_by_default(tmp_path, monkeypatch):
    import core.data_processor as dp_mod

    abf_path = tmp_path / "fake.abf"
    abf_path.write_bytes(b"ABF ")

    class FakeABF:
        def __init__(self, _path):
            self.channelCount = 4
            self.dataRate = 50000
            self.sweepPointCount = 3
            self.protocol = "gapfree"
            self.abfDateTime = "2026-11-24"
            self.sweepY = np.zeros(3)

        def setSweep(self, sweepNumber=0, channel=0):
            self.sweepY = np.full(3, float(channel + 1))

    monkeypatch.setattr(dp_mod, "ABF_SUPPORT", True)
    monkeypatch.setattr(dp_mod, "pyabf", type("FakeMod", (), {"ABF": FakeABF}))

    proc = FileDataProcessor()
    ok, data, info = proc.load_file(str(abf_path))
    assert ok is True
    assert list(data.keys()) == ["Channel 1", "Channel 2"]
    assert info["Channels"] == 4

    ok_all, data_all, _ = proc.load_file(str(abf_path), max_data_channels=None)
    assert ok_all is True
    assert list(data_all.keys()) == ["Channel 1", "Channel 2", "Channel 3", "Channel 4"]


def test_main_window_limit_two_channels_toggle(tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QApplication
    from gui.main_window import FileExplorerApp
    from utils.config_manager import ConfigManager
    from utils.notes_manager import NotesManager

    app = QApplication.instance() or QApplication([])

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
        lambda self, notes_dir="": orig_notes_init(self, str(tmp_path / "notes")),
    )

    csv_path = tmp_path / "three_ch.csv"
    csv_path.write_text(
        "Time,Voltage,Current,Aux\n0.0,0.1,1.0,7.0\n0.001,0.1,1.2,7.1\n",
        encoding="utf-8",
    )

    window = FileExplorerApp()
    assert window.viz_controls_tab.limit_channels_check.isChecked() is True

    window.current_folder = str(tmp_path)
    window.folder_path.setText(str(tmp_path))
    window.load_folder_contents(str(tmp_path))

    item = next(
        window.file_list.item(i)
        for i in range(window.file_list.count())
        if window.file_list.item(i).text() == "three_ch.csv"
    )
    window.on_file_selected(item)
    assert set(window.data_processor.current_data.keys()) == {"Time", "Voltage", "Current"}

    # Uncheck -> reloads all channels
    window.viz_controls_tab.limit_channels_check.setChecked(False)
    app.processEvents()
    assert set(window.data_processor.current_data.keys()) == {"Time", "Voltage", "Current", "Aux"}
    assert "Aux" in window.visualizer.visible_channels

    window.close()
