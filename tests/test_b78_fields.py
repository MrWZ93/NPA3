"""User edits made before acknowledgement must survive late replica results."""
from contextlib import contextmanager
from threading import Event

import h5py
import numpy as np
import pytest
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox

from core.file_channels import FileChannelRecords
from tests.test_b4_navigation import window
from tests.test_b74_provenance import _wait_until
from tests.test_b78_fix1 import wait_sync
from tests.test_b78_records import key
from tests.test_b78_ui import RAW, click, details, load, seed, source


def edit(window, alias=None, gain=None, *, channel=RAW, cancel=False):
    result = []

    def submit():
        dlg = QApplication.activeModalWidget()
        if alias is not None:
            dlg.names[channel].setText(alias)
        if gain is not None:
            dlg.choices[channel].setCurrentText("pA")
            dlg.gains[channel].setText(str(gain))
        if cancel:
            dlg.reject()
        else:
            dlg.accept()
        result.append((dlg.result(), dlg.error.text()))
        if not dlg.result() and not cancel:
            dlg.reject()

    if window._editing_channels:
        submit()
    else:
        QTimer.singleShot(0, submit)
        window.edit_channel_units()
    assert bool(result[0][0]) != cancel, result


def replica(window, tmp_path, monkeypatch):
    folder = tmp_path / "cloud"
    folder.mkdir()
    window.set_records_folder(str(folder))
    wait_sync(window)
    with monkeypatch.context() as env:
        env.setenv("NPA_RECORDS_DIR", str(folder))
        return FileChannelRecords()


@contextmanager
def blocked(window, monkeypatch):
    calls, release = [], Event()
    store = window.channel_records._store
    write = store.update

    def slow(identity, names, units, **options):
        calls.append((names, units, options.get("forget")))
        assert release.wait(10)
        return write(identity, names, units, **options)

    with monkeypatch.context() as patch:
        patch.setattr(store, "update", slow)
        try:
            yield calls
        finally:
            release.set()
            wait_sync(window)


def check(ctx, alias, gain):
    info = ctx.channels[RAW]
    assert (info.display_name, info.gain, info.unit) == (alias, gain, "pA")
    np.testing.assert_allclose(ctx.data[RAW], .2 * gain)


def test_replace_pending_name(window, tmp_path, monkeypatch):
    path = source(tmp_path / "change.h5")
    seed(window, path)
    remote = replica(window, tmp_path, monkeypatch)
    load(window, path)
    assert remote.update(key(path), {"Voltage": "Sensor"}, {})
    with blocked(window, monkeypatch) as calls:
        edit(window, "Sensor", 4)
        edit(window, "Probe")
    assert not window._editing_channels and "Not remembered" not in details(window)
    assert len(calls) == 2 and calls[-1][1][RAW]["gain"] == 4
    row = FileChannelRecords().get(key(path))[RAW]
    assert (row["display_name"], row["gain"], row["unit"]) == ("Probe", 4, "pA")
    check(window.analysis_context(), "Probe", 4)
    check(load(window, path), "Probe", 4)


@pytest.mark.parametrize("during", [True, False])
def test_rejected_name_holds_gain(window, tmp_path, monkeypatch, during):
    path = source(tmp_path / "atomic.h5")
    seed(window, path)
    remote = replica(window, tmp_path, monkeypatch)
    load(window, path)
    assert remote.update(key(path), {"Voltage": "Sensor"}, {})
    before = FileChannelRecords().get(key(path))[RAW]
    with blocked(window, monkeypatch):
        edit(window, "Sensor", 4)
        if during:
            edit(window, gain=5)
    if not during:
        edit(window, gain=5)
        wait_sync(window)
    assert FileChannelRecords().get(key(path))[RAW] == before
    assert window._editing_channels
    for part in ("Not remembered", "Sensor", "gain", "unit", "name"):
        assert part in window.statusBar.currentMessage() and part in details(window)
    check(window.analysis_context(), "Sensor", 5)
    edit(window, "Probe")
    wait_sync(window)
    assert "Not remembered" not in details(window)
    check(load(window, path), "Probe", 5)


@pytest.mark.parametrize("gains", [(4, 5), (4, 5, 4)])
def test_new_generation(window, tmp_path, monkeypatch, gains):
    path = source(tmp_path / "same.h5")
    replica(window, tmp_path, monkeypatch)
    load(window, path)
    with blocked(window, monkeypatch) as calls:
        for gain in gains:
            edit(window, gain=gain)
    assert [units[RAW]["gain"] for _, units, _ in calls] == [4, gains[-1]]
    assert FileChannelRecords().get(key(path))[RAW]["gain"] == gains[-1]


@pytest.mark.parametrize("rejected", [False, True])
def test_revision_priority(window, tmp_path, monkeypatch, rejected):
    path = source(tmp_path / "priority.h5")
    remote = replica(window, tmp_path, monkeypatch)
    load(window, path)
    if rejected:
        assert remote.update(key(path), {"Voltage": "Sensor"}, {})
    edit(window, "Sensor", 4)
    wait_sync(window)
    assert remote.update(key(path), {}, {RAW: dict(gain=5, unit="pA")})
    if rejected:
        edit(window, "Probe")
    else:
        edit(window, "Bias", channel="Voltage")
    wait_sync(window)
    rows = FileChannelRecords().get(key(path))
    assert rows["Voltage"]["display_name"] == ("Sensor" if rejected else "Bias")
    assert rows[RAW]["gain"] == (4 if rejected else 5)
    assert rows[RAW]["revision"] == 2


