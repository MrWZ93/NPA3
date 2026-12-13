import numpy as np
import pytest

from core.processing.baseline import BaselineCorrectionProcessor
from core.processing_chain import run_chain
from core.processing_ops import ProcessingOp


@pytest.mark.parametrize("degree", [2, 3])
def test_polynomial_preserve_origin(degree):
    t = np.arange(9.)
    data = 7 + t ** degree
    params = dict(channel="A", correction_method=f"poly{degree}", preserve_mean=True,
                  baseline_method="range", fit_start_time=2, fit_end_time=7)
    steps = [dict(operation=ProcessingOp.BASELINE, params=params)]
    result, _ = run_chain({"Time": t + 24, "A": data}, steps, 1)
    np.testing.assert_allclose(result["A"], 7)
    array, _ = run_chain(data, steps=[dict(operation=ProcessingOp.BASELINE,
                                          params={k: v for k, v in params.items() if k != "channel"})],
                         sampling_rate=1)
    np.testing.assert_allclose(array, data.mean())


@pytest.mark.parametrize("clock", ["Time", "time"])
def test_linear_reference_bytes(clock):
    t = np.array([0., .25, 1., 3., 4., 6.])
    y = np.array([1., 3., 8., 6., 3., 2.])
    slope, intercept = np.polyfit(t[:-1], y[:-1], 1)
    expected = y - (slope * t + intercept) + intercept
    source = {clock: t + 12, "A": y}
    params = dict(channel="A", correction_method="linear", preserve_mean=True)
    replay, _ = run_chain(source, [dict(operation=ProcessingOp.BASELINE, params=params)], 1)
    assert replay["A"].tobytes() == expected.tobytes()
    direct = BaselineCorrectionProcessor().process(source, params)
    assert direct["A"].tobytes() == expected.tobytes()
