"""Exercise the real display, verification, processing and save paths."""
import hashlib
import json
import shutil

import h5py
import numpy as np
import pytest
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QFileDialog

from core import provenance
from core.figure_exporter import FigureExportConfig, extract_visible_slices, render_publication_figure
from core.processing_chain import replay_saved_h5, run_chain
from core.processing_ops import ProcessingOp
from gui.channel_units import ChannelUnitsDialog
from tests.test_b4_navigation import window, open_tool
from tests.test_b74_provenance import slow_hash, _wait_until, _open_while_verifying
from utils.config_manager import ConfigManager

RAW = "Untitled/Untitled"
GAIN = {RAW: dict(gain=10, unit="nA")}
STEP = [dict(operation=ProcessingOp.LOW_PASS, params=dict(cutoff_hz=800))]


def source(path, value=.2, large=False):
    with h5py.File(path, "w") as h:
        h.attrs["sampling_rate"] = 8192
        samples = np.zeros(524288) if large else np.full(8192, value)
        samples[len(samples)//2] = value
        h.create_dataset(RAW, data=samples, track_times=False)
        if not large:
            h["Voltage"] = np.linspace(-1., 1., len(samples))
    return path


def load(window, path):
    assert window._load_timeseries_file(str(path))
    _wait_until(lambda: window._job is None and window._verification is None)
    return window.analysis_context()


def details(window):
    return window.details_tab.info_label.toPlainText()


def click(window, action):
    QTimer.singleShot(0, lambda: getattr(QApplication.activeModalWidget(), action).click())
    window.edit_channel_units()


def test_dialog_and_consumers(window, tmp_path, monkeypatch):
    path = source(tmp_path / "private.h5")
    before = path.stat().st_mtime_ns, path.read_bytes()
    ctx = load(window, path)
    dialog = ChannelUnitsDialog(ctx.channels, window)
    dialog.names[RAW].setText(" Voltage ")
    dialog.accept()
    assert not dialog.result()
    dialog.names[RAW].setText(" Current ")
    dialog.names["Voltage"].setText("Current")
    dialog.accept()
    assert not dialog.result()
    dialog.names["Voltage"].clear()
    dialog.gains[RAW].setText("10")
    dialog.choices[RAW].setCurrentText("nA")
    dialog.accept()
    assert dialog.result()
    assert window.set_channel_calibration(dialog.calibrations(), names=dialog.name_changes())
    assert RAW not in window._user_units()
    assert before == (path.stat().st_mtime_ns, path.read_bytes())
    copy = tmp_path / "renamed.h5"
    shutil.copyfile(path, copy)
    ctx = load(window, copy)
    assert ctx.data[RAW][0] == 2
    assert "remembered for this file" in details(window)
    assert "Calibration · Current" in details(window) and RAW in details(window)
    assert "Current (nA)" in [a.get_ylabel() for a in window.visualizer.axes]
    assert window.viz_controls_tab.channel_list.item(0).text() == "Current (nA)"
    sl = extract_visible_slices(window.visualizer)[0]
    assert sl.raw_name == RAW
    figure = render_publication_figure([sl], FigureExportConfig())
    assert figure.axes[0].get_ylabel() == "Current (nA)"
    for kind in ("histogram", "psd", "curve_fit"):
        d = open_tool(window, monkeypatch, kind)
        combo = (d.file_channel_control.channel_combo if kind == "histogram" else
                 d._channel_combo if kind == "psd" else d._i_combo)
        assert combo.itemText(0) == "Current" and combo.itemData(0) == RAW
    click(window, "forget_button")
    ctx = load(window, path)
    assert ctx.data[RAW][0] == .2 and not ctx.channels[RAW].display_name


def test_middle_diff(window, tmp_path):
    a, b = [source(tmp_path / f"{i}.h5", v, True) for i, v in enumerate((.2, 2.))]
    x, y = a.read_bytes(), b.read_bytes()
    assert len(x) == len(y) and x != y
    assert x[:2**20] == y[:2**20] and x[-2**20:] == y[-2**20:]
    for p, name, gain in ((a, "one", 10), (b, "two", 3)):
        assert not load(window, p).channels[RAW].gain
        window.set_channel_calibration({RAW: dict(gain=gain, unit="nA")}, names={RAW: name})
    for p, name, expected in ((a, "one", 2.), (b, "two", 6.)):
        ctx = load(window, p)
        assert ctx.channels[RAW].display_name == name and ctx.data[RAW][262144] == expected


def test_global_fallback(window, tmp_path):
    path = source(tmp_path / "x.h5")
    load(window, path)
    window.set_channel_calibration({"Voltage": dict(gain=3, unit="mV")})
    assert ConfigManager().config["channel_units"]["Voltage"]["gain"] == 3
    window.config_manager.update_config("channel_units", {"Voltage": "V"})
    assert load(window, path).channels["Voltage"].gain == 3
    click(window, "forget_button")
    assert window.analysis_context().channels["Voltage"].unit == "V"
    assert ConfigManager().config["channel_units"] == {"Voltage": "V"}


def seed(window, path):
    fid = f"{path.stat().st_size}:{hashlib.sha256(path.read_bytes()).hexdigest()}"
    assert window.channel_records.update(fid, {RAW: "Current"}, GAIN)


@pytest.mark.parametrize("manual", [True, False])
def test_late_result(window, tmp_path, slow_hash, manual):
    a = source(tmp_path / "a.h5")
    seed(window, a)
    entered, release = slow_hash
    _open_while_verifying(window, a, entered)
    assert "checking" in details(window)
    if manual:
        window.set_channel_calibration({RAW: dict(gain=5, unit="pA")}, names={RAW: "Manual"})
        assert "after file check" in details(window)
    else:
        b = source(tmp_path / "b.h5", .4)
        assert window._load_timeseries_file(str(b))
        _wait_until(lambda: window._job is None)
    release.set()
    _wait_until(lambda: window._verification is None)
    if manual:
        assert "Apply it in Channel Calibration" in details(window)
        ctx = load(window, a)
        assert ctx.channels[RAW].display_name == "Manual" and ctx.data[RAW][0] == 1.
    else:
        assert not window.analysis_context().channels[RAW].display_name
        assert window.visualizer.data[RAW][0] == .4


@pytest.mark.parametrize("reason", ["PermissionError", provenance.LOADED_TOO_LARGE])
def test_unverified(window, tmp_path, monkeypatch, reason):
    path = source(tmp_path / "x.h5")
    seed(window, path)
    if reason == "PermissionError":
        monkeypatch.setattr(provenance, "fingerprint", lambda *a: ("", reason))
    else:
        monkeypatch.setattr("gui.main_window.loaded_data_too_large", lambda *a: True)
    assert load(window, path).data[RAW][0] == .2
    assert reason in details(window)


@pytest.mark.parametrize("wait", [True, False])
def test_overlap_save_apply_replay(window, tmp_path, slow_hash, monkeypatch, wait_for_background, wait):
    path = source(tmp_path / "raw.h5")
    seed(window, path)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    assert window._replay(STEP)
    wait_for_background(window)
    hist = open_tool(window, monkeypatch, "histogram")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    window.processing_tab.filename_input.setText("before")
    QTimer.singleShot(30, release.set if wait else lambda: QApplication.activeModalWidget().cancel())
    window.save_processed_data()
    with h5py.File(tmp_path / "before.h5") as h:
        assert bool(h.attrs["source_sha256"]) == wait
        assert not dict(h[RAW].attrs)
        assert h[RAW][:].tobytes() == window.visualizer.data[RAW].tobytes()
        if not wait:
            assert json.loads(h.attrs["processing_json"])["source_sha256_error"] == provenance.CANCELLED_WAIT
    release.set()
    _wait_until(lambda: "Apply it in Channel Calibration" in details(window))
    assert "Apply it in Channel Calibration" in window.statusBar.currentMessage()
    assert not window.analysis_context().channels[RAW].display_name
    click(window, "apply_button")
    wait_for_background(window)
    assert hist.stale and window._calibrated_source[RAW][0] == 2
    expected = run_chain({RAW: np.full(8192, 2.), "Voltage": np.linspace(-1., 1., 8192)}, STEP, 8192)[0]
    window.processing_tab.filename_input.setText("result")
    window.save_processed_data()
    dest = tmp_path / "result.h5"
    replay = replay_saved_h5(path, dest)
    with h5py.File(dest) as h:
        assert h[RAW].attrs["calibration_gain"] == 10 and h[RAW].attrs["display_name"] == "Current"
        assert h[RAW].attrs["unit_string"] == "nA"
        for name, values in expected.items():
            assert values.tobytes() == replay[name].tobytes() == h[name][:].tobytes()
    ctx = load(window, dest)
    assert ctx.channels[RAW].lock_reason and ctx.channels[RAW].display_name == "Current"
    assert ctx.data[RAW].tobytes() == expected[RAW].tobytes()
    dialog = ChannelUnitsDialog(ctx.channels, window)
    assert RAW in dialog.names and RAW not in dialog.gains
    window.set_channel_calibration({RAW: dict(gain=100, unit="V")}, names={RAW: "Renamed"})
    ctx = load(window, dest)
    assert ctx.channels[RAW].display_name == "Renamed" and ctx.channels[RAW].gain == 10


def test_lda_rename_and_verified_attrs(window, tmp_path, lda, monkeypatch):
    from core import h5_save
    ctx = load(window, lda["path"])
    name = next(iter(ctx.channels))
    assert ctx.channels[name].lock_reason
    window.set_channel_calibration({name: dict(gain=10, unit="V")}, names={name: "Probe"})
    ctx = load(window, lda["path"])
    assert ctx.channels[name].display_name == "Probe"
    dest = tmp_path / "lda.h5"
    save = window.data_processor.save_processed_data
    kwargs = dict(display_names={name: "Probe"})
    assert save(window.visualizer.data, dest, **kwargs)[0]
    before = dest.read_bytes()
    ctx = load(window, dest)
    assert ctx.channels[name].display_name == "Probe" and ctx.channels[name].lock_reason
    original = h5_save._write_datasets

    def corrupt(h5, *args, **kwargs):
        expected = original(h5, *args, **kwargs)
        del h5[name].attrs["display_name"]
        return expected

    monkeypatch.setattr(h5_save, "_write_datasets", corrupt)
    assert not save(window.visualizer.data, dest, **kwargs)[0]
    assert dest.read_bytes() == before


def test_verification_during_dialog(window, tmp_path, slow_hash):
    path = source(tmp_path / "during.h5")
    seed(window, path)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)

    def edit():
        dlg = QApplication.activeModalWidget()
        dlg.names[RAW].setText("Manual")
        release.set()
        _wait_until(lambda: window._verification is None)
        dlg.accept()

    QTimer.singleShot(0, edit)
    window.edit_channel_units()
    assert window.analysis_context().channels[RAW].display_name == "Manual"
    assert window.visualizer.data[RAW][0] == .2
    assert "Apply it in Channel Calibration" in details(window)


