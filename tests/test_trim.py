"""Sample-level Trim contracts for replay and direct dispatch."""
from copy import deepcopy

import h5py
import numpy as np
import pytest

from core.data_processor import FileDataProcessor
from core.h5_save import save_verified_h5
from core.lda_recording import LdaRecording
from core.processing.trim import TrimProcessor
from core.processing_chain import replay_saved_steps, run_chain
from core.provenance import read_provenance


RATE = 1000
TIME = np.arange(6) / RATE
DELETE = dict(trim_mode="negative", negative_strategy="delete_shift")
INTERVALS = pytest.mark.parametrize("start,end", [(0, .003), (.002, .003), (.004, .005)],
                                     ids=["head", "middle", "tail"])


def signals(explicit=True):
    data = {"A": np.arange(10., 70., 10.), "B": np.array([5., -2., 1., 9., -7., 8.])}
    if explicit:
        data["Time"] = TIME.copy()
    return data


def chain(data, **params):
    return run_chain(data, [{"operation": "trim", "params": params}], RATE)[0]


def direct(data, **params):
    processor = FileDataProcessor()
    processor.replace_data(data)
    ok, result, message = processor.process_data("trim", dict(params, sampling_rate=RATE))
    if not ok:
        assert result is None
        raise ValueError(message)
    return result


@pytest.fixture(params=[chain, direct], ids=["chain", "direct"])
def trim(request):
    return request.param


@pytest.fixture(params=[True, False], ids=["explicit", "synthetic"])
def explicit(request):
    return request.param


def assert_clock(axis, count):
    assert len(axis) == count
    assert axis[0] == 0
    assert np.all(np.diff(axis) > 0)
    np.testing.assert_allclose(np.diff(axis), 1 / RATE, rtol=1e-12, atol=0)


@INTERVALS
def test_delete_keeps_signal_samples(trim, explicit, start, end):
    data = signals(explicit)
    if end == TIME[-1]:
        data["B"][0] = np.nan  # Missing samples must survive even a tail cut.
    keep = (TIME < start) | (TIME > end)
    expected = {key: data[key][keep] for key in ("A", "B")}
    result = trim(data, start_time=start, end_time=end, channel="A", **DELETE)
    for key, values in expected.items():
        np.testing.assert_array_equal(result[key], values)
    assert_clock(result["Time"], keep.sum())


@pytest.mark.parametrize("selection", [{}, {"channel": "A"}], ids=["all", "one"])
def test_smart_fill_preserves_clock_and_untouched_samples(trim, explicit, selection):
    t = np.arange(30) / RATE
    data = {"A": np.arange(30.), "B": -np.arange(30.)}
    data["B"][-1] = np.nan  # Outside both the fill and its reference window.
    if explicit:
        data["Time"] = t.copy()
    original = {k: v.copy() for k, v in data.items()}
    keep = (t < .002) | (t > .003)
    result = trim(data, start_time=.002, end_time=.003, trim_mode="negative",
                  negative_strategy="smart_fill", **selection)
    if explicit:
        assert result["Time"].tobytes() == t.tobytes()
    for key in ("A", "B"):
        assert result[key][keep].tobytes() == original[key][keep].tobytes()
        if selection and key != selection["channel"]:
            assert result[key].tobytes() == original[key].tobytes()
        else:
            assert np.isfinite(result[key][~keep]).all()
            assert np.all(result[key][~keep] != original[key][~keep])


def test_positive_keeps_closed_absolute_interval(trim, explicit):
    data = signals(explicit)
    data["A"][2] = np.nan
    keep = (TIME >= .001) & (TIME <= .003)
    result = trim(data, start_time=.001, end_time=.003, channel="A")
    np.testing.assert_array_equal(result["Time"], TIME[keep])
    for key in ("A", "B"):
        np.testing.assert_array_equal(result[key], data[key][keep])


def test_reject_entire_deletion(trim, explicit):
    with pytest.raises(ValueError, match="entire recording"):
        trim(signals(explicit), start_time=0, end_time=.005, **DELETE)


