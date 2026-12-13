"""Clock datasets are metadata for full-channel DSP."""
import h5py
import numpy as np
import pytest

from core.data_processor import FileDataProcessor
from core.lda_recording import LdaRecording
from core.processing_chain import replay_saved_h5, run_chain
from core.processing_ops import ProcessingOp


@pytest.mark.parametrize("clocks", [("Time",), ("time",), ("TIME",), ("G/Time",), ("G/Time", "time")])
@pytest.mark.parametrize("method, degree", [("linear", 1), ("poly2", 2), ("poly3", 3)])
@pytest.mark.parametrize("single", [False, True])
@pytest.mark.parametrize("chain", [False, True])
def test_baseline_clocks(tmp_path, clocks, method, degree, single, chain):
    path = tmp_path / "source.h5"
    t = np.arange(10) / 10
    recorded = {k: (4 + t ** 2 if "/" in k else 2 + t + .1 * t ** 2) for k in clocks}
    axis = recorded[clocks[-1]] if "/" not in clocks[-1] else t
    y = (2 + t) ** 2
    with h5py.File(path, "w") as h:
        h.attrs["sampling_rate"] = 10
        h["I"] = y
        for k, values in recorded.items():
            h[k] = values
    reader = FileDataProcessor()
    ok, data, info = reader.load_file(str(path))
    assert ok, info
    params = dict(correction_method=method, preserve_mean=True, first_n_seconds=4)
    if single:
        params["channel"] = "I"
    if chain:
        result, _ = run_chain(data, [dict(operation=ProcessingOp.BASELINE, params=params)], 10)
    else:
        ok, result, message = reader.process_data(ProcessingOp.BASELINE, params)
        assert ok, message
    assert result.keys() == data.keys()
    for k, values in recorded.items():
        assert result[k].tobytes() == values.tobytes()
    if method == "linear":
        relative = axis - axis[0]
        slope, intercept = np.polyfit(relative, y, 1)
        assert result["I"].tobytes() == (y - (slope * relative + intercept) + intercept).tobytes()
    design = np.vander(axis - axis[0], degree + 1, increasing=True)
    coefficients = np.linalg.lstsq(design, y, rcond=None)[0]
    np.testing.assert_allclose(result["I"], y - design @ coefficients + coefficients[0], atol=1e-12)


FILTERS = [(op, dict(cutoff_hz=100, use_sos=sos))
           for op in (ProcessingOp.LOW_PASS, ProcessingOp.HIGH_PASS) for sos in (True, False)]
FILTERS += [(op, dict(cutoff_hz=100)) for op in (ProcessingOp.HARMONIC_FIT, ProcessingOp.COMBO,
                                               ProcessingOp.AC_NOTCH, ProcessingOp.NOTCH)]


@pytest.mark.parametrize("op, params", FILTERS)
@pytest.mark.parametrize("chain", [False, True])
def test_filter_clocks(tmp_path, op, params, chain):
    t = np.arange(4000) / 2000
    y = np.sin(2 * np.pi * 60 * t) + np.cos(2 * np.pi * 400 * t)
    step = dict(operation=op, params=params)
    control, _ = run_chain({"Time": t + 2, "I": y}, [step], 2000)
    assert not np.allclose(control["I"], y)
    for clocks in (("Time",), ("time",), ("TIME",), ("G/Time",), ("time", "G/Time")):
        path = tmp_path / "input.h5"
        with h5py.File(path, "w") as h:
            h.attrs["sampling_rate"] = 2000
            h["I"] = y
            for key in clocks:
                h[key] = t + 2
        reader = FileDataProcessor()
        ok, data, info = reader.load_file(path)
        assert ok, info
        for finite in (True, False):
            if not finite:
                for key in clocks:
                    data[key][55:57] = [np.nan, np.inf]
            expected = {key: data[key].tobytes() for key in clocks}
            for options in (dict(params, channel="I"), params.copy()):
                if chain:
                    result, _ = run_chain(data, [dict(operation=op, params=options)], 2000)
                else:
                    ok, result, message = reader.process_data(op, options)
                    assert ok, message
                assert result.keys() == data.keys()
                assert result["I"].tobytes() == control["I"].tobytes()
                for key in clocks:
                    assert result[key].tobytes() == expected[key]


@pytest.mark.parametrize("op, method", [(ProcessingOp.BASELINE, m) for m in ("linear", "poly2", "poly3")]
                         + [(ProcessingOp.TRIM, None)])
@pytest.mark.parametrize("invalid", [np.nan, np.inf, -1.])
@pytest.mark.parametrize("chain", [False, True])
def test_invalid_reference(op, method, invalid, chain):
    t = np.arange(20.) / 10
    data = {"TIME": t.copy(), "I": t ** 2}
    data["TIME"][5] = invalid
    before = {k: v.tobytes() for k, v in data.items()}
    for params in ({"channel": "I"}, {}):
        if method:
            params["correction_method"] = method
        if chain:
            with pytest.raises(ValueError, match="TIME"):
                run_chain(data, [dict(operation=op, params=params)], 10)
        else:
            reader = FileDataProcessor()
            reader.replace_data(data)
            ok, result, message = reader.process_data(op, params)
            assert not ok and result is None and "TIME" in message
        assert before == {k: v.tobytes() for k, v in data.items()}


def test_legacy_filtered_clock_fails_replay(tmp_path):
    source, saved = tmp_path / "source.h5", tmp_path / "saved.h5"
    t = 2 + np.arange(4000) / 2000
    with h5py.File(source, "w") as h:
        h.attrs["sampling_rate"] = 2000
        h["time"] = t
        h["I"] = t ** 2
    reader = FileDataProcessor()
    ok, data, _ = reader.load_file(source, compute_fingerprint=True)
    assert ok
    steps = [dict(operation=ProcessingOp.LOW_PASS, params=dict(cutoff_hz=100))]
    # Reproduce the old All Channels output by treating the clock as a signal.
    legacy, _ = run_chain({"clock": t, "I": data["I"]}, steps, 2000)
    legacy["time"] = legacy.pop("clock")
    assert legacy["time"].tobytes() != t.tobytes()
    assert reader.save_processed_data(legacy, saved, steps=steps)[0]
    with pytest.raises(ValueError, match="Replay mismatch"):
        replay_saved_h5(source, saved)


def test_grouped_clock_missing_reading():
    clock = np.array([0., np.nan, 2., 3.])
    data = {"G/Time": clock, "I": np.arange(4.)}
    result, _ = run_chain(data, [dict(operation=ProcessingOp.BASELINE, params={"channel": "I"})], 1)
    assert result["G/Time"].tobytes() == clock.tobytes()


@pytest.mark.parametrize("role", ["current_channel", "voltage_channel"])
def test_clock_is_not_conductance_input(role):
    params = dict(current_channel="I", voltage_source="channel", voltage_channel="V", keep_current=False)
    params[role] = "G/Time"
    data = {name: np.arange(1., 6.) for name in ("I", "V", "G/Time")}
    with pytest.raises(ValueError, match="G/Time"):
        run_chain(data, [dict(operation=ProcessingOp.CONDUCTANCE, params=params)], 10)


def test_lda_trim_rejects_invalid_reference():
    data = LdaRecording({"Time": np.array([0., 1., np.inf, 3.]), "I": np.arange(4.)})
    with pytest.raises(ValueError, match="Time"):
        run_chain(data, [dict(operation=ProcessingOp.TRIM, params=dict(start_time=0, end_time=1))], 1)