def test_sync_folder_not_on_gui(window, tmp_path, monkeypatch):
    from pathlib import Path
    import threading
    folder = tmp_path / "cloud"
    folder.mkdir()
    original = Path.read_bytes
    threads = []

    def observe(path):
        if path.parent == folder:
            threads.append(threading.current_thread())
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", observe)
    window.set_records_folder(str(folder))
    _wait_until(lambda: (folder / "file_channels.json").exists())
    path = source(tmp_path / "local.h5")
    load(window, path)
    window.set_channel_calibration(GAIN)
    _wait_until(lambda: json.loads((folder / "file_channels.json").read_text())["files"])
    window.set_records_folder("")
    _wait_until(lambda: not window.channel_records.busy)
    assert ConfigManager().config["records_sync_folder"] == ""
    assert len(threads) >= 2 and threading.main_thread() not in threads


def test_pending_forget_is_not_offered_again(window, tmp_path, slow_hash):
    path = source(tmp_path / "pending.h5")
    seed(window, path)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    click(window, "forget_button")
    release.set()
    _wait_until(lambda: window._verification is None)
    assert "Apply it" not in details(window)
    assert load(window, path).data[RAW][0] == .2


def test_limit_reload_does_not_trust_previous_identity(window, tmp_path, monkeypatch, wait_for_background):
    path = source(tmp_path / "replaced.h5")
    seed(window, path)
    assert load(window, path).data[RAW][0] == 2
    source(path, .4)
    monkeypatch.setattr(provenance, "fingerprint", lambda *a: ("", "PermissionError"))
    window.on_limit_channels_toggled(False)
    wait_for_background(window)
    _wait_until(lambda: window._verification is None)
    assert window.visualizer.data[RAW][0] == .4
    assert not window.analysis_context().channels[RAW].display_name


