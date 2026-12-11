"""Spikes Detector session state: data source, range, layers, active layer, selection.

No Qt and no Matplotlib here, so everything can be tested without a display. The window and its
panels only render this state and forward user actions to it.
"""
import csv
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from core.analysis import intervals
from core.analysis.lda_file import TimeBase

# 图层横带的颜色：不含曲线用的蓝、橙（与 gui.styles.COMPARE_PALETTE 一致，另补三种）
LANE_COLORS = ("#00876f", "#6a4ce2", "#d0457f", "#a8861c", "#a9423f", "#5b6770", "#0f7ea8", "#8a5a2b")
ARRAY_COLORS = {"baseline": "#1c7d57", "cleaned_trace": "#7b8794"}
DEFAULT_ARRAY_COLOR = "#7b8794"
MAX_DEFAULT_FEATURE_COLUMNS = 6
# 事件表默认显示的特征列：先取这些常用量里有的，再按顺序补其他数值列；编号类的列不默认显示
PREFERRED_COLUMNS = ("peak_pA", "mean_pA", "peak_pS", "mean_pS", "charge_fC", "voltage_mV", "depth", "max_dev", "snr")
BOOKKEEPING_COLUMNS = frozenset({"epoch", "event", "seg", "sub", "id", "dur_ms", "dwell_s", "start_s", "end_s"})


@dataclass
class Range:
    label: str
    start: int
    end: int
    kind: str = "whole"            # "whole" | "epoch"
    skipped: int = 0               # samples left out after the voltage step (capacitive transient)
    note: str = ""                 # shown as a tooltip in the Range list


@dataclass
class LayerView:
    id: str
    run_id: str
    run_title: str
    name: str
    kind: str
    storage: str                   # "interval" | "array"
    channel: Optional[str]
    unit: Optional[str]
    summary: dict
    color: str
    visible: bool = False
    # interval data, loaded when first shown or activated
    starts: Optional[np.ndarray] = None
    ends: Optional[np.ndarray] = None
    codes: Optional[np.ndarray] = None
    labels: list = field(default_factory=list)
    event_ids: Optional[np.ndarray] = None
    # features, loaded when the layer becomes active
    features: Optional[list] = None
    source_keys: Optional[list] = None
    feature_names: list = field(default_factory=list)
    # array data, loaded when first shown
    segments: Optional[list] = None

    @property
    def n_events(self):
        return self.summary.get("n_events") if self.storage == "interval" else None

    @property
    def title(self):
        return f"{self.run_title} / {self.name}"


@dataclass
class RunView:
    id: str
    title: str
    execution_mode: str
    actor_kind: str
    actor_name: str
    reproducible: bool
    created_at: str
    note: Optional[dict]
    params: dict
    layers: list

    @property
    def subtitle(self):
        parts = [self.execution_mode, self.actor_name or self.actor_kind]
        if not self.reproducible:
            parts.append("not reproducible")
        return " · ".join(parts)

    def tooltip(self):
        lines = [self.title, f"Stored {self.created_at}", self.subtitle]
        for key, label in (("what", "What changed"), ("why", "Why"), ("tests", "Tests")):
            if self.note and self.note.get(key):
                lines.append(f"{label}: {self.note[key]}")
        if self.params:
            lines.append("Parameters: " + ", ".join(sorted(self.params))[:200])
        return "\n".join(lines)


def sort_indices(layer, index, column, descending=False):
    """`index` (event indices of `layer`) sorted by "start", "dur", "label" or a feature name.

    Stable; events without a value always come last. Used by the event table and the Gallery.
    """
    index = np.asarray(index, dtype=np.int64)
    if len(index) == 0:
        return index
    if column == "start":
        keys, missing = layer.starts[index].astype(float), None
    elif column == "dur":
        keys, missing = (layer.ends[index] - layer.starts[index]).astype(float), None
    else:
        raw = ([layer.labels[c] if c >= 0 else None for c in layer.codes[index]] if column == "label"
               else [layer.features[i].get(column) for i in index])
        numeric = all(v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)) for v in raw)
        missing = np.array([v is None for v in raw])
        if numeric:
            keys = np.array([np.nan if v is None else float(v) for v in raw])
        else:
            text = ["" if v is None else str(v) for v in raw]
            ranks = {value: rank for rank, value in enumerate(sorted(set(text)))}
            keys = np.array([ranks[v] for v in text], dtype=float)
    order = np.argsort(keys, kind="stable")
    if descending:
        order = order[::-1]
    if missing is not None and missing.any():                 # 没有值的行总是排在最后
        order = np.concatenate([order[~missing[order]], order[missing[order]]])
    return index[order]


