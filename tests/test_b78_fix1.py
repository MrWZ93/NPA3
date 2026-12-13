"""B7.8 regression cases for deferred edits, replicas and embedded labels."""
import json

import h5py
import numpy as np
import pytest
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QLabel

from core.file_channels import FileChannelRecords
from gui.channel_units import ChannelUnitsDialog
from tests.test_b4_navigation import window
from tests.test_b74_provenance import slow_hash, _open_while_verifying, _wait_until
from tests.test_b78_ui import RAW, STEP, seed, source, details, load, click
from tests.test_b78_records import key


def wait_sync(window):
    _wait_until(lambda: not window.channel_records.busy)


def edit_name(window, alias):
    result = {}

    def edit():
        dlg = QApplication.activeModalWidget()
        dlg.names["Voltage"].setText(alias)
        dlg.accept()
        result.update(error=dlg.error.text(), accepted=bool(dlg.result()),
                      saved=[label.text() for label in dlg.findChildren(QLabel)],
                      apply=not dlg.apply_button.isHidden())
        if not dlg.result():
            dlg.reject()

    QTimer.singleShot(0, edit)
    window.edit_channel_units()
    return result


@pytest.mark.parametrize("cloud", [False, True])
@pytest.mark.parametrize("early", [False, True])
def test_conflict_before_write(window, tmp_path, slow_hash, wait_for_background, cloud, early):
    path = source(tmp_path / "raw.h5")
    seed(window, path)
    store = FileChannelRecords()
    paths = [store.path]
    if cloud:
        folder = tmp_path / "cloud"
        folder.mkdir()
        window.set_records_folder(str(folder))
        wait_sync(window)
        paths.append(folder / store.path.name)
    before = [p.read_bytes() for p in paths]
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    if early:
        edit_name(window, "Current")
        release.set()
        _wait_until(lambda: window._verification is None)
        wait_sync(window)
        assert [p.read_bytes() for p in paths] == before
        assert "conflict" in details(window).lower()
        dlg = QApplication.activeModalWidget()
        assert isinstance(dlg, ChannelUnitsDialog)
        assert dlg.names["Voltage"].text() == "Current"
        assert RAW in dlg.error.text() and "Voltage" in dlg.error.text()
        dlg.reject()
    else:
        assert window._replay(STEP)
        wait_for_background(window)
        release.set()
        _wait_until(lambda: window._verification is None)
    result = edit_name(window, "Current")
    assert not result["accepted"] and result["apply"]
    assert RAW in result["error"] and "Voltage" in result["error"]
    assert any("Current" in s for s in result["saved"])
    assert [p.read_bytes() for p in paths] == before
    assert FileChannelRecords().get(key(path))[RAW]["gain"] == 10
    assert edit_name(window, "Reference")["accepted"]
    wait_sync(window)
    ctx = load(window, path)
    assert ctx.channels["Voltage"].display_name == "Reference"
    assert ctx.channels[RAW].display_name == "Current" and ctx.data[RAW][0] == 2.
    assert len({p.read_bytes() for p in paths}) == 1


def test_resolve_replica_conflict(window, tmp_path, monkeypatch):
    path = source(tmp_path / "raw.h5")
    seed(window, path)
    folder = tmp_path / "cloud"
    with monkeypatch.context() as patch:
        patch.setenv("NPA_RECORDS_DIR", str(folder))
        remote = FileChannelRecords()
        remote.update(key(path), {"Voltage": "Current"}, {"Voltage": dict(gain=2, unit="mV")})
    window.set_records_folder(str(folder))
    wait_sync(window)
    assert load(window, path).data[RAW][0] == .2
    assert "conflict" in details(window).lower() and RAW in window._record_status and "Voltage" in window._record_status
    result = edit_name(window, "Reference")
    assert result["accepted"] and any("Current" in s for s in result["saved"])
    wait_sync(window)
    ctx = load(window, path)
    assert ctx.data[RAW][0] == 2. and ctx.data["Voltage"][0] == -2.
    assert ctx.channels["Voltage"].display_name == "Reference"
    assert remote.path.read_bytes() == FileChannelRecords().path.read_bytes()


def test_toggle_while_checking(window, tmp_path, slow_hash, wait_for_background):
    path = source(tmp_path / "raw.h5")
    seed(window, path)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    window.set_channel_calibration({RAW: dict(gain=5, unit="pA")}, names={RAW: "Manual"})
    window.on_limit_channels_toggled(False)
    wait_for_background(window)
    for phase in ("before", "after", "reopen"):
        if phase == "after":
            release.set()
            _wait_until(lambda: window._verification is None)
        elif phase == "reopen":
            load(window, path)
        ctx = window.analysis_context()
        assert ctx.data[RAW][0] == 1. and ctx.channels[RAW].display_name == "Manual", phase
        assert ctx.channels[RAW].unit == "pA"


