"""File identity, in-flight overlays and delayed replica corrections through Qt."""
import shutil
from threading import Event

import h5py
import numpy as np
import pytest
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from core.file_channels import FileChannelRecords
from tests.test_b4_navigation import window
from tests.test_b74_provenance import _open_while_verifying, _wait_until, slow_hash
from tests.test_b78_fields import blocked, edit, replica
from tests.test_b78_fix1 import wait_sync
from tests.test_b78_records import key
from tests.test_b78_ui import RAW, STEP, click, details, load, seed, source


def setup(window, tmp_path, monkeypatch):
    path = source(tmp_path / "a.h5")
    seed(window, path)
    remote = replica(window, tmp_path, monkeypatch)
    load(window, path)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    return path, remote


def expect(window, name="Probe", gain=4, unit="pA"):
    ctx = window.analysis_context()
    info = ctx.channels[RAW]
    assert info.display_name == name and info.gain == gain
    if gain:
        assert info.unit == unit
    np.testing.assert_allclose(ctx.data[RAW], .2 * (gain or 1))


def save(window, tmp_path, filename, name, gain):
    window.processing_tab.filename_input.setText(filename)
    window.save_processed_data()
    with h5py.File(tmp_path / f"{filename}.h5") as saved:
        attrs = saved[RAW].attrs
        assert attrs.get("display_name", "") == name
        assert attrs.get("calibration_gain") == gain
        if gain:
            assert attrs["unit_string"] == "pA"
        np.testing.assert_allclose(saved[RAW][:], .2 * (gain or 1))


@pytest.mark.parametrize("route", ["direct", "via_b", "copy", "forget", "forget_then_name"])
def test_same_identity_in_flight(window, tmp_path, monkeypatch, wait_for_background, route):
    path, _ = setup(window, tmp_path, monkeypatch)
    other = source(tmp_path / "b.h5", .3)
    target = shutil.copyfile(path, tmp_path / "copy.h5") if route == "copy" else path
    name = "" if route == "forget" else "Probe"
    gain = None if route.startswith("forget") else 4
    with blocked(window, monkeypatch):
        if not gain:
            click(window, "forget_button")
        if name:
            edit(window, name, gain)
        if route != "direct":
            assert load(window, other).data[RAW][0] == .3
            assert "checking" not in details(window)
        load(window, target)
        expect(window, name, gain)
        assert "checking" not in details(window) and "remembered for this file" not in details(window)
        if not gain:
            assert window._replay(STEP)
            wait_for_background(window)
        save(window, tmp_path, "before", name, gain)
    expect(window, name, gain)
    save(window, tmp_path, "after", name, gain)
    row = FileChannelRecords().files[key(path)][RAW]
    assert (row["display_name"] or "", row["gain"]) == (name, gain)
    assert row["revision"] == (3 if route == "forget_then_name" else 2)
    load(window, path)
    expect(window, name, gain)


def test_first_refusal_after_reopen(window, tmp_path, monkeypatch):
    path, remote = setup(window, tmp_path, monkeypatch)
    assert remote.update(key(path), {"Voltage": "Sensor"}, {})
    with blocked(window, monkeypatch):
        edit(window, "Sensor", 4)
        load(window, path)
        expect(window, "Sensor")
        save(window, tmp_path, "early", "Sensor", 4)
    expect(window, "Sensor")
    assert "Not remembered" in details(window) and window._editing_channels
    edit(window, cancel=True)
    save(window, tmp_path, "late", "Sensor", 4)
    assert "Not remembered" in window.statusBar.currentMessage()
    load(window, path)
    expect(window, "Current", 10, "nA")
    assert "Not remembered" in details(window)
    window._edit_channels(review=True)
    assert window._channel_dialog.names[RAW].text() == "Sensor"
    assert float(window._channel_dialog.gains[RAW].text()) == 4
    edit(window, "Fixed")
    wait_sync(window)
    expect(window, "Fixed")


@pytest.mark.parametrize("wait", [True, False])
def test_reopen_already_rejected_file(window, tmp_path, monkeypatch, wait):
    path, remote = setup(window, tmp_path, monkeypatch)
    assert remote.update(key(path), {"Voltage": "Sensor"}, {})
    edit(window, "Sensor", 4)
    wait_sync(window)
    with blocked(window, monkeypatch):
        edit(window, gain=5)
        if not wait:
            load(window, path)
            expect(window, "Current", 10, "nA")
    if wait:
        edit(window, cancel=True)
        load(window, path)
    expect(window, "Current", 10, "nA")
    assert "Not remembered" in details(window)
    assert "remembered for this file" != window._record_status
    edit(window, "Fixed")
    wait_sync(window)
    expect(window, "Fixed", 5)


def intervene(window, action, wait_for_background):
    if action == "edit":
        edit(window, "Manual")
    elif action in ("process", "undo"):
        assert window._replay(STEP)
        wait_for_background(window)
        if action == "undo":
            assert window._replay([])
            wait_for_background(window)


