"""分箱、统计、区间选取与合并、轨迹图片（总设计文档 6.2、9.4）。"""
import numpy as np
import pytest

from core.analysis import intervals, trace_tools


def test_round_sig():
    assert trace_tools.round_sig([123456789.0, 0.000123456789, -1.23456789, 0.0]) == [123457000.0, 0.000123457, -1.23457, 0.0]
    assert trace_tools.round_sig([1.0, np.nan, np.inf]) == [1.0, None, None]


def test_short_trace_is_returned_raw():
    assert trace_tools.bin_trace(np.array([1.0, 2.5, np.nan]), max_points=3) == {"mode": "raw", "values": [1.0, 2.5, None]}


def test_binned_trace_keeps_extremes():
    rng = np.random.default_rng(0)
    y = rng.normal(0, 1, 100_003)
    y[77_777] = 50.0                      # 只有一个采样点的尖峰不能丢
    y[5] = -40.0
    out = trace_tools.bin_trace(y, max_points=2000)
    assert out["mode"] == "binned" and out["bin_size"] == 101 and out["n_bins"] == 991
    assert len(out["min"]) == len(out["max"]) == len(out["mean"]) == 991 <= 1000
    assert max(out["max"]) == 50.0 and min(out["min"]) == -40.0
    k = 77_777 // 101
    assert out["max"][k] == 50.0
    np.testing.assert_allclose(out["mean"][3], y[303:404].mean(), rtol=1e-5)
    np.testing.assert_allclose(out["mean"][-1], y[990 * 101:].mean(), rtol=1e-5)       # 最后一箱不满


def test_binned_trace_with_nan_block():
    y = np.arange(40, dtype=float)
    y[:10] = np.nan
    out = trace_tools.bin_trace(y, max_points=8)
    assert out["bin_size"] == 10 and out["min"] == [None, 10.0, 20.0, 30.0] and out["mean"][1] == 14.5


def test_stats():
    rng = np.random.default_rng(1)
    y = np.concatenate([rng.normal(20, 1.1, 200_000), [np.nan, np.nan]])
    out = trace_tools.stats(y, bins=50)
    assert out["n"] == 200_002 and out["n_nan"] == 2
    assert out["mean"] == pytest.approx(20, abs=0.02) and out["std"] == pytest.approx(1.1, abs=0.02)
    assert out["mad_sigma"] == pytest.approx(1.1, abs=0.02)
    assert out["percentiles"]["p1"] < out["percentiles"]["p25"] < out["median"] < out["percentiles"]["p99"]
    assert len(out["histogram"]["edges"]) == 51 and sum(out["histogram"]["counts"]) == 200_000
    ranged = trace_tools.stats(y, bins=10, value_range=[19, 21])
    assert ranged["histogram"]["edges"][0] == 19.0 and ranged["histogram"]["edges"][-1] == 21.0
    assert sum(ranged["histogram"]["counts"]) < 200_000
    empty = trace_tools.stats(np.array([np.nan]))
    assert empty["n"] == 1 and empty["mean"] is None and empty["histogram"] == {"edges": [], "counts": []}


def brute_visible(starts, ends, lo, hi):
    return np.flatnonzero((starts < hi) & (ends > lo))


def test_visible_matches_brute_force():
    rng = np.random.default_rng(2)
    for _ in range(300):
        n = int(rng.integers(0, 60))
        starts = np.sort(rng.integers(0, 1000, n))
        ends = starts + rng.integers(1, 200, n)             # 允许重叠、允许长事件盖住后面的短事件
        lo = int(rng.integers(-50, 1100))
        hi = lo + int(rng.integers(0, 300))
        np.testing.assert_array_equal(intervals.visible(starts, ends, lo, hi), brute_visible(starts, ends, lo, hi))


def test_visible_is_half_open():
    starts, ends = np.array([10, 20]), np.array([20, 30])
    assert intervals.visible(starts, ends, 20, 21).tolist() == [1]
    assert intervals.visible(starts, ends, 0, 10).tolist() == []
    assert intervals.visible(starts, ends, 19, 20).tolist() == [0]