def test_forget_keeps_overflow_mask(window, tmp_path):
    path = source(tmp_path / "raw.h5")
    with h5py.File(path, "a") as h:
        h["Voltage"][:] = np.full(8192, 2. ** 990)
    window.config_manager.update_config("channel_units", {"Voltage": dict(gain=1e12, unit="mV")})
    load(window, path)
    window.set_channel_calibration({}, names={RAW: "Named"})
    click(window, "forget_button")
    assert not window.analysis_context().channels[RAW].display_name
    assert not FileChannelRecords().get(key(path))
    assert window.visualizer.data["Voltage"][0] == 2. ** 990
    assert not window.analysis_context().channels["Voltage"].gain


@pytest.mark.parametrize("existing", [True, False])
@pytest.mark.parametrize("apply", [True, False])
@pytest.mark.parametrize("sync", [True, False])
def test_partial_edit_then_apply(window, tmp_path, slow_hash, wait_for_background, sync, apply, existing):
    path = source(tmp_path / "raw.h5")
    seed(window, path)
    if existing:
        window.channel_records.update(key(path), {"Voltage": "Original bias"}, {"Voltage": dict(gain=3, unit="V")})
    if sync:
        folder = tmp_path / "cloud"
        folder.mkdir()
        window.set_records_folder(str(folder))
        wait_sync(window)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    assert window._replay(STEP)
    wait_for_background(window)
    release.set()
    _wait_until(lambda: window._verification is None)
    window.set_channel_calibration({"Voltage": dict(gain=2, unit="mV")}, names={"Voltage": "Bias"})
    wait_for_background(window)
    wait_sync(window)
    assert "Apply it in Channel Calibration" in details(window) and RAW in window._record_status
    dlg = ChannelUnitsDialog(window.analysis_context().channels, window)
    assert not dlg.apply_button.isHidden()
    warnings = [l.text() for l in dlg.findChildren(QLabel) if "overwrite" in l.text().lower()]
    assert bool(warnings) == existing
    if existing:
        assert "Voltage" in warnings[0] and RAW not in warnings[0]
    assert FileChannelRecords().get(key(path))[RAW]["revision"] == 1
    assert "next time" in details(window)
    assert "Voltage" not in window._record_status
    if not apply:
        ctx = load(window, path)
        assert ctx.data[RAW][0] == 2. and ctx.channels["Voltage"].display_name == "Bias"
        assert ctx.data["Voltage"][0] == -2.
        return
    click(window, "apply_button")
    wait_for_background(window)
    wait_sync(window)
    assert "Apply it" not in details(window)
    applied = window.analysis_context()
    assert applied.channels[RAW].display_name == "Current"
    assert applied.channels["Voltage"].display_name == ("Original bias" if existing else "Bias")
    assert applied.channels["Voltage"].gain == (3 if existing else 2)
    assert FileChannelRecords().get(key(path))["Voltage"]["revision"] == (3 if existing else 1)
    reopened = load(window, path)
    assert window._replay(STEP)
    wait_for_background(window)
    for name in (RAW, "Voltage"):
        assert reopened.channels[name] == applied.channels[name]
        assert applied.data[name].tobytes() == window.visualizer.data[name].tobytes()


def test_offline_warning_once(window, tmp_path):
    path = source(tmp_path / "raw.h5")
    load(window, path)
    folder = tmp_path / "cloud"
    messages = []
    window.statusBar.messageChanged.connect(messages.append)
    window.set_records_folder(str(folder))
    wait_sync(window)
    for i, count in enumerate((1, 1, 1, 2)):
        if i == 2:
            folder.mkdir()
        if i == 3:
            folder.rename(tmp_path / "offline")
        # QStatusBar suppresses identical consecutive messages internally.
        window.statusBar.showMessage("Another action")
        window.set_channel_calibration({}, names={RAW: f"name {i}"})
        wait_sync(window)
        assert sum("sync folder unavailable" in s for s in messages) == count


