"""Run packages `npa-run-package/1`: read, validate and import (design doc section 5).

Nothing inside a package is executed. Only files named in manifest.json are read, and they must
resolve inside the package folder.
"""
import csv
import json
import os
import re
from dataclasses import dataclass, field

import numpy as np

from .fingerprint import bytes_sha256, file_sha256
from .store import UnsupportedDataset

FORMAT = "npa-run-package/1"
MAX_MANIFEST_BYTES = 1 << 20
MAX_ERRORS = 50
MAX_LAYERS = 32
MAX_EVENTS = 1_000_000
MAX_FEATURE_COLUMNS = 200
MAX_ARRAY_BYTES = 512 << 20
MAX_CODE_FILE_BYTES = 1 << 20
MAX_CODE_TOTAL_BYTES = 5 << 20
RESERVED_COLUMNS = ("start_sample", "end_sample", "key", "parent_key", "label", "rationale")
_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
_NUMBER = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$")
_INTEGER = re.compile(r"^-?(?:0|[1-9]\d*)$")


class PackageError(Exception):
    """The package failed validation. `errors` is a list of {file, where, message}."""

    def __init__(self, errors):
        self.errors = list(errors)
        first = self.errors[0] if self.errors else {"file": "", "where": "", "message": "invalid package"}
        super().__init__(f"{first['file']} {first['where']}: {first['message']} ({len(self.errors)} error(s))")


class ActorNotAllowed(Exception):
    """The declared actor kind may not use this ingest channel."""


class _Errors:
    def __init__(self):
        self.items = []

    def add(self, file, where, message):
        if len(self.items) < MAX_ERRORS:
            self.items.append({"file": file, "where": str(where), "message": message})

    def check(self):
        if self.items:
            raise PackageError(self.items)


@dataclass
class ValidatedPackage:
    package_dir: str
    manifest: dict
    manifest_sha256: str
    fingerprint: str
    dataset_path: str            # None when the dataset is already registered
    dataset_info: dict           # n_samples, sample_rate_hz, channel keys
    run: dict
    code: dict                   # None or {"sha256", "entry", "files": [...]}
    layers: list                 # dependency order
    warnings: list = field(default_factory=list)


def parse_feature(text):
    """CSV feature cell -> None (empty), int/float (JSON number grammar) or str."""
    if text is None or text == "":
        return None
    if _INTEGER.match(text):
        return int(text)
    if _NUMBER.match(text):
        return float(text)
    return text


def _inside(package_dir, relative):
    """Absolute path of a manifest-relative file, or None if it leaves the package folder."""
    if not isinstance(relative, str) or not relative or os.path.isabs(relative):
        return None
    root = os.path.realpath(package_dir)
    target = os.path.realpath(os.path.join(root, relative))
    if target != root and target.startswith(root + os.sep):
        return target
    return None


