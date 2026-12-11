"""AI setup → push → correct → read → compare → save, using only synthetic files and isolated libraries."""
import json
import os
import re
import sqlite3
import threading
import shlex
import sys
import tomllib
from pathlib import Path

import numpy as np
import pytest
from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QApplication

from api.mcp_adapter import INSTRUCTIONS
from api.service import ApiError, Service
from core.analysis import records
from core.analysis.exchange import import_package, validate_package
from core.analysis.store import Library
from gui.components.spikes_detector.ai_connection import client_configs, opening_message
from gui.components.spikes_detector.save_version import SaveVersionDialog
from gui.components.spikes_detector.window import SpikesWorkbench


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_client_setups_and_missing_mcp_dependency(app, library, tmp_path, monkeypatch):
    from gui.components.spikes_detector import ai_connection

    original = ai_connection.importlib.import_module
    def missing(name, *args, **kwargs):
        if name == "mcp":
            raise ModuleNotFoundError("mcp")
        return original(name, *args, **kwargs)
    monkeypatch.setattr(ai_connection.importlib, "import_module", missing)
    w = SpikesWorkbench(library=library, bridge_config_dir=str(tmp_path / "bridge"), bridge_port=0)
    try:
        dialog = w.open_ai_setup()
        assert "MCP dependency missing" in dialog.dependency.text()
        configs = client_configs()
        desktop = json.loads(configs["Claude Desktop"][1])["mcpServers"]["npa"]
        codex = tomllib.loads(configs["Codex"][1])["mcp_servers"]["npa"]
        assert desktop["command"] == codex["command"] == os.path.abspath(sys.executable)
        assert Path(desktop["args"][0]).is_file() and codex["args"] == desktop["args"]
        assert shlex.split(configs["Claude Code"][1])[-2:] == [desktop["command"], desktop["args"][0]]
        assert shlex.split(configs["Install"][1])[:5] == [desktop["command"], "-m", "pip", "install", "-r"]
        dialog.close()
    finally:
        w.close()


def test_documented_manifest_is_a_valid_package(library, lda, tmp_path):
    manifest = json.loads(re.search(r"```json\n(.*?)\n```", INSTRUCTIONS, re.S).group(1))
    dataset = library.register_dataset(lda["path"])
    manifest["dataset"].update(fingerprint=dataset.fingerprint, path=lda["path"],
                               n_samples=dataset.n_samples, sample_rate_hz=dataset.sample_rate_hz)
    folder = tmp_path / "documented-package"
    folder.mkdir()
    (folder / "events.csv").write_text("start_sample,end_sample,key,label,peak_pA\n1100,1110,e1,spike,7\n")
    np.savez(folder / "baseline.npz", start_sample=np.array([0], dtype=np.int64),
             step=np.array([1], dtype=np.int64), values_0=np.zeros(dataset.n_samples, dtype=np.float32))
    (folder / "manifest.json").write_text(json.dumps(manifest))
    package = validate_package(str(folder), library, ingest_channel="http")
    assert len(package.layers) == 2 and package.run["params"] == {}
    assert "docs/superpowers" not in INSTRUCTIONS


def test_activity_records_failed_calls_but_only_successful_dataset_reads(imported):
    service = Service(imported["library"])
    dataset = imported["result"]["dataset"]
    with pytest.raises(ApiError):
        service.call("list_corrections", {"dataset": "missing"}, actor_kind="ai", actor_name="Claude")
    assert service.activity(dataset)["last"]["actor_name"] == "Claude"
    assert service.activity(dataset)["corrections_read"] is None
    service.call("list_corrections", {"dataset": dataset}, actor_kind="ai", actor_name="Claude")
    assert service.activity(dataset)["corrections_read"] is not None
    assert service.activity("another recording")["corrections_read"] is None