@pytest.mark.parametrize("kind", ["third-party", "duplicate", "original"])
def test_h5_label_scope(window, tmp_path, kind):
    path = source(tmp_path / "raw.h5")
    with h5py.File(path, "a") as h:
        if kind != "third-party":
            h.attrs.update(npa_version="4", channels=json.dumps([RAW, "Voltage"]))
        h[RAW].attrs["display_name"] = "Voltage" if kind == "original" else "Current"
        h["Voltage"].attrs["display_name"] = "Current" if kind == "duplicate" else "Reference"
    ctx = load(window, path)
    assert not any(c.display_name for c in ctx.channels.values())
    if kind != "third-party":
        assert "conflict" in details(window).lower() and "display" in details(window).lower()


@pytest.mark.parametrize("replace", [False, True])
def test_toggle_hidden_channel_during_check(window, tmp_path, slow_hash, wait_for_background, replace):
    path = tmp_path / "three.h5"

    def write(v):
        with h5py.File(path, "w") as h:
            h.attrs["sampling_rate"] = 8192
            for name in ("A", "B", RAW):
                h[name] = np.full(8192, v)

    write(.2)
    seed(window, path)
    window.on_limit_channels_toggled(False)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    window.set_channel_calibration({RAW: dict(gain=5, unit="pA")}, names={RAW: "Manual"})
    if replace:
        write(.4)
    window.on_limit_channels_toggled(True)
    wait_for_background(window)
    assert RAW not in window.visualizer.data
    if replace:
        assert "Pending edits" in details(window)
    release.set()
    _wait_until(lambda: window._verification is None)
    entered.clear()
    release.clear()
    window.on_limit_channels_toggled(False)
    wait_for_background(window)
    _wait_until(entered.is_set)
    try:
        if not replace:
            interim = window.analysis_context()
            assert interim.data[RAW][0] == 1. and interim.channels[RAW].display_name == "Manual"
    finally:
        release.set()
    _wait_until(lambda: window._verification is None)
    for ctx in (window.analysis_context(), load(window, path)):
        if replace:
            assert not FileChannelRecords().get(key(path))
            assert ctx.data[RAW][0] == .4 and not ctx.channels[RAW].display_name
        else:
            assert ctx.data[RAW][0] == 1. and ctx.channels[RAW].display_name == "Manual"
            assert ctx.channels[RAW].gain == 5 and ctx.channels[RAW].unit == "pA"


def test_name_only_edit_still_identifies_missing_gain(window, tmp_path, slow_hash):
    path = source(tmp_path / "early.h5")
    seed(window, path)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    window.set_channel_calibration({}, names={RAW: "Manual"})
    release.set()
    _wait_until(lambda: window._verification is None)
    assert window.visualizer.data[RAW][0] == .2
    assert RAW in window._record_status and "next time" in window._record_status
    assert FileChannelRecords().get(key(path))[RAW]["display_name"] == "Manual"
    dlg = ChannelUnitsDialog(window.analysis_context().channels, window)
    assert "Current" in dlg.saved_labels.text()
    assert RAW in dlg.overwrite.text()
    click(window, "apply_button")
    applied = window.analysis_context()
    assert applied.channels[RAW].display_name == "Current" and applied.data[RAW][0] == 2.
    reopened = load(window, path)
    assert reopened.channels == applied.channels
    for name in reopened.channels:
        assert reopened.data[name].tobytes() == applied.data[name].tobytes()


def test_snapshot_apply_cannot_introduce_duplicate(window, tmp_path, slow_hash):
    path = source(tmp_path / "moved-label.h5")
    seed(window, path)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    window.set_channel_calibration({}, names={RAW: "Manual", "Voltage": "Current"})
    release.set()
    _wait_until(lambda: window._verification is None)
    dlg = ChannelUnitsDialog(window.analysis_context().channels, window)
    dlg.apply_button.click()
    assert not dlg.result() and RAW in dlg.error.text() and "Voltage" in dlg.error.text()
    assert edit_name(window, "Reference")["accepted"]
    click(window, "apply_button")
    ctx = load(window, path)
    assert ctx.channels[RAW].display_name == "Current" and ctx.channels["Voltage"].display_name == "Reference"


def test_reverted_edit_has_no_overwrite_warning(window, tmp_path, slow_hash):
    path = source(tmp_path / "reverted.h5")
    seed(window, path)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    window.set_channel_calibration({}, names={RAW: "Manual"})
    release.set()
    _wait_until(lambda: window._verification is None)
    window.set_channel_calibration({}, names={RAW: "Current"})
    dlg = ChannelUnitsDialog(window.analysis_context().channels, window)
    assert not dlg.apply_button.isHidden() and dlg.overwrite.isHidden()