def test_merge_to_columns_covers_every_event_and_nothing_else():
    rng = np.random.default_rng(4)
    for _ in range(100):
        n = int(rng.integers(1, 400))
        starts = np.sort(rng.integers(0, 100_000, n))
        ends = starts + rng.integers(1, 300, n)
        lo, hi, columns = 10_000, 90_000, int(rng.integers(1, 500))
        a, b = intervals.merge_to_columns(starts, ends, lo, hi, columns)
        assert len(a) <= (columns + 1) // 2 and np.all(a < b) and np.all(a[1:] > b[:-1])
        width = (hi - lo) / columns
        occupied = np.zeros(columns, bool)
        for s, e in zip(starts, ends):
            if s < hi and e > lo:
                first = (max(int(s), lo) - lo) * columns // (hi - lo)
                last = (min(int(e) - 1, hi - 1) - lo) * columns // (hi - lo)
                occupied[first:last + 1] = True
        drawn = np.zeros(columns, bool)
        for x0, x1 in zip(a, b):
            drawn[int(round((x0 - lo) / width)):int(round((x1 - lo) / width))] = True
        np.testing.assert_array_equal(drawn, occupied)


def test_merge_to_columns_empty():
    a, b = intervals.merge_to_columns(np.array([5]), np.array([9]), 100, 200, 50)
    assert len(a) == 0 and len(b) == 0


def test_render_trace_png():
    rng = np.random.default_rng(5)
    current = rng.normal(20, 1, 120_000)
    starts = np.sort(rng.integers(1_000, 119_000, 5_000))
    png, meta = trace_tools.render_trace_png(
        [{"key": "Raw/Membrane Current", "unit": "pA", "values": current},
         {"key": "Raw/Membrane Voltage", "unit": "mV", "values": np.full(120_000, 160.0)}],
        start_sample=500_000, sample_rate_hz=50_000.0,
        interval_layers=[{"layer_id": "L_a", "name": "events", "channel": "Raw/Membrane Current",
                          "starts": 500_000 + starts, "ends": 500_000 + starts + 20},
                         {"layer_id": "L_b", "name": "few", "channel": None,
                          "starts": np.array([510_000]), "ends": np.array([520_000])},
                         {"layer_id": "L_c", "name": "outside", "channel": None,
                          "starts": np.array([10]), "ends": np.array([20])}],
        array_layers=[{"layer_id": "L_base", "name": "baseline", "channel": "Raw/Membrane Current",
                       "segments": [(500_000, 50, np.full(2_400, 20.0, dtype=np.float32))]}],
        width_px=800, height_px=500)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert int.from_bytes(png[16:20], "big") == 800 and int.from_bytes(png[20:24], "big") == 500
    assert meta["width_px"] == 800 and meta["height_px"] == 500
    assert set(meta["y_ranges"]) == {"Raw/Membrane Current", "Raw/Membrane Voltage"}
    drawn = {item["layer_id"]: item for item in meta["layers_drawn"]}
    assert drawn["L_a"]["n_events"] == 5_000 and drawn["L_b"]["n_events"] == 1 and drawn["L_c"]["n_events"] == 0
    assert drawn["L_base"]["n_points"] == 2_400


def _lane_columns(png, color):
    """Pixel columns that contain the lane colour, from a PNG rendered by render_trace_png."""
    import io

    from matplotlib.image import imread

    image = imread(io.BytesIO(png))[..., :3]
    image = image[:image.shape[0] // 5]                          # 横带在坐标区顶部
    target = np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)]) / 255.0
    close = np.abs(image - target).sum(axis=2) < 0.3
    return np.flatnonzero(close.any(axis=0))


def test_render_draws_every_sparse_short_event():
    """Events far narrower than one pixel must still show up in the lane (fewer than MAX_EXACT of them)."""
    n, rate, width = 1_500_000, 50_000.0, 1200
    values = np.zeros(n)
    starts = np.arange(50_000, n, 100_000)                      # 15 events, 50 samples each = 0.04 px
    ends = starts + 50
    png, meta = trace_tools.render_trace_png(
        [{"key": "Raw/Current", "unit": "pA", "values": values}], 0, rate,
        interval_layers=[{"layer_id": "L_1", "name": "events", "channel": "Raw/Current",
                          "starts": starts, "ends": ends}], width_px=width)
    assert meta["layers_drawn"][0]["n_events"] == len(starts)
    columns = _lane_columns(png, trace_tools.LANE_COLORS[0])
    groups = np.split(columns, np.flatnonzero(np.diff(columns) > 3) + 1) if len(columns) else []
    assert len(groups) == len(starts)
