"""Corrections on a stored layer: the library on one side, the pure logic of corrections.py on the other.

Everything here is called by the service layer on behalf of the user. Nothing is deleted or
rewritten: an edit appends a correction, undo and restore append a log entry (design rule 9).
"""
import numpy as np

from . import corrections, matching
from .corrections import Assertion, EditError

DEFAULT_TOLERANCE = (matching.TOLERANCE_MS, matching.TOLERANCE_FRACTION)


def layer_events(library, layer_id):
    """(layer, dataset, starts, ends, labels list, event ids) of a stored interval layer."""
    layer = library.get_layer(layer_id)
    if layer is None or layer.storage != "interval":
        raise EditError("Not an interval layer")
    starts, ends, codes, table, ids = library.layer_intervals(layer_id)
    labels = [table[c] if c >= 0 else None for c in codes]
    return layer, library.layer_dataset(layer_id), starts, ends, labels, ids


def assertions(library, dataset_id, layer_kind):
    """Active corrections of a dataset and layer kind as Assertion objects (marks included)."""
    return [Assertion(row["id"], row["start_sample"], row["end_sample"], row["action"], row["events"])
            for row in library.list_corrections(dataset_id, layer_kind)]


def effective(library, layer_id, tolerance=DEFAULT_TOLERANCE):
    """The layer as the user sees it. Returns (Effective, context) where context holds what was read."""
    layer, dataset, starts, ends, labels, ids = layer_events(library, layer_id)
    active = assertions(library, dataset.id, layer.kind)
    result = corrections.effective_events(starts, ends, labels, active, dataset.sample_rate_hz, tolerance)
    return result, {"layer": layer, "dataset": dataset, "starts": starts, "ends": ends, "labels": labels,
                    "event_ids": ids, "assertions": active}


def _rows_at(rows, spans):
    found = []
    for start, end in spans:
        match = [row for row in rows if (row.start, row.end) == (int(start), int(end))]
        if not match:
            raise EditError(f"No event at [{start}, {end}) in the current result")
        found.append(match[0])
    return found


def _before(context, start, end):
    starts, ends = context["starts"], context["ends"]
    overlap = np.flatnonzero((starts < end) & (ends > start))
    return {"layer_id": context["layer"].id,
            "events": [{"event_id": int(context["event_ids"][i]), "start_sample": int(starts[i]),
                        "end_sample": int(ends[i]), "label": context["labels"][i]} for i in overlap]}


def apply_edit(library, layer_id, action, actor_name, remove=(), add=(), reason=None, tolerance=DEFAULT_TOLERANCE):
    """One edit of the user on a layer -> one correction row. Returns its id.

    remove: [(start, end)] of events of the current (corrected) result that disappear;
    add: [(start, end, label)] that appear. A relabel is remove + add of the same span.
    """
    result, context = effective(library, layer_id, tolerance)
    targets = _rows_at(result.rows, remove)
    if action == "relabel":                              # 改类别不改变"边界是否由用户断言"
        add = [(s, e, label, row.exact) for (s, e, label), row in zip(add, targets)] if len(add) == len(targets) else add
    made = corrections.make_assertion(result.rows, context["assertions"], action, remove=targets, add=add)
    layer, dataset = context["layer"], context["dataset"]
    if made["end"] > dataset.n_samples or made["start"] < 0:
        raise EditError("The event lies outside the recording")
    return library.add_correction(dataset.id, layer.kind, made["start"], made["end"], action, actor_name,
                                  events=made["events"], before=_before(context, made["start"], made["end"]),
                                  target_run_id=layer.run_id, reason=reason, replaces=made["replaces"])


def add_mark(library, layer_id, action, start, end, actor_name, reason=None):
    """Mark a range as uncertain, excluded or just commented. Says nothing about which events are right."""
    if action not in corrections.MARK_ACTIONS:
        raise EditError(f"{action} is not a mark")
    layer, dataset, starts, ends, labels, ids = layer_events(library, layer_id)
    start, end = int(start), int(end)
    if not 0 <= start < end <= dataset.n_samples:
        raise EditError("The range lies outside the recording")
    replaces = []
    if action == "exclude":                              # 重叠的排除区间合并成一个
        for row in library.list_corrections(dataset.id, layer.kind, start, end):
            if row["action"] == "exclude":
                start, end = min(start, row["start_sample"]), max(end, row["end_sample"])
                replaces.append(row["id"])
    return library.add_correction(dataset.id, layer.kind, start, end, action, actor_name, events=None,
                                  before={"layer_id": layer.id}, target_run_id=layer.run_id, reason=reason,
                                  replaces=replaces)


