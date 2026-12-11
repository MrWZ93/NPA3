"""Trace summaries for the local interface (design doc 6.2): binning, statistics, PNG rendering."""
import io
import math

import numpy as np

from . import intervals
from .lda_file import TimeBase

LANE_COLORS = ("#d0457f", "#00876f", "#6a4ce2", "#a8861c", "#d0794a", "#1c7d57", "#a9423f", "#5f5e5a")
TRACE_COLORS = {"current": "#2370cd", "voltage": "#e0601f"}
MAX_EXACT_INTERVALS = 2000


def round_sig(values, digits=6):
    """Round to `digits` significant figures -> list of floats (NaN / inf become None)."""
    values = np.asarray(values, dtype=float)
    out = np.zeros_like(values)
    finite = np.isfinite(values) & (values != 0)
    if finite.any():
        magnitude = np.floor(np.log10(np.abs(values[finite])))
        factor = 10.0 ** (digits - 1 - magnitude)
        out[finite] = np.round(values[finite] * factor) / factor
    result = out.tolist()
    if not np.isfinite(values).all():
        bad = ~np.isfinite(values)
        result = [None if b else v for v, b in zip(result, bad.tolist())]
    return result


def _nan_reduce(function, block):
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=RuntimeWarning)
            return function(block, axis=1)