def test_saved_version_migrates_v2_roundtrips_and_is_user_only(imported, tmp_path):
    library = imported["library"]
    run_id = imported["result"]["run_id"]
    path, directory = library.path, library.directory
    library.close()
    with sqlite3.connect(path) as conn:
        conn.executescript("ALTER TABLE run DROP COLUMN saved_name; ALTER TABLE run DROP COLUMN saved_note;"
                           "UPDATE meta SET value='2' WHERE key='schema_version';")
    migrated = Library(directory)
    try:
        assert migrated.meta("schema_version") == "3"
        assert migrated.get_run(run_id).saved_name is None
        with sqlite3.connect(path + ".v2.bak") as backup:
            assert backup.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == "2"
            assert backup.execute("SELECT title FROM run WHERE id=?", (run_id,)).fetchone()[0] == "test run"
        service = Service(migrated)
        for actor in ("ai", "script"):
            with pytest.raises(ApiError):
                service.save_version(run_id, "No", actor_kind=actor)
        assert "save_version" not in service.METHODS
        service.save_version(run_id, "Reserve A", "Checked against corrections", actor_name="tester")
        run = migrated.get_run(run_id)
        assert (run.title, run.saved_name, run.saved_note, run.confirmed_by) == (
            "test run", "Reserve A", "Checked against corrections", "tester")
        assert run.to_api()["saved_name"] == "Reserve A"
        exported = records.export_records(migrated, str(tmp_path))
        other = Library(str(tmp_path / "other"))
        try:
            target = import_package(imported["package"], other)["run_id"]
            records.import_records(other, exported)
            assert other.get_run(target).saved_name == "Reserve A"
            assert other.get_run(target).saved_note == "Checked against corrections"
            records.import_records(other, exported)
            assert other.get_run(target).confirmed_by == "tester"
        finally:
            other.close()
    finally:
        migrated.close()
    reopened = Library(directory)
    assert reopened.get_run(run_id).saved_name == "Reserve A"
    reopened.close()