def undo(library, correction_id, actor_name):
    """Take back one correction; whatever it had replaced is active again."""
    return library.retire_correction(correction_id, "undo", actor_name, reactivate=True)


def restore_original(library, layer_id, start, end, actor_name):
    """Drop every active assertion overlapping [start, end): back to the algorithm's result there.

    Returns the ids of the log entries (one per retired assertion); revive() takes one back.
    """
    layer, dataset, *_ = layer_events(library, layer_id)
    retired = []
    for row in library.list_corrections(dataset.id, layer.kind, start, end):
        if row["events"] is not None:
            retired.append(library.retire_correction(row["id"], "restore", actor_name))
    return retired


def remove_mark(library, correction_id, actor_name):
    """Take a mark (uncertain, note, excluded range) off again. Returns the log entry's id."""
    row = library.get_correction(correction_id)
    if row is None or row["action"] not in corrections.MARK_ACTIONS:
        raise EditError("Not a mark")
    return library.retire_correction(correction_id, "restore", actor_name)


def revive(library, log_id, actor_name):
    """Undo a restore_original() or remove_mark() step."""
    return library.revive_correction(log_id, actor_name)


def marks_at(library, layer_id, start, end, action=None):
    """Active marks of the layer's kind that are on the event [start, end)."""
    layer, dataset, *_ = layer_events(library, layer_id)
    out = []
    for row in library.list_corrections(dataset.id, layer.kind, start, end):
        if row["events"] is None and row["action"] in corrections.MARK_ACTIONS and (action is None or row["action"] == action):
            same = matching.is_same(start, end, row["start_sample"], row["end_sample"])
            if same or row["action"] == "exclude":
                out.append(row)
    return out


def check_run(library, run_id, tolerance=DEFAULT_TOLERANCE):
    """How a run's own events agree with the user's corrections, per layer kind (design doc 3.5)."""
    run = library.get_run(run_id)
    if run is None:
        raise EditError(f"Unknown run: {run_id}")
    dataset = library.run_dataset(run_id)
    by_kind = {}
    for row in library.list_corrections(dataset.id):
        by_kind.setdefault(row["layer_kind"], []).append(
            Assertion(row["id"], row["start_sample"], row["end_sample"], row["action"], row["events"]))
    total = {verdict: 0 for verdict in corrections.VERDICTS}
    out = []
    layers = {layer.kind: layer for layer in reversed(run.layers) if layer.storage == "interval"}
    for kind, active in sorted(by_kind.items()):
        asserting = [a for a in active if a.asserts]
        if not asserting:
            continue
        layer = layers.get(kind)
        if layer is None:
            # 空输入范围让未标记断言为 not_covered，同时复用 skipped 优先的顺序。
            results = corrections.check_events([], [], [], active, dataset.sample_rate_hz, (0, 0), tolerance)
            for result in results:
                if result["verdict"] == corrections.NOT_COVERED:
                    result["detail"] = f"this run has no {kind} layer"
        else:
            _, _, starts, ends, labels, _ = layer_events(library, layer.id)
            results = corrections.check_events(starts, ends, labels, active, dataset.sample_rate_hz,
                                               (run.input_start_sample, run.input_end_sample), tolerance)
        counts = corrections.summarize(results)
        for verdict, n in counts.items():
            total[verdict] += n
        out.append({"layer_kind": kind, "layer_id": layer.id if layer is not None else None,
                    "counts": counts, "results": results})
    return {"run_id": run_id, "counts": total, "layers": out,
            "tolerance": {"ms": tolerance[0], "fraction": tolerance[1]}}


