"""Selecting and merging interval-layer events for drawing (design doc 9.4). Pure numpy."""
import numpy as np


def visible(starts, ends, lo, hi):
    """Indices of events overlapping [lo, hi). `starts` must be ascending; events may overlap."""
    starts = np.asarray(starts)
    ends = np.asarray(ends)
    if len(starts) == 0 or hi <= lo:
        return np.empty(0, dtype=np.int64)
    last = int(np.searchsorted(starts, hi, side="left"))
    reach = np.maximum.accumulate(ends[:last]) if last else ends[:0]
    first = int(np.searchsorted(reach, lo, side="right"))
    index = np.arange(first, last, dtype=np.int64)
    return index[ends[index] > lo]


def merge_to_columns(starts, ends, lo, hi, n_columns):
    """Merge events overlapping [lo, hi) into runs of occupied pixel columns.

    Returns (run_start, run_end) in sample coordinates (floats), one pair per run of adjacent
    occupied columns; the number of runs never exceeds ceil(n_columns / 2).
    """
    n_columns, lo, hi = int(n_columns), int(lo), int(hi)
    if n_columns <= 0 or hi <= lo:
        return np.empty(0), np.empty(0)
    index = visible(starts, ends, lo, hi)
    if len(index) == 0:
        return np.empty(0), np.empty(0)
    span = hi - lo
    width = span / n_columns
    # 整数运算定列号，避免浮点除法在列边界上取整不一致
    first = (np.clip(np.asarray(starts, dtype=np.int64)[index], lo, hi - 1) - lo) * n_columns // span
    last = (np.clip(np.asarray(ends, dtype=np.int64)[index] - 1, lo, hi - 1) - lo) * n_columns // span
    last = np.maximum(last, first)
    delta = np.zeros(n_columns + 1, dtype=np.int64)
    np.add.at(delta, first, 1)
    np.add.at(delta, last + 1, -1)
    occupied = np.cumsum(delta[:-1]) > 0
    edges = np.diff(np.concatenate(([0], occupied.astype(np.int8), [0])))
    run_start, run_end = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    return lo + run_start * width, lo + run_end * width
