"""Sample-level Trim contracts for replay and direct dispatch."""
import numpy as np
import pytest

from core.data_processor import FileDataProcessor
from core.lda_recording import LdaRecording
from core.processing.trim import TrimProcessor
from core.processing_chain import run_chain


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
    with pytest.raises(ValueError, match="No electrical samples in the selected interval"):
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