def bin_trace(y, max_points=2000):
    """Raw values if len(y) <= max_points, else per-bin min / max / mean.

    bin_size = ceil(n / (max_points // 2)); the last bin may be shorter.
    """
    y = np.asarray(y, dtype=float)
    n = len(y)
    max_points = int(max_points)
    if n <= max_points:
        return {"mode": "raw", "values": round_sig(y)}
    bin_size = int(math.ceil(n / max(max_points // 2, 1)))
    full = n // bin_size
    parts = []
    if full:
        parts.append(y[:full * bin_size].reshape(full, bin_size))
    stats = {"min": [], "max": [], "mean": []}
    for block in parts:
        stats["min"].append(_nan_reduce(np.nanmin, block))
        stats["max"].append(_nan_reduce(np.nanmax, block))
        stats["mean"].append(_nan_reduce(np.nanmean, block))
    if full * bin_size < n:
        tail = y[full * bin_size:][None, :]
        stats["min"].append(_nan_reduce(np.nanmin, tail))
        stats["max"].append(_nan_reduce(np.nanmax, tail))
        stats["mean"].append(_nan_reduce(np.nanmean, tail))
    out = {key: round_sig(np.concatenate(value)) for key, value in stats.items()}
    out.update(mode="binned", bin_size=bin_size, n_bins=len(out["min"]))
    return out


def stats(y, bins=100, value_range=None):
    """Summary statistics and histogram of finite samples (design doc 6.2 get_stats)."""
    y = np.asarray(y, dtype=float)
    finite = y[np.isfinite(y)]
    out = {"n": int(len(y)), "n_nan": int(len(y) - len(finite))}
    if finite.size == 0:
        out.update(mean=None, std=None, min=None, max=None, median=None, mad_sigma=None,
                   percentiles={}, histogram={"edges": [], "counts": []})
        return out
    median = float(np.median(finite))
    quantiles = np.percentile(finite, [1, 5, 25, 75, 95, 99])
    lo, hi = (float(finite.min()), float(finite.max())) if value_range is None else map(float, value_range)
    if hi <= lo:
        hi = lo + (abs(lo) * 1e-6 or 1e-6)
    counts, edges = np.histogram(finite, bins=int(bins), range=(lo, hi))
    def one(value):
        return round_sig([value])[0]
    out.update(mean=one(finite.mean()), std=one(finite.std()), min=one(finite.min()), max=one(finite.max()),
               median=one(median), mad_sigma=one(1.4826 * np.median(np.abs(finite - median))),
               percentiles={name: one(value) for name, value in zip(("p1", "p5", "p25", "p75", "p95", "p99"), quantiles)},
               histogram={"edges": round_sig(edges), "counts": counts.astype(int).tolist()})
    return out


def _trace_color(key, unit):
    text = f"{key} {unit}".lower()
    if "current" in text or unit in ("pA", "nA"):
        return TRACE_COLORS["current"]
    if "voltage" in text or unit in ("mV", "V"):
        return TRACE_COLORS["voltage"]
    return "#444441"


def render_trace_png(traces, start_sample, sample_rate_hz, time_base=None, interval_layers=(),
                     array_layers=(), width_px=1200, height_px=None):
    """Draw channels as stacked subplots with layers on top -> (png bytes, meta).

    traces: [{"key", "unit", "values"}] all starting at `start_sample`.
    interval_layers: [{"layer_id", "name", "channel", "starts", "ends"}] (file samples, starts ascending).
    array_layers: [{"layer_id", "name", "channel", "segments": [(start, step, values)]}].
    Uses the Agg backend through Figure directly, so it is safe off the GUI thread.
    """
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from core.plot_decimation import MinMaxDecimator

    base = TimeBase.from_dict(time_base)
    n_rows = len(traces)
    height_px = int(height_px or 300 * n_rows)
    dpi = 100
    fig = Figure(figsize=(width_px / dpi, height_px / dpi), dpi=dpi)
    FigureCanvasAgg(fig)
    axes = fig.subplots(n_rows, 1, sharex=True, squeeze=False)[:, 0]
    n = len(traces[0]["values"])
    end_sample = start_sample + n
    t0, t1 = (float(v) for v in base.time([start_sample, end_sample], sample_rate_hz))
    samples = np.arange(start_sample, end_sample, dtype=np.int64)
    times = base.time(samples, sample_rate_hz) if base.gaps else None
    y_ranges, drawn = {}, []
    for ax, trace in zip(axes, traces):
        values = np.asarray(trace["values"], dtype=float)
        decimator = MinMaxDecimator(values, x=times, sampling_rate=sample_rate_hz)
        xs, ys = decimator.select_visible(-np.inf if times is None else times[0], np.inf if times is None else times[-1], width_px)
        if times is None:
            xs = xs + start_sample / sample_rate_hz
        ax.plot(xs, ys, linewidth=0.7, color=_trace_color(trace["key"], trace.get("unit", "")))
        ax.set_ylabel(f"{trace['key'].split('/')[-1]} ({trace.get('unit', '')})", fontsize=9)
        ax.grid(True, linewidth=0.5, alpha=0.4)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(labelsize=8)
    for layer in array_layers:
        targets = [ax for ax, trace in zip(axes, traces) if trace["key"] == layer.get("channel")]
        for ax in targets:
            for seg_start, step, values in layer["segments"]:
                seg_samples = seg_start + np.arange(len(values), dtype=np.int64) * step
                keep = (seg_samples >= start_sample) & (seg_samples < end_sample)
                if keep.any():
                    stride = max(1, int(keep.sum() // (2 * width_px)))
                    ax.plot(base.time(seg_samples[keep][::stride], sample_rate_hz), np.asarray(values)[keep][::stride],
                            linewidth=0.9, linestyle="--", color="#1c7d57")
        if targets:
            drawn.append({"layer_id": layer["layer_id"], "name": layer.get("name"), "n_points": int(
                sum(len(v) for _, _, v in layer["segments"]))})
    lane_height = 0.045
    for lane, layer in enumerate(interval_layers):
        color = LANE_COLORS[lane % len(LANE_COLORS)]
        starts, ends = np.asarray(layer["starts"]), np.asarray(layer["ends"])
        index = intervals.visible(starts, ends, start_sample, end_sample)
        if len(index) > MAX_EXACT_INTERVALS:
            a, b = intervals.merge_to_columns(starts, ends, start_sample, end_sample, width_px)
        else:
            a, b = starts[index], ends[index]
        if len(a):
            ta = base.time(np.round(a).astype(np.int64), sample_rate_hz)
            tb = base.time(np.round(b).astype(np.int64), sample_rate_hz)
            # 不足一个像素的矩形会被 Agg 对齐到像素后画没；保证每条至少约 1.5 像素宽
            tb = np.maximum(tb, ta + 1.5 * (t1 - t0) / width_px)
            targets = [ax for ax, trace in zip(axes, traces) if trace["key"] == layer.get("channel")] or list(axes)
            for ax in targets:
                bars = ax.broken_barh(list(zip(ta, tb - ta)), (1 - (lane + 1) * lane_height, lane_height * 0.8),
                                      transform=ax.get_xaxis_transform(), facecolors=color, linewidth=0)
                bars.set_zorder(3)
        drawn.append({"layer_id": layer["layer_id"], "name": layer.get("name"), "n_events": int(len(index))})
    axes[-1].set_xlabel("Time (s)", fontsize=9)
    axes[0].set_xlim(t0, t1)
    for ax, trace in zip(axes, traces):
        lo, hi = ax.get_ylim()
        y_ranges[trace["key"]] = [round_sig([lo])[0], round_sig([hi])[0]]
    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png")
    return buffer.getvalue(), {"width_px": int(width_px), "height_px": height_px, "y_ranges": y_ranges,
                               "layers_drawn": drawn}