def test_delete_matches_lda(trim):
    data = signals()
    data["Time"] = np.array([.1, .101, .103, .104, .107, .108])
    params = dict(start_time=.103, end_time=.104, **DELETE)
    lda = trim(LdaRecording(data), **params)
    result = trim(data, **params)
    for key in data:
        np.testing.assert_array_equal(result[key], lda[key])


@INTERVALS
@pytest.mark.parametrize("matrix", [False, True], ids=["vector", "matrix"])
def test_array_delete_shift(matrix, start, end):
    data = signals()["A"]
    if matrix:
        data = np.column_stack((data, signals()["B"]))
    keep = (TIME < start) | (TIME > end)
    result = chain(data, start_time=start, end_time=end, **DELETE)
    np.testing.assert_array_equal(result["Data"], data[keep])
    assert_clock(result["Time"], keep.sum())


def test_array_smart_fill_selected_column_on_absolute_axis():
    data = np.column_stack((signals()["A"], signals()["B"]))
    axis = np.arange(10, 16) / RATE
    params = dict(start_time=.012, end_time=.013, trim_mode="negative", channel="Channel 2")
    result = TrimProcessor().process(data, params, axis)
    keep = (axis < .012) | (axis > .013)
    np.testing.assert_array_equal(result[:, 0], data[:, 0])
    np.testing.assert_array_equal(result[keep], data[keep])
    assert np.all(result[~keep, 1] != data[~keep, 1])


def test_array_positive_uses_absolute_axis():
    data = signals()["A"]
    axis = np.arange(10, 16) / RATE
    result = TrimProcessor().process(data, dict(start_time=.012, end_time=.013), axis)
    np.testing.assert_array_equal(result["Data"], data[2:4])
    np.testing.assert_array_equal(result["Time"], axis[2:4])


def test_time_channel_precedes_supplied_axis():
    data = signals()
    data["Time"] = np.arange(10, 16) / RATE
    result = TrimProcessor().process(data, dict(start_time=.012, end_time=.013), TIME)
    for key in data:
        np.testing.assert_array_equal(result[key], data[key][2:4])


def test_array_fallback_ignores_mismatched_axis():
    data = signals()["A"]
    params = dict(start_time=.002, end_time=.003, **DELETE)
    result = TrimProcessor().process(data, params, TIME[:2])
    np.testing.assert_array_equal(result, data[(TIME < .002) | (TIME > .003)])


def test_array_reject_entire_deletion_without_axis():
    with pytest.raises(ValueError, match="entire recording"):
        TrimProcessor().process(signals()["A"], dict(start_time=0, end_time=.005, **DELETE))


def test_grouped_time_is_never_filled(trim):
    data = signals(False)
    data["G/Time"] = TIME.copy()
    result = trim(data, start_time=.002, end_time=.003, trim_mode="negative")
    assert result["G/Time"].tobytes() == TIME.tobytes()


@pytest.mark.parametrize("params", [{}, DELETE, dict(trim_mode="negative", negative_strategy="smart_fill")],
                         ids=["positive", "delete", "fill"])
def test_reject_interval_between_samples(trim, explicit, params):
    data = signals(explicit)
    with pytest.raises(ValueError, match="No samples in the selected interval"):
        trim(data, start_time=.0022, end_time=.0028, **params)
    for key, values in signals(explicit).items():
        np.testing.assert_array_equal(data[key], values)


@pytest.mark.parametrize("key", ["Time", "time", "TIME"])
def test_trim_preserves_original_clock_key(trim, key):
    data = signals(False)
    data[key] = TIME.copy()
    interval = dict(start_time=.002, end_time=.003)
    cropped = trim(data, **interval)
    assert cropped.keys() == data.keys()
    np.testing.assert_array_equal(cropped[key], TIME[2:4])
    filled = trim(data, **interval, trim_mode="negative", negative_strategy="smart_fill")
    assert filled.keys() == data.keys()
    assert filled[key].tobytes() == TIME.tobytes()
    deleted = trim(data, **interval, **DELETE)
    assert deleted.keys() == data.keys()
    assert_clock(deleted[key], 4)


