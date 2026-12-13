"""Regression tests for serialized record updates and calibration feedback."""
from threading import Event

import h5py
import numpy as np
import pytest
from PyQt6.QtWidgets import QFileDialog

from core.file_channels import FileChannelRecords
from core.h5_save import _write_datasets
from gui.channel_units import ChannelUnitsDialog
from tests.test_b4_navigation import window
from tests.test_b74_provenance import _open_while_verifying, _wait_until, slow_hash
from tests.test_b78_fields import edit
from tests.test_b78_fix1 import wait_sync
from tests.test_b78_records import key
from tests.test_b78_ui import RAW, load, seed, source


@pytest.mark.parametrize("cloud, conflict", [(False, False), (True, False), (True, True)])
def test_back_to_back_edits(window, tmp_path, monkeypatch, cloud, conflict):
    path = source(tmp_path / "source.h5")
    seed(window, path)
    before = FileChannelRecords().get(key(path))[RAW]
    folder = tmp_path / "sync"
    if cloud:
        folder.mkdir()
        window.set_records_folder(str(folder))
        wait_sync(window)
    load(window, path)
    if conflict:
        with monkeypatch.context() as env:
            env.setenv("NPA_RECORDS_DIR", str(folder))
            assert FileChannelRecords().update(key(path), {"Voltage": "Sensor"}, {})

    release = Event()
    if cloud:
        store = window.channel_records._store
        update = store.update

        def delayed(*args, **kwargs):
            assert release.wait(5)
            return update(*args, **kwargs)

        monkeypatch.setattr(store, "update", delayed)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    try:
        edit(window, "Sensor")
        edit(window, gain=5)
        ctx = window.analysis_context()
        assert ctx.channels[RAW].display_name == "Sensor" and ctx.data[RAW][0] == 1
        window.processing_tab.filename_input.setText("during")
        window.save_processed_data()
        with h5py.File(tmp_path / "during.h5") as h:
            assert h[RAW].attrs["display_name"] == "Sensor" and h[RAW][0] == 1
    finally:
        release.set()
        wait_sync(window)

    row = FileChannelRecords().get(key(path))[RAW]
    assert row["display_name"] == ("Current" if conflict else "Sensor")
    if conflict:
        assert row == before and row["gain"] == 10 and row["unit"] == "nA"
    else:
        assert row["gain"] == 5 and row["unit"] == "pA"
    ctx = window.analysis_context()
    assert ctx.channels[RAW].display_name == "Sensor"
    assert ctx.channels[RAW].gain == 5 and ctx.channels[RAW].unit == "pA"
    np.testing.assert_allclose(ctx.data[RAW], 1)
    assert not window.analysis_context().channels["Voltage"].display_name
    if conflict:
        assert window._name_error and window._editing_channels
        dialog = window._channel_dialog
        assert dialog.names[RAW].text() == "Sensor" and dialog.error.text()
        dialog.reject()
        window.statusBar.showMessage("Other activity")
        assert "Not remembered for this file" in window.statusBar.currentMessage()
    window.processing_tab.filename_input.setText("result")
    window.save_processed_data()
    with h5py.File(tmp_path / "result.h5") as saved:
        assert saved[RAW].attrs["display_name"] == "Sensor"
        assert "display_name" not in saved["Voltage"].attrs
        assert saved[RAW].attrs["calibration_gain"] == 5 and saved[RAW].attrs["unit_string"] == "pA"
        np.testing.assert_allclose(saved[RAW][:], 1)
    assert "File saved" in window.statusBar.currentMessage()
    assert ("Not remembered for this file" in window.statusBar.currentMessage()) == conflict
    if conflict:
        for part in (RAW, "name", "gain", "unit"):
            assert part in window.statusBar.currentMessage()
        edit(window, "Probe")
        wait_sync(window)
        row = FileChannelRecords().get(key(path))[RAW]
        assert (row["display_name"], row["gain"], row["unit"]) == ("Probe", 5, "pA")
        assert window.analysis_context().channels[RAW].display_name == "Probe"


