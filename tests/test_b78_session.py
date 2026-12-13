"""Session calibration must survive verification, slow replicas and failed writes."""
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
from time import monotonic

import h5py
import numpy as np
import pytest
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from core.file_channels import FileChannelRecords
from tests.test_b4_navigation import window
from tests.test_b74_provenance import _open_while_verifying, _wait_until, slow_hash
from tests.test_b78_fields import edit
from tests.test_b78_fix1 import wait_sync
from tests.test_b78_records import key
from tests.test_b78_ui import RAW, GAIN, STEP, details, load, seed, source
from utils.config_manager import ConfigManager


@pytest.mark.parametrize("wait", [True, False])
def test_save_during_file_check(window, tmp_path, slow_hash, monkeypatch, wait_for_background, wait):
    path = source(tmp_path / "pending.h5")
    seed(window, path)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    window.set_channel_calibration(GAIN, names={RAW: "Probe"})
    assert window._replay(STEP)
    wait_for_background(window)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    window.processing_tab.filename_input.setText("out")
    QTimer.singleShot(30, release.set if wait else lambda: QApplication.activeModalWidget().cancel())
    window.save_processed_data()
    assert (tmp_path / "out.h5").exists()
    assert "File saved" in window.statusBar.currentMessage()
    with h5py.File(tmp_path / "out.h5") as saved:
        assert bool(saved.attrs["source_sha256"]) == wait
        assert saved[RAW].attrs["display_name"] == "Probe"
        assert saved[RAW].attrs["calibration_gain"] == 10
        np.testing.assert_allclose(saved[RAW][:], 2.)
    release.set()
    _wait_until(lambda: window._verification is None)
    assert "File saved" in window.statusBar.currentMessage()


@pytest.mark.parametrize("cloud", [False, True])
def test_conflict_after_processing(window, tmp_path, slow_hash, monkeypatch, wait_for_background, cloud):
    path = source(tmp_path / "processed.h5")
    seed(window, path)
    folder = tmp_path / "cloud"
    if cloud:
        folder.mkdir()
        window.set_records_folder(str(folder))
        wait_sync(window)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    assert window._replay(STEP)
    wait_for_background(window)
    original = window.visualizer.data
    if cloud:
        release.set()
        _wait_until(lambda: window._verification is None)
        with monkeypatch.context() as env:
            env.setenv("NPA_RECORDS_DIR", str(folder))
            assert FileChannelRecords().update(key(path), {RAW: "Sensor"}, {})
    alias = "Sensor" if cloud else "Current"
    window.set_channel_calibration({}, names={"Voltage": alias})
    release.set()
    _wait_until(lambda: window._verification is None)
    wait_sync(window)
    wait_for_background(window)
    assert window.visualizer.data is original and window._calibrated_source[RAW][0] == .2
    ctx = window.analysis_context()
    assert ctx.channels["Voltage"].display_name == alias and not ctx.channels[RAW].display_name
    dialog = QApplication.activeModalWidget()
    assert dialog.names["Voltage"].text() == alias
    for text in (details(window), window.statusBar.currentMessage()):
        assert "Not remembered for this file" in text and alias in text and "Voltage" in text and RAW in text
    dialog.names["Voltage"].setText("Bias")
    dialog.accept()
    wait_sync(window)
    assert not window._name_error and "Not remembered" not in details(window)
    assert "Not remembered" not in window.statusBar.currentMessage()
    assert FileChannelRecords().get(key(path))["Voltage"]["display_name"] == "Bias"
    assert window.visualizer.data is original


@pytest.mark.parametrize("content, reason", [("{", "corrupt"), ('{"schema_version": 2, "files": {}}', "read-only")])
def test_store_failure_keeps_session(window, tmp_path, content, reason):
    load(window, source(tmp_path / "raw.h5"))
    store = FileChannelRecords().path
    store.write_text(content)
    window.set_channel_calibration(GAIN, names={RAW: "Probe"})
    window.set_channel_calibration({"Voltage": dict(gain=3, unit="mV")})
    ctx = window.analysis_context()
    assert ctx.data[RAW][0] == 2 and ctx.channels[RAW].display_name == "Probe"
    assert ctx.data["Voltage"][0] == -3
    assert ConfigManager().config["channel_units"]["Voltage"] == dict(gain=3, unit="mV")
    assert store.read_text() == content
    for text in (details(window), window.statusBar.currentMessage()):
        assert "Not remembered for this file" in text and reason in text.lower()
        assert "Voltage" in text and RAW in text


