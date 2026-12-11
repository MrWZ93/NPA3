#!/usr/bin/env python3
"""Convert one file's output of the alamethicin event pipeline into an NPA run package.

    python tools/ala_to_run_package.py <analysis>/by_file/0072 <0072-....tdms> <output folder>

External tool: NPA never imports it. It only reads its inputs (the TDMS is opened for metadata and
hashed; nothing is written next to the data) and writes the package into <output folder>.

Positions come from 1_events/state.npz (integer file samples). The CSV times are used as a check:
any event whose CSV time does not convert to the same sample aborts the conversion.
Layer mapping: design doc 5.5.
"""
import argparse
import ast
import csv
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone

import numpy as np

CURRENT, COMMAND = "Raw/Membrane Current", "Command/Voltage Command"
DECIMATION = 50                      # ala_stage1.DEC: baseline stored every 50 samples
SKIP_FEATURES = {"file", "start_s", "end_s"}


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def literal_dict(path, name):
    """Value of a module-level `name = dict(...)` / `name = {...}` assignment, without running the file."""
    try:
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            value = node.value
            try:
                if isinstance(value, ast.Call) and getattr(value.func, "id", None) == "dict" and not value.args:
                    return {kw.arg: ast.literal_eval(kw.value) for kw in value.keywords}
                return ast.literal_eval(value)
            except (ValueError, SyntaxError):
                return None
    return None


def to_sample(time_s, fs):
    return int(round(float(time_s) * fs))


def check(condition, message):
    if not condition:
        raise SystemExit(f"Conversion aborted: {message}")


def feature_columns(tables):
    """Union of the columns of several per-event tables, first table wins, without positional columns."""
    columns = []
    for rows in tables:
        for name in (rows[0].keys() if rows else ()):
            if name not in SKIP_FEATURES and name not in columns:
                columns.append(name)
    return columns


