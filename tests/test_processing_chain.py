"""Processing must match direct FileDataProcessor calls, including the time axis."""
from copy import deepcopy

import numpy as np
import pytest

from core.data_processor import FileDataProcessor
from core.processing_chain import run_chain


RATE = 50000


def signals():
    t = np.arange(10000) / RATE
    return {"Time": t, "Current": np.sin(120 * np.pi * t) + t, "Voltage": 10 + t}


def direct(data, operation, params):
    processor = FileDataProcessor()
    processor.current_data = data
    processor.sampling_rate = RATE
    processor._update_processors_sampling_rate()
    ok, result, message = processor.process_data(operation, dict(params, sampling_rate=RATE), data["Time"])
    assert ok, message
    return result


def assert_bits(actual, expected):
    assert list(actual) == list(expected)
    for key, values in expected.items():
        assert actual[key].dtype == values.dtype
        assert actual[key].shape == values.shape
        assert actual[key].tobytes() == values.tobytes(), key


@pytest.mark.parametrize("operation, params", [
    ("裁切", dict(start_time=.03, end_time=.13)),
    ("低通滤波", dict(cutoff_hz=1500, channel="Current")),
    ("高通滤波", dict(cutoff_hz=50)),
    ("AC_Notch_Filter", dict(power_frequency=60, quality_factor=30)),
    ("Combo_Filter", dict(power_frequency=60, harmonics_count=3, cutoff_hz=10000)),
    ("基线校正", dict(first_n_seconds=.1, channel="Current")),
    ("Conductance", dict(current_channel="Current", voltage_source="channel", voltage_channel="Voltage")),
], ids=["trim", "low", "high", "notch", "combo", "baseline", "conductance"])
def test_one_step_matches_legacy_bits(operation, params):
    source = signals()
    expected = direct(deepcopy(source), operation, params)
    steps = [{"operation": operation, "params": params.copy()}]
    result, _ = run_chain(source, steps, RATE)
    assert_bits(result, expected)
    assert_bits(source, signals())
    assert steps[0]["params"] == params


def test_noop_combo_postprocessing_never_rewrites_source():
    source = signals()
    source["Current"][20] = np.nan
    before = deepcopy(source)
    result, _ = run_chain(source, [dict(operation="Combo_Filter",
                                    params=dict(apply_lowpass=False, apply_hum_removal=False))], RATE)
    assert result["Current"][20] == 0
    assert_bits(source, before)


def test_replay_uses_cropped_clock_and_generated_channels_in_order():
    steps = [
        dict(operation="裁切", params=dict(start_time=.03, end_time=.13)),
        dict(operation="裁切", params=dict(start_time=.06, end_time=.12)),
        dict(operation="Conductance", params=dict(current_channel="Current", voltage_value=100)),
        dict(operation="高通滤波", params=dict(channel="Conductance (nS)", cutoff_hz=80)),
    ]
    expected = signals()
    for step in steps:
        expected = direct(expected, **step)
    source = signals()
    del source["Time"]
    result, _ = run_chain(source, steps, RATE)
    assert_bits(result, expected)
    assert "Time" not in source


def test_missing_channel_fails_instead_of_silent_noop():
    with pytest.raises(ValueError, match="Step 2.*Absent"):
        run_chain(signals(), [dict(operation="低通滤波", params=dict(cutoff_hz=100)),
                           dict(operation="AC_Notch_Filter", params=dict(channel="Absent"))], RATE)
