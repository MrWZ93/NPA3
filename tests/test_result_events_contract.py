"""Writer contract. conftest isolates HOME, config, records, analysis library and Qt."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from unittest.mock import Mock
from uuid import UUID

import h5py
import numpy as np
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from core import APP_STAGE
from core.data_context import DataContext
from core.version_info import current_version
from core.processing_ops import ProcessingOp
from tests.test_b74_provenance import _open_while_verifying, _wait_until, slow_hash
from tests.test_b76_calibration import verified_load
from tests.test_process_ui import recording
from tests.test_spikes_session import session

FIXTURES = Path(__file__).parent / "fixtures/npa_results_v1"
SCRIPT = Path(__file__).resolve().parents[1] / "npa_integration.py"
EXAMPLES = {e["type"]: e for path in FIXTURES.glob("session-*.jsonl")
            for e in map(json.loads, path.read_text().splitlines())}


def capabilities():
    return json.loads(subprocess.check_output([sys.executable, str(SCRIPT), "capabilities"]))


def test_probe_without_qt_or_configuration(isolated_user_data):
    expected = json.loads((FIXTURES / "capabilities.json").read_text())
    actual = capabilities()
    info = current_version()
    assert (actual["npa_version"], actual["npa_stage"], actual["commit"]) == (info.display, APP_STAGE, info.commit)
    assert actual.keys() == expected.keys()
    for key in ("interface", "interface_version", "modules", "launch_options"):
        assert actual[key] == expected[key]
    code = """
import runpy, sys
sys.path.insert(0, sys.argv.pop(1))
sys.argv.pop(0)
from unittest.mock import patch
with patch("subprocess.Popen", side_effect=AssertionError("Git during import")) as spawn:
    import npa_integration
    spawn.assert_not_called()
try:
    runpy.run_path(sys.argv[0], run_name='__main__')
except SystemExit as exc:
    assert exc.code == 0