def test_ai_review_loop_and_screenshots(app, library, lda, make_package, tmp_path):
    shots = Path(os.environ.get("NPA_UX_SHOTS", str(tmp_path / "shots")))
    shots.mkdir(parents=True, exist_ok=True)
    w = SpikesWorkbench(library=library, bridge_config_dir=str(tmp_path / "bridge"), bridge_port=0)
    w.resize(1440, 900)
    w.show()

    def shot(name, widget=w):
        app.processEvents()
        # Offscreen has no window compositor: place the captured dialog over the captured 1440×900 window.
        capture = w.grab()
        if widget is not w:
            painter = QPainter(capture)
            painter.drawPixmap(QPoint((w.width() - widget.width()) // 2, (w.height() - widget.height()) // 2), widget.grab())
            painter.end()
        capture.save(str(shots / (name + ".png")))

    try:
        assert w.top.status.isHidden()
        shot("01_empty")
        w.open_file(lda["path"], wait=True)
        assert "Connect your AI" in w.guide.text()
        dialog = w.open_ai_setup()
        dialog.toggle.click()
        assert w.bridge.running and "waiting" in dialog.status.text()
        dialog.copy_buttons["Codex"].click()
        assert QApplication.clipboard().text() == client_configs()["Codex"][1]
        dialog.opening_btn.click()
        assert lda["path"].split("/")[-1] in QApplication.clipboard().text()
        assert "npa_list_corrections" in opening_message(w.session)
        shot("02_connect", dialog)
        dialog.close()
        package, _ = make_package(title="Detection v1")
        pushed = w.service.call("push_run", {"package_path": str(package)}, actor_kind="ai", actor_name="Claude")
        first = w.session.active_id
        assert w.session.active.kind == "event" and w.session.active.visible
        shot("03_v1")
        w.select_event(0)
        w.edit_relabel("step")
        assert "saved · your AI can read it" in w.guide.text()
        assert "AI has not read" in w.results.correction_status.text()
        shot("04_corrected")

        errors = []
        def read_in_request_thread():
            try:
                w.service.call("list_corrections", {"dataset": w.session.dataset.fingerprint},
                               actor_kind="ai", actor_name="Claude")
            except Exception as error:
                errors.append(error)
        thread = threading.Thread(target=read_in_request_thread)
        thread.start()
        thread.join()
        app.processEvents()
        assert not errors and "AI read your corrections" in w.results.correction_status.text()
        assert "Claude" in w.top.ai_btn.text()

        def revision(manifest, directory):
            manifest["based_on_run"] = pushed["run_id"]
            manifest["note"] = {"what": "Corrected spike labels after your review", "why": "Use plateau duration", "tests": "1 correction agrees"}
        package2, _ = make_package(title="Detection v2", mutate=revision, events=[
            [1100, 1110, "ep1/ev1", "ep1", "step", 7, "", ""],
            [1500, 1520, "ep1/ev2", "ep1", "step", 12.5, "", ""],
            [3200, 3290, "ep2/ev1", "ep2", "step", 1000, "", ""]])
        second = w.service.call("push_run", {"package_path": str(package2)}, actor_kind="ai", actor_name="Claude")
        assert w.session.active_id != first and w.session.layer(first).visible
        assert len([l for l in w.session.all_layers() if l.kind == "event" and l.visible]) == 2
        w.show_check(second["run_id"])
        w.check.filter_combo.setCurrentIndex(w.check.filter_combo.findData("all"))
        shot("05_v2_check")
        assert w.check.filter_combo.width() > 250
        w._clear_notice()
        assert "All your corrections agree" in w.guide.text()
        run = next(r for r in w.session.runs if r.id == second["run_id"])
        save = SaveVersionDialog(run, w)
        save.name.setText("Plateau reserve")
        save.note.setPlainText("Reviewed with AI; all corrections agree.")
        save.show()
        shot("06_save_dialog", save)
        save.close()
        assert w.save_version(values=(save.name.text(), save.note.toPlainText()))
        w._clear_notice()
        assert "Saved “Plateau reserve”" in w.guide.text()
        shot("07_saved")
        assert "Saved" in w.results.tree.topLevelItem(0).text(0)
        w.results.saved_action.setChecked(True)
        assert w.results.tree.topLevelItemCount() == 1
        w.results.saved_action.setChecked(False)
        third, _ = make_package(title="Detection v3")
        w.service.call("push_run", {"package_path": str(third)}, actor_kind="ai", actor_name="Claude")
        assert not w.session.layer(first).visible
        assert len([l for l in w.session.all_layers() if l.kind == "event" and l.visible]) == 2
    finally:
        w.close()
        app.processEvents()


@pytest.fixture
def review_window(app, library, lda, make_package, tmp_path):
    w = SpikesWorkbench(library=library, bridge_config_dir=str(tmp_path / 'bridge'), bridge_port=0)
    w.resize(1440, 900)
    w.show()
    w.open_file(lda['path'], wait=True)
    package, _ = make_package(title='First')
    w.service.call('push_run', {'package_path': str(package)})
    yield w
    w.close()


def test_get_event_without_corrections_does_not_mark_read(review_window):
    w = review_window
    w.select_event(0)
    event_id = int(w.session.active.event_ids[0])
    result = w.service.call('get_event', {'event_id': event_id})
    assert not result.get('corrections')
    assert w.service.activity(w.session.dataset.fingerprint)['corrections_read'] is None
    w.edit_relabel('step')
    assert w.service.call('get_event', {'event_id': event_id})['corrections']
    assert w.service.activity(w.session.dataset.fingerprint)['corrections_read'] is not None


def test_saved_guide_after_notice_expires(review_window):
    w = review_window
    w.save_version(values=('Reserve', ''))
    w._clear_notice()
    assert 'Saved “Reserve”' in w.guide.text()
    assert 'Save it' not in w.guide.text()


def test_archived_latest_and_recovery_guide(review_window, make_package):
    w = review_window
    first = w.session.runs[0].id
    package, _ = make_package(title='Archived newer')
    newer = w.service.call('push_run', {'package_path': str(package)})['run_id']
    w.session.set_run_state(newer, 'archive')
    w.session.show_archived = True
    w.refresh_runs()
    titles = [w.results.tree.topLevelItem(i).text(0) for i in range(2)]
    assert 'latest' not in titles[0] and 'latest' in titles[1]
    w.save_version(first, values=('First reserve', ''))
    w._clear_notice()
    assert 'Saved “First reserve”' in w.guide.text()
    workflow_shot(w, '08_archived_latest')
    w.session.set_run_state(first, 'archive')
    w.session.show_archived = False
    w.refresh_runs()
    w._clear_notice()
    assert 'Show archived runs' in w.guide.text()
    workflow_shot(w, '09_archived_recovery')


def test_mixed_own_and_other_corrections_summary(review_window, make_package):
    w = review_window
    w.select_event(0)
    w.edit_relabel('step')
    package, _ = make_package(title='Second')
    second = w.service.call('push_run', {'package_path': str(package)})['run_id']
    w.select_event(1)
    w.edit_relabel('spike')
    sub = w.results._subs[second]
    assert 'your corrections here: 1 · vs others: 0 agree · 1 differ' in sub.toolTip(0)
    workflow_shot(w, '10_mixed_corrections')


def test_reopened_link_has_fresh_status_and_highlight(review_window):
    from gui.styles import button_css
    w = review_window
    w.set_ai_link(True)
    w.service.call('get_focus', {}, actor_name='Old AI')
    w.set_ai_link(False)
    w.set_ai_link(True)
    dialog = w.open_ai_setup()
    assert dialog.status.text() == 'On · waiting for AI'
    assert w.top.ai_btn.styleSheet() == button_css('primary')
    dialog.close()


def test_claude_code_actor_environment_before_separator():
    args = shlex.split(client_configs()['Claude Code'][1])
    assert args[:7] == ['claude', 'mcp', 'add', 'npa', '-e', 'NPA_ACTOR_NAME=Claude Code', '--']


def workflow_shot(window, name):
    directory = os.environ.get('NPA_UX_SHOTS')
    if directory:
        QApplication.processEvents()
        window.grab().save(str(Path(directory) / (name + '.png')))