@pytest.mark.parametrize("action", ["fresh", "edit", "process", "undo"])
@pytest.mark.parametrize("trigger", ["same", "other", "initial"])
def test_late_replica_correction(window, tmp_path, monkeypatch, wait_for_background, action, trigger):
    path = source(tmp_path / "opened.h5")
    if trigger == "initial":
        folder = tmp_path / "initial"
        with monkeypatch.context() as env:
            env.setenv("NPA_RECORDS_DIR", str(folder))
            assert FileChannelRecords().update(key(path), {"Voltage": "Bias"},
                                               {"Voltage": dict(gain=3, unit="mV")})
        gate = Event()
        read = FileChannelRecords._read

        def delayed(file, local):
            if not local:
                assert gate.wait(10)
            return read(file, local)

        monkeypatch.setattr(FileChannelRecords, "_read", staticmethod(delayed))
        window.set_records_folder(str(folder))
        try:
            load(window, path)
            assert "checking" not in details(window)
            intervene(window, action, wait_for_background)
        finally:
            gate.set()
            wait_sync(window)
    else:
        remote = replica(window, tmp_path, monkeypatch)
        assert remote.update(key(path), {"Voltage": "Bias"}, {"Voltage": dict(gain=3, unit="mV")})
        load(window, path if trigger == "same" else source(tmp_path / "another.h5", .3))
        with blocked(window, monkeypatch):
            edit(window, "Probe", 4)
            load(window, path)
            intervene(window, action, wait_for_background)
    if action != "fresh":
        assert not window.analysis_context().channels["Voltage"].display_name
        assert "Apply it in Channel Calibration" in details(window)
        assert "Voltage" in window._record_status
        if action == "edit":
            assert window.analysis_context().channels[RAW].display_name == "Manual"
        click(window, "apply_button")
        wait_for_background(window)
        wait_sync(window)
    info = window.analysis_context().channels["Voltage"]
    assert (info.display_name, info.gain, info.unit) == ("Bias", 3, "mV")
    assert window._calibrated_source["Voltage"][0] == -3
    if trigger == "same" and action == "fresh":
        expect(window)


def test_apply_during_write(window, tmp_path, monkeypatch):
    path, _ = setup(window, tmp_path, monkeypatch)
    with blocked(window, monkeypatch):
        edit(window, "Probe", 4)
        load(window, path)
        window._edit_channels(review=True)
        dialog = window._channel_dialog
        assert not dialog.apply_button.isHidden()
        assert "Probe" in dialog.saved_labels.text() and "Current" not in dialog.saved_labels.text()
        dialog.apply_button.click()
    expect(window)
    assert FileChannelRecords().get(key(path))[RAW]["revision"] == 3


@pytest.mark.parametrize("seeded", [False, True])
def test_apply_discards_rejected_fields(window, tmp_path, monkeypatch, seeded):
    path = source(tmp_path / "apply.h5")
    if seeded:
        seed(window, path)
    remote = replica(window, tmp_path, monkeypatch)
    load(window, path)
    assert remote.update(key(path), {"Voltage": "Sensor"}, {})
    edit(window, "Sensor", 4)
    wait_sync(window)
    dlg = window._channel_dialog
    assert not dlg.apply_button.isHidden()
    prompts = []
    answers = iter((QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes))

    def confirm(parent, title, message, *args):
        prompts.append(message)
        return next(answers)

    monkeypatch.setattr(QMessageBox, "question", confirm)
    dlg.apply_button.click()
    assert window._editing_channels and "Not remembered" in details(window)
    assert all(word in prompts[0] for word in ("discard", RAW, "name", "gain/unit"))
    dlg.apply_button.click()
    wait_sync(window)
    expect(window, "Current" if seeded else "", 10 if seeded else None, "nA")
    assert "Not remembered" not in details(window)
    assert not window.channel_records.pending_files
    row = FileChannelRecords().files[key(path)][RAW]
    assert row["revision"] == (2 if seeded else 1)
    assert row["display_name"] == ("Current" if seeded else None)


def test_close_rejected_idle(window, tmp_path, monkeypatch):
    path, remote = setup(window, tmp_path, monkeypatch)
    assert remote.update(key(path), {"Voltage": "Sensor"}, {})
    edit(window, "Sensor", 4)
    wait_sync(window)
    edit(window, cancel=True)
    assert not window.channel_records.busy
    prompts = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *args: prompts.append(args[2]) or QMessageBox.StandardButton.No)
    window.close()
    assert prompts and window.isVisible()
    assert all(part in prompts[0] for part in (path.name, RAW, "name", "gain/unit", "lost"))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window.close()
    assert not window.isVisible()
    assert FileChannelRecords().get(key(path))[RAW]["revision"] == 1


