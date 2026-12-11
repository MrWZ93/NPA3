"""Export and import the user's records of the recordings below one folder (phase-2 design doc 4.7).

Records are what cannot be recreated from a run package: corrections, review regions, and which
runs the user confirmed or archived. One JSON file (`npa-records/1`); datasets are named by content
fingerprint and runs by the hash of their manifest, so the file can be read into another library.
Runs themselves are not exported: import their run packages again.
"""
import json
import os
from collections import defaultdict

from .store import REVIEW_SCOPES, REVIEW_SELECTIONS, now_iso

FORMAT = "npa-records/1"
_LINKS = ("retires", "revives")        # keys of correction.before_json that hold another correction's id


class RecordsError(Exception):
    """The file is not a readable npa-records file."""


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _correction_key(item):
    return (item["layer_kind"], item["start_sample"], item["end_sample"], item["action"], item["actor_name"],
            item["created_at"], _canonical(item["asserted_events"]))


def _region_key(item):
    return tuple(item[name] for name in ("layer_kind", "start_sample", "end_sample", "selection", "scope",
                                         "actor_name", "created_at", "target_run"))


def _dataset_records(library, dataset):
    """(runs, corrections, review regions) of one dataset in the exported form."""
    runs = library.list_runs(dataset.fingerprint)
    manifest = {run.id: run.manifest_sha256 for run in runs}
    corrections = [
        {"id": row["id"], "layer_kind": row["layer_kind"], "start_sample": row["start_sample"],
         "end_sample": row["end_sample"],
         "asserted_events": None if row["asserted_events_json"] is None else json.loads(row["asserted_events_json"]),
         "action": row["action"], "before": json.loads(row["before_json"] or "{}"),
         "target_run": manifest.get(row["target_run_id"]), "reason": row["reason"], "actor_name": row["actor_name"],
         "created_at": row["created_at"], "superseded_by": row["superseded_by"], "status": row["status"]}
        for row in library.raw_corrections(dataset.id)]
    regions = [
        {"layer_kind": row["layer_kind"], "start_sample": row["start_sample"], "end_sample": row["end_sample"],
         "selection": row["selection"], "scope": row["scope"], "target_run": manifest.get(row["target_run_id"]),
         "actor_name": row["actor_name"], "created_at": row["created_at"], "status": row["status"],
         "retracted_at": row["retracted_at"]}
        for row in library.list_review_regions(dataset.id, active_only=False)]
    states = [{"manifest_sha256": run.manifest_sha256, "title": run.title, "status": run.status,
               "saved_name": run.saved_name, "saved_note": run.saved_note,
               "confirmed_by": run.confirmed_by, "confirmed_at": run.confirmed_at}
              for run in runs if run.status != "draft" or run.confirmed_by or run.saved_name]
    return states, corrections, regions


def export_records(library, folder):
    """The records of every dataset whose most recent path is in `folder` or below, as one dict."""
    root = os.path.abspath(folder)
    datasets = []
    for dataset, path in library.datasets_under(root):
        runs, corrections, regions = _dataset_records(library, dataset)
        if runs or corrections or regions:
            datasets.append({"fingerprint": dataset.fingerprint, "path": os.path.relpath(path, root),
                             "n_samples": dataset.n_samples, "sample_rate_hz": dataset.sample_rate_hz,
                             "runs": runs, "corrections": corrections, "review_regions": regions})
    return {"format": FORMAT, "exported_at": now_iso(), "library_id": library.library_id, "folder": root,
            "datasets": datasets}


def summary_of(records):
    """Counts for the message shown after an export."""
    datasets = records["datasets"]
    return {"datasets": len(datasets),
            "corrections": sum(1 for d in datasets for c in d["corrections"] if c["status"] != "log"),
            "review_regions": sum(len(d["review_regions"]) for d in datasets),
            "runs": sum(len(d["runs"]) for d in datasets)}


def write_records(library, folder, path):
    """Export the records below `folder` to the JSON file `path`. Returns summary_of() the file."""
    records = export_records(library, folder)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(records, handle, ensure_ascii=False, indent=1)
    return summary_of(records)


