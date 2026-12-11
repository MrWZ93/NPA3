"""Which events of two interval lists are the same event (phase-2 design doc 3.5, 3.6). Pure numpy.

Two independent algorithms rarely agree on boundaries to the sample, so "the same event" is
decided by overlap: the two intervals share at least half of the shorter one. Boundaries are
compared separately, and only where the user asserted them.
"""
import numpy as np

SAME_FRACTION = 0.5            # 重叠 ≥ 较短者的这个比例算同一个事件
TOLERANCE_MS = 0.2             # 边界容差：max(这么多毫秒, 事件时长的 TOLERANCE_FRACTION)
TOLERANCE_FRACTION = 0.25

ONLY, ONE_TO_ONE, MULTI = 0, 1, 2       # relation of an event to the other list


def boundary_tolerance(duration_samples, sample_rate_hz, tolerance_ms=TOLERANCE_MS, fraction=TOLERANCE_FRACTION):
    """Allowed boundary difference in samples for an event of the given duration."""
    duration = np.asarray(duration_samples, dtype=float)
    return np.maximum(tolerance_ms * sample_rate_hz / 1000.0, fraction * duration)


def is_same(a_start, a_end, b_start, b_end, fraction=SAME_FRACTION):
    overlap = min(a_end, b_end) - max(a_start, b_start)
    return overlap > 0 and overlap >= fraction * min(a_end - a_start, b_end - b_start)


def links(a_starts, a_ends, b_starts, b_ends, fraction=SAME_FRACTION):
    """Index pairs (i, j) where a[i] and b[j] are the same event. Both lists sorted by start.

    Returns an (n, 2) int array sorted by i then j. Events inside one list may overlap.
    """
    a_starts, a_ends = np.asarray(a_starts, dtype=np.int64), np.asarray(a_ends, dtype=np.int64)
    b_starts, b_ends = np.asarray(b_starts, dtype=np.int64), np.asarray(b_ends, dtype=np.int64)
    if len(a_starts) == 0 or len(b_starts) == 0:
        return np.empty((0, 2), dtype=np.int64)
    reach = np.maximum.accumulate(b_ends)                    # b 内部允许重叠：用"到目前为止最远的终点"找起始位置
    first = np.searchsorted(reach, a_starts, side="right")   # 第一个可能与 a[i] 重叠的 b
    last = np.searchsorted(b_starts, a_ends, side="left")    # b[last:] 都在 a[i] 之后
    pairs = []
    for i in range(len(a_starts)):
        lo, hi = int(first[i]), int(last[i])
        if hi <= lo:
            continue
        s, e = a_starts[i], a_ends[i]
        bs, be = b_starts[lo:hi], b_ends[lo:hi]
        overlap = np.minimum(e, be) - np.maximum(s, bs)
        keep = (overlap > 0) & (overlap >= fraction * np.minimum(e - s, be - bs))
        pairs.extend((i, lo + int(j)) for j in np.flatnonzero(keep))
    return np.array(pairs, dtype=np.int64).reshape(-1, 2)


def relations(pairs, n_a, n_b):
    """How each event relates to the other list.

    Returns (relation_a, partner_a, relation_b, partner_b): relation is ONLY (nothing there),
    ONE_TO_ONE (exactly one counterpart, which has no other) or MULTI (split / merged);
    partner is the counterpart's index for ONE_TO_ONE, else -1.
    """
    degree_a = np.bincount(pairs[:, 0], minlength=n_a) if len(pairs) else np.zeros(n_a, dtype=np.int64)
    degree_b = np.bincount(pairs[:, 1], minlength=n_b) if len(pairs) else np.zeros(n_b, dtype=np.int64)
    relation_a = np.where(degree_a == 0, ONLY, MULTI).astype(np.int8)
    relation_b = np.where(degree_b == 0, ONLY, MULTI).astype(np.int8)
    partner_a = np.full(n_a, -1, dtype=np.int64)
    partner_b = np.full(n_b, -1, dtype=np.int64)
    if len(pairs):
        single = (degree_a[pairs[:, 0]] == 1) & (degree_b[pairs[:, 1]] == 1)
        i, j = pairs[single, 0], pairs[single, 1]
        relation_a[i], relation_b[j] = ONE_TO_ONE, ONE_TO_ONE
        partner_a[i], partner_b[j] = j, i
    return relation_a, partner_a, relation_b, partner_b


def compare(a_starts, a_ends, b_starts, b_ends, fraction=SAME_FRACTION):
    """Everything the two-layer comparison needs, in one dict of arrays (see relations())."""
    pairs = links(a_starts, a_ends, b_starts, b_ends, fraction)
    relation_a, partner_a, relation_b, partner_b = relations(pairs, len(a_starts), len(b_starts))
    a_starts, a_ends = np.asarray(a_starts, dtype=np.int64), np.asarray(a_ends, dtype=np.int64)
    b_starts, b_ends = np.asarray(b_starts, dtype=np.int64), np.asarray(b_ends, dtype=np.int64)
    matched = relation_a == ONE_TO_ONE
    start_difference = np.zeros(len(a_starts), dtype=np.int64)       # b − a，采样点；只对一对一有意义
    end_difference = np.zeros(len(a_starts), dtype=np.int64)
    start_difference[matched] = b_starts[partner_a[matched]] - a_starts[matched]
    end_difference[matched] = b_ends[partner_a[matched]] - a_ends[matched]
    return {"pairs": pairs, "relation_a": relation_a, "partner_a": partner_a, "relation_b": relation_b,
            "partner_b": partner_b, "start_difference": start_difference, "end_difference": end_difference,
            "counts": {"one_to_one": int(matched.sum()),
                       "multi_a": int((relation_a == MULTI).sum()), "multi_b": int((relation_b == MULTI).sum()),
                       "only_a": int((relation_a == ONLY).sum()), "only_b": int((relation_b == ONLY).sum())}}