FILL = dict(trim_mode="negative", negative_strategy="smart_fill", fill_seed=0)
MODES = pytest.mark.parametrize("mode", [{}, DELETE, FILL], ids=["positive", "delete", "fill"])


def assert_bits(data, original):
    assert data.keys() == original.keys()
    for name, values in original.items():
        assert data[name].dtype == values.dtype
        assert data[name].shape == values.shape
        assert data[name].tobytes() == values.tobytes()


@pytest.mark.parametrize("suffix", ["tdms", "h5"])
@pytest.mark.parametrize("action", ["positive", "delete", "fill", "twice"])
def test_grouped_clock_uses_plot_coordinates(tmp_path, suffix, action):
    path = tmp_path / f"clock.{suffix}"
    # The group clock runs at a different scale even when it starts at zero.
    clock = 2 * TIME + (0 if action == "twice" else 100)
    signal = signals()["A"]
    if suffix == "tdms":
        from nptdms import ChannelObject, TdmsWriter

        with TdmsWriter(path) as writer:
            writer.write_segment([ChannelObject("G", name, values, properties={"wf_increment": .001})
                                  for name, values in (("Time", clock), ("A", signal))])
    else:
        with h5py.File(path, "w") as h:
            h.attrs["sampling_rate"] = RATE
            h["G/Time"], h["G/A"] = clock, signal

    processor = FileDataProcessor()
    ok, data, info = processor.load_file(path)
    assert ok, info
    assert processor.sampling_rate == RATE
    mode = {"delete": DELETE, "fill": FILL}.get(action, {})
    steps = [dict(operation="trim", params=dict(start_time=.002, end_time=.003, **mode))]
    if action == "twice":
        steps.insert(0, dict(operation="trim", params=dict(start_time=.001, end_time=.004)))
    result, _ = run_chain(data, steps, processor.sampling_rate)
    assert_bits(data, {"G/Time": clock, "G/A": signal})
    keep = (TIME < .002) | (TIME > .003)
    if action == "delete":
        np.testing.assert_array_equal(result["G/A"], signal[keep])
        np.testing.assert_allclose(result["G/Time"], clock[:4], rtol=0, atol=1e-12)
        assert_clock(result["Time"], 4)
    elif action == "fill":
        expected = signal.copy()
        expected[~keep] = np.random.RandomState(0).normal(35, 5, 2)
        assert_bits(result, {"G/Time": clock, "G/A": expected})
    else:
        assert_bits(result, {"Time": TIME[~keep], "G/Time": clock[~keep], "G/A": signal[~keep]})


@MODES
@pytest.mark.parametrize("bounds", [None, (128.000010, 128.000025), (128.000020, 128.000030)],
                         ids=["stored", "microseconds", "empty"])
def test_float32_long_record_clock(mode, bounds):
    # Window from a 100 kHz recording starting 128 s into acquisition.
    rate = 100_000
    axis = (np.arange(128 * rate, 128 * rate + 24) / rate).astype(np.float32)
    assert axis[4] == axis[5] and axis[7] == axis[8]
    # Comparing float32 arrays directly can round both six-decimal UI bounds.
    stored = axis.astype(np.float64)
    start, end = bounds or (stored[4], stored[7])
    inside = (stored >= start) & (stored <= end)
    values = np.arange(len(axis), dtype=float)
    source = {"Time": axis.copy(), "A": values.copy()}
    steps = [dict(operation="trim", params=dict(start_time=start, end_time=end, **mode))]
    if bounds == (128.000020, 128.000030):
        assert not inside.any()
        with pytest.raises(ValueError, match="No samples in the selected interval"):
            run_chain(source, steps, rate)
        assert_bits(source, {"Time": axis, "A": values})
        return
    if bounds:
        np.testing.assert_array_equal(np.flatnonzero(inside), [1, 2])
    result, _ = run_chain(source, steps, rate)
    assert_bits(source, {"Time": axis, "A": values})
    if mode == DELETE:
        expected = stored[~inside]
        expected[expected > end] -= stored[stored > end][0] - stored[inside][0]
        assert_bits(result, {"Time": expected.astype(axis.dtype), "A": values[~inside]})
    elif mode == FILL:
        before, after = values[stored < start][-10:], values[stored > end][:10]
        expected = values.copy()
        expected[inside] = np.random.RandomState(0).normal(
            (before.mean() + after.mean()) / 2, (before.std() + after.std()) / 2, inside.sum())
        assert_bits(result, {"Time": axis, "A": expected})
    else:
        assert_bits(result, {"Time": axis[inside], "A": values[inside]})