def test_busy_processing_defers_record(window, tmp_path, slow_hash, monkeypatch, wait_for_background):
    import threading
    path = source(tmp_path / "busy.h5")
    seed(window, path)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    processed = threading.Event()

    def delayed(*args, **kwargs):
        assert processed.wait(6)
        return run_chain(*args, **kwargs)

    monkeypatch.setattr("gui.main_window.run_chain", delayed)
    try:
        assert window._replay(STEP)
        release.set()
        _wait_until(lambda: window._verification is None)
        assert window._job and window.visualizer.data[RAW][0] == .2
    finally:
        processed.set()
    wait_for_background(window)
    assert "Apply it in Channel Calibration" in details(window)
    click(window, "apply_button")
    wait_for_background(window)
    assert window._calibrated_source[RAW][0] == 2


def test_hidden_channel_name_reserved(window, tmp_path):
    path = source(tmp_path / "limited.h5")
    with h5py.File(path, "a") as h:
        h["Z"] = np.arange(8192.)
    fid = f"{path.stat().st_size}:{hashlib.sha256(path.read_bytes()).hexdigest()}"
    assert window.channel_records.update(fid, {"Z": "Hidden"}, {})
    ctx = load(window, path)
    assert "Z" not in ctx.channels
    dlg = ChannelUnitsDialog(ctx.channels, window)
    for value in ("Hidden", "Z"):
        dlg.names[RAW].setText(value)
        dlg.accept()
        assert not dlg.result()