def rule(library, layer_id, correction_id, accept, actor_name, tolerance=DEFAULT_TOLERANCE):
    """Settle a correction that an event of this layer reaches beyond (design doc 4.3).

    accept=True: this layer's events there become the new assertion ("the new result is right").
    accept=False: the earlier assertion is kept, widened to cover the event that stuck out
    ("my correction stands; that longer event is wrong"). Either way the old row is superseded.
    """
    layer, dataset, starts, ends, labels, ids = layer_events(library, layer_id)
    row = library.get_correction(correction_id)
    if row is None or row["status"] != "active" or row["events"] is None or row["layer_kind"] != layer.kind:
        raise EditError("Not an active correction of this layer's kind")
    active = assertions(library, dataset.id, layer.kind)
    inside, crossing = corrections._classify_assertions(starts, ends, active, dataset.sample_rate_hz,
                                                        tolerance)[correction_id]
    if not crossing:
        raise EditError("Nothing needs a ruling here")
    involved = inside + crossing
    start = min(row["start_sample"], int(starts[involved].min()))
    end = max(row["end_sample"], int(ends[involved].max()))
    while True:
        previous = (start, end)
        swallowed = [r for r in library.list_corrections(dataset.id, layer.kind, start, end)
                     if r["events"] is not None]
        start = min([start] + [r["start_sample"] for r in swallowed])
        end = max([end] + [r["end_sample"] for r in swallowed])
        swallowed_ids = {r["id"] for r in swallowed}
        candidate = Assertion(correction_id, start, end, "rule", [])
        remaining = [a for a in active if a.id not in swallowed_ids]
        # 扩展后的边界还可能让短事件同时属于相邻断言；也要合入后再判定。
        keep, crossing = corrections._classify_assertions(
            starts, ends, remaining + [candidate], dataset.sample_rate_hz, tolerance)[correction_id]
        if crossing:
            start = min(start, int(starts[crossing].min()))
            end = max(end, int(ends[crossing].max()))
        # 保存的断言必须完整包住其事件；扩展后继续检查邻居和其他断言。
        if accept:
            event_spans = [(int(starts[i]), int(ends[i])) for i in keep]
        else:
            event_spans = [(s, e) for r in swallowed for s, e, *_ in r["events"]]
        if event_spans:
            start = min(start, min(s for s, _ in event_spans))
            end = max(end, max(e for _, e in event_spans))
        if (start, end) == previous:
            break
    if accept:
        # 容差内伸出的事件也属于这里，不能用严格包含筛选而静默丢掉。
        events = [(int(starts[i]), int(ends[i]), labels[i], False) for i in keep]
        reason = "accepted this run's result"
    else:
        events = sorted(event for r in swallowed for event in r["events"])
        reason = "kept the earlier correction"
    context = {"layer": layer, "starts": starts, "ends": ends, "labels": labels, "event_ids": ids}
    return library.add_correction(dataset.id, layer.kind, start, end, "rule", actor_name, events=events,
                                  before=_before(context, start, end), target_run_id=layer.run_id, reason=reason,
                                  replaces=[r["id"] for r in swallowed])


# ------------------------------------------------------------ review regions (design rule 7, doc 3.7)
def add_review_region(library, layer_id, start, end, selection, scope, actor_name):
    """The user has looked at [start, end) of this layer's run. Returns the region's id."""
    layer, dataset, *_ = layer_events(library, layer_id)
    start, end = max(0, int(start)), min(dataset.n_samples, int(end))
    if end <= start:
        raise EditError("The range is empty")
    try:
        return library.add_review_region(dataset.id, layer.kind, start, end, selection, scope, layer.run_id, actor_name)
    except ValueError as error:
        raise EditError(str(error)) from None


def set_review_region(library, region_id, active):
    """Retract a review region (active=False) or take the retraction back (active=True)."""
    try:
        library.set_review_region_status(region_id, active)
    except ValueError as error:
        raise EditError(str(error)) from None


def reviewed_mask(starts, ends, regions, run_id):
    """Events lying wholly inside a completely reviewed region that was made on this run.

    An event is "confirmed" when this holds and it is neither corrected nor marked uncertain;
    the caller knows those. Nothing is stored, and nothing carries over to another run.
    """
    mask = np.zeros(len(starts), dtype=bool)
    for region in regions:
        if region["status"] == "active" and region["selection"] == "complete" and region["target_run_id"] == run_id:
            mask |= (starts >= region["start_sample"]) & (ends <= region["end_sample"])
    return mask


def set_run_confirmed(library, run_id, actor_name):
    run = library.get_run(run_id)
    if run is None:
        raise EditError(f"Unknown run: {run_id}")
    if run.status == "archived":
        raise EditError("Bring the run back from the archive first")
    library.set_run_confirmed(run_id, actor_name)


def set_run_archived(library, run_id, archived):
    if library.get_run(run_id) is None:
        raise EditError(f"Unknown run: {run_id}")
    library.set_run_archived(run_id, archived)
