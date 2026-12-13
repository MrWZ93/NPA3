"""Service layer shared by the GUI and the local interface (design doc 6.1-6.3).

Everything reachable from the local interface is listed in Service.METHODS. There is no method
to confirm, delete, correct or review anything: those belong to the GUI, and the actor kind of a
call arriving over the local interface is never "user".
"""
import base64
import os
import threading
import time

import numpy as np

from core import result_events
from core.analysis import corrections, lda_file, matching, records, review, trace_tools
from core.analysis.corrections import EditError
from core.analysis.exchange import ActorNotAllowed, PackageError, import_package
from core.analysis.store import UnsupportedDataset

API_VERSION = 1
MAX_RANGE_SAMPLES = 50_000_000
MAX_CHANNELS = 4
MAX_IMAGE_LAYERS = 8
HTTP_ACTOR_KINDS = ("ai", "script")


class ApiError(Exception):
    def __init__(self, code, message, http_status=400, details=None):
        super().__init__(message)
        self.code, self.message, self.http_status, self.details = code, message, http_status, details or {}

    def to_dict(self):
        return {"code": self.code, "message": self.message, "details": self.details}


def invalid(message, **details):
    return ApiError("invalid_argument", message, 400, details)


def not_found(what, message):
    return ApiError("not_found", message, 404, {"what": what})


class FocusSnapshot:
    """What the Spikes Detector currently shows. Written by the GUI thread, read by request threads."""

    def __init__(self):
        self._lock = threading.Lock()
        self._open_file = None

    def set(self, open_file):
        with self._lock:
            self._open_file = None if open_file is None else dict(open_file)

    def update(self, **changes):
        with self._lock:
            if self._open_file is not None:
                self._open_file.update(changes)

    def get(self):
        with self._lock:
            return None if self._open_file is None else dict(self._open_file)


def _integer(params, name, required=True, default=None):
    value = params.get(name, default)
    if value is None:
        if required:
            raise invalid(f"Missing parameter: {name}", parameter=name)
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise invalid(f"{name} must be an integer", parameter=name)
    return value


def _string(params, name, required=True):
    value = params.get(name)
    if value is None:
        if required:
            raise invalid(f"Missing parameter: {name}", parameter=name)
        return None
    if not isinstance(value, str) or not value:
        raise invalid(f"{name} must be a non-empty string", parameter=name)
    return value


def _string_list(params, name, required=False, max_items=None):
    value = params.get(name)
    if value is None:
        if required:
            raise invalid(f"Missing parameter: {name}", parameter=name)
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise invalid(f"{name} must be a list of strings", parameter=name)
    if max_items is not None and len(value) > max_items:
        raise ApiError("too_large", f"{name} accepts at most {max_items} items", 413, {"parameter": name})
    return value