def code_snapshot_sha256(entry, files):
    canonical = json.dumps({"entry": entry, "files": [{"path": f["path"], "sha256": f["sha256"]}
                                                      for f in sorted(files, key=lambda f: f["path"])]},
                           sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return bytes_sha256(canonical.encode("utf-8"))


def _load_manifest(package_dir, errors):
    path = os.path.join(package_dir, "manifest.json")
    if not os.path.isdir(package_dir):
        errors.add("", "package", f"Not a folder: {package_dir}")
        errors.check()
    if not os.path.isfile(path):
        errors.add("manifest.json", "file", "manifest.json not found")
        errors.check()
    if os.path.getsize(path) > MAX_MANIFEST_BYTES:
        errors.add("manifest.json", "file", "manifest.json is larger than 1 MB")
        errors.check()
    with open(path, "rb") as handle:
        raw = handle.read()
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        errors.add("manifest.json", "file", f"Not valid UTF-8 JSON: {error}")
        errors.check()
    if not isinstance(manifest, dict):
        errors.add("manifest.json", "file", "The manifest must be a JSON object")
        errors.check()
    return manifest, bytes_sha256(raw)


def _check_dataset(manifest, library, errors):
    spec = manifest.get("dataset")
    if not isinstance(spec, dict):
        errors.add("manifest.json", "dataset", "Missing object")
        errors.check()
    fingerprint = spec.get("fingerprint")
    if not isinstance(fingerprint, str) or ":" not in fingerprint:
        errors.add("manifest.json", "dataset.fingerprint", "Missing or malformed fingerprint")
        errors.check()
    dataset = library.get_dataset(fingerprint)
    path = None
    if dataset is not None:
        info = {"n_samples": dataset.n_samples, "sample_rate_hz": dataset.sample_rate_hz,
                "channels": dataset.channel_keys()}
    else:
        path = spec.get("path")
        if not isinstance(path, str) or not os.path.isfile(path):
            errors.add("manifest.json", "dataset.path",
                       "The dataset is not registered and dataset.path does not point to a file")
            errors.check()
        try:
            actual, probed = library.probe(path)
        except UnsupportedDataset as error:
            errors.add("manifest.json", "dataset.path", str(error))
            errors.check()
        if actual != fingerprint:
            errors.add("manifest.json", "dataset.fingerprint",
                       f"The file at dataset.path has fingerprint {actual}")
            errors.check()
        info = {"n_samples": probed["n_samples"], "sample_rate_hz": probed["sample_rate_hz"],
                "channels": [c["key"] for c in probed["channels"]]}
    if spec.get("n_samples") != info["n_samples"]:
        errors.add("manifest.json", "dataset.n_samples",
                   f"Expected {info['n_samples']}, the manifest says {spec.get('n_samples')!r}")
    rate = spec.get("sample_rate_hz")
    if not isinstance(rate, (int, float)) or isinstance(rate, bool) or abs(rate - info["sample_rate_hz"]) > 1e-9 * info["sample_rate_hz"]:
        errors.add("manifest.json", "dataset.sample_rate_hz",
                   f"Expected {info['sample_rate_hz']}, the manifest says {rate!r}")
    n = info["n_samples"]
    input_range = spec.get("input_range", [0, n])
    if (not isinstance(input_range, list) or len(input_range) != 2
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in input_range)
            or not 0 <= input_range[0] < input_range[1] <= n):
        errors.add("manifest.json", "dataset.input_range", f"Must be [start, end) inside [0, {n}]")
        input_range = [0, n]
    channels = spec.get("channels")
    if not isinstance(channels, list) or not channels or not all(isinstance(c, str) for c in channels):
        errors.add("manifest.json", "dataset.channels", "Must list at least one channel key")
        channels = []
    for key in channels:
        if key not in info["channels"]:
            errors.add("manifest.json", "dataset.channels", f"Unknown channel: {key}")
    return fingerprint, dataset, path, info, input_range, channels


def _check_code(package_dir, manifest, errors):
    spec = manifest.get("code")
    if spec is None:
        return None
    if not isinstance(spec, dict) or not isinstance(spec.get("files"), list) or not spec["files"]:
        errors.add("manifest.json", "code", "Must be null or an object with a non-empty files list")
        return None
    entry = spec.get("entry")
    if entry is not None and not isinstance(entry, str):
        errors.add("manifest.json", "code.entry", "Must be a string")
        entry = None
    files, total, seen = [], 0, set()
    for i, item in enumerate(spec["files"]):
        where = f"code.files[{i}]"
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            errors.add("manifest.json", where, "Each entry needs a path")
            continue
        relative = item["path"]
        target = _inside(package_dir, relative)
        if target is None or not os.path.isfile(target):
            errors.add(relative, where, "File not found inside the package")
            continue
        if relative in seen:
            errors.add(relative, where, "Listed twice")
            continue
        seen.add(relative)
        size = os.path.getsize(target)
        if size > MAX_CODE_FILE_BYTES:
            errors.add(relative, where, "Code file is larger than 1 MB")
            continue
        with open(target, "rb") as handle:
            content = handle.read()
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            errors.add(relative, where, "Code file is not UTF-8 text")
            continue
        digest = bytes_sha256(content)
        if item.get("sha256") != digest:
            errors.add(relative, where, f"sha256 does not match the file (actual {digest})")
            continue
        total += size
        files.append({"path": relative, "sha256": digest, "bytes": size, "content": content})
    if total > MAX_CODE_TOTAL_BYTES:
        errors.add("manifest.json", "code.files", "Code files total more than 5 MB")
    return {"sha256": code_snapshot_sha256(entry, files), "entry": entry, "files": files}


