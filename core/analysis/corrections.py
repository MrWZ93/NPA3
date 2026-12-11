"""User corrections as assertions (phase-2 design doc 3). Pure logic: no database, no Qt.

An assertion says: "inside [start, end) the correct events of this kind are exactly these"
(the list may be empty). It is a fact about the data, not about one run. This module
  - turns one edit of the user into an assertion (make_assertion),
  - overlays assertions on a run's algorithm events (effective_events),
  - reports how a run's own events agree with the assertions (check_events).
"""
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from . import matching

# actions that state where the boundaries are; for the others the boundaries are the algorithm's
BOUNDARY_ACTIONS = frozenset({"move_boundary", "split", "merge", "add"})
ASSERTING_ACTIONS = frozenset({"relabel", "delete", "rule"}) | BOUNDARY_ACTIONS
MARK_ACTIONS = frozenset({"uncertain", "comment", "exclude"})
LOG_ACTIONS = frozenset({"undo", "restore"})           # 只是记录"做过撤销 / 恢复"，本身不带断言

AGREE, LABEL_DIFFERS, DISAGREE, NEEDS_RULING, NOT_COVERED, SKIPPED = (
    "agree", "label_differs", "disagree", "needs_ruling", "not_covered", "skipped")
VERDICTS = (AGREE, LABEL_DIFFERS, DISAGREE, NEEDS_RULING, NOT_COVERED, SKIPPED)

ALGORITHM, RELABELLED, CORRECTED = "algorithm", "relabelled", "corrected"


class EditError(ValueError):
    """The requested edit cannot be turned into an assertion (overlapping events, empty span, ...)."""


@dataclass
class Assertion:
    """One active row of the correction table."""
    id: int
    start: int
    end: int
    action: str
    # [(start, end, label, exact)], [] = "nothing here"; None for marks.
    # exact: the user stated these boundaries (moved, split, merged or drew them); otherwise the
    # boundaries are the algorithm's and only the presence and the label of the event are asserted.
    events: Optional[list] = None

    def __post_init__(self):
        if self.events is not None:
            default = self.action in BOUNDARY_ACTIONS
            self.events = sorted((int(e[0]), int(e[1]), e[2], bool(e[3]) if len(e) > 3 else default)
                                 for e in self.events)

    @property
    def asserts(self):
        return self.events is not None


@dataclass
class Row:
    """One event of a layer as the user sees it: an algorithm event or the product of a correction."""
    start: int
    end: int
    label: Optional[str]
    source: str = ALGORITHM                  # ALGORITHM | RELABELLED | CORRECTED
    index: Optional[int] = None              # position in the layer's algorithm events (None: no counterpart)
    correction_id: Optional[int] = None
    exact: bool = False                      # boundaries asserted by the user
    uncertain: bool = False
    excluded: bool = False
    needs_ruling: bool = False


@dataclass
class Effective:
    rows: list                               # sorted by (start, end)
    hidden: list = field(default_factory=list)       # [(algorithm index, correction id)] events replaced or removed
    ruling: list = field(default_factory=list)       # correction ids that could not be applied to this layer


def _tolerance(duration, rate, tolerance):
    return float(matching.boundary_tolerance(duration, rate, *tolerance))


def _classify(starts, ends, region, rate, tolerance):
    """Algorithm events against a region: (inside indices, crossing indices).

    inside: sticks out of the region by no more than its boundary tolerance.
    crossing: partly in, partly out. Events that only touch the region by a tolerance are ignored.
    """
    a, b = region
    first = int(np.searchsorted(np.maximum.accumulate(ends), a, side="right")) if len(ends) else 0
    last = int(np.searchsorted(starts, b, side="left"))
    inside, crossing = [], []
    for i in range(first, last):
        s, e = int(starts[i]), int(ends[i])
        overlap = min(e, b) - max(s, a)
        if overlap <= 0:
            continue
        outside = (e - s) - overlap
        if outside <= _tolerance(e - s, rate, tolerance):
            inside.append(i)
        elif overlap >= matching.SAME_FRACTION * (b - a) or overlap > _tolerance(min(e - s, b - a), rate, tolerance):
            # 覆盖至少半个断言不是只碰到边的邻居，即使重叠短于绝对容差。
            crossing.append(i)
    return inside, crossing