def test_rejected_combined_edit(window, tmp_path, monkeypatch):
    path = source(tmp_path / "input.h5")
    seed(window, path)
    folder = tmp_path / "sync"
    folder.mkdir()
    window.set_records_folder(str(folder))
    wait_sync(window)
    load(window, path)
    with monkeypatch.context() as env:
        env.setenv("NPA_RECORDS_DIR", str(folder))
        assert FileChannelRecords().update(key(path), {"Voltage": "Sensor"}, {})
    window.set_channel_calibration({RAW: dict(gain=4, unit="pA")}, names={RAW: "Sensor"})
    wait_sync(window)
    dlg = window._channel_dialog
    assert window.analysis_context().data[RAW][0] == .8
    assert window.analysis_context().channels[RAW].unit == "pA"
    assert dlg.names[RAW].text() == "Sensor" and float(dlg.gains[RAW].text()) == 4
    dlg.names[RAW].setText("Probe")
    dlg.accept()
    wait_sync(window)
    row = FileChannelRecords().get(key(path))[RAW]
    assert row["display_name"] == "Probe" and row["gain"] == 4 and row["unit"] == "pA"


def test_clock_alias_dialog(window, tmp_path):
    path = source(tmp_path / "clock.h5")
    with h5py.File(path, "a") as h:
        h["G/Time"] = np.arange(8192)
    dlg = ChannelUnitsDialog(load(window, path).channels, window)
    field = dlg.names["G/Time"]
    assert field.isReadOnly() and "time" in field.toolTip().lower()
    window.set_channel_calibration({}, names={"G/Time": "Clock"})
    assert not window.analysis_context().channels["G/Time"].display_name


def test_clock_alias_export(tmp_path):
    names = ["Time", "g/TIME", "Signal"]
    with h5py.File(tmp_path / "clock.h5", "w") as h:
        _write_datasets(h, {n: np.arange(4) for n in names}, {}, {}, {}, dict.fromkeys(names, "Alias"))
        assert [n for n in names if "display_name" in h[n].attrs] == ["Signal"]


def test_single_unsaved_warning(window, tmp_path, monkeypatch):
    monkeypatch.setattr("gui.main_window.loaded_data_too_large", lambda *args: True)
    load(window, source(tmp_path / "source.h5"))
    for alias in ("One", "Two"):
        window.set_channel_calibration({}, names={RAW: alias})
    assert window._record_status.count("File edits could not be saved.") == 1


@pytest.mark.parametrize("gain, unit, expected", [(10, "nA", ""), (5, "nA", "gain"),
                                                   (10, "pA", "unit"), (5, "pA", "gain, unit")])
def test_apply_warning_fields(window, tmp_path, slow_hash, gain, unit, expected):
    path = source(tmp_path / "source.h5")
    seed(window, path)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    window.set_channel_calibration({RAW: dict(gain=gain, unit=unit)}, names={RAW: "Manual"})
    release.set()
    _wait_until(lambda: window._verification is None)
    dlg = ChannelUnitsDialog(window.analysis_context().channels, window)
    fields = "name, " + expected if expected else "name"
    assert dlg.overwrite.text() == f"Apply will overwrite edits to: {RAW} ({fields})"


def test_apply_name_only_keeps_global_gain(window, tmp_path, slow_hash):
    path = source(tmp_path / "name.h5")
    assert window.channel_records.update(key(path), {"Voltage": "Bias"}, {})
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    window.set_channel_calibration({"Voltage": dict(gain=5, unit="mV")})
    release.set()
    _wait_until(lambda: window._verification is None)
    dlg = ChannelUnitsDialog(window.analysis_context().channels, window)
    assert not dlg.overwrite.text()
    window._apply_saved_channels(explicit=True)
    info = window.analysis_context().channels["Voltage"]
    assert (info.display_name, info.gain, info.unit) == ("Bias", 5, "mV")