def test_locked_name_override_and_blank(window, tmp_path):
    path = source(tmp_path / "locked.h5")
    with h5py.File(path, "a") as h:
        h.attrs.update(npa_version="4", channels=json.dumps([RAW, "Voltage"]))
        h[RAW].attrs.update(unit_string="pA", unit_source="user", display_name="Embedded")
    seed(window, path)
    ctx = load(window, path)
    assert ctx.channels[RAW].unit == "pA" and ctx.data[RAW][0] == .2
    assert ctx.channels[RAW].display_name == "Current"
    window.set_channel_calibration({}, names={RAW: ""})
    assert load(window, path).channels[RAW].label(RAW) == f"{RAW} (pA)"
    click(window, "forget_button")
    assert load(window, path).channels[RAW].display_name == "Embedded"


def test_merged_duplicate_names_never_apply_half_record(window, tmp_path):
    path = source(tmp_path / "duplicate.h5")
    # Reproduce a legacy invalid merge on disk. New writes reject duplicates.
    from core.file_channels import FileChannelRecords
    fid = f"{path.stat().st_size}:{hashlib.sha256(path.read_bytes()).hexdigest()}"
    assert window.channel_records.update(fid, {"Voltage": "Current"}, {})
    store = FileChannelRecords()
    doc = json.loads(store.path.read_bytes())
    doc["files"][fid][RAW] = dict(doc["files"][fid]["Voltage"], gain=10, unit="nA")
    store.path.write_text(json.dumps(doc))
    window.set_records_folder("")
    _wait_until(lambda: not window.channel_records.busy)
    ctx = load(window, path)
    assert ctx.data[RAW][0] == .2 and not ctx.channels[RAW].display_name
    assert "conflict" in details(window).lower()


@pytest.mark.parametrize("kind", ["csv", "tdms", "lda", "abf"])
def test_unloaded_original_name_reserved(window, tmp_path, lda, monkeypatch, kind):
    from nptdms import ChannelObject, TdmsWriter
    from types import SimpleNamespace
    path = tmp_path / f"limited.{kind}"
    if kind == "csv":
        path.write_text("A,B,C\n" + "1,2,3\n"*128)
        hidden = "C"
    elif kind == "tdms":
        with TdmsWriter(str(path)) as writer:
            writer.write_segment([ChannelObject("G", ch, np.arange(128.)) for ch in "ABC"])
        hidden = "G/C"
    elif kind == "lda":
        path, hidden = lda["path"], "Voltage Command (mV)"
    else:
        path.write_bytes(b"ABF ")
        reader = SimpleNamespace(channelCount=3, dataRate=1000, sweepPointCount=128,
                                 protocol="", abfDateTime="", sweepY=np.ones(128), setSweep=lambda **kw: None)
        monkeypatch.setattr("core.data_processor.ABF_SUPPORT", True)
        monkeypatch.setattr("core.loaders.abf.pyabf", SimpleNamespace(ABF=lambda _: reader))
        hidden = "Channel 3"
    ctx = load(window, path)
    dlg = ChannelUnitsDialog(ctx.channels, window)
    next(iter(dlg.names.values())).setText(hidden)
    dlg.accept()
    assert not dlg.result()


