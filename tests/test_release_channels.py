"""Channel selection for ordinary H5 results and B7.4 replay."""
import hashlib
import json

import h5py
import numpy as np
import pytest

from core.data_processor import FileDataProcessor
from core.lda_recording import LdaRecording
from core.processing_chain import replay_saved_h5, run_chain
from tests.test_b4_navigation import window
from tests.test_b74_provenance import _wait_until


@pytest.mark.parametrize("current", ["Z_I", "B_I"])
def test_reopen_saved_signals_in_recorded_order(window, tmp_path, wait_for_background, current):
    raw, saved, again = (tmp_path / f"{name}.h5" for name in ("raw", "first", "second"))
    x = np.arange(128.)
    with h5py.File(raw, "w") as h:
        h.attrs["sampling_rate"] = 1024
        h["Time"], h["A_V"], h[current] = x / 1024, 1 + x / 256, 2 + x / 32
    processor = FileDataProcessor()
    ok, data, info = processor.load_file(raw, compute_fingerprint=True)
    assert ok, info
    steps = [dict(operation="Conductance", params=dict(
        current_channel=current, voltage_channel="A_V", voltage_source="channel", voltage_scale=1.))]
    result, _ = run_chain(data, steps, 1024)
    assert processor.save_processed_data(result, saved, steps=steps)[0]

    assert window.viz_controls_tab.limit_channels_check.isChecked()
    assert window._load_timeseries_file(str(saved), is_processed=True)
    wait_for_background(window)
    _wait_until(lambda: window._verification is None)
    processor = window.data_processor
    signals = ["A_V", current, "Conductance (nS)"]
    assert [k for k in processor.current_data if k != "Time"] == signals
    assert not processor.unloaded_channels
    assert "All 3 channels saved by NPA were loaded (channel limit not applied)" in (
        window.details_tab.info_label.toPlainText())
    for name, array in result.items():
        assert processor.current_data[name].tobytes() == array.tobytes()

    # The order matters because all three channels draw from one random stream.
    fill = [dict(operation="裁切", params=dict(trim_mode="negative", negative_strategy="smart_fill",
                                            start_time=20/1024, end_time=26/1024, fill_seed=749))]
    filled, _ = run_chain(processor.current_data, fill, 1024)
    assert processor.save_processed_data(filled, again, steps=fill)[0]
    replay = replay_saved_h5(saved, again)
    assert [k for k in replay if k != "Time"] == signals
    for name, array in filled.items():
        assert replay[name].tobytes() == array.tobytes()
    with h5py.File(again, "r+") as h:
        assert json.loads(h.attrs["source_channels"]) == signals
        h.attrs["source_channels"] = json.dumps(signals[::-1])
    with pytest.raises(ValueError, match="source channels"):
        replay_saved_h5(saved, again)


@pytest.mark.parametrize("kind,channels", [
    ("daily", None), ("b73", None), ("third_party", '["Z", "B", "A"]'),
    ("missing", None), ("broken", "["), ("not_list", '"ZBA"'),
    ("not_string", '["Z", "B", 1]'), ("partial", '["Z", "B"]'),
    ("duplicate", '["Z", "B", "A", "A"]'), ("unknown", '["Z", "B", "PrivateSignal"]'),
    ("valid", '["Z", "B", "A"]'),
])
def test_h5_order_requires_complete_npa_metadata(tmp_path, caplog, kind, channels):
    path = tmp_path / "PrivateFile.h5"
    with h5py.File(path, "w", track_order=True) as h:
        if kind in ("daily", "b73"):
            h.attrs.update(source_file="input.tdms", source_type=".tdms",
                           processed_date="2026-12-01 12:00:00", sampling_rate=1024)
        elif kind != "third_party":
            h.attrs["npa_version"] = "4.0.0a1"
        if channels is not None:
            h.attrs["channels"] = channels
        for name in ("B", "Time", "Z", "A"):
            ds = h.create_dataset(name, data=np.arange(10.))
            if kind == "b73":
                ds.attrs.update(unit_string="s" if name == "Time" else "nA", unit_source="file")
    processor = FileDataProcessor()
    for limit in (2, None):
        ok, data, info = processor.load_file(path, max_data_channels=limit)
        assert ok, info
        expected = ["Z", "B", "A"] if kind == "valid" else ["A", "B", "Z"][:limit]
        assert [key for key in data if key != "Time"] == expected
        assert "Time" in data and len(data) == len(expected) + 1
        assert processor.unloaded_channels == (("Z",) if len(expected) == 2 else ())
    invalid = kind not in ("daily", "b73", "third_party", "valid")
    assert ("Invalid NPA channel list" in caplog.text) == invalid
    assert "Private" not in caplog.text


def test_bad_order_warns_once_per_open_including_background_verification(
        window, tmp_path, wait_for_background, caplog):
    path = tmp_path / "invalid-order.h5"
    with h5py.File(path, "w") as h:
        h.attrs.update(npa_version="4.0.0a1", channels='["A","A"]')
        for name in ("A", "B", "C"):
            h[name] = np.arange(128.)
    for count in (1, 2):
        assert window._load_timeseries_file(str(path), is_processed=True)
        wait_for_background(window)
        _wait_until(lambda: window._verification is None)
        assert window.data_processor.source_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
        assert window.data_processor.unloaded_channels == ("C",)
        assert caplog.text.count("Invalid NPA channel list") == count


def test_lda_retains_signal_order_and_limit(tmp_path):
    path = tmp_path / "lda.h5"
    values = np.arange(32.)
    rec = LdaRecording({k: values for k in ("Z", "B", "A", "Time")}, [0., 1.], {"Motor Z (µm)": values[:2]})
    with h5py.File(path, "w") as h:
        rec.write_h5(h)
        h.attrs.update(npa_version="4.0.0a1", channels='["Z", "B", "A"]')
    processor = FileDataProcessor()
    ok, data, info = processor.load_file(path)
    assert ok, info
    assert list(data) == ["Z", "B", "Time"] and processor.unloaded_channels == ("A",)
    assert list(data.positions) == ["Motor Z (µm)"]


@pytest.mark.parametrize("count", [2, 3])
def test_legacy_replay_uses_alphabetical_prefix(tmp_path, count):
    # Recreate the old wire format independently of the current writer.
    first, second = tmp_path / "first.h5", tmp_path / "second.h5"
    saved = ["A_V", "Z_I", "Conductance (nS)"]
    loaded = sorted(saved)[:count]
    with h5py.File(first, "w") as h:
        h.attrs.update(npa_version="4.0.0a1", channels=json.dumps(saved), sampling_rate=1024)
        for i, name in enumerate(saved):
            h[name] = np.arange(64.) + i
    steps = [dict(operation="裁切", params=dict(start_time=0, end_time=31/1024))]
    with h5py.File(second, "w") as h:
        h.attrs.update(npa_version="4.0.0a1", channels=json.dumps(loaded), sampling_rate=1024,
                       source_file=first.name, source_sha256=hashlib.sha256(first.read_bytes()).hexdigest(),
                       processing_json=json.dumps(dict(version=1, steps=steps, parent=None)))
        # Positive trim adds a clock when the source had no explicit time axis.
        h["Time"] = np.arange(32.) / 1024
        for name in loaded:
            h[name] = np.arange(32.) + saved.index(name)
    replay = replay_saved_h5(first, second)
    assert [k for k in replay if k != "Time"] == loaded
    assert replay["Time"].tobytes() == (np.arange(32.) / 1024).tobytes()
    for name in loaded:
        assert replay[name].tobytes() == (np.arange(32.) + saved.index(name)).tobytes()
