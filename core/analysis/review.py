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
            results = [{"id": a.id, "verdict": corrections.NOT_COVERED,
                        "detail": f"this run has no {kind} layer", "found": []} for a in asserting]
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