assert not any(k.startswith(('PyQt', 'PySide', 'utils.config_manager')) for k in sys.modules)
"""
    result = subprocess.check_output([sys.executable, "-c", code, str(SCRIPT.parent), str(SCRIPT), "capabilities"])
    assert json.loads(result) == actual
    assert not list(isolated_user_data.config_dir.iterdir())


@pytest.fixture
def window(tmp_path, monkeypatch, wait_for_background):
    from core import result_events as events
    from gui.main_window import FileExplorerApp

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, "information", Mock())
    monkeypatch.setattr(QMessageBox, "warning", Mock())
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    events.start(tmp_path / "log", tmp_path, "Test")
    w = FileExplorerApp(start_dir=str(tmp_path), title="Test")
    yield w
    wait_for_background(w)
    w.close()
    app.processEvents()
    events.stop()


def read(root):
    path, = (root / "log").glob("npa-*.jsonl")
    raw = path.read_bytes()
    assert raw.endswith(b"\n") and not raw.startswith(b"\xef\xbb\xbf")
    rows = [json.loads(line, parse_constant=pytest.fail) for line in raw.decode().splitlines()]
    assert path.name == f"npa-{rows[0]['session_id']}.jsonl"
    return rows


def assert_contract(rows, root):
    info = current_version()
    probe = capabilities()
    assert {e["type"] for e in rows} == set(EXAMPLES) == {
        t for types in probe["modules"].values() for t in types}
    assert len({e["id"] for e in rows}) == len(rows)
    nullable = {"source", "source_rel", "input_save_id", "previous_event", "source_sha256", "origin"}
    for i, e in enumerate(rows, 1):
        expected = EXAMPLES[e["type"]]
        assert e.keys() == expected.keys()
        for k, v in e.items():
            if k in nullable:
                assert v is None or isinstance(v, dict if k == "origin" else str)
            else:
                assert type(v) is type(expected[k]), k
        assert e["module"] == expected["module"] and e["type"] in probe["modules"][e["module"]]
        assert e["schema"] == "npa-results/1" and e["seq"] == i
        assert e["label"] and e["label"].isascii()
        assert e["session_id"] == rows[0]["session_id"]
        for key in ("id", "session_id"):
            assert UUID(e[key]).version == 4 and UUID(e[key]).hex == e[key]
        assert datetime.fromisoformat(e["time"]).tzinfo and re.search(r"\.\d{6}[+-]", e["time"])
        assert e["npa"] == dict(version=probe["npa_version"], stage=probe["npa_stage"], commit=probe["commit"])
        assert e["npa"] == dict(version=info.display, stage=APP_STAGE, commit=info.commit)
        if e.get("source"):
            src = Path(e["source"])
            assert src == src.resolve()
            assert e["source_rel"] == str(src.relative_to(root.resolve()))
        if e["type"].startswith("result.") and "parameters" in expected:
            assert e["parameters"].keys() == expected["parameters"].keys()
            for key, value in expected["parameters"].items():
                assert type(e["parameters"][key]) is type(value), (e["type"], key)
        for channel in e.get("channels", []):
            assert channel.keys() == {"name", "key", "unit"}
            assert all(isinstance(channel[k], str) for k in ("name", "key"))
            assert channel["unit"] is None or isinstance(channel["unit"], str)
        for step in e.get("chain", []):
            assert step.keys() == {"operation", "params"}
            assert isinstance(step["operation"], str) and isinstance(step["params"], dict)
        for out in e.get("outputs", []):
            assert out.keys() - {"role"} == {"path", "rel", "format", "kind", "overwrote"}
            p = Path(out["path"])
            assert p == p.resolve() and p.exists()
            assert out["kind"] == ("dir" if p.is_dir() else "file")
            assert out["format"] == ("dir" if p.is_dir() else p.suffix[1:])
            assert type(out["overwrote"]) is bool
            assert out["rel"] == (str(p.relative_to(root.resolve())) if p.is_relative_to(root.resolve()) else None)


def save(w, path):
    w.processing_tab.filename_input.setText(path.stem)
    w.save_processed_data()
    assert path.is_file()
    with h5py.File(path) as h:
        return h.attrs["npa_event_id"], json.loads(h.attrs["npa_origin"])


def test_first_step(window, tmp_path, monkeypatch, wait_for_background, session, imported):
    from core import result_events as events
    from api.service import Service
    from gui.components.histogram.histogram_dialog import HistogramDialog
    from gui.components.histogram.state_label.exporter import StateLabelExporter
    from gui.components.psd_analyzer.psd_analyzer_dialog import PSDAnalyzerDialog
    from gui.components.copy_figure_dialog import CopyFigureDialog
    from core.figure_exporter import ChannelViewSlice, FigureExportConfig

    w = window
    assert w.windowTitle() == "NPA · Test" and w.current_folder == str(tmp_path)
    assert w.config_manager.config.get("default_path") != str(tmp_path)
    raw = tmp_path / "raw.h5"
    alias = tmp_path / "link.h5"
    alias.symlink_to(recording(raw))
    verified_load(w, alias)
    assert w.windowTitle() == "NPA - link.h5 · Test"
    step = dict(operation=ProcessingOp.TRIM, params=dict(trim_mode="positive", start_time=.01, end_time=.08))
    for action in (lambda: w._replay([step]), lambda: w._replay([step, step]),
                   w.undo_processing_step, w.clear_processing_steps, lambda: w._replay([step])):
        assert action()
        wait_for_background(w)
    first = tmp_path / "first.h5"
    eid, origin = save(w, first)
    assert origin == dict(name=raw.name, size=raw.stat().st_size, path=str(raw.resolve()), rel=raw.name,
                          sha256=hashlib.sha256(raw.read_bytes()).hexdigest())
    assert w._load_timeseries_file(str(first), is_processed=True)
    wait_for_background(w)
    ctx = w.analysis_context()
    second, inherited = save(w, first)
    assert inherited == origin and eid != second
    rows = read(tmp_path)
    assert [e["type"] for e in rows] == ["session.started", "data.loaded", "data.processed",
        "data.processed", "data.reverted", "data.reverted", "data.processed", "result.h5_saved",
        "data.loaded", "result.h5_saved"]
    assert [len(e["chain"]) for e in rows[2:7]] == [1, 2, 1, 0, 1]
    assert rows[3]["previous_event"] == rows[2]["id"]
    assert rows[1]["source"] == str(raw.resolve()) and rows[1]["source_sha256"] == origin["sha256"]
    assert rows[2]["chain"][0] == dict(operation="trim", params=step["params"])
    assert rows[2]["parameters"] == step["params"]
    assert rows[7]["id"] == eid and rows[9]["id"] == second
    assert not rows[7]["outputs"][0]["overwrote"] and rows[9]["outputs"][0]["overwrote"]
    assert rows[8]["input_save_id"] == rows[9]["input_save_id"] == eid
    assert rows[8]["origin"] == origin and rows[9]["previous_event"] == rows[8]["id"]

    hist = HistogramDialog(w)
    hist.set_data(ctx)
    monkeypatch.setattr("gui.components.histogram.export_tools.choose_export_directory", lambda *a: str(tmp_path))
    monkeypatch.setattr(hist.integrated_exporter, "_export_fit_data", lambda path: False)
    assert hist.integrated_exporter.export_comprehensive_data()[0]
    event = read(tmp_path)[-1]
    assert not event["complete"] and event["outputs"][0]["kind"] == "dir"
    assert "metadata" in {o.get("role") for o in event["outputs"]}
    assert not any(o.get("role") == "fit" for o in event["outputs"])
    x = np.linspace(0, 1, 100)
    state = tmp_path / "states"
    state.mkdir()
    (state / "analysis_summary.txt").touch()
    result = StateLabelExporter.export_all(state, x, x, None, [], None, context=ctx, channel="Current")
    assert result["success"]
    outputs = read(tmp_path)[-1]["outputs"]
    assert [o["overwrote"] for o in outputs] == [True, False, True]
    assert outputs[-1]["role"] == "summary"

    psd = PSDAnalyzerDialog(w)
    psd.context = ctx
    spectrum = dict(source="first.h5", channel="Current", unit="nA", fs=1000., window="hann",
                    nperseg=64, overlap=.5, detrend="constant", n_segments=2, time_range=(0., 1.), f=x, psd=x)
    for ext in ("csv", "json", "npy"):
        path = tmp_path / f"spectrum.{ext}"
        monkeypatch.setattr("gui.components.psd_analyzer.psd_analyzer_dialog.choose_export_file",
                            lambda *a: (str(path), ""))
        psd._export_spectrum(spectrum)
        event = read(tmp_path)[-1]
        assert event["outputs"][0]["format"] == ext and event["input_save_id"] == eid
        assert event["parameters"]["time_range_s"] == [0., 1.]
    assert event["outputs"][1]["role"] == "metadata" and event["outputs"][1]["path"].endswith("_metadata.json")

    fit = pinned_curves(w, tmp_path, monkeypatch, ctx)
    for prior in (False, True):
        assert (tmp_path / "shared.csv").exists() is prior
        fit._export_data()
        pair = read(tmp_path)[-2:]
        assert [e["source_rel"] for e in pair] == ["first.h5", "raw.h5"]
        assert [e["parameters"]["curve_index"] for e in pair] == [1, 2]
        assert [e["outputs"][0]["overwrote"] for e in pair] == [prior, False]
    outside = tmp_path.parent / (tmp_path.name + "-figure.svg")
    monkeypatch.setattr("gui.components.copy_figure_dialog.choose_export_file", lambda *a: (str(outside), ""))
    figure = CopyFigureDialog([ChannelViewSlice("Current", x, x, (0., 1.), (0., 1.), 0.)], FigureExportConfig(), w)
    figure.export_file()
    assert read(tmp_path)[-1]["outputs"][0]["rel"] is None

    session.set_active(imported["layers"]["events"])
    for prior in (False, True):
        assert session.export_csv(str(tmp_path / "events.csv")) == 3
        assert read(tmp_path)[-1]["outputs"][0]["overwrote"] is prior
    service = Service(imported["library"])
    service.save_version(session.active.run_id, "reviewed")
    link = tmp_path / "records.json"
    link.symlink_to(tmp_path / "records-target.json")
    assert service.export_records(tmp_path, link)["datasets"] == 1
    events.stop()
    rows = read(tmp_path)
    assert rows[-3]["outputs"] == [] and rows[-3]["parameters"]["version_name"] == "reviewed"
    assert rows[-1]["type"] == "session.ended"
    assert rows[-2]["outputs"][0]["path"] == str(link.resolve())
    for e in rows[-5:-1]:
        assert e["source"] == str(Path(session.path).resolve())
        assert e["source_sha256"] == session.dataset.fingerprint
    assert all(e["complete"] == (e["module"] != "histogram") for e in rows if "complete" in e)
    assert_contract(rows, tmp_path)


def pinned_curves(w, root, monkeypatch, ctx):
    from gui.components.fitter_dialog.simple_fitter import SimpleFitterDialog

    fit = SimpleFitterDialog(w)
    x = np.arange(8.)
    for context in (ctx, DataContext({"Current": x, "Voltage": x}, 1000., str(root / "raw.h5"))):
        fit.set_data(context)
        fit._last_fit_data = dict(popt=[1., 0.], v_fit=x, i_fit=x, v_scale=1., i_scale=1., v_unit="V", i_unit="nA")
        fit._last_result_text = "fit"
        fit._pin_iv_curve()
    for i in range(2):
        item = fit._list.item(i)
        curve = item.data(Qt.ItemDataRole.UserRole)
        curve["name"] = "shared"
        item.setData(Qt.ItemDataRole.UserRole, curve)
        item.setSelected(True)
    monkeypatch.setattr("gui.components.fitter_dialog.simple_fitter.choose_export_directory", lambda *a: str(root))
    return fit


def test_fit_shared_new_target(window, tmp_path, monkeypatch):
    ctx = verified_load(window, recording(tmp_path / "first.h5"))
    fit = pinned_curves(window, tmp_path, monkeypatch, ctx)
    assert not (tmp_path / "shared.csv").exists()
    fit._export_data()
    pair = read(tmp_path)[-2:]
    assert [e["outputs"][0]["rel"] for e in pair] == ["shared.csv", "shared.csv"]
    assert [e["outputs"][0]["overwrote"] for e in pair] == [False, False]


def test_retry_and_gap(window, tmp_path, wait_for_background):
    from core import result_events as events

    events.stop()
    notify = Mock()
    log = tmp_path / "offline"
    log.touch()
    events.start(log, tmp_path, "Test", notify)
    assert window._load_timeseries_file(recording(tmp_path / "source.h5"), is_processed=True)
    wait_for_background(window)
    saved, _ = save(window, tmp_path / "unregistered.h5")
    notify.assert_called_once_with("Result saved, but registering it for external tools failed")
    log.unlink()
    assert window._load_timeseries_file(str(tmp_path / "unregistered.h5"), is_processed=True)
    wait_for_background(window)
    log.rename(tmp_path / "away")
    log.touch()
    save(window, tmp_path / "again.h5")
    log.unlink()
    (tmp_path / "away").rename(log)
    events.stop()
    rows = list(map(json.loads, next(log.glob("*.jsonl")).read_text().splitlines()))
    assert [e["type"] for e in rows] == ["session.started", "data.loaded", "session.ended"]
    assert rows[1]["input_save_id"] == saved
    assert rows[0]["seq"] > 1 and rows[-1]["seq"] == rows[1]["seq"] + 2
    assert notify.call_count == 1


def test_options_and_parameters(tmp_path, monkeypatch):
    from main import launch_options
    from core import result_events as events
    monkeypatch.setenv("NPA_START_DIR", str(tmp_path))
    monkeypatch.setenv("NPA_WINDOW_TITLE", "env")
    monkeypatch.setenv("NPA_EVENT_DIR", "env-log")
    opts, qt = launch_options(["--title", "cli", "--event-dir", "cli-log", "-platform", "offscreen"])
    assert (opts.start_dir, opts.title, opts.event_dir) == (str(tmp_path), "cli", "cli-log")
    assert qt == ["-platform", "offscreen"]
    assert events.parameters({"bad": np.inf, "ok": [True, None, np.nan, {"x": 1}], "samples": np.arange(5)}) == {
        "ok": [True, None, {"x": 1}]}


def test_example_ids():
    for path in FIXTURES.glob("session-*.jsonl"):
        rows = list(map(json.loads, path.read_text().splitlines()))
        assert len({row["session_id"] for row in rows}) == 1
        for row in rows:
            for key in ("id", "session_id"):
                assert UUID(row[key]).version == 4 and UUID(row[key]).hex == row[key]


def test_startup_fallback_and_nonmodal_warning(tmp_path, monkeypatch, wait_for_background):
    from main import create_window, launch_options
    from core import result_events as events

    app = QApplication.instance() or QApplication([])
    for variable in ("NPA_START_DIR", "NPA_EVENT_DIR", "NPA_WINDOW_TITLE"):
        monkeypatch.delenv(variable, raising=False)
    blocked = tmp_path / "file"
    blocked.touch()
    options, _ = launch_options(["--start-dir", str(blocked), "--event-dir", str(blocked)])
    w = create_window(options)
    try:
        verified_load(w, recording(tmp_path / "input.h5"))
        app.processEvents()
        assert w.current_folder == w.get_initial_folder()
        boxes = w.findChildren(QMessageBox)
        assert len(boxes) == 2 and all(not box.isModal() for box in boxes)
        assert {box.text() for box in boxes} == {
            "Cannot open the start directory. Using the default folder.",
            "Result saved, but registering it for external tools failed"}
    finally:
        events.stop()
        w.close()
    options, _ = launch_options([])
    w = create_window(options)
    try:
        assert not events.enabled()
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
        assert w._load_timeseries_file(recording(tmp_path / "input.h5"), is_processed=True)
        wait_for_background(w)
        event_id, origin = save(w, tmp_path / "standalone.h5")
        assert UUID(event_id).version == 4 and origin["path"] is None
        assert not list(tmp_path.rglob("*.jsonl"))
    finally:
        events.stop()
        w.close()


def test_concurrent_appends_and_sync(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from core import result_events as events

    events.start(tmp_path / "log")
    try:
        writes = Mock(wraps=events.os.write)
        sync = Mock(wraps=events.os.fsync)
        with monkeypatch.context() as patch:
            patch.setattr(events.os, "write", writes)
            patch.setattr(events.os, "fsync", sync)
            with ThreadPoolExecutor(4) as pool:
                ids = list(pool.map(lambda _: events.emit("data.reverted", "Undo", events.Source(), chain=[]),
                                    range(12)))
        assert writes.call_count == sync.call_count == len(set(ids)) == 12
        assert all(call.args[1].endswith(b"\n") and call.args[1].count(b"\n") == 1 for call in writes.call_args_list)
        rows = read(tmp_path)
        assert [e["seq"] for e in rows] == list(range(1, 14))
        assert {e["id"] for e in rows[1:]} == set(ids)
    finally:
        events.stop()


def test_short_write_does_not_swallow_next_event(tmp_path, monkeypatch):
    from core import result_events as events

    notify = Mock()
    events.start(tmp_path / "log", notify=notify)
    try:
        write = events.os.write
        with monkeypatch.context() as patch:
            patch.setattr(events.os, "write", lambda fd, data: write(fd, data[:8]))
            assert not events.emit("data.reverted", "Undo", events.Source(), chain=[])
    finally:
        events.stop()
    path, = (tmp_path / "log").glob("*.jsonl")
    assert json.loads(path.read_text().splitlines()[-1])["seq"] == 3
    assert notify.call_count == 1


def test_h5_verification_failure_never_registers(window, tmp_path, monkeypatch):
    from core import h5_save

    raw = tmp_path / "input.h5"
    verified_load(window, recording(raw))
    original = raw.read_bytes()
    write = h5_save._write_datasets

    def corrupt(h5, *args):
        datasets = write(h5, *args)
        del h5.attrs["npa_event_id"]
        return datasets

    monkeypatch.setattr(h5_save, "_write_datasets", corrupt)
    window._current_is_processed = True
    window.processing_tab.filename_input.setText(raw.stem)
    window.save_processed_data()
    assert raw.read_bytes() == original
    assert [e["type"] for e in read(tmp_path)] == ["session.started", "data.loaded"]


def test_registration_metadata_failure_is_not_save_failure(window, tmp_path, monkeypatch):
    from core import result_events as events
    verified_load(window, recording(tmp_path / "input.h5"))
    window._current_is_processed = True
    monkeypatch.setattr(events, "channels", Mock(side_effect=ValueError("invalid metadata")))
    target = tmp_path / "saved.h5"
    saved, origin = save(window, target)
    assert UUID(saved).version == 4 and origin["name"] == "input.h5"
    assert read(tmp_path)[-1]["type"] == "data.loaded"
    assert target.name in window.processed_files_widget.file_paths


def test_start_dir_not_in_recents_until_browsed(tmp_path, monkeypatch):
    from core import result_events
    from main import create_window, launch_options
    from utils.config_manager import ConfigManager

    app = QApplication.instance() or QApplication([])
    env, cli = tmp_path / "env", tmp_path / "cli"
    env.mkdir()
    cli.mkdir()
    monkeypatch.setenv("NPA_START_DIR", str(env))
    monkeypatch.delenv("NPA_EVENT_DIR", raising=False)
    before = ConfigManager().get_recent_folders()
    options, _ = launch_options(["--start-dir", str(cli)])
    w = create_window(options)
    try:
        assert w.current_folder == str(cli)
        assert ConfigManager().get_recent_folders() == before
        w._open_recent_folder(str(env))
        w._open_recent_folder(str(cli))
        assert ConfigManager().get_recent_folders()[:2] == [str(cli), str(env)]
    finally:
        result_events.stop()
        w.close()
        app.processEvents()


def test_pending_snapshot_only_uses_matching_verified_digest(window, tmp_path, slow_hash, monkeypatch):
    from core.result_events import Source
    from gui.components.psd_analyzer import psd_analyzer_dialog as psd
    from tests.test_b3_context import _compute_spectrum

    path = tmp_path / "raw.h5"
    link = tmp_path / "linked.h5"
    link.symlink_to(recording(path))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    entered, release = slow_hash
    _open_while_verifying(window, link, entered)
    dialog = psd.PSDAnalyzerDialog(window)
    assert dialog.set_data(window.analysis_context())
    _compute_spectrum(dialog)
    assert dialog._result["event_source"].sha256 is None
    monkeypatch.setattr(psd, "choose_export_file", lambda *a: (str(tmp_path / "spectrum.csv"), ""))

    def export():
        dialog.export_psd()
        row = read(tmp_path)[-1]
        assert row["type"] == "result.psd_exported"
        assert row["origin"]["sha256"] == row["source_sha256"]
        return row["source_sha256"]

    assert export() is None
    release.set()
    _wait_until(lambda: window._verification is None)
    assert window.data_processor.source_sha256 == digest
    assert export() == digest
    stat = path.stat()
    other = tmp_path / "other.h5"
    other.write_bytes(path.read_bytes())
    os.utime(other, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    original = dialog._result["event_source"]
    dialog._result["event_source"] = Source.capture(other)
    assert export() is None  # Same size and modification time, different path.
    dialog._result["event_source"] = original
    with path.open("r+b") as stream:
        stream.write(b"changed")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
    assert export() is None  # Same size, different modification time.
    with path.open("ab") as stream:
        stream.write(b"x")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert export() is None  # Same modification time, different size.
    dialog.close()


def test_image_loaded(window, tmp_path, wait_for_background):
    from PyQt6.QtGui import QImage

    path = tmp_path / "image.png"
    image = QImage(16, 16, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    assert image.save(str(path))
    assert window._start_file_load(str(path), image=True)
    wait_for_background(window)
    event = read(tmp_path)[-1]
    assert event["type"] == "data.loaded" and event["file_type"] == "png"
    assert event["source"] == str(path.resolve()) and event["source_rel"] == path.name
    assert event["sampling_rate"] is None and event["channels"] == []


@pytest.mark.parametrize("count", [0, 2])
def test_records_without_single_source(window, tmp_path, library, count, make_package, write_lda):
    from api.service import Service
    from core.analysis.exchange import import_package

    service = Service(library)
    for i in range(count):
        source = write_lda(tmp_path / f"source{i}.tdms", seed=i)
        directory, _ = make_package(lda=source)
        run = import_package(directory, library)
        service.save_version(run["run_id"], "reviewed")
    assert service.export_records(tmp_path, tmp_path / "bundle.json")["datasets"] == count
    event = read(tmp_path)[-1]
    assert event["type"] == "result.workbench_records_exported"
    for key in ("source", "source_rel", "source_sha256", "origin", "input_save_id", "previous_event"):
        assert event[key] is None


def test_kept_spectrum_after_file_switch(window, tmp_path, monkeypatch):
    from gui.components.psd_analyzer import psd_analyzer_dialog as psd
    from tests.test_b3_context import _compute_spectrum

    first = verified_load(window, recording(tmp_path / "a.h5"))
    dialog = psd.PSDAnalyzerDialog(window)
    dialog.set_data(first)
    _compute_spectrum(dialog)
    dialog._keep_btn.click()
    dialog.set_data(verified_load(window, recording(tmp_path / "b.h5", offset=5)))
    _compute_spectrum(dialog)
    assert dialog.context.source_name == "b.h5"
    monkeypatch.setattr(psd.QMenu, "exec", lambda menu, pos: menu.actions()[0])
    monkeypatch.setattr(psd, "choose_export_file", lambda *a: (str(tmp_path / "kept.csv"), ""))
    items = dialog._kept_list
    dialog._kept_menu(items.visualItemRect(items.item(0)).center())
    event = read(tmp_path)[-1]
    assert event["type"] == "result.psd_exported" and event["source_rel"] == "a.h5"
    assert event["source_sha256"] == first.event_source.sha256
    assert event["previous_event"] == first.event_source.previous_event
    dialog.close()


def test_histogram_export_preserves_selected_channel(window, tmp_path, monkeypatch):
    from gui.components.histogram.histogram_dialog import HistogramDialog

    x = np.linspace(0, 1, 1000)
    hist = HistogramDialog(window)
    hist.set_data(DataContext({"Data/Current": x, "Data/Voltage": 1 + x}, 1000., str(tmp_path / "raw.h5")))
    assert hist.data_manager.selected_channel == "Data/Current"
    monkeypatch.setattr("gui.components.histogram.export_tools.choose_export_directory", lambda *a: str(tmp_path))

    success, message = hist.integrated_exporter.export_comprehensive_data()
    assert success, message
    event = read(tmp_path)[-1]
    assert event["type"] == "result.histogram_exported"
    assert [ch["key"] for ch in event["channels"]] == ["Data/Current"]
    assert event["parameters"]["channel"] == "Data/Current"
    assert hist.data_manager.selected_channel == "Data/Current"
    raw, = (Path(o["path"]) for o in event["outputs"] if o.get("role") == "raw")
    assert "# Selected Channel: Data/Current" in raw.read_text(encoding="utf-8-sig").splitlines()
    hist.close()


def test_state_label_dialog_full_export(window, tmp_path, monkeypatch):
    from gui.components.histogram.histogram_dialog import HistogramDialog
    from gui.components.histogram.state_label.state_label_dialog import StateLabelExportDialog

    source = tmp_path / "levels.h5"
    with h5py.File(source, "w") as h:
        h.attrs["sampling_rate"] = 1000.
        h["Current"] = np.tile(np.repeat([1., 2.], 200), 5) + np.random.default_rng(7).normal(0., .03, 2000)
    hist = HistogramDialog(window)
    hist.set_data(verified_load(window, source))
    hist.open_state_label_dialog()
    dialog = hist.state_label_dialog
    dialog.run_hmm_analysis()
    assert dialog.plot_canvas.hmm_result is not None
    folder = tmp_path / "analysis"
    monkeypatch.setattr(StateLabelExportDialog, "exec", lambda self: self.DialogCode.Accepted)
    monkeypatch.setattr(StateLabelExportDialog, "get_export_path", lambda self: str(folder))
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: pytest.fail(str(a[-1])))
    dialog.export_analysis_results()
    event = read(tmp_path)[-1]
    assert event["type"] == "result.state_label_exported" and event["complete"]
    assert event["source"] == str(source.resolve()) and event["channels"][0]["key"] == "Current"
    assert event["parameters"] == {"n_states": len(dialog.current_params), "method": "hmm"}
    outputs = event["outputs"]
    assert outputs[0]["kind"] == "dir" and outputs[0]["path"] == str(folder.resolve())
    assert {Path(o["path"]).name for o in outputs[1:]} == {
        "raw_and_fitted_data.csv", "state_statistics.csv", "transition_counts.csv",
        "transition_rates_per_s.csv", "analysis_summary.txt", "state_label_plot.png", "state_label_plot.pdf"}
    assert all(Path(o["path"]).stat().st_size > 0 for o in outputs[1:])
    dialog.close()
    hist.close()
