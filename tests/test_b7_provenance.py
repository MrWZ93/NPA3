"""Characterize the existing H5 contract and observable failure signals."""
import json

import h5py
import numpy as np
import pytest

from core.data_processor import FileDataProcessor
from core.processing_chain import run_chain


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
    ok, data, info = processor.load_file(str(source), max_data_channels=None)
    assert ok, info
    steps = [
        dict(operation="裁切", params=dict(start_time=0.25, end_time=1.25)),
        dict(operation="低通滤波", params=dict(channel=channel, cutoff_hz=120, order=3)),
    ]
    processed, _ = run_chain(data, steps, processor.sampling_rate)
    assert 0 < len(processed[channel]) < len(data[channel])
    assert processed[channel].std() < data[channel].std()
    target = tmp_path / "result.h5"
    ok, message = processor.save_processed_data(processed, str(target))
    assert ok, message

    # Exact inventory catches new metadata at either level. Neither dialect
    # records a recipe, resolved parameters, software version or source hash.
    with h5py.File(target, "r") as h:
        attrs = {"source_file", "source_type", "processed_date", "sampling_rate"}
        if is_lda:
            attrs.update({"signal_order", "npa_schema"})
            assert h.attrs["npa_schema"] == "NPA/LDA-1"
            assert json.loads(h.attrs["signal_order"]) == list(processed)
        assert set(h.attrs) == attrs
        assert h.attrs["source_file"] == str(source)
        assert h.attrs["source_type"] == source.suffix
        assert h.attrs["processed_date"]
        assert h.attrs["sampling_rate"] == 2000
        assert set(h) == set(units)
        for name, unit in units.items():
            assert dict(h[name].attrs) == ({"unit_string": unit} if is_lda else {})
            np.testing.assert_array_equal(h[name][:], processed[name])


def test_bad_h5(tmp_path):
    path = tmp_path / "invalid.h5"
    path.write_bytes(b"invalid")
    ok, data, info = FileDataProcessor().load_file(str(path))
    assert not ok and data is None and info["Error"]


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="B7 finding: empty CSV accepted as an Error channel of 100 zeros")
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