def read_records(path):
    try:
        with open(path, encoding="utf-8") as handle:
            records = json.load(handle)
    except (OSError, ValueError) as error:
        raise RecordsError(f"Cannot read the file: {error}") from None
    if not isinstance(records, dict) or records.get("format") != FORMAT or not isinstance(records.get("datasets"), list):
        raise RecordsError(f"This is not a {FORMAT} file")
    try:
        for entry in records["datasets"]:
            entry["fingerprint"], entry["corrections"], entry["review_regions"], entry["runs"]
            for item in entry["corrections"]:
                _correction_key(item), item["id"], item["status"]
            for item in entry["review_regions"]:
                _region_key(item), item["status"]
                if item["selection"] not in REVIEW_SELECTIONS or item["scope"] not in REVIEW_SCOPES:
                    raise RecordsError("Unknown selection or scope in a review region")
    except (KeyError, TypeError) as error:
        raise RecordsError(f"The file is incomplete: {error}") from None
    return records


def _import_runs(conn, entry, local_runs, summary):
    for item in entry["runs"]:
        run = local_runs.get(item["manifest_sha256"])
        if run is None:
            summary["runs_missing"] += 1
            continue
        changed = False
        if item.get("saved_name") and not run.saved_name:
            conn.execute("UPDATE run SET saved_name = ?, saved_note = ? WHERE id = ?",
                         (item["saved_name"], item.get("saved_note"), run.id))
            changed = True
        if item.get("confirmed_by") and not run.confirmed_by:
            conn.execute("UPDATE run SET confirmed_by = ?, confirmed_at = ?, status = CASE status WHEN 'archived'"
                         " THEN 'archived' ELSE 'confirmed' END WHERE id = ?",
                         (item["confirmed_by"], item.get("confirmed_at"), run.id))
            changed = True
        if item["status"] == "archived" and run.status != "archived":
            conn.execute("UPDATE run SET status = 'archived' WHERE id = ?", (run.id,))
            changed = True
        summary["runs_updated"] += changed


def _import_corrections(conn, library, dataset, entry, local_runs, foreign, summary):
    pool = defaultdict(list)                     # key -> ids of local rows not yet matched, oldest first
    local_rows = {row["id"]: row for row in library.raw_corrections(dataset.id)}
    for row in local_rows.values():
        events = None if row["asserted_events_json"] is None else json.loads(row["asserted_events_json"])
        pool[_correction_key(dict(row, asserted_events=events))].append(row["id"])
    mapping, existing, new, befores = {}, [], [], {}
    for item in sorted(entry["corrections"], key=lambda item: item["id"]):
        matched = pool[_correction_key(item)]
        if matched:
            mapping[item["id"]] = matched.pop(0)
            existing.append(item)
        else:
            new.append(item)
    summary["corrections_existing"] += sum(item["status"] != "log" for item in existing)
    for item in new:
        before = json.loads(_canonical(item.get("before") or {}))
        if foreign:                              # ids of another library's layers and events mean nothing here
            before.pop("layer_id", None)
            for event in before.get("events", []):
                event.pop("event_id", None)
        run = local_runs.get(item["target_run"])
        asserted = None if item["asserted_events"] is None else _canonical(item["asserted_events"])
        cursor = conn.execute(
            "INSERT INTO correction (dataset_id, layer_kind, start_sample, end_sample, asserted_events_json, action,"
            " target_run_id, reason, actor_name, created_at, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (dataset.id, item["layer_kind"], item["start_sample"], item["end_sample"], asserted, item["action"],
             run.id if run is not None else None, item.get("reason"), item["actor_name"], item["created_at"],
             item["status"]))
        mapping[item["id"]] = cursor.lastrowid
        befores[item["id"]] = before
    source_rows = {item["id"]: item for item in entry["corrections"]}
    affected = set()
    for item in new:
        before = item.get("before") or {}
        affected.update(before.get("replaces", []))
        affected.update(before[key] for key in _LINKS if before.get(key) is not None)
        if item["action"] == "undo" and before.get("retires") in source_rows:
            target = source_rows[before["retires"]]
            affected.update((target.get("before") or {}).get("replaces", []))
    for item in new:
        before = befores[item["id"]]
        before["replaces"] = [mapping[i] for i in before.get("replaces", []) if i in mapping]
        for key in _LINKS:
            if key in before:
                before[key] = mapping.get(before[key])
        conn.execute("UPDATE correction SET before_json = ?, superseded_by = ? WHERE id = ?",
                     (_canonical(before), mapping.get(item.get("superseded_by")), mapping[item["id"]]))
    imported_ids = set(mapping.values())
    changed_ids = {mapping[item["id"]] for item in new}
    for item in existing:
        local_id = mapping[item["id"]]
        superseder = local_rows[local_id]["superseded_by"]
        # 只同步新增记录的因果影响；本地取代/撤销/恢复的链不能被导入改写。
        # 同样保护 uncertain/exclude 等标记，重复导入没有新增行便不改变状态。
        if item["id"] not in affected or (superseder is not None and superseder not in imported_ids):
            continue
        conn.execute("UPDATE correction SET status = ?, superseded_by = ? WHERE id = ?",
                     (item["status"], mapping.get(item.get("superseded_by")), local_id))
        changed_ids.add(local_id)
    # 导入或重新激活的断言遇到本库独立修正时，保留本库的；重复导入也一样。
    # 标记不声明事件集合，按设计可与断言或其他标记重叠，无需按区间裁掉标记。
    rows = conn.execute(
        "SELECT id, layer_kind, start_sample, end_sample FROM correction WHERE dataset_id = ? AND status = 'active'"
        " AND asserted_events_json IS NOT NULL ORDER BY layer_kind, start_sample, end_sample, id",
        (dataset.id,)).fetchall()
    kept = None
    for row in rows:
        if kept is not None and kept["layer_kind"] == row["layer_kind"] and row["start_sample"] < kept["end_sample"]:
            if (kept["id"] in changed_ids) != (row["id"] in changed_ids):
                loser = kept if kept["id"] in changed_ids else row
            elif row["id"] in changed_ids:
                loser = min(kept, row, key=lambda r: r["id"])
            else:
                loser = None
            if loser is not None:
                conn.execute("UPDATE correction SET status = 'superseded', superseded_by = NULL WHERE id = ?",
                             (loser["id"],))
                summary["corrections_conflicts"] += 1
                kept = row if loser is kept else kept
                continue
        if kept is None or kept["layer_kind"] != row["layer_kind"] or row["end_sample"] > kept["end_sample"]:
            kept = row
    summary["corrections_added"] += sum(item["status"] != "log" for item in new)


