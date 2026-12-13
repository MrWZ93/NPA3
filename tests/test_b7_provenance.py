"""Characterize the existing H5 contract and observable failure signals."""
import hashlib
import json

import h5py
import numpy as np
import pytest

from core.data_processor import FileDataProcessor
from core.lda_recording import LdaRecording
from core.processing_chain import replay_saved_h5, run_chain
from gui import APP_STAGE
from core.version_info import current_version


@pytest.mark.parametrize("is_lda", [False, True], ids=["ordinary", "lda"])
def test_saved_metadata(tmp_path, write_lda, is_lda):
    if is_lda:
        source = tmp_path / "synthetic.tdms"
        write_lda(source, rate=2000)
        channel = "Membrane Current (pA)"
        units = {"Time": "s", channel: "pA", "Membrane Voltage (mV)": "mV",
                 "Voltage Command (mV)": "mV"}
    else:
        source = tmp_path / "synthetic.h5"
        channel = "Current"
        units = {"Time": "s", channel: "pA"}
        with h5py.File(source, "w") as h:
            h.attrs["sampling_rate"] = 2000
            h.create_dataset("Time", data=np.arange(4000) / 2000).attrs["unit_string"] = "s"
            h.create_dataset(channel, data=np.random.default_rng(0).normal(size=4000)).attrs["unit_string"] = "pA"

    processor = FileDataProcessor()
    ok, data, info = processor.load_file(str(source), max_data_channels=None, compute_fingerprint=True)
    assert ok, info
    steps = [
        dict(operation="裁切", params=dict(start_time=0.25, end_time=1.25)),
        dict(operation="低通滤波", params=dict(channel=channel, cutoff_hz=120, order=3)),
    ]
    processed, _ = run_chain(data, steps, processor.sampling_rate)
    assert 0 < len(processed[channel]) < len(data[channel])
    assert processed[channel].std() < data[channel].std()
    target = tmp_path / "result.h5"
    ok, message = processor.save_processed_data(processed, str(target), steps=steps)
    assert ok, message

    replay = replay_saved_h5(source, target)
    # Exact inventory catches new metadata at either level.
    with h5py.File(target, "r") as h:
        attrs = {"source_file", "source_type", "processed_date", "sampling_rate",
                 "channels", "processing_json", "source_sha256", "npa_version", "npa_commit", "npa_stage"}
        if is_lda:
            attrs.update({"signal_order", "npa_schema"})
            assert h.attrs["npa_schema"] == "NPA/LDA-1"
            assert json.loads(h.attrs["signal_order"]) == list(processed)
            restored, count = LdaRecording.from_h5(h, None)
            assert count == len(processed) - 1
            for name in processed:
                assert restored[name].tobytes() == processed[name].tobytes()
        assert set(h.attrs) == attrs
        assert h.attrs["source_file"] == source.name
        assert h.attrs["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
        assert h.attrs["npa_version"] == current_version().display
        assert h.attrs["npa_commit"] == (current_version().commit or "")
        assert h.attrs["npa_stage"] == APP_STAGE
        assert json.loads(h.attrs["channels"]) == [k for k in processed if k != "Time"]
        assert json.loads(h.attrs["processing_json"]) == dict(version=1, steps=steps, parent=None)
        assert h.attrs["source_type"] == source.suffix
        assert h.attrs["processed_date"]
        assert h.attrs["sampling_rate"] == 2000
        assert set(h) == set(units)
        for name, unit in units.items():
            assert dict(h[name].attrs) == ({"unit_string": unit} if is_lda else
                                           {"unit_string": unit, "unit_source": "file"})
            np.testing.assert_array_equal(h[name][:], processed[name])
            assert h[name].dtype == replay[name].dtype and h[name].shape == replay[name].shape
            assert h[name][:].tobytes() == replay[name].tobytes()


def test_bad_h5(tmp_path):
    path = tmp_path / "invalid.h5"
    path.write_bytes(b"invalid")
    ok, data, info = FileDataProcessor().load_file(str(path))
    assert not ok and data is None and info["Error"]


def test_reject_empty_csv(tmp_path):
    path = tmp_path / "empty.csv"
    path.touch()
    ok, data, _ = FileDataProcessor().load_file(str(path))
    assert not ok and data is None


def test_failure_messages():
    # Record step context on both the short-input and parameter error paths.
    for size, cutoff, detail in [(0, 100, "padlen"), (100, 500, "Nyquist")]:
        step = dict(operation="低通滤波", params=dict(cutoff_hz=cutoff))
        with pytest.raises(ValueError, match=f"Step 1: .*{detail}"):
            run_chain({"X": np.zeros(size)}, [step], 1000)


@pytest.mark.parametrize("contents", [
    "Time,Current\n0,broken\n1,invalid\n",
    "Time,Current\n",
    "Model,Scope\nHResolution,0.001\nHUnit,s\nbad,invalid\n",
    "Model,Scope\nHResolution,0.001\nHUnit,s\n",
])
def test_reject_unreadable_csv(tmp_path, contents):
    path = tmp_path / "broken.csv"
    path.write_text(contents)
    ok, data, info = FileDataProcessor().load_file(str(path))
    assert not ok and data is None
    assert "CSV" in info["Error"] and str(tmp_path) not in info["Error"]


@pytest.mark.parametrize("kind", ["csv", "scope", "tdms", "h5", "abf"])
def test_zero_waveform_is_valid(tmp_path, monkeypatch, kind):
    from types import SimpleNamespace
    from nptdms import ChannelObject, TdmsWriter
    from core import data_processor

    path = tmp_path / ("scope.csv" if kind == "scope" else f"zero.{kind}")
    channel = "Current"
    zeros = np.zeros(3)
    if kind == "csv":
        path.write_text("Time,Current\n0,0\n1,0\n2,0\n")
    elif kind == "scope":
        path.write_text("Model,Scope\nTraceName,Current,Voltage\nHResolution,0.001\n"
                        "HUnit,s\n,0,0\n,0,0\n,0,0\n")
    elif kind == "tdms":
        with TdmsWriter(str(path)) as writer:
            writer.write_segment([ChannelObject("Group", "Current", zeros)])
        channel = "Group/Current"
    elif kind == "h5":
        with h5py.File(path, "w") as h:
            h.create_dataset(channel, data=zeros)
    else:
        # Isolate the ABF adapter without relying on real acquisition files.
        path.touch()
        reader = SimpleNamespace(channelCount=1, dataRate=1000, sweepPointCount=3,
                                 protocol="test", abfDateTime="synthetic", sweepY=zeros,
                                 setSweep=lambda **kwargs: None)
        monkeypatch.setattr(data_processor, "ABF_SUPPORT", True)
        monkeypatch.setattr("core.loaders.abf.pyabf", SimpleNamespace(ABF=lambda _: reader), raising=False)
        channel = "Channel 1"
    ok, data, info = FileDataProcessor().load_file(str(path))
    assert ok, info
    np.testing.assert_array_equal(data[channel], zeros)


@pytest.mark.parametrize("kind", ["time_only", "empty", "scalar", "tdms", "missing"])
def test_failed_load_preserves_recording(tmp_path, kind):
    from nptdms import ChannelObject, TdmsWriter

    processor = FileDataProcessor()
    original = tmp_path / "original.csv"
    original.write_text("# Sampling rate 2000\nCurrent\n1\n2\n")
    ok, previous, previous_info = processor.load_file(str(original))
    assert ok
    if kind == "tdms":
        path = tmp_path / "clock.tdms"
        with TdmsWriter(str(path)) as writer:
            writer.write_segment([ChannelObject("G", "Time", np.arange(3.))])
    elif kind == "missing":
        path = tmp_path / "missing.csv"
    else:
        path = tmp_path / "invalid.h5"
        with h5py.File(path, "w") as h:
            h.attrs["sampling_rate"] = 4000
            h.create_dataset("Time", data=np.arange(3.))
            if kind == "empty":
                h.create_dataset("Current", data=np.array([]))
            elif kind == "scalar":
                h.create_dataset("Count", data=3)
    ok, data, info = processor.load_file(str(path))
    assert not ok and data is None and info["Error"]
    assert str(tmp_path) not in info["Error"]
    assert processor.current_data is previous and processor.file_info is previous_info
    assert processor.file_path == str(original) and processor.file_type == ".csv"
    assert processor.sampling_rate == processor.filter_processor.sampling_rate == 2000


def test_h5_read_error_cannot_be_a_channel(tmp_path, monkeypatch):
    path = tmp_path / "unreadable.h5"
    with h5py.File(path, "w") as h:
        h.create_dataset("A", data=np.arange(3.))
        h.create_dataset("B", data=np.arange(3.))
    read = h5py.Dataset.__getitem__

    def fail_second(dataset, key):
        if dataset.name == "/B":
            raise OSError(f"Cannot read {path}")
        return read(dataset, key)

    monkeypatch.setattr(h5py.Dataset, "__getitem__", fail_second)
    ok, data, info = FileDataProcessor().load_file(str(path))
    assert not ok and data is None
    assert str(tmp_path) not in info["Error"]


def test_main_window_rejects_empty_csv(tmp_path, monkeypatch, wait_for_background):
    from PyQt6.QtWidgets import QApplication, QMessageBox
    from gui.main_window import FileExplorerApp

    app = QApplication.instance() or QApplication([])
    warnings, completed = [], []
    monkeypatch.setattr(QMessageBox, "warning", lambda parent, title, text: warnings.append(text))
    window = FileExplorerApp()
    window.load_finished.connect(lambda path, ok: completed.append(ok))
    try:
        original = tmp_path / "valid.csv"
        original.write_text("Time,Current\n0,1\n1,2\n2,3\n")
        bad = tmp_path / "empty.csv"
        bad.touch()
        assert window._load_timeseries_file(str(original))
        wait_for_background(window)
        old = window.data_processor
        values = old.current_data
        assert window._load_timeseries_file(str(bad))
        wait_for_background(window)
        assert completed == [True, False]
        assert window.data_processor is old and window.current_file_path == str(original)
        assert window.visualizer.data is values is old.current_data
        assert len(warnings) == 1 and "CSV" in warnings[0] and str(tmp_path) not in warnings[0]
        assert warnings[0] in window.statusBar.currentMessage()
    finally:
        window.close()
        app.processEvents()


def test_plain_csv_header_is_not_scope_metadata(tmp_path):
    path = tmp_path / "ordinary.csv"
    path.write_text("TraceName,Current\nzero,0\nzero,0\n")
    ok, data, info = FileDataProcessor().load_file(str(path))
    assert ok, info
    np.testing.assert_array_equal(data["Current"], np.zeros(2))


def test_scope_validation_failure_is_not_ignored(tmp_path, monkeypatch):
    path = tmp_path / "scope.csv"
    path.write_text("Model,Scope\nTraceName,A,B\nHResolution,0.001\nHUnit,s\n,1,2\n")
    monkeypatch.setattr("core.load_oscilloscope_csv.self_validation", lambda *args: False)
    ok, data, info = FileDataProcessor().load_file(str(path))
    assert not ok and data is None and "oscilloscope" in info["Error"]


def test_h5_non_waveform_metadata_consumes_no_channel_slots(tmp_path):
    path = tmp_path / "metadata.h5"
    with h5py.File(path, "w") as h:
        h.create_dataset("Count", data=2)
        h.create_dataset("Empty", data=np.array([]))
        h.create_dataset("Signal", data=np.array([0., 0.]))
    ok, data, info = FileDataProcessor().load_file(str(path), max_data_channels=1)
    assert ok, info
    assert list(data) == ["Signal"]
    np.testing.assert_array_equal(data["Signal"], [0., 0.])


@pytest.mark.parametrize("display,commit", [
    ("4.1.0", "1234567"), ("4.1.0-dev", "abcdef0"), ("4.1.0-dev", None),
])
def test_version_attrs_and_legacy_read(monkeypatch, display, commit):
    from types import SimpleNamespace
    from core import provenance

    info = SimpleNamespace(display=display, commit=commit)
    monkeypatch.setattr(provenance, "current_version", lambda: info)
    attrs = provenance.provenance_attrs("in.csv", ("", None), {}, [], None)
    assert attrs["npa_version"] == display
    assert attrs.pop("npa_commit") == (commit or "")
    assert provenance.read_provenance(attrs)["npa_version"] == display