@pytest.mark.parametrize("quit_anyway", [True, False])
def test_close_with_blocked_sync(window, tmp_path, monkeypatch, quit_anyway):
    path = source(tmp_path / "blocked.h5")
    folder = tmp_path / "sync"
    folder.mkdir()
    window.set_records_folder(str(folder))
    wait_sync(window)
    load(window, path)
    entered, release = Event(), Event()
    read = Path.read_bytes

    def stalled(file):
        if file.parent == folder:
            entered.set()
            release.wait(15)
        return read(file)

    prompts = []

    def answer(parent, title, text, *args):
        prompts.append((text, monotonic() - start))
        if quit_anyway:
            return QMessageBox.StandardButton.Yes
        release.set()
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(Path, "read_bytes", stalled)
    monkeypatch.setattr(QMessageBox, "question", answer)
    try:
        window.set_channel_calibration({}, names={RAW: "Probe"})
        assert entered.wait(2)
        window.set_channel_calibration(GAIN)
        start = monotonic()
        window.close()
        _wait_until(lambda: bool(prompts), timeout=7)
        text, elapsed = prompts[0]
        assert 4.5 <= elapsed < 7
        assert "Records are still being written. Quit anyway?" in text and path.name in text
        _wait_until(lambda: not window.isVisible())
        row = FileChannelRecords().get(key(path))[RAW]
        assert row["display_name"] == "Probe" and row["gain"] == 10
        if not quit_anyway:
            assert (folder / "file_channels.json").read_bytes() == FileChannelRecords().path.read_bytes()
    finally:
        release.set()
        wait_sync(window)


@pytest.mark.parametrize("conflict", [False, True])
def test_late_write_belongs_to_previous_file(window, tmp_path, monkeypatch, conflict):
    first = source(tmp_path / "a.h5")
    second = source(tmp_path / "b.h5", value=.4)
    seed(window, first)
    folder = tmp_path / "sync"
    folder.mkdir()
    window.set_records_folder(str(folder))
    wait_sync(window)
    load(window, first)
    if conflict:
        with monkeypatch.context() as env:
            env.setenv("NPA_RECORDS_DIR", str(folder))
            assert FileChannelRecords().update(key(first), {"Voltage": "A"}, {})
    release = Event()
    update = window.channel_records._store.update

    def slow(*args, **kwargs):
        assert release.wait(8)
        return update(*args, **kwargs)

    monkeypatch.setattr(window.channel_records._store, "update", slow)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    try:
        for path, alias, gain in ((first, "A", 5), (second, "B", 3)):
            if path == second:
                load(window, path)
            edit(window, alias, gain)
            window.processing_tab.filename_input.setText(alias + "-saved")
            window.save_processed_data()
            for part in ("File saved", RAW, "name", "gain", "unit"):
                assert part in window.statusBar.currentMessage()
        assert set(window.channel_records.pending_files) == {first.name, second.name}
    finally:
        release.set()
        wait_sync(window)
    assert not window._editing_channels and not window._name_error
    assert "Not remembered" not in details(window)
    if conflict:
        window.statusBar.showMessage("Activity")
        for part in ("Not remembered", first.name, RAW, "name", "gain", "unit"):
            assert part in window.statusBar.currentMessage()
    else:
        assert "Not remembered" not in window.statusBar.currentMessage()
    assert window.analysis_context().channels[RAW].display_name == "B"
    assert window.analysis_context().channels[RAW].gain == 3
    for alias, gain, value in (("A", 5, 1.), ("B", 3, 1.2)):
        ctx = load(window, tmp_path / (alias + "-saved.h5"))
        assert ctx.channels[RAW].display_name == alias and ctx.channels[RAW].gain == gain
        np.testing.assert_allclose(ctx.data[RAW], value)
    reopened = load(window, first)
    assert reopened.channels[RAW].display_name == ("Current" if conflict else "A")
    assert reopened.channels[RAW].gain == (10 if conflict else 5)
    assert reopened.channels[RAW].unit == ("nA" if conflict else "pA")
    np.testing.assert_allclose(reopened.data[RAW], 2 if conflict else 1)
    assert ("Not remembered" in details(window)) == conflict
    assert load(window, second).channels[RAW].display_name == "B"
    assert "Not remembered" not in window.statusBar.currentMessage()