def test_retry_ok_only(window, tmp_path):
    path = source(tmp_path / "retry.h5")
    load(window, path)
    records = FileChannelRecords().path
    records.write_text("{")
    edit(window, "Probe", 4)
    records.unlink()
    edit(window, cancel=True)
    assert not records.exists() and "Not remembered" in details(window)
    edit(window)
    assert "Not remembered" not in details(window)
    check(load(window, path), "Probe", 4)


@pytest.mark.parametrize("later", [False, True])
def test_forget_pending(window, tmp_path, monkeypatch, later):
    path = source(tmp_path / "forget.h5")
    seed(window, path)
    remote = replica(window, tmp_path, monkeypatch)
    load(window, path)
    with blocked(window, monkeypatch) as calls:
        edit(window, "First", 4)
        click(window, "forget_button")
        if later:
            edit(window, "After")
    assert len(calls) == 2 and RAW in calls[1][2] and not calls[1][1]
    row = FileChannelRecords().files[key(path)][RAW]
    assert row["display_name"] == ("After" if later else None)
    assert row["gain"] is None and row["revision"] == 3
    window.set_records_folder("")
    wait_sync(window)
    click(window, "forget_button")
    assert FileChannelRecords().files[key(path)][RAW]["revision"] == 4
    window.set_records_folder(str(remote.path.parent))
    wait_sync(window)
    assert not FileChannelRecords().get(key(path))


@pytest.mark.parametrize("hidden, conflict, replace", [
    (hidden, conflict, False) for hidden in (True, False) for conflict in (True, False)
] + [(True, True, True)])
def test_reload_before_result(window, tmp_path, monkeypatch, wait_for_background, hidden, conflict, replace):
    path = source(tmp_path / "toggle.h5")
    if hidden:
        with h5py.File(path, "a") as h:
            h["A"] = h["B"] = np.ones(8192)
    window.on_limit_channels_toggled(False)
    seed(window, path)
    remote = replica(window, tmp_path, monkeypatch)
    load(window, path)
    if conflict:
        assert remote.update(key(path), {"Voltage": "Manual"}, {})
    with blocked(window, monkeypatch):
        edit(window, "Manual", 5)
        window.on_limit_channels_toggled(True)
        wait_for_background(window)
        _wait_until(lambda: window._verification is None)
        assert (RAW in window.visualizer.data) != hidden
    if hidden:
        assert not window._editing_channels
        if replace:
            source(path, .4)
        window.on_limit_channels_toggled(False)
        wait_for_background(window)
        _wait_until(lambda: window._verification is None)
    ctx = window.analysis_context()
    if replace:
        assert ctx.data[RAW][0] == .4 and not ctx.channels[RAW].display_name
        assert "Not remembered" not in details(window)
        return
    check(ctx, "Manual", 5)
    assert ("Not remembered" in details(window)) == conflict
    if conflict:
        edit(window, "Fixed")
        wait_sync(window)
        check(load(window, path), "Fixed", 5)


def test_lookup_and_close_files(window, tmp_path, monkeypatch):
    a = source(tmp_path / "failed.h5")
    b = source(tmp_path / "queued.h5", .3)
    c = source(tmp_path / "lookup.h5", .4)
    seed(window, c)
    remote = replica(window, tmp_path, monkeypatch)
    load(window, a)
    assert remote.update(key(a), {"Voltage": "Sensor"}, {})
    edit(window, "Sensor")
    wait_sync(window)
    edit(window, cancel=True)
    load(window, b)
    prompts = []

    def answer(parent, title, message, *args):
        prompts.append(message)
        return QMessageBox.StandardButton.No if len(prompts) == 1 else QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", answer)
    with blocked(window, monkeypatch):
        edit(window, "Other")
        ctx = load(window, c)
        assert ctx.channels[RAW].display_name == "Current" and ctx.data[RAW][0] == 4
        assert "checking" not in details(window)
        window.close()
        _wait_until(lambda: bool(prompts), timeout=7)
        assert a.name in prompts[0] and b.name in prompts[0] and c.name not in prompts[0]
    _wait_until(lambda: not window.isVisible())
    assert len(prompts) == 2 and a.name in prompts[1] and b.name not in prompts[1]


def test_retry_reopened_file(window, tmp_path, monkeypatch):
    first = source(tmp_path / "first.h5")
    other = source(tmp_path / "other.h5", .3)
    seed(window, first)
    remote = replica(window, tmp_path, monkeypatch)
    load(window, first)
    assert remote.update(key(first), {"Voltage": "Sensor"}, {})
    edit(window, "Sensor", 4)
    wait_sync(window)
    edit(window, cancel=True)
    load(window, other)
    ctx = load(window, first)
    assert ctx.data[RAW][0] == 2 and ctx.channels[RAW].display_name == "Current"
    assert "Not remembered" in details(window)
    edit(window, "Probe")
    wait_sync(window)
    check(window.analysis_context(), "Probe", 4)
    check(load(window, first), "Probe", 4)


@pytest.mark.parametrize("reopen", [False, True])
def test_retry_unchanged_name(window, tmp_path, monkeypatch, reopen):
    path = source(tmp_path / "retry_name.h5")
    seed(window, path)
    remote = replica(window, tmp_path, monkeypatch)
    load(window, path)
    assert remote.update(key(path), {"Voltage": "Sensor"}, {})
    edit(window, "Sensor", 4)
    wait_sync(window)
    assert window._editing_channels
    assert remote.update(key(path), {"Voltage": "Bias"}, {})
    if reopen:
        edit(window, cancel=True)
        load(window, path)
        window._edit_channels(review=True)
    window._channel_dialog.accept()
    wait_sync(window)
    assert not window._editing_channels and "Not remembered" not in details(window)
    check(load(window, path), "Sensor", 4)
