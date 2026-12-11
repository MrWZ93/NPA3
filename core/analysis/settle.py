"""How long the capacitive transient lasts after a voltage step (phase-1 design doc 7.6). Pure numpy.

After the command voltage changes, the amplifier output is saturated for a fraction of a
millisecond and then relaxes over tens of milliseconds. Views and analyses of one voltage segment
start where this has settled, so the vertical scale is set by the signal and not by the transient.
"""
import numpy as np

BLOCK_MS = 5.0          # 分块长度
LOOK_MS = 20.0          # 与多久之后的块比较
SETTLE_K = 0.5          # 相差小于 SETTLE_K * sigma 算稳定
PRESENT_K = 3.0         # 头一块偏离稳定值不到 PRESENT_K * sigma：没有瞬变
MIN_MS = 20.0
MAX_MS = 500.0
TAIL_S = 2.0            # 用段末尾这么长来估计稳定值和噪声


def robust_sigma(values):
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if values.size == 0:
        return 0.0, 0.0
    median = float(np.median(values))
    return median, float(1.4826 * np.median(np.abs(values - median)))


def head_length(sample_rate_hz):
    """Samples after the step that settle_samples() needs to see."""
    block = max(1, int(round(BLOCK_MS * sample_rate_hz / 1000.0)))
    return block * (int(MAX_MS / BLOCK_MS) + int(round(LOOK_MS / BLOCK_MS)) + 2)


def tail_length(n_segment, sample_rate_hz):
    return int(min(n_segment // 2, TAIL_S * sample_rate_hz))


def settle_samples(head, tail, sample_rate_hz, n_segment=None):
    """Samples to leave out at the start of a voltage segment.

    head: values from the step onwards (head_length() samples are enough; fewer is fine).
    tail: values from the settled end of the same segment (level and noise reference).
    n_segment: length of the whole segment; the result never exceeds half of it.
    Returns 0 when there is no transient to speak of or the segment is too short to tell.
    """
    head = np.asarray(head, dtype=float)
    block = max(1, int(round(BLOCK_MS * sample_rate_hz / 1000.0)))
    look = max(1, int(round(LOOK_MS / BLOCK_MS)))
    lo, hi = int(np.ceil(MIN_MS / BLOCK_MS)), int(MAX_MS / BLOCK_MS)
    n_blocks = len(head) // block
    level, sigma = robust_sigma(tail)
    if n_blocks < lo + look + 2 or sigma <= 0:
        return 0
    medians = np.nanmedian(head[:n_blocks * block].reshape(n_blocks, block), axis=1)
    if not np.isfinite(medians[0]) or abs(medians[0] - level) < PRESENT_K * sigma:
        return 0
    limit = SETTLE_K * sigma
    result = hi * block
    for i in range(lo, min(hi, n_blocks - look - 1)):
        if abs(medians[i] - medians[i + look]) < limit and abs(medians[i + 1] - medians[i + 1 + look]) < limit:
            result = i * block
            break
    else:
        result = min(result, (n_blocks - look - 1) * block)
    if n_segment is not None:
        result = min(result, int(n_segment) // 2)
    return int(result)


def epoch_settles(epochs, read, sample_rate_hz):
    """Settle length for each command epoch [(start, end, level)]; `read(start, end)` returns current values.

    The first epoch has no step before it, so nothing is left out there.
    """
    out = []
    for k, (start, end, _level) in enumerate(epochs):
        start, end = int(start), int(end)
        n = end - start
        tail = tail_length(n, sample_rate_hz)
        if k == 0 or tail < 1:
            out.append(0)
            continue
        head = read(start, min(end - tail, start + head_length(sample_rate_hz)))
        out.append(settle_samples(head, read(end - tail, end), sample_rate_hz, n))
    return out