def convert(by_file_dir, tdms_path, out_dir, title=None, recorded_path=None):
    from nptdms import TdmsFile

    by_file_dir = os.path.abspath(by_file_dir)
    file_id = os.path.basename(by_file_dir.rstrip(os.sep))
    code_dir = os.path.join(os.path.dirname(os.path.dirname(by_file_dir)), "code")
    path = lambda *parts: os.path.join(by_file_dir, *parts)

    state = np.load(path("1_events", "state.npz"))
    traces = np.load(path("1_events", "traces_clean.npz"))
    fs = float(state["fs"])
    epochs = sorted(int(key[2:-5]) for key in state.files if key.endswith("_meta"))
    meta = {ep: state[f"ep{ep}_meta"] for ep in epochs}          # [V, a2, n, sigma_fast, sigma_slow, step]

    tdms = TdmsFile.read_metadata(tdms_path)
    n_samples = len(tdms["Raw"]["Membrane Current"])
    check(abs(float(tdms.properties["sample_rate"]) - fs) < 1e-9, "sample rate of the TDMS differs from state.npz")
    check(not json.loads(tdms.properties.get("gaps_json", "[]") or "[]"),
          "the recording has gaps; the pipeline's sample positions assume none")

    os.makedirs(os.path.join(out_dir, "code"), exist_ok=True)

    # ---- epochs
    epoch_rows = {int(r["epoch"]): r for r in read_csv(path("1_events", "epochs.csv"))}
    epoch_features = [c for c in next(iter(epoch_rows.values())).keys() if c not in ("file", "epoch")]
    rows = []
    for ep in epochs:
        voltage, a2, n = int(meta[ep][0]), int(meta[ep][1]), int(meta[ep][2])
        check(a2 + n <= n_samples, f"epoch {ep} ends after the recording")
        check(abs(float(epoch_rows[ep]["t_start_s"]) * fs - a2) <= 5, f"epoch {ep}: epochs.csv disagrees with state.npz")
        rows.append([a2, a2 + n, f"ep{ep}", f"{voltage:+d} mV", ep] + [epoch_rows[ep][c] for c in epoch_features])
    write_csv(os.path.join(out_dir, "epochs.csv"), ["start_sample", "end_sample", "key", "label", "epoch"] + epoch_features, rows)

    # ---- baseline and cleaned trace
    starts = np.array([int(meta[ep][1]) for ep in epochs], dtype=np.int64)
    for ep in epochs:
        check(len(traces[f"ep{ep}_xc"]) == int(meta[ep][2]), f"epoch {ep}: cleaned trace length differs from state.npz")
    np.savez(os.path.join(out_dir, "baseline.npz"), start_sample=starts,
             step=np.full(len(epochs), DECIMATION, dtype=np.int64),
             **{f"values_{k}": traces[f"ep{ep}_base"].astype(np.float32) for k, ep in enumerate(epochs)})
    np.savez(os.path.join(out_dir, "cleaned.npz"), start_sample=starts, step=np.ones(len(epochs), dtype=np.int64),
             **{f"values_{k}": traces[f"ep{ep}_xc"].astype(np.float32) for k, ep in enumerate(epochs)})

    # ---- events
    def keyed(rel):
        return {(int(r["epoch"]), int(r["event"])): r for r in read_csv(path(*rel))}

    base_rows = read_csv(path("1_events", "events.csv"))
    tables = [keyed(("2_features", "events_features.csv")), keyed(("3_steps", "events_shape.csv")),
              keyed(("4_levels", "events_levels.csv")), keyed(("5_classified", "events_classified.csv"))]
    classified = tables[3]
    columns = feature_columns([list(t.values()) for t in tables])
    columns = [c for c in columns if c != "signal_type"]
    rows, n_events = [], 0
    for ep in epochs:
        a2, s, e = int(meta[ep][1]), state[f"ep{ep}_s"], state[f"ep{ep}_e"]
        mine = [r for r in base_rows if int(r["epoch"]) == ep]
        check(len(mine) == len(s), f"epoch {ep}: events.csv has {len(mine)} rows, state.npz has {len(s)} events")
        for j, row in enumerate(mine):
            event = int(row["event"])
            start, end = a2 + int(s[j]), a2 + int(e[j])
            check(event == j + 1 and to_sample(row["start_s"], fs) == start and to_sample(row["end_s"], fs) == end,
                  f"epoch {ep} event {event}: CSV time does not match state.npz")
            merged = {}
            for table in tables:
                for name, value in table.get((ep, event), {}).items():
                    merged.setdefault(name, value)
            final = classified.get((ep, event), {})
            rationale = {"rule": "family = class_final x shape; top_level by family (README stage 3)",
                         "values": {k: final.get(k, "") for k in ("class_final", "shape", "family", "top_level",
                                                                    "filter_tier", "usable", "flags")}}
            rows.append([start, end, f"ep{ep}/ev{event}", f"ep{ep}", final.get("signal_type", ""),
                         json.dumps(rationale, ensure_ascii=False)] + [merged.get(c, "") for c in columns])
            n_events += 1
    write_csv(os.path.join(out_dir, "events.csv"),
              ["start_sample", "end_sample", "key", "parent_key", "label", "rationale"] + columns, rows)

    # ---- sub-events
    sub_rows = read_csv(path("2_features", "subevents_features.csv"))
    columns = feature_columns([sub_rows])
    rows = []
    for ep in epochs:
        a2, s2, e2, parent = int(meta[ep][1]), state[f"ep{ep}_s2"], state[f"ep{ep}_e2"], state[f"ep{ep}_parent"]
        mine = [r for r in sub_rows if int(r["epoch"]) == ep]
        check(len(mine) == len(s2), f"epoch {ep}: subevents table has {len(mine)} rows, state.npz has {len(s2)}")
        for j, row in enumerate(mine):
            start, end = a2 + int(s2[j]), a2 + int(e2[j])
            event = int(parent[j]) + 1
            check(int(row["event"]) == event and to_sample(row["start_s"], fs) == start and to_sample(row["end_s"], fs) == end,
                  f"epoch {ep} sub-event {j + 1}: CSV does not match state.npz")
            rows.append([start, end, f"ep{ep}/ev{event}/sub{int(row['sub'])}", f"ep{ep}/ev{event}"] + [row.get(c, "") for c in columns])
    write_csv(os.path.join(out_dir, "subevents.csv"), ["start_sample", "end_sample", "key", "parent_key"] + columns, rows)
    n_sub = len(rows)

    # ---- fitted segments (+ level labels where the pipeline assigned one)
    levels = {(int(r["epoch"]), int(r["event"]), int(r["seg"])): r for r in read_csv(path("4_levels", "segments_levels.csv"))}
    rows = []
    for row in read_csv(path("3_steps", "steps.csv")):
        ep, event, seg = int(row["epoch"]), int(row["event"]), int(row["seg"])
        start = to_sample(row["start_s"], fs)
        length = float(row["dur_ms"]) * fs / 1000.0
        check(abs(float(row["start_s"]) * fs - start) < 1e-3 and abs(length - round(length)) < 1e-3 and round(length) >= 1,
              f"epoch {ep} event {event} segment {seg}: not a whole number of samples")
        level = levels.get((ep, event, seg), {})
        rows.append([start, start + int(round(length)), f"ep{ep}/ev{event}/seg{seg}", f"ep{ep}/ev{event}",
                     level.get("level", ""), ep, row["voltage_mV"], event, seg, row["mean_pA"], row["mean_pS"],
                     row["inside"], level.get("is_plateau", "")])
    write_csv(os.path.join(out_dir, "segments.csv"),
              ["start_sample", "end_sample", "key", "parent_key", "label", "epoch", "voltage_mV", "event", "seg",
               "mean_pA", "mean_pS", "inside", "is_plateau"], rows)
    n_seg = len(rows)

    # ---- code snapshot and parameters
    code_files, params = [], {}
    for name in sorted(os.listdir(code_dir)) if os.path.isdir(code_dir) else []:
        if name.endswith(".py") and not name.startswith("."):
            shutil.copyfile(os.path.join(code_dir, name), os.path.join(out_dir, "code", name))
            code_files.append({"path": f"code/{name}", "sha256": sha256_file(os.path.join(out_dir, "code", name))})
    for module, variable in (("ala_stage1", "P"), ("ala_stage2b", "Q"), ("ala_stage2c", "C")):
        value = literal_dict(os.path.join(code_dir, module + ".py"), variable)
        if isinstance(value, dict):
            params[f"{module}.{variable}"] = value
    executed = datetime.fromtimestamp(os.path.getmtime(path("5_classified", "events_classified.csv")), timezone.utc)

    manifest = {
        "format": "npa-run-package/1",
        "title": title or f"ala pipeline v1 ({file_id}, imported)",
        "dataset": {"fingerprint": "file-sha256:" + sha256_file(tdms_path), "path": recorded_path or os.path.abspath(tdms_path),
                    "n_samples": int(n_samples), "sample_rate_hz": fs, "input_range": [0, int(n_samples)],
                    "channels": [CURRENT, COMMAND]},
        "execution": {"mode": "imported", "executed_at": executed.isoformat(timespec="seconds")},
        "actor": {"kind": "ai", "name": "Claude (alamethicin_event_analysis)"},
        "based_on_run": None,
        "code": {"entry": "python3 run_all.py <analysis_dir> [--figs] <file.tdms>", "files": code_files} if code_files else None,
        "params": params, "overrides": None,
        "env": None,                    # 当时的 Python 和依赖版本没有记录，所以这次运行标为不可复现
        "note": {"what": "Existing results of the alamethicin event pipeline, converted without recomputation.",
                 "why": "Reference run for NPA4 phase 1.",
                 "tests": f"{n_events} events, {n_sub} sub-events and {n_seg} fitted segments match state.npz sample for sample."},
        "layers": [
            {"name": "epochs", "storage": "interval", "kind": "voltage_epoch", "channel": COMMAND, "file": "epochs.csv"},
            {"name": "baseline", "storage": "array", "kind": "baseline", "unit": "pA", "channel": CURRENT,
             "depends_on": ["epochs"], "file": "baseline.npz"},
            {"name": "cleaned", "storage": "array", "kind": "cleaned_trace", "unit": "pA", "channel": CURRENT,
             "depends_on": ["baseline"], "file": "cleaned.npz"},
            {"name": "events", "storage": "interval", "kind": "event", "channel": CURRENT,
             "depends_on": ["cleaned"], "event_parent": "epochs", "file": "events.csv"},
            {"name": "subevents", "storage": "interval", "kind": "subevent", "channel": CURRENT,
             "depends_on": ["cleaned"], "event_parent": "events", "file": "subevents.csv"},
            {"name": "segments", "storage": "interval", "kind": "segment", "channel": CURRENT,
             "depends_on": ["events"], "event_parent": "events", "file": "segments.csv"},
        ],
    }
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
    return {"epochs": len(epochs), "events": n_events, "subevents": n_sub, "segments": n_seg,
            "fingerprint": manifest["dataset"]["fingerprint"], "package": os.path.abspath(out_dir)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("by_file_dir", help="<analysis>/by_file/<id> folder of the pipeline output")
    parser.add_argument("tdms", help="the original TDMS recording (opened read-only)")
    parser.add_argument("out_dir", help="folder to write the run package into")
    parser.add_argument("--title", default=None)
    parser.add_argument("--recorded-path", default=None,
                        help="path of the TDMS on the computer running NPA, written into the manifest "
                             "(when this script sees the file under a different path)")
    args = parser.parse_args(argv)
    summary = convert(args.by_file_dir, args.tdms, args.out_dir, args.title, args.recorded_path)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