@pytest.mark.parametrize("action", ["quit", "cancel", "switch"])
def test_leave_unverified_draft(window, tmp_path, monkeypatch, slow_hash, action):
    path = source(tmp_path / "draft.h5")
    other = source(tmp_path / "other.h5", .3)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    edit(window, "Probe", 4)
    prompts = []
    answer = QMessageBox.StandardButton.Yes if action == "quit" else QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "question", lambda *args: prompts.append(args[2]) or answer)
    try:
        if action == "switch":
            assert window._load_timeseries_file(str(other))
            _wait_until(lambda: window._job is None)
            assert not prompts
        else:
            window.close()
            assert prompts and all(s in prompts[0] for s in (path.name, "check", RAW, "gain/unit", "lost"))
            assert window.isVisible() == (action == "cancel")
    finally:
        release.set()
    _wait_until(lambda: window._verification is None)
    if action == "cancel":
        row = FileChannelRecords().get(key(path))[RAW]
        assert (row["display_name"], row["gain"]) == ("Probe", 4)
    else:
        assert not FileChannelRecords().get(key(path))
        assert not window._draft
        if action == "switch":
            for message in (details(window), window.statusBar.currentMessage()):
                assert all(s in message for s in (path.name, "Not remembered", "check"))
            assert window.analysis_context().data[RAW][0] == .3


def test_stalled_same_file_close(window, tmp_path, monkeypatch):
    path, _ = setup(window, tmp_path, monkeypatch)
    prompts = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a: prompts.append(a[2]) or QMessageBox.StandardButton.No)
    with blocked(window, monkeypatch):
        edit(window, "Probe", 4)
        load(window, path)
        window.close()
        _wait_until(lambda: bool(prompts), timeout=7)
        assert all(s in prompts[0] for s in (path.name, RAW, "gain/unit", "name"))
        expect(window)
    _wait_until(lambda: not window.isVisible())


@pytest.mark.parametrize("event", ["save", "dialog", "delete", "delete_dialog"])
def test_replace_applied_record(window, tmp_path, monkeypatch, event):
    path, remote = setup(window, tmp_path, monkeypatch)
    if event.startswith("delete"):
        assert remote.update(key(path), {}, {}, forget={RAW})
    else:
        assert remote.update(key(path), {RAW: "Later"}, {RAW: dict(gain=4, unit="pA")})

    def sync():
        window.set_records_folder(str(remote.path.parent))
        wait_sync(window)
        expect(window, "Current", 10, "nA")

    if event == "save":
        original = window._save_processed_data

        def while_saving():
            sync()
            return original()

        monkeypatch.setattr(window, "_save_processed_data", while_saving)
        window.processing_tab.filename_input.setText("frozen")
        window.save_processed_data()
        with h5py.File(tmp_path / "frozen.h5") as stored:
            assert stored[RAW].attrs["display_name"] == "Current"
            np.testing.assert_allclose(stored[RAW][:], 2)
    elif event.endswith("dialog"):
        window._edit_channels(review=True)
        sync()
        dlg = window._channel_dialog
        assert "Current" not in dlg.saved_labels.text()
        if event == "dialog":
            assert "Later" in dlg.saved_labels.text()
        dlg.reject()
        if event == "delete_dialog":
            expect(window, "", None)
            return
    else:
        window.set_records_folder(str(remote.path.parent))
        wait_sync(window)
        expect(window, "", None)
        return
    expect(window, "Later")


def test_limit_reload_of_inflight_overlay(window, tmp_path, monkeypatch, wait_for_background):
    path, _ = setup(window, tmp_path, monkeypatch)
    with blocked(window, monkeypatch):
        edit(window, "Probe", 4)
        load(window, path)
        expect(window)
        window.on_limit_channels_toggled(False)
        wait_for_background(window)
        _wait_until(lambda: window._verification is None)
        expect(window)
    expect(window)


def test_confirmed_edit_survives_late_replica_and_reload(window, tmp_path, monkeypatch,
                                                       wait_for_background):
    path, remote = setup(window, tmp_path, monkeypatch)
    edit(window, "Probe", 4)
    wait_sync(window)
    assert remote.update(key(path), {RAW: "Late"}, {RAW: dict(gain=5, unit="pA")})
    window.set_records_folder(str(remote.path.parent))
    wait_sync(window)
    expect(window)
    assert RAW in window._record_status and "Apply" in window._record_status
    window.on_limit_channels_toggled(False)
    wait_for_background(window)
    _wait_until(lambda: window._verification is None)
    expect(window)
    window._edit_channels(review=True)
    dlg = window._channel_dialog
    assert "Late" in dlg.saved_labels.text()
    assert dlg.overwrite.text().endswith(RAW + " (name, gain)")
    dlg.apply_button.click()
    wait_sync(window)
    expect(window, "Late", 5)


@pytest.mark.parametrize("partial", ["name", "gain"])
def test_limit_reload_keeps_other_applied_fields(window, tmp_path, monkeypatch, wait_for_background, partial):
    path, _ = setup(window, tmp_path, monkeypatch)
    if partial == "name":
        edit(window, "Probe")
    else:
        edit(window, gain=4)
    wait_sync(window)
    window.on_limit_channels_toggled(False)
    wait_for_background(window)
    _wait_until(lambda: window._verification is None)
    if partial == "name":
        expect(window, "Probe", 10, "nA")
    else:
        expect(window, "Current", 4)