@pytest.mark.parametrize("blocked", ["read", "write"])
def test_quit_exits_process_with_stalled_replica(tmp_path, blocked):
    path = source(tmp_path / "source.h5")
    folder = tmp_path / "cloud"
    folder.mkdir()
    env = dict(os.environ, HOME=str(tmp_path), NPA_CONFIG_DIR=str(tmp_path / "config"),
               NPA_RECORDS_DIR=str(tmp_path / "records"))
    # No release signal. A pool worker stuck in either call would keep Python alive.
    subprocess.run([sys.executable, "-c", """
from pathlib import Path
import sys
from threading import Event
from time import monotonic
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox
from core import file_channels
from gui.main_window import FileExplorerApp
from tests.test_b78_ui import RAW, load
from tests.test_b78_fields import edit
from tests.test_b78_fix1 import wait_sync
source, folder, blocked = sys.argv[1:]
app = QApplication([])
window = FileExplorerApp()
window.show()
window.set_records_folder(folder)
wait_sync(window)
load(window, Path(source))
entered = Event()
def stall(original):
    def call(file, *args):
        if file.parent == Path(folder):
            entered.set()
            Event().wait()
        return original(file, *args)
    return call
if blocked == "read":
    Path.read_bytes = stall(Path.read_bytes)
else:
    file_channels._write = stall(file_channels._write)
edit(window, "Initial")
assert entered.wait(3)
edit(window, gain=4)
edit(window, "Persisted", 5)
asked = []
started = monotonic()
def quit_now(*args):
    asked.append(monotonic() - started)
    return QMessageBox.StandardButton.Yes
QMessageBox.question = quit_now
QTimer.singleShot(0, window.close)
QTimer.singleShot(9000, lambda: app.exit(42))
assert app.exec() == 0 and 4.5 <= asked[0] < 7
""", str(path), str(folder), blocked], env=env, check=True, timeout=60)
    subprocess.run([sys.executable, "-c", """
import sys
from core.file_channels import FileChannelRecords
row = FileChannelRecords().get(sys.argv[1])[sys.argv[2]]
assert (row["display_name"], row["gain"], row["unit"]) == ("Persisted", 5, "pA")
assert row["revision"] == 2
""", key(path), RAW], env=env, check=True, timeout=60)


@pytest.mark.parametrize("queued", ["gain", "rename", None])
def test_quit_does_not_retry_known_conflict(window, tmp_path, monkeypatch, queued):
    from core import file_channels

    path = source(tmp_path / "names.h5")
    seed(window, path)
    folder = tmp_path / "cloud"
    folder.mkdir()
    window.set_records_folder(str(folder))
    wait_sync(window)
    load(window, path)
    with monkeypatch.context() as env:
        env.setenv("NPA_RECORDS_DIR", str(folder))
        remote = FileChannelRecords()
        assert remote.update(key(path), {"Voltage": "Sensor"}, {})
    # Force an unrelated merge to reach the remote write even after rejection.
    assert FileChannelRecords().update("2:" + "b" * 64, {"X": "Other"}, {})
    before = FileChannelRecords().get(key(path))
    cloud_before = remote.path.read_bytes()
    entered, release = Event(), Event()
    write = file_channels._write

    def stall(target, *args):
        if target.parent == folder:
            entered.set()
            release.wait(12)
        return write(target, *args)

    monkeypatch.setattr(file_channels, "_write", stall)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    try:
        edit(window, "Sensor")
        assert entered.wait(2)
        if queued:
            edit(window, "Probe" if queued == "rename" else None, gain=5)
        window.close()
        _wait_until(lambda: not window.isVisible(), timeout=7)
        rows = FileChannelRecords().get(key(path))
        if queued == "rename":
            assert rows[RAW]["display_name"] == "Probe" and rows[RAW]["gain"] == 5
        else:
            assert rows == before
        assert remote.path.read_bytes() == cloud_before
    finally:
        release.set()
        wait_sync(window)