@MODES
def test_reject_zero_span_clock(trim, mode):
    data = signals()
    data["Time"].fill(0)
    original = deepcopy(data)
    with pytest.raises(ValueError, match="positive time span"):
        trim(data, start_time=0, end_time=.001, **mode)
    assert_bits(data, original)


def test_single_sample_clock(trim):
    data = {"Time": np.array([0.]), "A": np.array([12.])}
    interval = dict(start_time=0, end_time=.001)
    assert_bits(trim(data, **interval), data)
    with pytest.raises(ValueError, match="entire recording"):
        trim(data, **interval, **DELETE)
    original = deepcopy(data)
    with pytest.raises(ValueError, match="Smart Fill.*entire recording"):
        trim(data, **interval, **FILL)
    assert_bits(data, original)


@pytest.mark.parametrize("selection", [{}, {"channel": "B"}], ids=["all", "one"])
def test_reject_fill_entire_recording(trim, explicit, selection):
    data = signals(explicit)
    data["A"] += 1000
    data["B"] += 1000
    original = deepcopy(data)
    with pytest.raises(ValueError, match="Smart Fill.*entire recording.*reference samples"):
        trim(data, start_time=0, end_time=.005, **selection, **FILL)
    assert_bits(data, original)


@pytest.mark.parametrize("start,end", [(0, .004), (.002, .005)], ids=["right", "left"])
def test_smart_fill_one_sided_reference(trim, start, end):
    data = signals()
    original = deepcopy(data)
    expected = deepcopy(data)
    inside = (TIME >= start) & (TIME <= end)
    reference = original["A"][~inside]
    expected["A"][inside] = np.random.RandomState(0).normal(
        reference.mean(), reference.std() or .01, inside.sum())
    result = trim(data, start_time=start, end_time=end, channel="A", **FILL)
    assert_bits(result, expected)
    assert_bits(data, original)


def test_legacy_h5_repeated_join(tmp_path, trim):
    path = tmp_path / "legacy.h5"
    axis = np.array([0, 1, 1, 2], dtype=float) / RATE
    values = np.array([10., 20., 50., 60.])
    with h5py.File(path, "w") as h:
        h.attrs["sampling_rate"] = RATE
        h["Time"], h["A"] = axis, values
    ok, data, info = FileDataProcessor().load_file(path)
    assert ok, info
    result = trim(data, start_time=.001, end_time=.0015)
    assert_bits(result, {"Time": axis[1:3], "A": values[1:3]})
    with pytest.raises(ValueError, match="No samples in the selected interval"):
        trim(data, start_time=.0012, end_time=.0018, **DELETE)
    assert_bits(data, {"Time": axis, "A": values})


@pytest.mark.parametrize("value", [.0005, np.nan, np.inf], ids=["reversed", "nan", "inf"])
def test_reject_invalid_clock(trim, value):
    data = signals()
    data["Time"][2] = value
    original = deepcopy(data)
    with pytest.raises(ValueError, match="finite and non-decreasing"):
        trim(data, start_time=.002, end_time=.003, **DELETE)
    assert_bits(data, original)


def test_reject_invalid_external_clock():
    axis = np.array([0, 2, 1, 3, 4, 5], dtype=np.uint32)
    data = signals(False)
    with pytest.raises(ValueError, match="finite and non-decreasing"):
        TrimProcessor().process(data, dict(start_time=1, end_time=3), axis)
    assert_bits(data, signals(False))
    np.testing.assert_array_equal(axis, [0, 2, 1, 3, 4, 5])


