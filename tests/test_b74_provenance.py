"""H5 provenance across actual background processing, undo and reload."""
import hashlib
import json
import threading

import h5py
import numpy as np
import pytest
from PyQt6.QtWidgets import QFileDialog

from core import provenance, source_verification
from core.data_processor import FileDataProcessor
from core.processing_chain import replay_saved_h5, replay_saved_steps, run_chain
from core.processing_ops import ProcessingOp
from tests.test_b4_navigation import window
from tests.test_process_ui import recording


def _read_result(path, source):
    with h5py.File(path) as h:
        recipe = json.loads(h.attrs["processing_json"])
        replay = replay_saved_steps(source, recipe["steps"], h.attrs["sampling_rate"], saved_h5=h)
        assert set(h) == set(replay)
        for name, values in replay.items():
            assert h[name].dtype == values.dtype
            assert h[name].shape == values.shape
            assert h[name][:].tobytes() == values.tobytes()
        return dict(source_file=h.attrs["source_file"], source_sha256=h.attrs["source_sha256"],
                    npa_version=h.attrs["npa_version"], processing=recipe)


def test_undo_and_parent_replay(window, tmp_path, monkeypatch, wait_for_background):
    hashes = []
    original = provenance.fingerprint

    def digest(*args):
        hashes.append(threading.current_thread())
        return original(*args)

    monkeypatch.setattr(provenance, "fingerprint", digest)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    window.current_folder = str(tmp_path)
    source = tmp_path / "input.h5"
    recording(source)
    with h5py.File(source, "a") as h:
        h["Z"] = np.arange(5000)
    assert window._load_timeseries_file(str(source))
    wait_for_background(window)
    data = window.data_processor.current_data
    assert window.data_processor.source_record is None
    assert window.data_processor.unloaded_channels == ("Z",)
    _wait_until(lambda: window._verification is None)
    assert len(hashes) == 2 and all(t is not threading.main_thread() for t in hashes)

    def save(name):
        window.processing_tab.filename_input.setText(name)
        window.save_processed_data()
        return tmp_path / (name + ".h5")

    def step(op, **params):
        return dict(operation=op, params=dict(params, sampling_rate=50000))

    steps = [
        step(ProcessingOp.LOW_PASS, cutoff_hz=1500, channel="Current", file_path=str(source)),
        step(ProcessingOp.TRIM, start_time=.01, end_time=.09),
        step(ProcessingOp.BASELINE, first_n_seconds=.01, channel="Current"),
        step(ProcessingOp.TRIM, trim_mode="negative", start_time=.02, end_time=.03),
        step(ProcessingOp.HIGH_PASS, cutoff_hz=50),
    ]
    assert window._replay(steps)
    wait_for_background(window)
    assert window.undo_processing_step()
    wait_for_background(window)
    window.viz_controls_tab.sampling_rate_input.setValue(42000)
    first = save("first")
    root = _read_result(first, data)
    assert root["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert root["processing"]["parent"] is None
    assert str(tmp_path) not in json.dumps(root, ensure_ascii=False)
    assert [s["operation"] for s in root["processing"]["steps"]] == [
        "低通滤波", "裁切", "基线校正", "裁切"]
    assert len(hashes) == 2
    with h5py.File(first) as h:
        assert json.loads(h.attrs["channels"]) == ["Current", "Voltage"]
        assert h.attrs["sampling_rate"] == 42000

    assert window._load_timeseries_file(str(first), is_processed=True)
    wait_for_background(window)
    data = window.data_processor.current_data
    assert data.provenance == root
    assert window._replay([step(ProcessingOp.CONDUCTANCE, current_channel="Current",
                                voltage_source="channel", voltage_channel="Voltage")])
    wait_for_background(window)
    second = save("second")
    child = _read_result(second, data)
    assert child["processing"]["parent"] == root
    assert child["source_file"] == first.name
    assert child["source_sha256"] == hashlib.sha256(first.read_bytes()).hexdigest()
    with h5py.File(second) as h:
        assert "Conductance (nS)" in json.loads(h.attrs["channels"])

    processor = FileDataProcessor()
    assert processor.load_file(second)[0]
    assert processor.source_record == child
    assert not processor.load_file(tmp_path / "absent.h5")[0]
    assert processor.source_record == child
    assert processor.load_file(source)[0]
    assert processor.source_record is None


@pytest.mark.parametrize("broken", ["{", '{"version":1,"steps":[{"operation":"裁切","params":{"x":NaN}}],"parent":null}',
                                    '{"version":2,"steps":[],"parent":null}',
                                    '{"version":1,"steps":[null],"parent":null}'])
def test_bad_record_still_loads(tmp_path, caplog, broken):
    source = tmp_path / "private.h5"
    recording(source)
    with h5py.File(source, "a") as h:
        h.attrs.update(processing_json=broken, source_file=str(source), source_sha256="",
                       npa_version="0")
    processor = FileDataProcessor()
    ok, data, _ = processor.load_file(source, compute_fingerprint=True)
    assert ok and len(data["Current"]) == 5000
    assert processor.source_record is None
    assert "processing_json" in caplog.text and str(tmp_path) not in caplog.text


@pytest.mark.parametrize("removed", [True, False])
def test_missing_or_changed_source(tmp_path, removed, monkeypatch):
    source = tmp_path / "input.h5"
    recording(source)
    processor = FileDataProcessor()
    original = provenance.fingerprint

    calls = []

    def change_before_hash(path, stream, cancelled=None):
        assert cancelled is None
        calls.append(path)
        if len(calls) == 1:
            return original(path, stream)
        if removed:
            source.unlink()
        else:
            source.write_bytes(b"replacement")
        return original(path, stream)

    monkeypatch.setattr(provenance, "fingerprint", change_before_hash)
    ok, data, _ = processor.load_file(source, compute_fingerprint=True)
    assert ok
    target = tmp_path / "result.h5"
    assert processor.save_processed_data(data, target)[0]
    with h5py.File(target) as h:
        assert h.attrs["source_sha256"] == ""
        error = json.loads(h.attrs["processing_json"])["source_sha256_error"]
        assert error == ("FileNotFoundError" if removed else "source changed during load")


def test_source_replacement_and_repeat_overwrite(tmp_path):
    raw, opened = tmp_path / "raw.h5", tmp_path / "opened.h5"
    recording(raw)
    processor = FileDataProcessor()
    ok, data, _ = processor.load_file(raw, compute_fingerprint=True)
    assert ok
    expected = hashlib.sha256(raw.read_bytes()).hexdigest()
    replacement = tmp_path / "replacement.h5"
    recording(replacement, offset=2)
    replacement.replace(raw)
    assert processor.save_processed_data(data, opened, steps=[])[0]
    with h5py.File(opened) as h:
        assert h.attrs["source_sha256"] == expected
        assert h["Current"][0] == 0

    with pytest.raises(ValueError, match="fingerprint"):
        replay_saved_h5(raw, opened)
    loaded_digest = hashlib.sha256(opened.read_bytes()).hexdigest()
    ok, data, _ = processor.load_file(opened, compute_fingerprint=True)
    assert ok
    parent = data.provenance
    assert parent["source_sha256"] == expected
    steps = [dict(operation="低通滤波", params=dict(cutoff_hz=1000))]
    result = run_chain(data, steps, processor.sampling_rate)[0]
    for path in (opened, tmp_path / "again.h5"):
        assert processor.save_processed_data(result, path, steps=steps)[0]
        record = _read_result(path, data)
        assert record["source_sha256"] == loaded_digest
        assert record["processing"]["parent"] == parent
        assert hashlib.sha256(path.read_bytes()).hexdigest() != loaded_digest


def test_busy_load_fingerprint_isolation(window, tmp_path, monkeypatch, wait_for_background):
    a, b = tmp_path / "A.h5", tmp_path / "B.h5"
    recording(a)
    recording(b, offset=2)
    started, release = threading.Event(), threading.Event()
    original = FileDataProcessor._load_h5

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(FileDataProcessor, "_load_h5", delayed)
    try:
        assert window._load_timeseries_file(str(a))
        assert started.wait(3)
        assert not window._load_timeseries_file(str(b))
    finally:
        release.set()
        wait_for_background(window)
    for path, offset in ((a, 0), (b, 2)):
        if path == b:
            assert window._load_timeseries_file(str(b))
            wait_for_background(window)
        _wait_until(lambda: window._verification is None)
        processor = window.data_processor
        target = tmp_path / ("saved-" + path.name)
        assert processor.save_processed_data(processor.current_data, target)[0]
        with h5py.File(target) as h:
            assert h["Current"][0] == offset
            assert h.attrs["source_file"] == path.name
            assert h.attrs["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_scrub_all_generations(tmp_path, caplog, monkeypatch):
    paths = ["/sensitivePOSIX/lab/input.h5", r"C:\sensitiveWIN\lab\base.csv"]
    record = None
    for path in reversed(paths):
        params = dict(channel="G/Current", cutoff_hz=123, notes=path, other={"location": path})
        step = dict(operation="低通滤波", params=params)
        record = dict(source_file=path, source_sha256="a"*64, npa_version="0.1",
                      processing=dict(version=1, steps=[step], parent=record))
    source = tmp_path / "old.h5"
    recording(source)
    with h5py.File(source, "a") as h:
        h.attrs.update(processing_json=json.dumps(record.pop("processing")), **record)
    processor = FileDataProcessor()
    ok, data, _ = processor.load_file(source, compute_fingerprint=True)
    assert ok
    target = tmp_path / "result.h5"
    assert processor.save_processed_data(data, target)[0]
    with h5py.File(target) as h:
        attrs = str(dict(h.attrs))
        node = json.loads(h.attrs["processing_json"])["parent"]
        for name in ("input.h5", "base.csv"):
            assert node["source_file"] == name
            assert node["processing"]["steps"][0]["params"] == dict(channel="G/Current", cutoff_hz=123)
            node = node["processing"]["parent"]
        assert node is None

    def fail(*args):
        raise OSError(" ".join(paths))

    monkeypatch.setattr("core.h5_save.os.replace", fail)
    ok, message = processor.save_processed_data(data, target)
    assert not ok and "stage=replace" in caplog.text
    for private in ("sensitivePOSIX", "sensitiveWIN"):
        assert private not in attrs + message + caplog.text


@pytest.mark.parametrize("keep_current", [True, False])
def test_clean_process_replay(window, tmp_path, monkeypatch, wait_for_background, keep_current):
    import os
    import subprocess
    import sys

    source = tmp_path / "input.h5"
    recording(source)
    with h5py.File(source, "a") as h:
        h["Z"] = np.arange(5000.)
    assert window._load_timeseries_file(str(source))
    wait_for_background(window)
    window.set_channel_calibration({"Current": {"gain": 10, "unit": "pA"},
                                    "Voltage": {"gain": 1 / 7, "unit": "V"}})
    window.viz_controls_tab.sampling_rate_input.setValue(30000)
    tab = window.processing_tab
    tab.operation_buttons["Low-pass"].click()
    tab.param_widgets["cutoff_hz"].setValue(1000)
    assert window.process_data()
    wait_for_background(window)
    tab.operation_buttons["Conductance"].click()
    widgets = tab.param_widgets
    widgets["voltage_source"].setCurrentIndex(widgets["voltage_source"].findData("channel"))
    assert "voltage_gain" not in widgets
    widgets["keep_current"].setChecked(keep_current)
    assert window.process_data()
    wait_for_background(window)
    window.viz_controls_tab.sampling_rate_input.setValue(45000)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    tab.filename_input.setText("result")
    window.save_processed_data()
    target = tmp_path / "result.h5"
    with h5py.File(target) as h:
        recipe = json.loads(h.attrs["processing_json"])
        assert recipe["calibration"]["Voltage"] == dict(gain=1 / 7, unit="V", raw_unit="V")
        assert recipe["calibration"]["Current"] == dict(gain=10, unit="pA", raw_unit="V")
        steps = recipe["steps"]
        assert h.attrs["sampling_rate"] == 45000
        assert steps[0]["params"]["sampling_rate"] == 30000
        params = steps[1]["params"]
        assert params["current_scale"] == 1e-12 and params["voltage_scale"] == 1
        assert "voltage_gain" not in params and params["output_scale"] == 1e9
        assert "Z" not in h and "Conductance (nS)" in h
        assert ("Current" in h) == keep_current

    config = tmp_path / "fresh"
    config.mkdir()
    env = dict(os.environ, NPA_CONFIG_DIR=str(config), HOME=str(config))
    subprocess.run([sys.executable, "-c", """
import sys
import h5py
from core.processing_chain import replay_saved_h5
result = replay_saved_h5(sys.argv[1], sys.argv[2])
with h5py.File(sys.argv[2]) as h:
    assert set(result) == set(h)
    for name, values in result.items():
        assert h[name].shape == values.shape and h[name].dtype == values.dtype
        assert h[name][:].tobytes() == values.tobytes()
""", str(source), str(target)], env=env, check=True, timeout=30)


def test_default_loader_skips_hash(tmp_path, monkeypatch):
    source = tmp_path / "source.h5"
    recording(source)
    monkeypatch.setattr(hashlib, "file_digest", lambda *a: pytest.fail("unexpected digest"))
    monkeypatch.setattr(provenance, "fingerprint", lambda *a: pytest.fail("unexpected hash pass"))
    processor = FileDataProcessor()
    assert processor.load_file(source)[0]
    assert processor.source_sha256 == ""


@pytest.mark.parametrize("kind", ["h5", "csv"])
def test_same_size_rewrite_during_load(tmp_path, monkeypatch, kind):
    import os

    source = tmp_path / ("raw." + kind)
    if kind == "h5":
        recording(source)
    else:
        source.write_text("Time,Current,Voltage\n0,1,2\n1,3,4\n2,5,6\n")
    before = source.stat()
    initial = source.read_bytes()
    reader = getattr(FileDataProcessor, "_load_" + kind)

    def replace_after_parse(*args, **kwargs):
        unloaded = reader(*args, **kwargs)
        with source.open("r+b") as handle:
            handle.seek(-2, os.SEEK_END)
            handle.write(b"9")
        os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
        return unloaded

    monkeypatch.setattr(FileDataProcessor, "_load_" + kind, replace_after_parse)
    processor = FileDataProcessor()
    with monkeypatch.context() as frozen:
        _freeze_source_stat(frozen, before)
        ok, data, _ = processor.load_file(source, compute_fingerprint=True)
    assert ok
    assert source.stat().st_mtime_ns == before.st_mtime_ns
    assert source.stat().st_size == before.st_size and source.read_bytes() != initial
    target = tmp_path / "result.h5"
    assert processor.save_processed_data(data, target, steps=[])[0]
    with h5py.File(target) as h:
        assert h.attrs["source_sha256"] == ""
        assert json.loads(h.attrs["processing_json"])["source_sha256_error"] == "source changed during load"


@pytest.mark.parametrize("channel", ["A:Current", "I: Current", "G/Current", r"x\y", "..a",
                                     "Group/../Current", "Infinity"])
def test_exact_channel_and_tampered_waveform(tmp_path, channel):
    source = tmp_path / "raw.h5"
    recording(source, channel=channel)
    processor = FileDataProcessor()
    ok, data, _ = processor.load_file(source, compute_fingerprint=True)
    assert ok
    steps = [dict(operation="低通滤波", params=dict(cutoff_hz=500, channel=channel))]
    target = tmp_path / "result.h5"
    result = run_chain(data, steps, processor.sampling_rate)[0]
    assert processor.save_processed_data(result, target, steps=steps)[0]
    with h5py.File(target) as h:
        assert json.loads(h.attrs["processing_json"])["steps"] == steps
        assert provenance.read_provenance(h.attrs)["processing"]["steps"] == steps
    replay = replay_saved_h5(source, target)
    for name in result:
        assert result[name].tobytes() == replay[name].tobytes()
    with h5py.File(target, "r+") as h:
        h["Voltage"][20] += 1
    with pytest.raises(ValueError, match="values"):
        replay_saved_h5(source, target)
    with h5py.File(target) as h, pytest.raises(ValueError, match="values"):
        replay_saved_steps(data, steps, processor.sampling_rate, saved_h5=h)


def test_unknown_steps_distinct_from_no_processing(tmp_path):
    source = tmp_path / "raw.h5"
    recording(source)
    processor = FileDataProcessor()
    ok, data, _ = processor.load_file(source, compute_fingerprint=True)
    assert ok
    target = tmp_path / "result.h5"
    assert processor.save_processed_data(data, target)[0]
    with h5py.File(target) as h:
        recipe = json.loads(h.attrs["processing_json"])
        assert recipe["steps"] is None and recipe["steps_unknown"] is True
        assert provenance.read_provenance(h.attrs)["processing"] == recipe
    with pytest.raises(ValueError, match="incomplete"):
        replay_saved_h5(source, target)
    assert processor.save_processed_data(data, target, steps=[])[0]
    with h5py.File(target) as h:
        recipe = json.loads(h.attrs["processing_json"])
        assert recipe["steps"] == [] and "steps_unknown" not in recipe
    replay_saved_h5(source, target)


@pytest.mark.parametrize("operation,params", [
    ("harmonic_fit", {"harmonics_count": 2, "segment_duration": .05}),
    ("notch", {"notch_freq": 60, "quality_factor": 30}),
    ("裁切", {"start_time": 0., "end_time": float("inf")}),
])
def test_extended_operations_roundtrip(tmp_path, operation, params):
    source = tmp_path / "raw.h5"
    recording(source)
    processor = FileDataProcessor()
    ok, data, _ = processor.load_file(source, compute_fingerprint=True)
    assert ok
    steps = [dict(operation=operation, params=params)]
    result = run_chain(data, steps, processor.sampling_rate)[0]
    target = tmp_path / "result.h5"
    assert processor.save_processed_data(result, target, steps=steps)[0]
    with h5py.File(target) as h:
        recipe = json.loads(h.attrs["processing_json"])
        assert "serialization_error" not in recipe
        if operation == "裁切":
            assert recipe["steps"][0]["params"]["end_time"] == "Infinity"
    replay_saved_h5(source, target)


def test_partial_serialization_keeps_data(tmp_path, caplog):
    source = tmp_path / "raw.h5"
    recording(source)
    processor = FileDataProcessor()
    ok, data, _ = processor.load_file(source, compute_fingerprint=True)
    assert ok
    steps = [dict(operation="裁切", params=dict(start_time=float("-inf"), end_time=float("nan"))),
             dict(operation="notch", params=dict(notch_freq=60, quality_factor=source))]
    target = tmp_path / "result.h5"
    assert processor.save_processed_data(data, target, steps=steps)[0]
    with h5py.File(target) as h:
        recipe = json.loads(h.attrs["processing_json"])
        assert recipe["steps"][0]["params"] == {"start_time": "-Infinity", "end_time": "NaN"}
        restored = provenance.restored_params(recipe["steps"][0]["params"])
        assert restored["start_time"] == -np.inf and np.isnan(restored["end_time"])
        assert recipe["steps"][1]["params"] == {"notch_freq": 60}
        assert recipe["serialization_error"] == "TypeError"
        assert provenance.read_provenance(h.attrs)["processing"] == recipe
        assert h["Current"][:].tobytes() == data["Current"].tobytes()
        assert "TypeError" in caplog.text and str(tmp_path) not in caplog.text + str(dict(h.attrs))
    with pytest.raises(ValueError, match="incomplete"):
        replay_saved_h5(source, target)


def test_replay_checks_lda_stage_including_nan(tmp_path):
    from core.lda_recording import LdaRecording

    source = tmp_path / "input.h5"
    target = tmp_path / "result.h5"
    values = np.arange(500.)
    with h5py.File(source, "w") as h:
        h.attrs["sampling_rate"] = 1000
        LdaRecording({"I (pA)": values, "Time": values / 1000}, [.1, .2],
                     {"Motor Z (µm)": np.array([3., np.nan])}).write_h5(h)
    processor = FileDataProcessor()
    ok, data, _ = processor.load_file(source, compute_fingerprint=True)
    assert ok and processor.save_processed_data(data, target, steps=[])[0]
    replay = replay_saved_h5(source, target)
    assert np.isnan(replay.positions["Motor Z (µm)"][1])
    with h5py.File(target, "r+") as h:
        h["XE Stage/Z"][1] = 1.
    with pytest.raises(ValueError, match="values"):
        replay_saved_h5(source, target)


def _wait_until(condition, timeout=5):
    import time
    from PyQt6.QtTest import QTest

    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        QTest.qWait(5)
    assert condition()


@pytest.fixture
def slow_hash(monkeypatch, window, wait_for_background):
    entered, release = threading.Event(), threading.Event()
    original = provenance.fingerprint

    def delayed(*args):
        entered.set()
        if not release.wait(8):
            raise TimeoutError
        return original(*args)

    monkeypatch.setattr(provenance, "fingerprint", delayed)
    try:
        yield entered, release
    finally:
        release.set()
        wait_for_background(window)


def _open_while_verifying(window, path, entered):
    assert window._load_timeseries_file(str(path), is_processed=True)
    _wait_until(entered.is_set)
    assert window.current_file_path == str(path)
    assert window._job is None and not window._busy()
    assert window.data_processor.source_sha256 == ""
    return window.data_processor


def test_display_and_processing_before_hash(window, tmp_path, slow_hash, wait_for_background):
    entered, release = slow_hash
    source = tmp_path / "source.h5"
    recording(source)
    processor = _open_while_verifying(window, source, entered)
    assert window.visualizer.data is processor.current_data
    original = processor.current_data
    assert window._replay([dict(operation=ProcessingOp.LOW_PASS, params=dict(cutoff_hz=800))])
    wait_for_background(window)
    assert processor.current_data is not original and not processor.source_sha256
    release.set()
    _wait_until(lambda: window._verification is None)
    assert processor.source_sha256 == hashlib.sha256(source.read_bytes()).hexdigest()


@pytest.mark.parametrize("action", ["switch", "close"])
def test_discard_verification(window, tmp_path, slow_hash, caplog, action):
    entered, release = slow_hash
    a, b = tmp_path / "a.h5", tmp_path / "b.h5"
    recording(a)
    recording(b, offset=5)
    old = _open_while_verifying(window, a, entered)
    first = window._verification
    if action == "switch":
        assert window._load_timeseries_file(str(b))
        _wait_until(lambda: window._job is None)
        assert window.data_processor is not old
    else:
        assert window.close()
    discarded = old._fingerprint
    release.set()
    _wait_until(first.finished.is_set)
    _wait_until(lambda: window._verification is None)
    assert old._fingerprint == discarded and not old.source_sha256
    if action == "switch":
        assert window.data_processor.source_sha256 == hashlib.sha256(b.read_bytes()).hexdigest()
    assert "RuntimeError" not in caplog.text


@pytest.mark.parametrize("outcome", ["confirmed", "cancel", "failed", "failed_open"])
def test_save_while_verifying(window, tmp_path, slow_hash, monkeypatch, outcome):
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication, QProgressDialog

    entered, release = slow_hash
    source = tmp_path / "source.h5"
    recording(source)
    processor = _open_while_verifying(window, source, entered)
    expected = hashlib.sha256(source.read_bytes()).hexdigest()
    if outcome == "failed_open":
        broken = tmp_path / "broken.h5"
        broken.write_bytes(b"not an H5 file")
        assert window._load_timeseries_file(str(broken))
        _wait_until(lambda: window._job is None)
        assert "Task failed" in window.statusBar.currentMessage()
        assert window.data_processor is processor and window.current_file_path == str(source)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    window.processing_tab.filename_input.setText("result")
    seen = []

    def respond():
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, QProgressDialog):
            seen.append(dialog.labelText())
            if outcome == "cancel":
                dialog.cancel()
                return
        if outcome == "failed":
            source.unlink()
        release.set()

    timer = QTimer(window)
    timer.setSingleShot(True)
    timer.timeout.connect(respond)
    timer.start(30)
    window.save_processed_data()
    timer.stop()
    assert seen == ["Verifying source file…"]
    with h5py.File(tmp_path / "result.h5") as h:
        assert h["Current"][:].tobytes() == processor.current_data["Current"].tobytes()
        assert h.attrs["source_sha256"] == (expected if outcome in ("confirmed", "failed_open") else "")
        recipe = json.loads(h.attrs["processing_json"])
        if outcome == "failed":
            assert recipe["source_sha256_error"] == "FileNotFoundError"
        elif outcome == "cancel":
            assert recipe["source_sha256_error"] == "fingerprint pending (save cancelled wait)"
            assert provenance.read_provenance(h.attrs)["processing"] == recipe
    if outcome in ("failed", "cancel"):
        reason = "verification failed" if outcome == "failed" else "wait cancelled"
        assert window.statusBar.currentMessage() == (
            f"File saved without a source fingerprint ({reason}). Replay cannot be verified.")
    else:
        assert window.statusBar.currentMessage() == "File saved: result.h5"
    if outcome == "cancel":
        release.set()
        _wait_until(lambda: window._verification is None)
        assert processor.source_sha256 == expected
        window.processing_tab.filename_input.setText("later")
        window.save_processed_data()
        with h5py.File(tmp_path / "later.h5") as h:
            assert h.attrs["source_sha256"] == expected


def test_new_content_before_first_hash_is_not_original(window, tmp_path, slow_hash, monkeypatch):
    import os

    entered, release = slow_hash
    source = tmp_path / "source.h5"
    recording(source)
    before = source.stat()
    with h5py.File(source) as h:
        offset = h["Current"].id.get_offset()
    processor = _open_while_verifying(window, source, entered)
    with source.open("r+b") as f:
        f.seek(offset)
        f.write(np.float64(-0.).tobytes())  # numerically equal, distinct bits
    os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert source.stat().st_size == before.st_size and source.stat().st_mtime_ns == before.st_mtime_ns
    _freeze_source_stat(monkeypatch, before)
    release.set()
    _wait_until(lambda: window._verification is None)
    assert processor._fingerprint == ("", "source changed during load")
    assert not np.signbit(processor.current_data["Current"][0])


def _freeze_source_stat(monkeypatch, before):
    import os

    def frozen(fn):
        def wrapped(*args, **kwargs):
            actual = fn(*args, **kwargs)
            return before if os.path.samestat(before, actual) else actual
        return wrapped

    monkeypatch.setattr(os, "stat", frozen(os.stat))
    monkeypatch.setattr(os, "fstat", frozen(os.fstat))


@pytest.mark.parametrize("extra", [0, 1])
def test_verification_within_memory_limit(window, tmp_path, monkeypatch, extra):
    source = tmp_path / "raw.h5"
    recording(source)
    # Three float64 arrays including Time. At exactly 20% verification still runs.
    memory = 5 * 3 * 5000 * 8 + extra
    from unittest.mock import Mock
    query = Mock(return_value=memory)
    monkeypatch.setattr(source_verification, "physical_memory_bytes", query, raising=False)
    assert window._load_timeseries_file(str(source))
    _wait_until(lambda: window._job is None and window._verification is None)
    query.assert_called_once_with()
    assert window.data_processor.source_sha256 == hashlib.sha256(source.read_bytes()).hexdigest()


def test_large_recording_parent_and_replay(window, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox

    source, first, second = (tmp_path / name for name in ("raw.h5", "first.h5", "second.h5"))
    recording(source)
    monkeypatch.setattr(source_verification, "physical_memory_bytes", lambda: 5 * 3 * 5000 * 8 - 1,
                        raising=False)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    monkeypatch.setattr("gui.main_window.QProgressDialog", lambda *a: pytest.fail("unexpected wait"))
    reason = "not verified (loaded data too large)"
    for src, dst in [(source, first), (first, second)]:
        assert window._load_timeseries_file(str(src), is_processed=True)
        _wait_until(lambda: window._job is None)
        assert window._verification is None and not window._verification_timer.isActive()
        assert window.data_processor._fingerprint == ("", reason)
        window.processing_tab.filename_input.setText(dst.stem)
        window.save_processed_data()
        QMessageBox.warning.assert_not_called()
        assert window.statusBar.currentMessage() == (
            "File saved without a source fingerprint (data too large). Replay cannot be verified.")
        with h5py.File(dst) as h:
            assert h.attrs["source_sha256"] == ""
            recipe = json.loads(h.attrs["processing_json"])
            assert recipe["source_sha256_error"] == reason
    assert recipe["parent"]["source_sha256"] == ""
    assert recipe["parent"]["processing"]["source_sha256_error"] == reason
    for src, dst in [(source, first), (first, second)]:
        with pytest.raises(ValueError, match="Cannot verify the source of this H5 result"):
            replay_saved_h5(src, dst)


def test_large_reason_allowlist():
    reason = "not verified (loaded data too large)"
    for given in (reason, reason + " /private/file", "private\\file"):
        attrs = provenance.provenance_attrs("source.h5", ("", given), {}, [], None)
        parent = provenance.read_provenance(attrs)
        attrs = provenance.provenance_attrs("saved.h5", ("", "verification_failed"), {}, [], parent)
        record = json.loads(attrs["processing_json"])["parent"]["processing"]
        assert record.get("source_sha256_error") == (reason if given == reason else None)


def test_memory_limit_includes_lda_positions(monkeypatch):
    from core.lda_recording import LdaRecording

    data = LdaRecording({"Current": np.zeros(10)}, np.zeros(4), {"Z": np.zeros(4)})
    monkeypatch.setattr(source_verification, "physical_memory_bytes", lambda: 5 * 18 * 8 - 1,
                        raising=False)
    assert source_verification.loaded_data_too_large(data)


def test_physical_memory_fallback(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(source_verification, "os", SimpleNamespace(name="posix"), raising=False)
    assert source_verification.physical_memory_bytes() == 8 << 30


@pytest.mark.parametrize("cancel", [False, True])
def test_chunked_fingerprint(tmp_path, monkeypatch, cancel):
    path = tmp_path / "source.bin"
    path.write_bytes(bytes(range(256)) * 32768 + b"tail")
    with path.open("rb") as handle:
        expected = hashlib.file_digest(handle, "sha256").hexdigest()
    cancelled = threading.Event()
    reads = []
    with path.open("rb") as handle:
        read = handle.read

        def track(size):
            block = read(size)
            reads.append(len(block))
            if cancel:
                cancelled.set()
            return block

        monkeypatch.setattr(handle, "read", track)
        result = provenance.fingerprint(path, handle, cancelled)
    if cancel:
        assert result == ("", "discarded")
        assert reads == [4 << 20]
    else:
        assert result == (expected, "")
        assert reads == [4 << 20, 4 << 20, 4, 0]


def test_both_hash_passes_use_worker_cancellation(tmp_path, monkeypatch):
    source = tmp_path / "raw.h5"
    recording(source)
    processor = FileDataProcessor()
    ok, data, _ = processor.load_file(source)
    assert ok
    task = source_verification.SourceVerification(processor, data)
    passes = []

    def capture(path, stream=None, cancelled=None):
        passes.append(cancelled)
        return "a" * 64, ""

    monkeypatch.setattr(provenance, "fingerprint", capture)
    task.run()
    assert passes == [task.cancelled, task.cancelled]


def test_physical_memory_platforms(monkeypatch):
    import ctypes
    from types import SimpleNamespace

    pages = {"SC_PAGE_SIZE": 4096, "SC_PHYS_PAGES": 1 << 22}
    monkeypatch.setattr(source_verification, "os",
                        SimpleNamespace(name="posix", sysconf=pages.__getitem__), raising=False)
    assert source_verification.physical_memory_bytes() == 16 << 30

    def fill_status(pointer):
        status = pointer._obj
        assert status.dwLength == ctypes.sizeof(status) == 64
        status.ullTotalPhys = 32 << 30
        return 1

    monkeypatch.setattr(source_verification, "os", SimpleNamespace(name="nt"))
    kernel = SimpleNamespace(GlobalMemoryStatusEx=fill_status)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False)
    assert source_verification.physical_memory_bytes() == 32 << 30
    kernel.GlobalMemoryStatusEx = lambda pointer: 0
    assert source_verification.physical_memory_bytes() == 8 << 30