def _classify_assertions(starts, ends, assertions, rate, tolerance):
    """Shared ownership for effective results and checks: id -> (inside, needs ruling).

    多条断言都认为事件在区间内时，归属于重叠长度唯一最大的断言。
    若最大重叠并列或对任何关联断言跨界，则相关断言全部待裁决。
    待裁决断言的归属事件保留并标记，不再由其他断言隐藏或重复生成；
    effective、check 和 rule 共用这个与断言输入顺序无关的规则。
    """
    assigned, owners = {}, {}
    for assertion in assertions:
        if not assertion.asserts:
            continue
        inside, crossing = _classify(starts, ends, (assertion.start, assertion.end), rate, tolerance)
        assigned[assertion.id] = []
        crossing_set = set(crossing)
        for i in inside + crossing:
            overlap = min(int(ends[i]), assertion.end) - max(int(starts[i]), assertion.start)
            owners.setdefault(i, []).append((assertion.id, overlap, i in crossing_set))
    ruling = set()
    for i, candidates in owners.items():
        largest = max(overlap for _, overlap, _ in candidates)
        winners = [cid for cid, overlap, _ in candidates if overlap == largest]
        if any(crossing for _, _, crossing in candidates) or len(winners) > 1:
            winners = [cid for cid, _, _ in candidates]
            ruling.update(winners)
        for cid in winners:
            assigned[cid].append(i)
    return {cid: ([], sorted(indices)) if cid in ruling else (sorted(indices), [])
            for cid, indices in assigned.items()}


def _marks(assertions):
    uncertain = [(a.start, a.end) for a in assertions if a.action == "uncertain"]
    excluded = [(a.start, a.end) for a in assertions if a.action == "exclude"]
    return uncertain, excluded


def _touches(spans, start, end, same=False):
    for a, b in spans:
        if same:
            if matching.is_same(start, end, a, b):
                return True
        elif min(end, b) - max(start, a) > 0:
            return True
    return False


def _pairwise_same(candidates, asserted):
    return len(candidates) == len(asserted) and all(
        matching.is_same(cs, ce, item[0], item[1]) for (cs, ce), item in zip(candidates, asserted))


def effective_events(starts, ends, labels, assertions, sample_rate_hz,
                     tolerance=(matching.TOLERANCE_MS, matching.TOLERANCE_FRACTION)):
    """Algorithm events of one layer + the active assertions of its kind -> what the user sees.

    starts/ends: algorithm events sorted by start; labels: one label (or None) per event.
    assertions: active Assertion rows of this dataset and layer kind (asserting ones are disjoint).
    """
    starts, ends = np.asarray(starts, dtype=np.int64), np.asarray(ends, dtype=np.int64)
    uncertain, excluded = _marks(assertions)
    classified = _classify_assertions(starts, ends, assertions, sample_rate_hz, tolerance)
    replaced = {}                                        # algorithm index -> correction id
    produced, ruling = [], []
    for assertion in sorted((a for a in assertions if a.asserts), key=lambda a: a.start):
        inside, crossing = classified[assertion.id]
        if crossing:
            ruling.append((assertion.id, crossing))
            continue
        spans = [(int(starts[i]), int(ends[i])) for i in inside]
        paired = _pairwise_same(spans, assertion.events)
        made = []
        for position, (s, e, label, exact) in enumerate(assertion.events):
            if paired and not exact:                     # 用户没有断言边界：沿用这次运行自己的边界和特征
                i = inside[position]
                changed = label != labels[i]
                made.append(Row(spans[position][0], spans[position][1], label,
                                RELABELLED if changed else ALGORITHM, i, assertion.id if changed else None))
                continue
            same = [i for i in inside if (int(starts[i]), int(ends[i])) == (s, e)]
            if same:
                i = same[0]
                changed = label != labels[i]
                made.append(Row(s, e, label, RELABELLED if changed else ALGORITHM, i,
                                assertion.id if (changed or exact) else None, exact))
            else:
                made.append(Row(s, e, label, CORRECTED, None, assertion.id, exact))
        produced.extend(made)
        kept = {row.index for row in made if row.index is not None}
        for i in inside:
            if i not in kept:
                replaced[i] = assertion.id
            else:
                replaced.setdefault(i, None)             # 已经由 produced 里的行代表
    flagged = {i for _, indices in ruling for i in indices}
    rows = [Row(int(starts[i]), int(ends[i]), labels[i], ALGORITHM, i, needs_ruling=i in flagged)
            for i in range(len(starts)) if i not in replaced]
    rows.extend(produced)
    rows.sort(key=lambda row: (row.start, row.end))
    for row in rows:
        row.uncertain = _touches(uncertain, row.start, row.end, same=True)
        row.excluded = _touches(excluded, row.start, row.end)
    hidden = sorted((i, cid) for i, cid in replaced.items() if cid is not None)
    return Effective(rows, hidden, [cid for cid, _ in ruling])