def _import_regions(conn, library, dataset, entry, local_runs, summary):
    manifest = {run.id: sha for sha, run in local_runs.items()}
    pool = defaultdict(list)
    for row in library.list_review_regions(dataset.id, active_only=False):
        pool[_region_key(dict(row, target_run=manifest.get(row["target_run_id"])))].append(row)
    for item in entry["review_regions"]:
        matched = pool[_region_key(item)]
        if matched:
            row = matched.pop(0)
            if (item["status"], item.get("retracted_at")) != (row["status"], row["retracted_at"]):
                conn.execute("UPDATE review_region SET status = ?, retracted_at = ? WHERE id = ?",
                             (item["status"], item.get("retracted_at"), row["id"]))
            summary["regions_existing"] += 1
            continue
        run = local_runs.get(item["target_run"])
        if run is None:                          # a review region is about one run; without it, it says nothing
            summary["regions_skipped"] += 1
            continue
        conn.execute(
            "INSERT INTO review_region (dataset_id, layer_kind, start_sample, end_sample, selection, scope,"
            " target_run_id, actor_name, created_at, status, retracted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (dataset.id, item["layer_kind"], item["start_sample"], item["end_sample"], item["selection"],
             item["scope"], run.id, item["actor_name"], item["created_at"], item["status"], item.get("retracted_at")))
        summary["regions_added"] += 1


def import_records(library, records):
    """Add the records of an exported file to the library; what is already there is skipped.

    All or nothing (one transaction). Returns counts; `datasets_unknown` lists the recordings this
    library has never seen (open them once, then import again), `runs_missing` and `regions_skipped`
    count what refers to runs that are not in this library (import the run package, then import again).
    """
    summary = {"datasets": 0, "datasets_unknown": [], "corrections_added": 0, "corrections_existing": 0,
               "corrections_conflicts": 0, "regions_added": 0, "regions_existing": 0, "regions_skipped": 0,
               "runs_updated": 0, "runs_missing": 0}
    foreign = records.get("library_id") != library.library_id
    with library.transaction() as conn:
        for entry in records["datasets"]:
            dataset = library.get_dataset(entry["fingerprint"])
            if dataset is None:
                summary["datasets_unknown"].append(entry.get("path") or entry["fingerprint"])
                continue
            summary["datasets"] += 1
            local_runs = {run.manifest_sha256: run for run in library.list_runs(dataset.fingerprint)}
            _import_runs(conn, entry, local_runs, summary)
            _import_corrections(conn, library, dataset, entry, local_runs, foreign, summary)
            _import_regions(conn, library, dataset, entry, local_runs, summary)
    return summary