class Service:
    METHODS = ("get_focus", "get_dataset_info", "get_trace", "get_trace_image", "get_stats", "list_runs",
               "query_events", "get_event", "push_run", "navigate",
               "list_corrections", "check_run", "compare_layers", "list_review_regions")     # 第 2 期：只读

    def __init__(self, library, npa_version=""):
        self.library = library
        self.npa_version = npa_version
        self.focus = FocusSnapshot()
        self.navigate_handler = None       # callable(dict); must be safe to call from any thread
        self.on_run_added = None           # callable(dict); notifies the GUI, any thread
        self.on_activity = None            # callable(dict); Qt receiver queues onto the GUI thread
        self._activity_lock = threading.Lock()
        self._last_activity = None
        self._corrections_read = {}

    # ------------------------------------------------------------ dispatch
    def call(self, method, params, actor_kind="script", actor_name=""):
        """Entry point of the local interface. `actor_kind` can never be "user" here."""
        if method not in self.METHODS:
            raise not_found("method", f"Unknown method: {method}")
        if actor_kind not in HTTP_ACTOR_KINDS:
            raise ApiError("actor_not_allowed", "The local interface only accepts actor kinds ai and script", 403)
        if not isinstance(params, dict):
            raise invalid("The request body must be a JSON object")
        started = time.time()
        activity = {"actor_name": actor_name or actor_kind, "method": method, "time": started}
        with self._activity_lock:
            self._last_activity = activity
        if self.on_activity is not None:
            self.on_activity(dict(activity))
        result = getattr(self, method)(params, actor_kind=actor_kind, actor_name=actor_name)
        dataset = None
        if method == "list_corrections":
            dataset = self.library.get_dataset(params["dataset"])
        elif method == "check_run":
            dataset = self.library.run_dataset(params["run_id"])
        elif method == "get_event" and result.get("corrections"):
            event = self.library.get_event(params["event_id"])
            dataset = self.library.layer_dataset(event.layer_id) if event else None
        with self._activity_lock:
            if dataset is not None:
                self._corrections_read[dataset.fingerprint] = max(started, self._corrections_read.get(dataset.fingerprint, 0))
        if dataset is not None and self.on_activity is not None:
            self.on_activity(dict(activity))
        return result

    def activity(self, dataset=None):
        with self._activity_lock:
            return {"last": dict(self._last_activity) if self._last_activity else None,
                    "corrections_read": self._corrections_read.get(dataset)}

    # ------------------------------------------------------------ helpers
    def _dataset(self, params):
        fingerprint = _string(params, "dataset")
        dataset = self.library.get_dataset(fingerprint)
        if dataset is None:
            raise not_found("dataset", f"Unknown dataset: {fingerprint}")
        return dataset

    def _path(self, dataset):
        path = self.library.dataset_path(dataset.fingerprint)
        if path is None:
            raise ApiError("dataset_unavailable", "The data file is not at its recorded location, or has changed", 409,
                           {"last_known_path": self.library.last_known_path(dataset.fingerprint)})
        return path

    @staticmethod
    def _range(params, dataset, max_samples=MAX_RANGE_SAMPLES):
        start, end = _integer(params, "start_sample"), _integer(params, "end_sample")
        if not 0 <= start < end <= dataset.n_samples:
            raise ApiError("range_out_of_bounds", f"[{start}, {end}) is not inside [0, {dataset.n_samples}]", 400,
                           {"n_samples": dataset.n_samples})
        if end - start > max_samples:
            raise ApiError("too_large", f"At most {max_samples} samples per call", 413, {"max_samples": max_samples})
        return start, end

    @staticmethod
    def _channels(params, dataset, name="channels"):
        keys = _string_list(params, name, required=True, max_items=MAX_CHANNELS)
        if not keys:
            raise invalid(f"{name} must name at least one channel", parameter=name)
        for key in keys:
            if dataset.channel(key) is None:
                raise invalid(f"Unknown channel: {key}", parameter=name, channels=dataset.channel_keys())
        return keys

    def _layer(self, layer_id, dataset=None):
        layer = self.library.get_layer(layer_id)
        if layer is None:
            raise not_found("layer", f"Unknown layer: {layer_id}")
        if dataset is not None:
            owner = self.library.layer_dataset(layer_id)
            if owner is None or owner.id != dataset.id:
                raise invalid(f"Layer {layer_id} belongs to another dataset", parameter="layers")
        return layer

    def _times(self, dataset, samples):
        return lda_file.sample_to_time(samples, dataset.sample_rate_hz, dataset.time_base)

    # ------------------------------------------------------------ context
    def get_focus(self, params=None, **actor):
        return {"npa_version": self.npa_version, "api_version": API_VERSION,
                "library_id": self.library.library_id, "open_file": self.focus.get()}

    def get_dataset_info(self, params, **actor):
        dataset = self._dataset(params)
        path = self.library.dataset_path(dataset.fingerprint)
        meta = dataset.metadata
        protocol = []
        for item in meta.get("protocols", []) or []:
            segments = [{"type": s.get("type"), **{k: v for k, v in (s.get("params") or {}).items()}}
                        for s in item.get("segments", []) or []]
            for segment in segments:
                if "duration" in segment:
                    segment["duration_s"] = segment.pop("duration")
            protocol.append({"name": item.get("name"), "kind": item.get("kind"), "segments": segments})
        source = None
        if dataset.source_fingerprint:
            source = {"dataset": dataset.source_fingerprint, "offset_samples": dataset.source_offset_samples}
        return {"dataset": dataset.fingerprint, "file_type": dataset.file_type,
                "path": path or self.library.last_known_path(dataset.fingerprint), "available": path is not None,
                "byte_size": dataset.byte_size, "n_samples": dataset.n_samples,
                "sample_rate_hz": dataset.sample_rate_hz, "duration_s": dataset.n_samples / dataset.sample_rate_hz,
                "channels": [{k: c[k] for k in ("key", "role", "unit", "scale", "offset")} for c in dataset.channels],
                "time_base": {"gaps": dataset.time_base.get("gaps", [])},
                "recording": {k: meta.get(k) for k in ("created", "app_version", "protocol_name", "trial_label",
                                                        "file_status", "integrity")},
                "amplifier": meta.get("amplifier", {}), "protocol": protocol,
                "experiment": meta.get("experiment", {}), "source": source}

    # ------------------------------------------------------------ data
    def get_trace(self, params, **actor):
        dataset = self._dataset(params)
        keys = self._channels(params, dataset)
        start, end = self._range(params, dataset)
        max_points = _integer(params, "max_points", required=False, default=2000)
        if not 1 <= max_points <= 20000:
            raise invalid("max_points must be between 1 and 20000", parameter="max_points")
        path = self._path(dataset)
        channels, shape = {}, None
        for key in keys:
            binned = trace_tools.bin_trace(lda_file.read_slice(path, key, start, end), max_points)
            shape = {k: binned.pop(k) for k in ("mode", "bin_size", "n_bins") if k in binned}
            channels[key] = {"unit": dataset.channel(key)["unit"], **binned}
        return {**shape, "start_sample": start, "end_sample": end, "unit_time": "sample", "channels": channels}

    def get_trace_image(self, params, **actor):
        dataset = self._dataset(params)
        keys = self._channels(params, dataset)
        start, end = self._range(params, dataset)
        width = _integer(params, "width_px", required=False, default=1200)
        height = _integer(params, "height_px", required=False, default=300 * len(keys))
        if not 400 <= width <= 2000 or not 100 <= height <= 2000:
            raise invalid("width_px must be 400-2000 and height_px 100-2000")
        layer_ids = _string_list(params, "layers", max_items=MAX_IMAGE_LAYERS) or []
        interval_layers, array_layers = [], []
        for layer_id in layer_ids:
            layer = self._layer(layer_id, dataset)
            if layer.storage == "interval":
                starts, ends, _, _, _ = self.library.layer_intervals(layer_id)
                interval_layers.append({"layer_id": layer_id, "name": layer.name, "channel": layer.channel,
                                        "starts": starts, "ends": ends})
            else:
                array_layers.append({"layer_id": layer_id, "name": layer.name, "channel": layer.channel,
                                     "segments": self.library.layer_array(layer_id)})
        path = self._path(dataset)
        traces = [{"key": key, "unit": dataset.channel(key)["unit"], "values": lda_file.read_slice(path, key, start, end)}
                  for key in keys]
        png, meta = trace_tools.render_trace_png(traces, start, dataset.sample_rate_hz, dataset.time_base,
                                                 interval_layers, array_layers, width, height)
        return {"image_png_base64": base64.b64encode(png).decode("ascii"), "start_sample": start,
                "end_sample": end, **meta}

    def get_stats(self, params, **actor):
        dataset = self._dataset(params)
        key = _string(params, "channel")
        if dataset.channel(key) is None:
            raise invalid(f"Unknown channel: {key}", parameter="channel", channels=dataset.channel_keys())
        start, end = self._range(params, dataset)
        bins = _integer(params, "bins", required=False, default=100)
        if not 1 <= bins <= 1000:
            raise invalid("bins must be between 1 and 1000", parameter="bins")
        value_range = params.get("range")
        if value_range is not None:
            if (not isinstance(value_range, list) or len(value_range) != 2
                    or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value_range)
                    or not value_range[0] < value_range[1]):
                raise invalid("range must be [low, high] with low < high", parameter="range")
        values = lda_file.read_slice(self._path(dataset), key, start, end)
        return {"unit": dataset.channel(key)["unit"], "start_sample": start, "end_sample": end,
                **trace_tools.stats(values, bins, value_range)}

    # ------------------------------------------------------------ results
    def list_runs(self, params, **actor):
        dataset = self._dataset(params)
        corrected = any(row["events"] is not None for row in self.library.list_corrections(dataset.id))
        runs = []
        for run in self.library.list_runs(dataset.fingerprint):
            item = run.to_api()
            if corrected and run.status != "archived":   # 与用户修正比对的小结（第 2 期设计文档 3.5）；归档的不比
                item["check"] = review.check_run(self.library, run.id)["counts"]
            runs.append(item)
        return {"runs": runs}

    def query_events(self, params, **actor):
        layer_id = _string(params, "layer_id")
        layer = self._layer(layer_id)
        if layer.storage != "interval":
            raise invalid(f"Layer {layer_id} is an array layer and has no events", parameter="layer_id")
        dataset = self.library.layer_dataset(layer_id)
        start = _integer(params, "start_sample", required=False)
        end = _integer(params, "end_sample", required=False)
        if (start is None) != (end is None):
            raise invalid("start_sample and end_sample must be given together")
        if start is not None and not 0 <= start < end <= dataset.n_samples:
            raise ApiError("range_out_of_bounds", f"[{start}, {end}) is not inside [0, {dataset.n_samples}]", 400,
                           {"n_samples": dataset.n_samples})
        limit = _integer(params, "limit", required=False, default=200)
        if not 1 <= limit <= 1000:
            raise invalid("limit must be between 1 and 1000", parameter="limit")
        cursor = _string(params, "cursor", required=False)
        view = params.get("view", "original")
        if view not in ("original", "corrected"):
            raise invalid("view must be original or corrected", parameter="view")
        if view == "corrected" or params.get("where") or params.get("order_by"):
            return self._query_events_filtered(layer_id, dataset, params, start, end, limit, cursor, view)
        try:
            total, events, next_cursor = self.library.query_events(
                layer_id, start, end, _string_list(params, "labels"), _string_list(params, "fields") or [], limit, cursor)
        except ValueError as error:
            raise invalid(str(error), parameter="cursor") from None
        return {"total_matching": total, "next_cursor": next_cursor,
                "events": [{"event_id": e.id, "ordinal": e.ordinal, "start_sample": e.start_sample,
                            "end_sample": e.end_sample, "label": e.label, "features": e.features} for e in events]}

    _OPERATORS = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b,
                  ">=": lambda a, b: a >= b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b,
                  "in": lambda a, b: a in b}

    def _query_events_filtered(self, layer_id, dataset, params, start, end, limit, cursor, view):
        """query_events with `where`, `order_by` or the corrected view: done in memory (layers are small)."""
        starts, ends, codes, table, ids = self.library.layer_intervals(layer_id)
        labels = [table[c] if c >= 0 else None for c in codes]
        features, _ = self.library.layer_features(layer_id)
        if view == "corrected":
            result, _ = review.effective(self.library, layer_id)
            rows = [{"event_id": int(ids[r.index]) if r.index is not None else None, "start_sample": r.start,
                     "end_sample": r.end, "label": r.label, "features": features[r.index] if r.index is not None else {},
                     "source": r.source, "uncertain": r.uncertain, "excluded": r.excluded} for r in result.rows]
        else:
            rows = [{"event_id": int(ids[i]), "start_sample": int(starts[i]), "end_sample": int(ends[i]),
                     "label": labels[i], "features": features[i]} for i in range(len(starts))]
        wanted = _string_list(params, "labels")
        if wanted:
            rows = [row for row in rows if row["label"] in wanted]
        if start is not None:
            rows = [row for row in rows if row["start_sample"] < end and row["end_sample"] > start]
        rate = dataset.sample_rate_hz

        def value(row, field):
            if field == "label":
                return row["label"]
            if field == "dur_ms":
                return (row["end_sample"] - row["start_sample"]) * 1000.0 / rate
            if field == "start_sample":
                return row["start_sample"]
            return row["features"].get(field)

        where = params.get("where") or []
        if not isinstance(where, list) or not all(isinstance(c, dict) for c in where):
            raise invalid("where must be a list of {field, op, value}", parameter="where")
        for condition in where:
            field, op = condition.get("field"), condition.get("op")
            if not isinstance(field, str) or op not in self._OPERATORS or "value" not in condition:
                raise invalid("Each where item needs field, op (< <= > >= == != in) and value", parameter="where")
            test, target = self._OPERATORS[op], condition["value"]
            kept = []
            for row in rows:
                current = value(row, field)
                try:
                    if current is not None and test(current, target):
                        kept.append(row)
                except TypeError:
                    pass                                 # 类型比不了（数和文字）：当作不满足
            rows = kept
        order_by = _string(params, "order_by", required=False)
        if order_by:
            present = [row for row in rows if value(row, order_by) is not None]
            missing = [row for row in rows if value(row, order_by) is None]
            try:
                present.sort(key=lambda row: value(row, order_by), reverse=bool(params.get("descending", False)))
            except TypeError:
                raise invalid(f"{order_by} cannot be sorted (mixed types)", parameter="order_by") from None
            rows = present + missing
        try:
            offset = int(base64.urlsafe_b64decode(cursor.encode()).decode().split(":", 1)[1]) if cursor else 0
        except Exception:
            raise invalid("Invalid cursor", parameter="cursor") from None
        page = rows[offset:offset + limit]
        fields = _string_list(params, "fields") or []
        for row in page:
            row["features"] = {name: row["features"].get(name) for name in fields}
        more = offset + limit < len(rows)
        return {"total_matching": len(rows), "view": view, "events": page,
                "next_cursor": base64.urlsafe_b64encode(f"p:{offset + limit}".encode()).decode() if more else None}

    # ------------------------------------------------------------ corrections: read-only for the AI
    def _correction_to_api(self, row, dataset):
        events = None if row["events"] is None else [
            {"start_sample": s, "end_sample": e, "label": label, "boundaries_asserted": exact}
            for s, e, label, exact in row["events"]]
        return {"correction_id": row["id"], "layer_kind": row["layer_kind"], "start_sample": row["start_sample"],
                "end_sample": row["end_sample"], "start_s": float(self._times(dataset, [row["start_sample"]])[0]),
                "action": row["action"], "asserted_events": events,
                "algorithm_result_then": [{k: e.get(k) for k in ("start_sample", "end_sample", "label")}
                                          for e in row["before"].get("events", [])],
                "made_on_run": row["target_run_id"], "reason": row["reason"], "actor_name": row["actor_name"],
                "created_at": row["created_at"], "status": row["status"]}

    def list_corrections(self, params, **actor):
        """The user's corrections of a dataset: what the right answer is, where the user stated it."""
        dataset = self._dataset(params)
        start = _integer(params, "start_sample", required=False)
        end = _integer(params, "end_sample", required=False)
        rows = self.library.list_corrections(dataset.id, _string(params, "layer_kind", required=False), start, end,
                                             active_only=not params.get("include_superseded", False))
        rows = [row for row in rows if row["status"] != "log"]
        return {"corrections": [self._correction_to_api(row, dataset) for row in rows], "total": len(rows)}

    def list_review_regions(self, params, **actor):
        """What the user has reviewed: where, how the range was chosen, what was checked, on which run."""
        dataset = self._dataset(params)
        rows = self.library.list_review_regions(
            dataset.id, _string(params, "layer_kind", required=False),
            _integer(params, "start_sample", required=False), _integer(params, "end_sample", required=False))
        times = self._times(dataset, [sample for row in rows for sample in (row["start_sample"], row["end_sample"])])
        return {"review_regions": [
            {"region_id": row["id"], "layer_kind": row["layer_kind"], "start_sample": row["start_sample"],
             "end_sample": row["end_sample"], "start_s": float(times[2 * i]), "end_s": float(times[2 * i + 1]),
             "selection": row["selection"], "scope": row["scope"], "made_on_run": row["target_run_id"],
             "actor_name": row["actor_name"], "created_at": row["created_at"]}
            for i, row in enumerate(rows)], "total": len(rows)}

    @staticmethod
    def _tolerance(params):
        ms = params.get("tolerance_ms", matching.TOLERANCE_MS)
        fraction = params.get("tolerance_fraction", matching.TOLERANCE_FRACTION)
        for name, number in (("tolerance_ms", ms), ("tolerance_fraction", fraction)):
            if isinstance(number, bool) or not isinstance(number, (int, float)) or number < 0:
                raise invalid(f"{name} must be a non-negative number", parameter=name)
        return float(ms), float(fraction)

    def check_run(self, params, **actor):
        """How a run's own events agree with the user's corrections (counts, and the items that do not agree)."""
        run_id = _string(params, "run_id")
        if self.library.get_run(run_id) is None:
            raise not_found("run", f"Unknown run: {run_id}")
        wanted = _string_list(params, "verdicts") or [corrections.DISAGREE, corrections.LABEL_DIFFERS,
                                                      corrections.NEEDS_RULING]
        limit = _integer(params, "limit", required=False, default=200)
        if not 1 <= limit <= 1000:
            raise invalid("limit must be between 1 and 1000", parameter="limit")
        result = review.check_run(self.library, run_id, self._tolerance(params))
        dataset = self.library.run_dataset(run_id)
        rows = {row["id"]: row for row in self.library.list_corrections(dataset.id)}
        items = []
        for layer in result["layers"]:
            for item in layer["results"]:
                if item["verdict"] not in wanted:
                    continue
                row = rows[item["id"]]
                entry = self._correction_to_api(row, dataset)
                entry.update(verdict=item["verdict"], detail=item["detail"], layer_id=layer["layer_id"],
                             this_run_found=[{"start_sample": s, "end_sample": e, "label": label}
                                             for s, e, label in item["found"]])
                items.append(entry)
        return {"run_id": run_id, "counts": result["counts"], "tolerance": result["tolerance"],
                "by_layer_kind": [{"layer_kind": l["layer_kind"], "layer_id": l["layer_id"], "counts": l["counts"]}
                                  for l in result["layers"]],
                "items": items[:limit], "items_total": len(items)}

    def compare_layers(self, params, **actor):
        """Which events of two interval layers are the same event, and which exist in only one of them."""
        layer_a, layer_b = self._layer(_string(params, "layer_a")), self._layer(_string(params, "layer_b"))
        dataset = self.library.layer_dataset(layer_a.id)
        self._layer(layer_b.id, dataset)
        if layer_a.storage != "interval" or layer_b.storage != "interval":
            raise invalid("Both layers must be interval layers")
        limit = _integer(params, "limit", required=False, default=200)
        if not 1 <= limit <= 1000:
            raise invalid("limit must be between 1 and 1000", parameter="limit")
        relation = _string(params, "relation", required=False) or "only_a"
        if relation not in ("only_a", "only_b", "multi_a", "multi_b", "one_to_one"):
            raise invalid("relation must be only_a, only_b, multi_a, multi_b or one_to_one", parameter="relation")
        a = self.library.layer_intervals(layer_a.id)
        b = self.library.layer_intervals(layer_b.id)
        result = matching.compare(a[0], a[1], b[0], b[1])
        rate = dataset.sample_rate_hz
        side, other = (b, a) if relation.endswith("_b") else (a, b)
        codes = {"only": matching.ONLY, "multi": matching.MULTI, "one": matching.ONE_TO_ONE}[relation.split("_")[0]]
        chosen = np.flatnonzero(result["relation_b" if relation.endswith("_b") else "relation_a"] == codes)
        items = []
        for i in chosen[:limit]:
            entry = {"event_id": int(side[4][i]), "start_sample": int(side[0][i]), "end_sample": int(side[1][i]),
                     "label": side[3][side[2][i]] if side[2][i] >= 0 else None}
            if relation == "one_to_one":
                j = int(result["partner_a"][i])
                entry.update(other_event_id=int(other[4][j]), other_label=other[3][other[2][j]] if other[2][j] >= 0 else None,
                             start_difference_ms=round(float(result["start_difference"][i]) * 1000.0 / rate, 4),
                             end_difference_ms=round(float(result["end_difference"][i]) * 1000.0 / rate, 4))
            items.append(entry)
        return {"layer_a": layer_a.id, "layer_b": layer_b.id, "counts": result["counts"], "relation": relation,
                "items": items, "items_total": int(len(chosen)),
                "rule": "same event = the two intervals share at least half of the shorter one"}

    def get_event(self, params, **actor):
        event_id = _integer(params, "event_id")
        event = self.library.get_event(event_id)
        if event is None:
            raise not_found("event", f"Unknown event: {event_id}")
        layer = self.library.get_layer(event.layer_id)
        dataset = self.library.layer_dataset(event.layer_id)
        start_s, end_s = (float(v) for v in self._times(dataset, [event.start_sample, event.end_sample]))
        parent = None
        if event.parent_event_id is not None:
            p = self.library.get_event(event.parent_event_id)
            parent = {"layer_id": p.layer_id, "event_id": p.id, "start_sample": p.start_sample,
                      "end_sample": p.end_sample, "label": p.label}
        children, truncated = self.library.event_children(event_id)
        out = {"event_id": event.id, "layer_id": event.layer_id, "run_id": layer.run_id,
               "dataset": dataset.fingerprint, "ordinal": event.ordinal, "source_key": event.source_key,
               "start_sample": event.start_sample, "end_sample": event.end_sample,
               "start_s": round(start_s, 9), "end_s": round(end_s, 9),
               "duration_ms": round((end_s - start_s) * 1000.0, 6), "label": event.label,
               "features": event.features, "rationale": event.rationale, "parent": parent,
               "children": [{"layer_id": c.layer_id, "event_id": c.id, "start_sample": c.start_sample,
                             "end_sample": c.end_sample, "label": c.label} for c in children]}
        if truncated:
            out["children_truncated"] = True
        stated = self.library.list_corrections(dataset.id, layer.kind, event.start_sample, event.end_sample)
        if stated:                                       # 用户在这个事件的位置上说过什么（第 2 期设计文档 6.2）
            out["corrections"] = [self._correction_to_api(row, dataset) for row in stated]
        return out

    # ------------------------------------------------------------ write
    def _import(self, package_path, dry_run, ingest_channel):
        if not os.path.isabs(package_path):
            raise invalid("package_path must be an absolute path on the computer running NPA", parameter="package_path")
        try:
            result = import_package(package_path, self.library, ingest_channel=ingest_channel, dry_run=dry_run)
        except PackageError as error:
            raise ApiError("package_invalid", str(error), 422, {"errors": error.errors}) from None
        except ActorNotAllowed as error:
            raise ApiError("actor_not_allowed", str(error), 403) from None
        except UnsupportedDataset as error:
            raise ApiError("unsupported_dataset_type", str(error), 400) from None
        if not dry_run and result.get("run_id"):         # 与用户已有的修正比对（第 2 期设计文档 3.5）
            dataset = self.library.run_dataset(result["run_id"])
            if any(row["events"] is not None for row in self.library.list_corrections(dataset.id)):
                result["check"] = review.check_run(self.library, result["run_id"])["counts"]
        if not dry_run and not result["already_existed"] and self.on_run_added is not None:
            try:
                self.on_run_added(dict(result))
            except Exception:
                pass
        return result

    def push_run(self, params, **actor):
        dry_run = params.get("dry_run", False)
        if not isinstance(dry_run, bool):
            raise invalid("dry_run must be true or false", parameter="dry_run")
        return self._import(_string(params, "package_path"), dry_run, "http")

    def import_package_from_ui(self, package_path, dry_run=False):
        """The user picked a package folder in the GUI: the manifest may name a user as the actor."""
        return self._import(os.path.abspath(package_path), dry_run, "ui")

    # ------------------------------------------------------------ corrections (GUI only)
    # 这些方法不在 METHODS 里，本机接口调不到；再检查一次操作者类别（设计规则 2）。
    @staticmethod
    def _user(actor_kind):
        if actor_kind != "user":
            raise ApiError("actor_not_allowed", "Only the user can change, undo or restore results", 403)

    @staticmethod
    def _edit(call, *args, **kwargs):
        try:
            return call(*args, **kwargs)
        except EditError as error:
            raise invalid(str(error)) from None
        except ValueError as error:
            raise invalid(str(error)) from None

    def effective_layer(self, layer_id):
        """A stored interval layer with the user's corrections applied: (Effective, context)."""
        return self._edit(review.effective, self.library, layer_id)

    def apply_edit(self, layer_id, action, remove=(), add=(), reason=None, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.apply_edit, self.library, layer_id, action, actor_name, remove, add, reason)

    def add_mark(self, layer_id, action, start, end, reason=None, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.add_mark, self.library, layer_id, action, start, end, actor_name, reason)

    def undo_correction(self, correction_id, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.undo, self.library, correction_id, actor_name)

    def restore_original(self, layer_id, start, end, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.restore_original, self.library, layer_id, start, end, actor_name)

    def remove_mark(self, correction_id, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.remove_mark, self.library, correction_id, actor_name)

    def revive_correction(self, log_id, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.revive, self.library, log_id, actor_name)

    def rule_correction(self, layer_id, correction_id, accept, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.rule, self.library, layer_id, correction_id, bool(accept), actor_name)

    def check_run_for_ui(self, run_id, tolerance=review.DEFAULT_TOLERANCE):
        return self._edit(review.check_run, self.library, run_id, tolerance)

    # 审核区间、确认和归档运行、导出和导入记录（2E）：同样只有界面能调
    def add_review_region(self, layer_id, start, end, selection, scope, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.add_review_region, self.library, layer_id, start, end, selection, scope, actor_name)

    def retract_review_region(self, region_id, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.set_review_region, self.library, region_id, False)

    def restore_review_region(self, region_id, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.set_review_region, self.library, region_id, True)

    def confirm_run(self, run_id, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.set_run_confirmed, self.library, run_id, actor_name)

    def save_version(self, run_id, name, note="", actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        result = self._edit(self.library.save_version, run_id, name, note, actor_name)
        if result_events.enabled():
            result_events.emit("result.workbench_version_saved", "Save version",
                               lambda: result_events.run_source(self.library, run_id), outputs=[],
                               parameters=dict(run_id=run_id, version_name=name.strip()))
        return result

    def unconfirm_run(self, run_id, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.set_run_confirmed, self.library, run_id, None)

    def archive_run(self, run_id, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.set_run_archived, self.library, run_id, True)

    def unarchive_run(self, run_id, actor_kind="user", actor_name="user"):
        self._user(actor_kind)
        return self._edit(review.set_run_archived, self.library, run_id, False)

    def export_records(self, folder, path, actor_kind="user", actor_name="user"):
        """Write the records of the recordings below `folder` to the JSON file `path`. Returns counts."""
        self._user(actor_kind)
        target = result_events.output(path)
        try:
            counts = records.write_records(self.library, folder, path)
        except OSError as error:
            raise invalid(f"Cannot write the file: {error}") from None

        result_events.emit("result.workbench_records_exported", "Export records",
                           lambda: result_events.records_source(path, counts), outputs=[target])
        return counts

    def import_records(self, path, actor_kind="user", actor_name="user"):
        """Read an exported records file into the library; what is already there is skipped. Returns counts."""
        self._user(actor_kind)
        try:
            return records.import_records(self.library, records.read_records(path))
        except records.RecordsError as error:
            raise invalid(str(error)) from None

    # ------------------------------------------------------------ interface
    def navigate(self, params, **actor):
        show_layers = _string_list(params, "show_layers") or []
        if "event_id" in params:
            event_id = _integer(params, "event_id")
            event = self.library.get_event(event_id)
            if event is None:
                raise not_found("event", f"Unknown event: {event_id}")
            dataset = self.library.layer_dataset(event.layer_id)
            margin = max(2 * (event.end_sample - event.start_sample), int(round(0.005 * dataset.sample_rate_hz)))
            target = {"dataset": dataset.fingerprint, "event_id": event.id, "layer_id": event.layer_id,
                      "start_sample": max(0, event.start_sample - margin),
                      "end_sample": min(dataset.n_samples, event.end_sample + margin)}
        else:
            dataset = self._dataset(params)
            start, end = self._range(params, dataset, max_samples=dataset.n_samples)
            target = {"dataset": dataset.fingerprint, "event_id": None, "layer_id": None,
                      "start_sample": start, "end_sample": end}
        for layer_id in show_layers:
            self._layer(layer_id, dataset)
        target["show_layers"] = show_layers
        focus = self.focus.get()
        if self.navigate_handler is None or focus is None or focus.get("dataset") != dataset.fingerprint:
            return {"accepted": False, "reason": "dataset_not_open"}
        self.navigate_handler(target)
        return {"accepted": True}