@MODES
def test_reject_mismatched_channels(trim, explicit, mode):
    data = signals(explicit)
    data["B"] = data["B"][:-1]
    original = deepcopy(data)
    with pytest.raises(ValueError, match="Channel 'B'.*same length"):
        trim(data, start_time=.002, end_time=.003, channel="A", **mode)
    assert_bits(data, original)


def test_grouped_clock_length_error(trim):
    data = signals()
    data["G/Time"] = TIME[:-1].copy()
    with pytest.raises(ValueError, match="Channel 'G/Time'.*same length"):
        trim(data, start_time=.002, end_time=.003, **FILL)


def test_lda_independent_stage_clock(trim):
    data = LdaRecording(signals(), [.001, .004], {"Z": np.array([9., 8.])})
    filled = trim(data, start_time=.002, end_time=.003, **FILL)
    np.testing.assert_array_equal(filled.elapsed, [.001, .004])
    np.testing.assert_array_equal(filled.positions["Z"], [9., 8.])
    np.testing.assert_array_equal(filled["Time"], TIME)
    assert np.isfinite(filled["A"]).all()
    cropped = trim(data, start_time=.001, end_time=.003)
    np.testing.assert_array_equal(cropped.elapsed, [.001])
    np.testing.assert_array_equal(cropped.positions["Z"], [9.])
    deleted = trim(data, start_time=.002, end_time=.003, **DELETE)
    np.testing.assert_allclose(deleted.elapsed, [.001, .002])
    np.testing.assert_array_equal(deleted.positions["Z"], [9., 8.])
    for mode in ({}, DELETE, FILL):
        with pytest.raises(ValueError, match="No electrical samples in the selected interval"):
            trim(data, start_time=.0022, end_time=.0028, **mode)


@pytest.mark.parametrize("value", [np.nan, np.inf, 1e300], ids=["nan", "inf", "overflow"])
def test_reject_invalid_fill_statistics(trim, value):
    data = signals()
    data["A"][0] = value
    original = deepcopy(data)
    cause = "overflow" if np.isfinite(value) else "NaN or Inf"
    with pytest.raises(ValueError, match=f"Smart Fill.*channel 'A'.*finite.*{cause}"):
        trim(data, start_time=.002, end_time=.003, **FILL)
    assert_bits(data, original)
    result = trim(data, start_time=.002, end_time=.003, channel="B", **FILL)
    np.testing.assert_array_equal(result["A"], original["A"])
    assert np.isfinite(result["B"]).all()


@pytest.mark.parametrize("dtype", [np.int8, np.int16, np.int32, np.int64, np.uint8, np.uint16, np.uint32, np.uint64])
def test_integer_fill_preserves_fraction_and_range(trim, dtype):
    data = signals()
    offset = 150 if dtype == np.int8 else 0
    data["A"] = (np.array([200, 250, 255, 255, 250, 240]) - offset).astype(dtype)
    original = deepcopy(data)
    result = trim(data, start_time=.002, end_time=.003, channel="A", **FILL)
    expected = original["A"].astype(np.float64)
    expected[2:4] = np.random.RandomState(0).normal(235. - offset, 15., 2)
    assert expected[2] > 255 - offset
    assert_bits(data, original)
    assert_bits(result, {**original, "A": expected})


@pytest.mark.parametrize("matrix", [False, True], ids=["vector", "matrix"])
def test_integer_array_fill(matrix):
    source = np.arange(6, dtype=np.int16)
    if matrix:
        source = np.column_stack((source, -source))
    original = source.copy()
    selection = {"channel": "Channel 1"} if matrix else {}
    result = chain(source, start_time=.002, end_time=.003, **selection, **FILL)
    expected = original.astype(np.float64)
    channel = expected[:, 0] if matrix else expected
    channel[2:4] = np.random.RandomState(0).normal(2.5, .5, 2)
    np.testing.assert_array_equal(source, original)
    assert result.dtype == np.float64
    np.testing.assert_array_equal(result, expected)