class Session:
    def __init__(self, library):
        self.library = library
        self.dataset = None
        self.path = None
        self.channel_key = None
        self.values = None             # the whole selected channel, physical units
        self.time_base = TimeBase()
        self.epochs = []               # [(start, end, level)] of the command channel
        self.ranges = []
        self.range_index = 0
        self.runs = []
        self._layers = {}
        self.active_id = None
        self.selected = None           # index into the active layer's events
        self.label_filter = None
        self.sort_column = None        # None = time order; else "start", "dur", "label" or a feature name
        self.sort_descending = False
        self._order = None

    # ------------------------------------------------------------ data source
    @property
    def linked(self):
        return self.dataset is not None

    @property
    def sample_rate(self):
        return self.dataset.sample_rate_hz if self.dataset is not None else 1.0

    @property
    def n_samples(self):
        return self.dataset.n_samples if self.dataset is not None else 0

    @property
    def unit(self):
        channel = self.dataset.channel(self.channel_key) if self.dataset is not None else None
        return channel["unit"] if channel else ""

    def default_channel(self):
        channels = self.dataset.channels
        current = [c["key"] for c in channels if c.get("role") == "Current"]
        return current[0] if current else channels[0]["key"]

    def open_dataset(self, dataset, path, channel_key, values, epochs, settles=None):
        """A registered dataset with one loaded channel (called after the loader thread finishes).

        settles: samples to leave out at the start of each epoch (capacitive transient after the
        voltage step, see core.analysis.settle); None or 0 keeps the whole epoch.
        """
        same = self.dataset is not None and dataset.fingerprint == self.dataset.fingerprint
        self.dataset, self.path = dataset, path
        self.channel_key, self.values = channel_key, values
        self.time_base = TimeBase.from_dict(dataset.time_base, dataset.n_samples)
        self.epochs = list(epochs)
        settles = list(settles) if settles is not None else [0] * len(self.epochs)
        duration = float(self.time_of(dataset.n_samples))
        self.ranges = [Range(f"Whole recording · {duration:.1f} s", 0, dataset.n_samples, "whole",
                             note="Everything in the file, including the transients after voltage steps.")]
        for k, (start, end, level) in enumerate(self.epochs, start=1):
            skipped = int(min(max(settles[k - 1], 0), (int(end) - int(start)) // 2))
            first = int(start) + skipped
            t0, t1 = (float(v) for v in self.time_of([first, end]))
            note = ""
            if skipped:
                note = (f"Starts {1000.0 * skipped / self.sample_rate:.0f} ms after the voltage step: the capacitive "
                        "transient is left out. Choose Whole recording to see it.")
            self.ranges.append(Range(f"Epoch {k} · {level:+.0f} mV · {t0:.1f}–{t1:.1f} s", first, int(end), "epoch",
                                     skipped, note))
        if not same:
            self.range_index = 0
            self._layers, self.runs = {}, []
            self.active_id, self.selected = None, None
            self.label_filter, self.sort_column, self.sort_descending, self._order = None, None, False, None
        self.refresh_runs()

    def set_channel(self, channel_key, values):
        self.channel_key, self.values = channel_key, values

    def close(self):
        self.__init__(self.library)

    # ------------------------------------------------------------ coordinates
    def time_of(self, samples):
        return self.time_base.time(samples, self.sample_rate)

    def _sample(self, recorded):
        if not self.time_base.gaps:
            return int(min(max(recorded, 0), self.n_samples))
        return int(self.time_base.index_of(self.time_base.daq_start + recorded))

    def sample_of(self, time_s):
        """File sample at display time `time_s` (clipped to the recording).

        The 1e-6 sample tolerance absorbs floating-point error, so sample_of(time_of(k)) == k.
        """
        return self._sample(int(np.floor(float(time_s) * self.sample_rate + 1e-6)))

    def sample_ceil(self, time_s):
        """First file sample at or after `time_s`: the exclusive end of a view that stops there."""
        return self._sample(int(np.ceil(float(time_s) * self.sample_rate - 1e-6)))

    @property
    def range(self):
        return self.ranges[self.range_index] if self.ranges else Range("", 0, 0)

    def set_range(self, index):
        if 0 <= index < len(self.ranges):
            self.range_index = index

    def step_range(self, delta):
        self.set_range(min(max(self.range_index + delta, 0), len(self.ranges) - 1))

    def range_containing(self, start, end):
        """Index of the narrowest range that contains [start, end) (0 = whole recording)."""
        best, width = 0, None
        for i, item in enumerate(self.ranges):
            if item.start <= start and end <= item.end and (width is None or item.end - item.start < width):
                best, width = i, item.end - item.start
        return best

    # ------------------------------------------------------------ runs and layers
    def refresh_runs(self):
        """Reload the run list from the library. Returns the ids of runs that were not known before."""
        if not self.linked:
            self.runs, self._layers = [], {}
            return []
        known = {run.id for run in self.runs}
        old = self._layers
        self.runs, self._layers = [], {}
        lane = 0
        for run in reversed(self.library.list_runs(self.dataset.fingerprint)):      # oldest first: stable colours
            layers = []
            for layer in run.layers:
                if layer.storage == "interval":
                    color = LANE_COLORS[lane % len(LANE_COLORS)]
                    lane += 1
                else:
                    color = ARRAY_COLORS.get(layer.kind, DEFAULT_ARRAY_COLOR)
                view = old.get(layer.id) or LayerView(
                    id=layer.id, run_id=run.id, run_title=run.title, name=layer.name, kind=layer.kind,
                    storage=layer.storage, channel=layer.channel, unit=layer.unit, summary=layer.summary, color=color)
                view.color = color
                self._layers[layer.id] = view
                layers.append(view)
            self.runs.append(RunView(id=run.id, title=run.title, execution_mode=run.execution_mode,
                                     actor_kind=run.actor_kind, actor_name=run.actor_name,
                                     reproducible=run.reproducible, created_at=run.created_at, note=run.note,
                                     params=run.params, layers=layers))
        if self.active_id not in self._layers:
            self.active_id, self.selected, self._order = None, None, None
        return [run.id for run in self.runs if run.id not in known]

    def layer(self, layer_id):
        return self._layers.get(layer_id)

    def all_layers(self):
        return [layer for run in self.runs for layer in run.layers]

    def _load(self, layer):
        if layer.storage == "interval" and layer.starts is None:
            layer.starts, layer.ends, layer.codes, layer.labels, layer.event_ids = self.library.layer_intervals(layer.id)
        elif layer.storage == "array" and layer.segments is None:
            layer.segments = self.library.layer_array(layer.id)

    def set_visible(self, layer_id, visible):
        layer = self._layers[layer_id]
        if visible:
            self._load(layer)
        layer.visible = bool(visible)

    def show_only(self, layer_id):
        """Show this interval layer and hide every other interval layer."""
        for layer in self.all_layers():
            if layer.storage == "interval":
                self.set_visible(layer.id, layer.id == layer_id)

    def visible_interval_layers(self):
        return [layer for layer in self.all_layers() if layer.visible and layer.storage == "interval"]

    def visible_array_layers(self):
        return [layer for layer in self.all_layers()
                if layer.visible and layer.storage == "array" and layer.channel == self.channel_key]

    def baseline_segments(self, layer):
        """Segments of the baseline curve stored in the same run as `layer`, on the shown channel; or None."""
        if layer is None:
            return None
        for run in self.runs:
            if run.id != layer.run_id:
                continue
            for other in run.layers:
                if other.storage == "array" and other.kind == "baseline" and other.channel == self.channel_key:
                    self._load(other)
                    return other.segments
        return None

    def default_active(self):
        """The layer to list when none is chosen: a shown interval layer, event layers first."""
        shown = self.visible_interval_layers()
        events = [layer for layer in shown if layer.kind == "event"]
        chosen = (events or shown or [None])[0]
        return chosen.id if chosen is not None else None

    @property
    def active(self):
        return self._layers.get(self.active_id)

    def set_active(self, layer_id):
        """Make an interval layer the one listed in the table and stepped through. Shows it as well."""
        layer = self._layers.get(layer_id)
        if layer is None or layer.storage != "interval":
            return False
        if layer_id != self.active_id:
            self.selected, self.label_filter, self.sort_column, self.sort_descending = None, None, None, False
        self.set_visible(layer_id, True)
        if layer.features is None:
            layer.features, layer.source_keys = self.library.layer_features(layer.id)
            names = []
            for row in layer.features[:200]:
                for name in row:
                    if name not in names:
                        names.append(name)
            layer.feature_names = names
        self.active_id, self._order = layer_id, None
        return True

    # ------------------------------------------------------------ table order
    def feature_column(self, name):
        layer = self.active
        return [row.get(name) for row in layer.features] if layer is not None else []

    def default_columns(self):
        """First few numeric features of the active layer."""
        layer = self.active
        if layer is None or not layer.features:
            return []
        numeric = []
        for name in layer.feature_names:
            values = [row.get(name) for row in layer.features[:50] if row.get(name) is not None]
            if values and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
                numeric.append(name)
        preferred = [name for name in PREFERRED_COLUMNS if name in numeric]
        others = [name for name in numeric if name not in preferred and name not in BOOKKEEPING_COLUMNS]
        return (preferred + others)[:MAX_DEFAULT_FEATURE_COLUMNS]

    def set_label_filter(self, label):
        self.label_filter, self._order = label, None

    def set_sort(self, column, descending=False):
        self.sort_column, self.sort_descending, self._order = column, bool(descending), None

    def order(self):
        """Event indices of the active layer in table order (label filter and sort applied)."""
        layer = self.active
        if layer is None:
            return np.empty(0, dtype=np.int64)
        if self._order is not None:
            return self._order
        index = np.arange(len(layer.starts), dtype=np.int64)
        if self.label_filter is not None:
            code = layer.labels.index(self.label_filter) if self.label_filter in layer.labels else -2
            index = index[layer.codes == code]
        if self.sort_column is not None:
            index = sort_indices(layer, index, self.sort_column, self.sort_descending)
        elif self.sort_descending:
            index = index[::-1]
        self._order = index
        return index

    # ------------------------------------------------------------ selection
    def select(self, index):
        layer = self.active
        if layer is None or index is None or not 0 <= index < len(layer.starts):
            self.selected = None
        else:
            self.selected = int(index)
        return self.selected

    def step(self, delta):
        """Move the selection by `delta` rows of the table; selects the first row when nothing is selected."""
        order = self.order()
        if len(order) == 0:
            return None
        if self.selected is None:
            return self.select(order[0] if delta >= 0 else order[-1])
        position = np.flatnonzero(order == self.selected)
        if len(position) == 0:
            return self.select(order[0])
        return self.select(order[min(max(int(position[0]) + delta, 0), len(order) - 1)])

    def event_at(self, sample, tolerance=0):
        """Index of the active layer's event at `sample`, or the nearest one within `tolerance` samples."""
        layer = self.active
        if layer is None or len(layer.starts) == 0:
            return None
        near = intervals.visible(layer.starts, layer.ends, int(sample) - int(tolerance), int(sample) + int(tolerance) + 1)
        if len(near) == 0:
            return None
        inside = near[(layer.starts[near] <= sample) & (sample < layer.ends[near])]
        if len(inside):
            return int(inside[np.argmin(layer.ends[inside] - layer.starts[inside])])       # 重叠时取最短的
        distance = np.minimum(np.abs(layer.starts[near] - sample), np.abs(layer.ends[near] - sample))
        return int(near[np.argmin(distance)])

    def selected_span(self):
        layer = self.active
        if layer is None or self.selected is None:
            return None
        return int(layer.starts[self.selected]), int(layer.ends[self.selected])

    def zoom_window(self, margin_factor=1.0, min_margin_s=0.002):
        """Sample window around the selected event: the event plus a margin on each side."""
        span = self.selected_span()
        if span is None:
            return None
        start, end = span
        margin = max(int(round((end - start) * margin_factor)), int(round(min_margin_s * self.sample_rate)), 1)
        return max(0, start - margin), min(self.n_samples, end + margin)

    def event_row(self, index):
        """Basic fields of one event of the active layer, for tables and captions."""
        layer = self.active
        start, end = int(layer.starts[index]), int(layer.ends[index])
        t0, t1 = (float(v) for v in self.time_of([start, end]))
        code = int(layer.codes[index])
        return {"index": int(index), "event_id": int(layer.event_ids[index]), "start_sample": start,
                "end_sample": end, "start_s": t0, "dur_ms": (t1 - t0) * 1000.0,
                "label": layer.labels[code] if code >= 0 else None}

    # ------------------------------------------------------------ export
    def export_csv(self, path):
        """Write every event of the active layer with all its features. Returns the number of rows."""
        layer = self.active
        if layer is None:
            return 0
        names = list(layer.feature_names)
        for row in layer.features:
            for name in row:
                if name not in names:
                    names.append(name)
        with open(path, "w", newline="", encoding="utf-8") as handle:
            handle.write(f"# dataset: {self.dataset.fingerprint}\n# run: {layer.run_title} ({layer.run_id})\n"
                         f"# layer: {layer.name} ({layer.id}), kind {layer.kind}\n"
                         f"# sample_rate_hz: {self.sample_rate}\n")
            writer = csv.writer(handle)
            writer.writerow(["ordinal", "start_sample", "end_sample", "start_s", "dur_ms", "label", "key"] + names)
            for i in range(len(layer.starts)):
                row = self.event_row(i)
                writer.writerow([i, row["start_sample"], row["end_sample"], f"{row['start_s']:.6f}",
                                 f"{row['dur_ms']:.4f}", row["label"] or "", layer.source_keys[i] or ""]
                                + ["" if layer.features[i].get(n) is None else layer.features[i].get(n) for n in names])
        return len(layer.starts)

    # ------------------------------------------------------------ interface state
    def focus(self, view=None, status="ready"):
        """The `open_file` object of get_focus (design doc 6.2), or None when nothing linked is open."""
        if not self.linked:
            return None
        out = {"path": self.path, "dataset": self.dataset.fingerprint, "fingerprint_status": status,
               "view": None, "displayed_channels": [self.channel_key], "displayed_data": "raw",
               "visible_layers": [layer.id for layer in self.all_layers() if layer.visible],
               "active_layer": self.active_id, "selected_event": None}
        if view is not None:
            start, end = int(view[0]), int(view[1])
            t0, t1 = (float(v) for v in self.time_of([start, end]))
            out["view"] = {"start_sample": start, "end_sample": end, "start_s": round(t0, 6), "end_s": round(t1, 6)}
        if self.active is not None and self.selected is not None:
            out["selected_event"] = {"layer_id": self.active_id, "event_id": int(self.active.event_ids[self.selected])}
        return out

    def guide_state(self):
        """Which line of guidance applies now (see phase-1 design 4.7)."""
        if not self.linked:
            return "not_linked"
        if not self.runs:
            return "no_results"
        if not any(layer.visible for layer in self.all_layers()):
            return "no_layers_shown"
        if self.active is None:
            return "no_active_layer"
        if self.selected is None:
            return "no_selection"
        return "event_selected"