def check_events(starts, ends, labels, assertions, sample_rate_hz, input_range=None,
                 tolerance=(matching.TOLERANCE_MS, matching.TOLERANCE_FRACTION)):
    """How the algorithm events of one layer agree with each asserting correction.

    Returns [{"id", "verdict", "detail", "found": [(start, end, label)]}] in position order.
    """
    starts, ends = np.asarray(starts, dtype=np.int64), np.asarray(ends, dtype=np.int64)
    uncertain, excluded = _marks(assertions)
    classified = _classify_assertions(starts, ends, assertions, sample_rate_hz, tolerance)
    out = []
    for assertion in sorted((a for a in assertions if a.asserts), key=lambda a: a.start):
        region = (assertion.start, assertion.end)

        def result(verdict, detail="", found=()):
            out.append({"id": assertion.id, "verdict": verdict, "detail": detail, "found": list(found)})

        if _touches(uncertain, *region, same=True) or _touches(excluded, *region):
            result(SKIPPED, "marked uncertain or excluded")
            continue
        if input_range is not None and not (input_range[0] <= region[0] and region[1] <= input_range[1]):
            result(NOT_COVERED, "outside the range this run analysed")
            continue
        inside, crossing = classified[assertion.id]
        found = [(int(starts[i]), int(ends[i]), labels[i]) for i in sorted(inside + crossing)]
        if crossing:
            result(NEEDS_RULING, "an event extends beyond the corrected range or belongs to multiple corrections", found)
            continue
        expected = assertion.events
        if len(inside) != len(expected):
            if not expected:
                detail = f"still detected ({len(inside)} event{'s' if len(inside) != 1 else ''})"
            elif not inside:
                detail = "missed"
            else:
                detail = f"expected {len(expected)} event{'s' if len(expected) != 1 else ''}, found {len(inside)}"
            result(DISAGREE, detail, found)
            continue
        spans = [(s, e) for s, e, _ in found]
        if not _pairwise_same(spans, expected):
            result(DISAGREE, "found at a different position", found)
            continue
        off = False
        for (fs, fe), (s, e, _, exact) in zip(spans, expected):
            if exact and max(abs(fs - s), abs(fe - e)) > _tolerance(e - s, sample_rate_hz, tolerance):
                off = True
        if off:
            result(DISAGREE, "boundaries differ by more than the tolerance", found)
            continue
        wrong = [(item[2], f[2]) for item, f in zip(expected, found) if item[2] is not None and item[2] != f[2]]
        if wrong:
            result(LABEL_DIFFERS, "; ".join(f"expected {want}, found {got}" for want, got in wrong), found)
        else:
            result(AGREE, "", found)
    return out


def summarize(results):
    counts = {verdict: 0 for verdict in VERDICTS}
    for item in results:
        counts[item["verdict"]] += 1
    return counts


# ---------------------------------------------------------------------------- edits
def make_assertion(rows, assertions, action, remove=(), add=()):
    """Turn one edit into an assertion.

    rows: the layer's current Effective.rows; assertions: the active ones of this dataset and kind.
    remove: rows that disappear (objects from `rows`); add: [(start, end, label)] or
    [(start, end, label, exact)] that appear (exact defaults to "this action states boundaries").
    Returns {"start", "end", "events": [(start, end, label, exact)], "replaces": [ids]}: the region
    is the hull of everything touched, widened to swallow every active assertion and every row it
    overlaps, so that active assertions stay disjoint and no event straddles the region's edge.
    """
    if action not in ASSERTING_ACTIONS:
        raise EditError(f"{action} is not an asserting action")
    removed = {id(row) for row in remove}
    default = action in BOUNDARY_ACTIONS
    add = sorted((int(e[0]), int(e[1]), e[2], bool(e[3]) if len(e) > 3 else default) for e in add)
    for s, e, _, _ in add:
        if e <= s:
            raise EditError("An event must be at least one sample long")
    for first, second in zip(add[:-1], add[1:]):
        if second[0] < first[1]:
            raise EditError("The new events overlap each other")
    spans = [(row.start, row.end) for row in remove] + [(s, e) for s, e, _, _ in add]
    if not spans:
        raise EditError("Nothing to change")
    start, end = min(s for s, _ in spans), max(e for _, e in spans)
    asserting = [a for a in assertions if a.asserts]
    while True:                                          # 扩到不再有断言或事件跨在边上
        grown = False
        for item in asserting:
            if min(end, item.end) - max(start, item.start) > 0 and not (start <= item.start and item.end <= end):
                start, end, grown = min(start, item.start), max(end, item.end), True
        for row in rows:
            if id(row) in removed:
                continue
            if min(end, row.end) - max(start, row.start) > 0 and not (start <= row.start and row.end <= end):
                start, end, grown = min(start, row.start), max(end, row.end), True
        if not grown:
            break
    kept = [(row.start, row.end, row.label, row.exact) for row in rows
            if id(row) not in removed and start <= row.start and row.end <= end]
    for s, e, _, _ in add:
        if any(min(e, ke) - max(s, ks) > 0 for ks, ke, _, _ in kept):
            raise EditError("The new event overlaps another event; merge them or move the boundary instead")
    events = sorted(kept + add)
    replaces = [a.id for a in asserting if start <= a.start and a.end <= end]
    return {"start": int(start), "end": int(end), "events": events, "replaces": replaces}


def relabel(rows, assertions, row, label):
    if label == row.label:
        raise EditError("The event already has this label")
    return make_assertion(rows, assertions, "relabel", remove=[row], add=[(row.start, row.end, label, row.exact)])


def delete(rows, assertions, row):
    return make_assertion(rows, assertions, "delete", remove=[row])