@pytest.mark.parametrize("start,end", [(.101, .103), (.1012, .1038)], ids=["offset", "fractional"])
def test_delete_on_absolute_clock(trim, start, end):
    data = signals()
    axis = np.arange(100, 106) / RATE
    data["Time"] = axis.copy()
    keep = (axis < start) | (axis > end)
    result = trim(data, start_time=start, end_time=end, **DELETE)
    for key in ("A", "B"):
        np.testing.assert_array_equal(result[key], data[key][keep])
    np.testing.assert_allclose(result["Time"], axis[:keep.sum()], rtol=0, atol=1e-15)


@pytest.mark.parametrize("selection", [{}, {"channel": "A"}], ids=["all", "one"])
def test_seeded_fill_h5_replay(tmp_path, selection):
    x = np.arange(6, dtype=np.int16)
    source = {"Z": x + 20, "time": TIME.copy(), "A": x + 10, "C": x + 30}
    original = deepcopy(source)
    params = dict(start_time=.002, end_time=.003, **FILL, **selection)
    steps = [dict(operation="trim", params=params)]
    result, _ = run_chain(source, steps, RATE)
    target = tmp_path / "filled.h5"
    save_verified_h5(result, target, "source.h5", ".h5", RATE, user_units=None, local_units=None,
                     steps=steps, parent=None, fingerprint_result=("", ""))
    expected = deepcopy(original)
    rng = np.random.RandomState(0)
    for key, mean in [("Z", 22.5), ("A", 12.5), ("C", 32.5)]:
        if not selection or selection["channel"] == key:
            expected[key] = original[key].astype(np.float64)
            expected[key][2:4] = rng.normal(mean, .5, 2)
    with h5py.File(target) as saved:
        recipe = read_provenance(saved.attrs)["processing"]["steps"]
        assert recipe[0]["params"]["fill_seed"] == 0
        replay = replay_saved_steps(source, recipe, saved.attrs["sampling_rate"], saved_h5=saved)
        assert_bits({key: saved[key][:] for key in saved}, expected)
    assert_bits(source, original)
    assert_bits(result, expected)
    assert_bits(replay, expected)


@pytest.mark.parametrize("dtype", [np.int64, np.uint64])
@pytest.mark.parametrize("value", [2**53 + 1, None], ids=["rounded", "max"])
def test_reject_inexact_integer_fill(trim, dtype, value):
    samples = np.arange(6, dtype=dtype)
    samples[-1] = np.iinfo(dtype).max if value is None else value
    data = {"A": samples}
    original = deepcopy(data)
    with pytest.raises(ValueError, match="channel 'A'.*exactly as float64"):
        trim(data, start_time=.002, end_time=.003, **FILL)
    assert_bits(data, original)


@pytest.mark.parametrize("dtype", [np.int64, np.uint64])
def test_integer_precision_only_required_for_kept_samples(dtype):
    samples = np.arange(6, dtype=dtype)
    samples[0], samples[2] = 2**53, 2**53 + 1
    result = chain({"A": samples}, start_time=.002, end_time=.003, **FILL)
    assert result["A"].dtype == np.float64
    assert int(result["A"][0]) == 2**53
    assert np.isfinite(result["A"]).all()


def test_matrix_rejects_inexact_unselected_column():
    samples = np.arange(12, dtype=np.int64).reshape(6, 2)
    samples[2, 1] = 2**53 + 1
    original = samples.copy()
    with pytest.raises(ValueError, match="channel 'Channel 2'.*exactly as float64"):
        chain(samples, start_time=.002, end_time=.003, channel="Channel 1", **FILL)
    np.testing.assert_array_equal(samples, original)


def test_fill_error_names_failing_channel(trim):
    data = signals()
    data["B"][5] = np.nan
    original = deepcopy(data)
    with pytest.raises(ValueError, match="Smart Fill.*channel 'B'.*finite"):
        trim(data, start_time=.002, end_time=.003, **FILL)
    assert_bits(data, original)
