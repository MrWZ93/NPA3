"""Shared fixtures for the NPA4 analysis-library and local-interface tests.

Synthetic LDA-Studio/1 recordings are written with nptdms.TdmsWriter, following
tests/test_lda_recording.py. Nothing here touches ~/.npa: every library lives under tmp_path.
"""
import csv
import hashlib
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest


@pytest.fixture
def wait_for_background():
    """Wait for the main-thread completion slot, not just the worker thread."""
    import time
    from PyQt6.QtTest import QTest

    def wait(window):
        deadline = time.monotonic() + 10
        while window._job is not None and time.monotonic() < deadline:
            QTest.qWait(10)
        assert window._job is None, 'Background task did not complete'

    return wait


def pytest_configure(config):
    """Protect collection/module fixtures too, before application imports run."""
    config._record_file = Path(__file__).resolve().parents[1] / 'records/file_channels.json'
    config._record_before = _record_snapshot(config._record_file)
    config._npa_sandbox = tempfile.TemporaryDirectory(prefix='npa-pytest-')
    config._npa_env = pytest.MonkeyPatch()
    root = Path(config._npa_sandbox.name)
    for key, value in {
        'NPA_RECORDS_DIR': root / 'records',
        'HOME': root,
        'NPA_CONFIG_DIR': root / '.npa',
        'NPA_LIBRARY_DIR': root / '.npa' / 'analysis',
        'MPLCONFIGDIR': root / 'matplotlib',
        'NPA_UX_SHOTS': root / 'shots',
        'QT_QPA_PLATFORM': 'offscreen',
    }.items():
        config._npa_env.setenv(key, str(value))


def _record_snapshot(path):
    return (path.read_bytes(), path.stat().st_mtime_ns) if path.exists() else None


def pytest_sessionfinish(session, exitstatus):
    assert _record_snapshot(session.config._record_file) == session.config._record_before


def pytest_unconfigure(config):
    if hasattr(config, '_npa_env'):
        config._npa_env.undo()
        config._npa_sandbox.cleanup()


@pytest.fixture(autouse=True)
def isolated_user_data(tmp_path, monkeypatch):
    """One sandbox per test, shared by real constructors (never replaced)."""
    home, work, directory = tmp_path / 'home', tmp_path / 'work', tmp_path / 'config'
    for path in (home, work, directory):
        path.mkdir(exist_ok=True)
    monkeypatch.setenv('NPA_RECORDS_DIR', str(tmp_path / 'records'))
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('NPA_CONFIG_DIR', str(directory))
    monkeypatch.setenv('NPA_LIBRARY_DIR', str(directory / 'analysis'))
    monkeypatch.setenv('NPA_UX_SHOTS', str(tmp_path / 'shots'))
    monkeypatch.chdir(work)
    return SimpleNamespace(home=home, work=work, config_dir=directory,
                           notes_dir=directory / 'notes', legacy_settings_dir=home / '.npa3')

V_KEY, I_KEY, CMD_KEY = "Raw/Membrane Voltage", "Raw/Membrane Current", "Command/Voltage Command"