def _read_intervals(package_dir, layer, n_samples, needs_key, errors):
    """Parse one interval CSV -> (events sorted by (start, end), keys set, overlap count)."""
    name = layer["file"]
    path = _inside(package_dir, name)
    events, keys = [], set()
    with open(path, "r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        try:
            header = next(reader)
        except StopIteration:
            errors.add(name, "line 1", "Empty file")
            return [], set(), 0
        except (UnicodeDecodeError, csv.Error) as error:
            errors.add(name, "line 1", f"Cannot read CSV: {error}")
            return [], set(), 0
        header = [h.strip() for h in header]
        if len(set(header)) != len(header):
            errors.add(name, "line 1", "Duplicate column names")
            return [], set(), 0
        for required in ("start_sample", "end_sample"):
            if required not in header:
                errors.add(name, "line 1", f"Missing column {required}")
        if needs_key and "key" not in header:
            errors.add(name, "line 1", "Column key is required because another layer uses this one as event_parent")
        if "parent_key" in header and not layer.get("event_parent"):
            errors.add(name, "line 1", "Column parent_key needs event_parent in the manifest")
        features = [h for h in header if h not in RESERVED_COLUMNS]
        if len(features) > MAX_FEATURE_COLUMNS:
            errors.add(name, "line 1", f"More than {MAX_FEATURE_COLUMNS} feature columns")
        if "start_sample" not in header or "end_sample" not in header:
            return [], set(), 0
        index = {h: i for i, h in enumerate(header)}
        try:
            for line, row in enumerate(reader, start=2):
                if not row:
                    continue
                if len(events) >= MAX_EVENTS:
                    errors.add(name, f"line {line}", f"More than {MAX_EVENTS} rows")
                    break
                if len(row) != len(header):
                    errors.add(name, f"line {line}", f"Expected {len(header)} cells, found {len(row)}")
                    continue
                start_text, end_text = row[index["start_sample"]].strip(), row[index["end_sample"]].strip()
                if not _INTEGER.match(start_text) or not _INTEGER.match(end_text):
                    errors.add(name, f"line {line}", "start_sample and end_sample must be integers")
                    continue
                start, end = int(start_text), int(end_text)
                if not 0 <= start < end <= n_samples:
                    errors.add(name, f"line {line}", f"[{start}, {end}) is not inside [0, {n_samples}]")
                    continue
                event = {"start_sample": start, "end_sample": end, "line": line,
                         "label": (row[index["label"]] or None) if "label" in index else None,
                         "key": (row[index["key"]] or None) if "key" in index else None,
                         "parent_key": (row[index["parent_key"]] or None) if "parent_key" in index else None,
                         "rationale": None,
                         "features": {h: parse_feature(row[index[h]]) for h in features}}
                if "rationale" in index and row[index["rationale"]]:
                    try:
                        rationale = json.loads(row[index["rationale"]])
                    except ValueError:
                        rationale = None
                    if not isinstance(rationale, dict):
                        errors.add(name, f"line {line}", "rationale must be a JSON object")
                        continue
                    event["rationale"] = rationale
                if "key" in index:
                    if event["key"] is None:
                        if needs_key:
                            errors.add(name, f"line {line}", "Empty key")
                            continue
                    elif event["key"] in keys:
                        errors.add(name, f"line {line}", f"Duplicate key {event['key']}")
                        continue
                    else:
                        keys.add(event["key"])
                events.append(event)
        except (UnicodeDecodeError, csv.Error) as error:
            errors.add(name, "file", f"Cannot read CSV: {error}")
    events.sort(key=lambda e: (e["start_sample"], e["end_sample"]))
    overlaps, reach = 0, -1
    for event in events:
        if event["start_sample"] < reach:
            overlaps += 1
        reach = max(reach, event["end_sample"])
    return events, keys, overlaps


def _read_array(package_dir, layer, n_samples, errors):
    """Validate one array NPZ -> summary dict (the file itself is copied on import)."""
    name = layer["file"]
    path = _inside(package_dir, name)
    if os.path.getsize(path) > MAX_ARRAY_BYTES:
        errors.add(name, "file", "Array file is larger than 512 MB")
        return None
    try:
        data = np.load(path, allow_pickle=False)
    except Exception as error:
        errors.add(name, "file", f"Cannot read NPZ: {error}")
        return None
    with data:
        if not hasattr(data, "files") or "start_sample" not in data.files or "step" not in data.files:
            errors.add(name, "file", "Needs arrays start_sample and step")
            return None
        try:
            starts, steps = data["start_sample"], data["step"]
        except Exception as error:
            errors.add(name, "file", f"Cannot read NPZ: {error}")
            return None
        if (starts.ndim != 1 or steps.shape != starts.shape or len(starts) == 0
                or starts.dtype.kind not in "iu" or steps.dtype.kind not in "iu"):
            errors.add(name, "start_sample/step", "Must be integer arrays of the same length (K >= 1)")
            return None
        n_points, lo, hi, previous_last = 0, np.inf, -np.inf, -1
        for k in range(len(starts)):
            key = f"values_{k}"
            if key not in data.files:
                errors.add(name, key, "Missing")
                return None
            try:
                values = data[key]
            except Exception as error:
                errors.add(name, key, f"Cannot read: {error}")
                return None
            if values.ndim != 1 or values.dtype not in (np.float32, np.float64) or len(values) == 0:
                errors.add(name, key, "Must be a non-empty 1-D float32 or float64 array")
                return None
            start, step = int(starts[k]), int(steps[k])
            last = start + (len(values) - 1) * step
            if step < 1 or start < 0 or last >= n_samples:
                errors.add(name, key, f"Segment (start {start}, step {step}, {len(values)} points) is outside [0, {n_samples})")
                return None
            if start <= previous_last:
                errors.add(name, key, "Segments must be sorted by start_sample and must not overlap")
                return None
            previous_last = last
            n_points += len(values)
            finite = values[np.isfinite(values)]
            if finite.size:
                lo, hi = min(lo, float(finite.min())), max(hi, float(finite.max()))
    return {"n_segments": int(len(starts)), "n_points": int(n_points),
            "min": None if lo == np.inf else lo, "max": None if hi == -np.inf else hi}


def _order_layers(layers, errors):
    """Topological order by depends_on and event_parent; reports cycles."""
    by_name = {layer["name"]: layer for layer in layers}
    order, state = [], {}

    def visit(name, trail):
        if state.get(name) == 2:
            return
        if state.get(name) == 1:
            errors.add("manifest.json", f"layers[{name}]", "Dependency cycle: " + " -> ".join(trail + [name]))
            return
        state[name] = 1
        layer = by_name[name]
        for dep in list(layer.get("depends_on") or []) + ([layer["event_parent"]] if layer.get("event_parent") else []):
            if dep in by_name:
                visit(dep, trail + [name])
        state[name] = 2
        order.append(layer)

    for layer in layers:
        visit(layer["name"], [])
    return order


def validate_package(package_dir, library, *, ingest_channel="http"):
    """Check everything in design doc 5.1-5.4 and return a ValidatedPackage, or raise PackageError."""
    package_dir = os.path.abspath(package_dir)
    errors = _Errors()
    manifest, manifest_sha = _load_manifest(package_dir, errors)
    if manifest.get("format") != FORMAT:
        errors.add("manifest.json", "format", f"Must be {FORMAT}")
        errors.check()
    title = manifest.get("title")
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 80:
        errors.add("manifest.json", "title", "Must be 1-80 characters")
    fingerprint, dataset, dataset_path, info, input_range, channels = _check_dataset(manifest, library, errors)
    n_samples = info["n_samples"]

    execution = manifest.get("execution")
    mode = execution.get("mode") if isinstance(execution, dict) else None
    if mode not in ("external", "imported"):
        errors.add("manifest.json", "execution.mode", "Must be external or imported")
    executed_at = execution.get("executed_at") if isinstance(execution, dict) else None
    if executed_at is not None and not isinstance(executed_at, str):
        errors.add("manifest.json", "execution.executed_at", "Must be a string")
    actor = manifest.get("actor")
    actor_kind = actor.get("kind") if isinstance(actor, dict) else None
    actor_name = actor.get("name") if isinstance(actor, dict) else None
    if actor_kind not in ("ai", "script", "user"):
        errors.add("manifest.json", "actor.kind", "Must be ai, script or user")
    if not isinstance(actor_name, str) or not actor_name.strip():
        errors.add("manifest.json", "actor.name", "Missing")
    if ingest_channel == "http" and actor_kind == "user":
        raise ActorNotAllowed("actor.kind 'user' is not accepted through the local interface")
    based_on = manifest.get("based_on_run")
    if based_on is not None:
        base = library.get_run(based_on) if isinstance(based_on, str) else None
        if base is None or dataset is None or base.dataset_id != dataset.id:
            errors.add("manifest.json", "based_on_run", "Not a run of this dataset in the library")
    params = manifest.get("params")
    if not isinstance(params, dict):
        errors.add("manifest.json", "params", "Must be a JSON object (may be {})")
    env = manifest.get("env")
    if env is not None and not isinstance(env, dict):
        errors.add("manifest.json", "env", "Must be null or an object")
    note = manifest.get("note")
    if note is not None and not isinstance(note, dict):
        errors.add("manifest.json", "note", "Must be null or an object")
    code = _check_code(package_dir, manifest, errors)

    specs = manifest.get("layers")
    if not isinstance(specs, list) or not specs:
        errors.add("manifest.json", "layers", "At least one layer is required")
        errors.check()
    if len(specs) > MAX_LAYERS:
        errors.add("manifest.json", "layers", f"More than {MAX_LAYERS} layers")
        errors.check()
    layers, names = [], set()
    for i, spec in enumerate(specs):
        where = f"layers[{i}]"
        if not isinstance(spec, dict):
            errors.add("manifest.json", where, "Must be an object")
            continue
        name = spec.get("name")
        if not isinstance(name, str) or not _NAME.match(name):
            errors.add("manifest.json", f"{where}.name", "Letters, digits, _ and - only")
            continue
        if name in names:
            errors.add("manifest.json", f"{where}.name", f"Duplicate layer name {name}")
            continue
        names.add(name)
        where = f"layers[{name}]"
        ok = True
        if spec.get("storage") not in ("interval", "array"):
            errors.add("manifest.json", f"{where}.storage", "Must be interval or array")
            ok = False
        if not isinstance(spec.get("kind"), str) or not spec["kind"].strip():
            errors.add("manifest.json", f"{where}.kind", "Missing")
            ok = False
        target = _inside(package_dir, spec.get("file"))
        if target is None or not os.path.isfile(target):
            errors.add("manifest.json", f"{where}.file", "File not found inside the package")
            ok = False
        channel = spec.get("channel")
        if channel is not None and channel not in info["channels"]:
            errors.add("manifest.json", f"{where}.channel", f"Unknown channel: {channel}")
            ok = False
        if spec.get("storage") == "array" and channel is None:
            errors.add("manifest.json", f"{where}.channel", "Array layers need a channel")
            ok = False
        unit = spec.get("unit")
        if unit is not None and not isinstance(unit, str):
            errors.add("manifest.json", f"{where}.unit", "Must be a string")
            ok = False
        for key in ("depends_on", "depends_on_existing"):
            value = spec.get(key, [])
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                errors.add("manifest.json", f"{where}.{key}", "Must be a list of strings")
                ok = False
        if ok:
            layers.append({"name": name, "storage": spec["storage"], "kind": spec["kind"].strip(),
                           "file": spec["file"], "channel": channel, "unit": unit,
                           "depends_on": list(spec.get("depends_on", [])),
                           "depends_on_existing": list(spec.get("depends_on_existing", [])),
                           "event_parent": spec.get("event_parent")})
    errors.check()

    by_name = {layer["name"]: layer for layer in layers}
    for layer in layers:
        where = f"layers[{layer['name']}]"
        for dep in layer["depends_on"]:
            if dep not in by_name or dep == layer["name"]:
                errors.add("manifest.json", f"{where}.depends_on", f"No other layer named {dep} in this package")
        for existing in layer["depends_on_existing"]:
            owner = library.layer_dataset(existing)
            if owner is None or dataset is None or owner.id != dataset.id:
                errors.add("manifest.json", f"{where}.depends_on_existing", f"{existing} is not a layer of this dataset")
        parent = layer["event_parent"]
        if parent is not None:
            if layer["storage"] != "interval":
                errors.add("manifest.json", f"{where}.event_parent", "Only interval layers can have event_parent")
            elif parent == layer["name"] or parent not in by_name or by_name[parent]["storage"] != "interval":
                errors.add("manifest.json", f"{where}.event_parent", f"No other interval layer named {parent} in this package")
    errors.check()
    ordered = _order_layers(layers, errors)
    errors.check()

    parents_needed = {layer["event_parent"] for layer in layers if layer["event_parent"]}
    warnings, keys_by_layer = [], {}
    for layer in ordered:
        if layer["storage"] == "interval":
            events, keys, overlaps = _read_intervals(package_dir, layer, n_samples,
                                                     layer["name"] in parents_needed, errors)
            keys_by_layer[layer["name"]] = keys
            if layer["event_parent"]:
                parent_keys = keys_by_layer.get(layer["event_parent"], set())
                for event in events:
                    if event["parent_key"] is not None and event["parent_key"] not in parent_keys:
                        errors.add(layer["file"], f"line {event['line']}",
                                   f"parent_key {event['parent_key']} not found in layer {layer['event_parent']}")
            if overlaps:
                warnings.append(f"{layer['file']}: {overlaps} event(s) overlap an earlier event")
            counts = {}
            for event in events:
                if event["label"] is not None:
                    counts[event["label"]] = counts.get(event["label"], 0) + 1
            layer["events"] = events
            layer["summary"] = {"n_events": len(events), "label_counts": counts,
                                "first_sample": events[0]["start_sample"] if events else None,
                                "last_sample": max(e["end_sample"] for e in events) if events else None}
        else:
            summary = _read_array(package_dir, layer, n_samples, errors)
            layer["summary"] = summary or {}
            layer["array_source"] = _inside(package_dir, layer["file"])
            if summary is not None:
                layer["array_sha256"] = file_sha256(layer["array_source"]).split(":", 1)[1]
    errors.check()

    reproducible = bool(code and code.get("entry") and isinstance(params, dict) and env)
    run = {"title": title.strip(), "input_start_sample": input_range[0], "input_end_sample": input_range[1],
           "channels": channels, "params": params, "overrides": manifest.get("overrides"), "env": env,
           "execution_mode": mode, "actor_kind": actor_kind, "actor_name": actor_name.strip(),
           "ingest_channel": ingest_channel, "executed_at": executed_at, "based_on_run_id": based_on,
           "reproducible": reproducible, "note": note, "manifest_sha256": manifest_sha}
    return ValidatedPackage(package_dir=package_dir, manifest=manifest, manifest_sha256=manifest_sha,
                            fingerprint=fingerprint, dataset_path=dataset_path, dataset_info=info, run=run,
                            code=code, layers=ordered, warnings=warnings)


def _layer_result(layer, layer_id):
    out = {"name": layer["name"], "layer_id": layer_id}
    if layer["storage"] == "interval":
        out["n_events"] = layer["summary"]["n_events"]
    else:
        out["n_points"] = layer["summary"].get("n_points")
    return out


def import_package(package_dir, library, *, ingest_channel="http", dry_run=False):
    """Validate and store one run package. Returns the result described in design doc 6.2 (push_run).

    Pushing the same manifest for the same dataset twice returns the existing run
    (`already_existed = True`) and writes nothing.
    """
    package = validate_package(package_dir, library, ingest_channel=ingest_channel)
    dataset = library.get_dataset(package.fingerprint)
    existing = library.find_run(dataset.id, package.manifest_sha256) if dataset is not None else None
    if existing is not None:
        ids = {layer.name: layer.id for layer in existing.layers}
        return {"run_id": existing.id, "already_existed": True, "dataset": package.fingerprint,
                "reproducible": existing.reproducible,
                "layers": [_layer_result(layer, ids.get(layer["name"])) for layer in package.layers],
                "warnings": package.warnings}
    if dry_run:
        return {"run_id": None, "already_existed": False, "dataset": package.fingerprint,
                "reproducible": package.run["reproducible"],
                "layers": [_layer_result(layer, None) for layer in package.layers],
                "warnings": package.warnings}
    if dataset is None:
        dataset = library.register_dataset(package.dataset_path)
    run_id, layer_ids = library.add_run(dataset.id, package.run, package.code, package.layers)
    return {"run_id": run_id, "already_existed": False, "dataset": package.fingerprint,
            "reproducible": package.run["reproducible"],
            "layers": [_layer_result(layer, layer_ids[layer["name"]]) for layer in package.layers],
            "warnings": package.warnings}