def test_future_sync_refusal_visible(window, tmp_path):
    path = source(tmp_path / "reserved.h5")
    seed(window, path)
    folder = tmp_path / "future"
    folder.mkdir()
    store = tmp_path / "records" / "file_channels.json"
    original = store.read_bytes()
    remote = folder / store.name
    remote.write_text('{"schema_version": 2, "files": {}}')
    window.set_records_folder(str(folder))
    _wait_until(lambda: not window.channel_records.busy)
    load(window, path)
    window.set_channel_calibration({}, names={RAW: "New"})
    _wait_until(lambda: not window.channel_records.busy)
    assert "could not be saved" in details(window) and "read-only" in details(window)
    assert store.read_bytes() == original
    assert json.loads(remote.read_text())["schema_version"] == 2


def test_manual_apply_after_early_edit_survives_reopen(window, tmp_path, slow_hash):
    path = source(tmp_path / "early.h5")
    seed(window, path)
    entered, release = slow_hash
    _open_while_verifying(window, path, entered)
    window.set_channel_calibration({RAW: dict(gain=5, unit="pA")}, names={RAW: "Manual"})
    release.set()
    _wait_until(lambda: window._verification is None)
    assert window.visualizer.data[RAW][0] == 1.
    click(window, "apply_button")
    assert window.visualizer.data[RAW][0] == 2.
    ctx = load(window, path)
    assert ctx.channels[RAW].display_name == "Current"
    assert ctx.channels[RAW].unit == "nA" and ctx.data[RAW][0] == 2.


def test_forget_releases_hidden_names(window, tmp_path):
    path = source(tmp_path / "hidden.h5")
    with h5py.File(path, "a") as h:
        h["Z"] = np.zeros(8192)
    fid = f"{path.stat().st_size}:{hashlib.sha256(path.read_bytes()).hexdigest()}"
    window.channel_records.update(fid, {"Z": "Hidden"}, {})
    load(window, path)
    click(window, "forget_button")
    dlg = ChannelUnitsDialog(window.analysis_context().channels, window)
    for alias, allowed in (("Z", False), ("Hidden", True)):
        dlg.names[RAW].setText(alias)
        dlg.accept()
        assert bool(dlg.result()) == allowed


def test_two_channel_calibration_to_replay(window, tmp_path, monkeypatch, wait_for_background):
    path = source(tmp_path / "acquisition.h5")
    load(window, path)
    names = {RAW: "Current", "Voltage": "Bias"}
    changes = {**GAIN, "Voltage": dict(gain=1, unit="V")}
    window.set_channel_calibration(changes, names=names)
    ctx = load(window, path)
    assert ctx.data[RAW][0] == 2.
    assert window._replay(STEP)
    wait_for_background(window)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    window.processing_tab.filename_input.setText("processed")
    window.save_processed_data()
    dest = tmp_path / "processed.h5"
    reopened = load(window, dest)
    replay = replay_saved_h5(path, dest)
    expected = run_chain({RAW: np.full(8192, 2.), "Voltage": np.linspace(-1., 1., 8192)}, STEP, 8192)[0]
    with h5py.File(dest) as h:
        for key, alias in names.items():
            assert h[key].attrs["display_name"] == reopened.channels[key].display_name == alias
            assert h[key].attrs["unit_string"] == reopened.channels[key].unit == changes[key]["unit"]
            assert h[key].attrs.get("calibration_gain") == (10 if key == RAW else None)
            assert expected[key].tobytes() == h[key][:].tobytes() == reopened.data[key].tobytes() == replay[key].tobytes()


def test_limit_reload_drops_manual_gain_if_source_replaced(window, tmp_path):
    path = source(tmp_path / "swapped.h5")
    load(window, path)
    window.set_channel_calibration(GAIN, names={RAW: "Current"})
    source(path, .4)
    window.on_limit_channels_toggled(False)
    _wait_until(lambda: window._job is None and window._verification is None)
    ctx = window.analysis_context()
    assert not ctx.channels[RAW].display_name and ctx.data[RAW][0] == .4