def _write_lda(path, n=4000, rate=1000.0, gaps=(), start_sample=100, history=None, seed=0, extra_props=None):
    from nptdms import ChannelObject, RootObject, TdmsWriter

    rng = np.random.default_rng(seed)
    raw_v = rng.normal(0.5, 0.01, n)
    raw_i = rng.normal(0.02, 0.001, n)
    raw_c = np.zeros(n)
    raw_c[n // 4:n // 2] = 1.6
    raw_c[n // 2:3 * n // 4] = -1.2
    raw_c[3 * n // 4:] = 1.8
    if history is None:
        history = [[None, {"ai_vm": [100.0, 0.0], "ai_im": [1000.0, 0.0], "ao_cmd": [100.0, 0.0]}]]

    def wave(group, name, values, cid, role, unit, scale):
        return ChannelObject(group, name, values, properties={
            "channel_id": cid, "role": role, "physical_unit": unit, "scale": scale, "offset": 0.0,
            "wf_increment": 1.0 / rate})

    props = {"schema": "LDA-Studio/1", "sample_rate": float(rate), "start_sample": int(start_sample),
             "calibration_json": json.dumps(history), "gaps_json": json.dumps([list(g) for g in gaps]),
             "created": "2026-12-07T23:13:38.099-05:00", "protocol_name": "Test protocol",
             "file_status": "completed", "integrity": "ok",
             "protocols_json": json.dumps([{"name": "Test protocol", "segments": []}]),
             "hardware_json": json.dumps({"amplifier": {"model": "Axopatch 200B", "filter_khz": 5.0}}),
             "metadata_json": json.dumps({"experiment": {"id": "T-001"}})}
    props.update(extra_props or {})
    with TdmsWriter(str(path)) as writer:
        writer.write_segment([
            RootObject(props),
            wave("Raw", "Membrane Voltage", raw_v, "ai_vm", "Voltage", "mV", 100.0),
            wave("Raw", "Membrane Current", raw_i, "ai_im", "Current", "pA", 1000.0),
            wave("Command", "Voltage Command", raw_c, "ao_cmd", "Command", "mV", 100.0),
        ])
    return {"path": str(path), "n": n, "rate": float(rate), "raw": {V_KEY: raw_v, I_KEY: raw_i, CMD_KEY: raw_c}}


@pytest.fixture
def write_lda():
    return _write_lda


@pytest.fixture
def lda(tmp_path):
    return _write_lda(tmp_path / "0001-test.tdms")


@pytest.fixture
def library(tmp_path):
    from core.analysis.store import Library

    lib = Library(str(tmp_path / "library"))
    yield lib
    lib.close()


def _sha(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def _write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def _make_package(directory, lda, fingerprint, *, title="test run", mutate=None, with_code=True, with_env=True,
                  events=None, include_path=True):
    """Write a valid run package for the synthetic recording and return (dir, manifest)."""
    directory = str(directory)
    os.makedirs(os.path.join(directory, "code"), exist_ok=True)
    n = lda["n"]
    _write_csv(os.path.join(directory, "epochs.csv"), ["start_sample", "end_sample", "key", "label", "voltage_mV"],
               [[n // 4, n // 2, "ep1", "+160 mV", 160], [3 * n // 4, n, "ep2", "+180 mV", 180]])
    if events is None:
        events = [[1500, 1520, "ep1/ev2", "ep1", "step", 12.5, "", '{"rule": "dur>=0.5"}'],
                  [1100, 1110, "ep1/ev1", "ep1", "spike", 7, "x", ""],
                  [3200, 3290, "ep2/ev1", "ep2", "step", 1e3, "low_only", ""]]
    _write_csv(os.path.join(directory, "events.csv"),
               ["start_sample", "end_sample", "key", "parent_key", "label", "peak_pA", "flags", "rationale"], events)
    _write_csv(os.path.join(directory, "subevents.csv"), ["start_sample", "end_sample", "parent_key", "mean_pA"],
               [[1502, 1510, "ep1/ev2", 9.5], [1512, 1519, "ep1/ev2", 11.0], [3201, 3280, "ep2/ev1", 20.25]])
    np.savez(os.path.join(directory, "baseline.npz"), start_sample=np.array([n // 4, 3 * n // 4], dtype=np.int64),
             step=np.array([10, 10], dtype=np.int64), values_0=np.full(n // 40, 20.0, dtype=np.float32),
             values_1=np.linspace(20, 21, n // 40).astype(np.float32))
    code_path = os.path.join(directory, "code", "detect.py")
    with open(code_path, "w", encoding="utf-8") as handle:
        handle.write("print('detect')\n")
    manifest = {
        "format": "npa-run-package/1", "title": title,
        "dataset": {"fingerprint": fingerprint, "n_samples": n, "sample_rate_hz": lda["rate"],
                    "input_range": [0, n], "channels": [I_KEY, CMD_KEY]},
        "execution": {"mode": "external", "executed_at": "2026-12-10T18:17:00-05:00"},
        "actor": {"kind": "ai", "name": "pytest"},
        "based_on_run": None,
        "code": {"entry": "python detect.py <file>", "files": [{"path": "code/detect.py", "sha256": _sha(code_path)}]}
        if with_code else None,
        "params": {"k": 6.0}, "overrides": None,
        "env": {"python": "3.13", "packages": {"numpy": "2.2.3"}, "seed": None} if with_env else None,
        "note": {"what": "first version", "why": "", "tests": ""},
        "layers": [
            {"name": "subevents", "storage": "interval", "kind": "subevent", "channel": I_KEY,
             "depends_on": ["baseline"], "event_parent": "events", "file": "subevents.csv"},
            {"name": "epochs", "storage": "interval", "kind": "voltage_epoch", "channel": CMD_KEY, "file": "epochs.csv"},
            {"name": "baseline", "storage": "array", "kind": "baseline", "unit": "pA", "channel": I_KEY,
             "depends_on": ["epochs"], "file": "baseline.npz"},
            {"name": "events", "storage": "interval", "kind": "event", "channel": I_KEY,
             "depends_on": ["baseline"], "event_parent": "epochs", "file": "events.csv"},
        ],
    }
    if include_path:
        manifest["dataset"]["path"] = lda["path"]
    if mutate is not None:
        mutate(manifest, directory)
    with open(os.path.join(directory, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False)
    return directory, manifest


@pytest.fixture
def make_package(tmp_path, lda):
    from core.analysis.fingerprint import file_sha256

    counter = {"n": 0}

    def factory(**kwargs):
        counter["n"] += 1
        source = kwargs.pop("lda", lda)
        fingerprint = kwargs.pop("fingerprint", None) or file_sha256(source["path"])
        return _make_package(tmp_path / f"package_{counter['n']}", source, fingerprint, **kwargs)

    return factory


@pytest.fixture
def imported(library, make_package):
    """A library holding one imported run of the synthetic recording."""
    from core.analysis.exchange import import_package

    directory, manifest = make_package()
    result = import_package(directory, library)
    return {"library": library, "result": result, "manifest": manifest, "package": directory,
            "layers": {item["name"]: item["layer_id"] for item in result["layers"]}}
