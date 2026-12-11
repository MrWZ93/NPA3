"""What the Gallery shows: which events, in which order, with which scale (design doc 4.12). No Qt.

The Gallery looks at the session's active layer but has its own label filter, sort order and
grouping, so arranging the Gallery does not rearrange the event table.
"""
import numpy as np

from . import thumbnails
from .session import sort_indices

SORT_TIME, SORT_DURATION = "start", "dur"
NO_LABEL = "(no label)"
FIXED_WINDOWS_MS = (2.0, 5.0, 10.0, 20.0, 50.0, 100.0)


class GalleryState:
    def __init__(self, session):
        self.session = session
        self.labels = set()            # chosen labels (None = events without a label); empty = all
        self.statuses = set()          # chosen statuses ("edited", "uncertain", ...); empty = all
        self.sort = SORT_TIME
        self.descending = False
        self.group = False             # one section per label
        self.shared_y = True           # the same vertical range in every cell
        self.fixed_ms = None           # None = fit each event; else the same time width in every cell
        self._layer_id = self._layer_key()
        self._cache = {}

    # ------------------------------------------------------------ layer
    def _layer_key(self):
        layer = self.session.active
        return layer.id if layer is not None else None

    @property
    def layer(self):
        layer = self.session.active
        key = self._layer_key()
        if key != self._layer_id:                    # 活动图层换了：筛选和排序回到默认
            self._layer_id = key
            self.labels, self.statuses, self.sort, self.descending = set(), set(), SORT_TIME, False
            self._cache = {}
        return layer

    def invalidate(self):
        self._cache = {}
        self._compare_seen = self.session.compare_filter

    def indices_key(self):
        """The table's comparison filter that the shown cells were computed for."""
        return getattr(self, "_compare_seen", None)

    def label_counts(self):
        """[(label or None, count)] in the layer's label order; unlabelled events last."""
        layer = self.layer
        if layer is None or not layer.labels:        # 整个图层都没有类别：不列
            return []
        counts = np.bincount(layer.codes[layer.codes >= 0], minlength=len(layer.labels))
        out = [(label, int(counts[i])) for i, label in enumerate(layer.labels) if counts[i]]
        missing = int((layer.codes < 0).sum())
        return out + ([(None, missing)] if missing else [])

    def sort_choices(self):
        """[(text, key)] for the Sort list: time, duration, then every numeric feature."""
        layer = self.layer
        choices = [("Time", SORT_TIME), ("Duration", SORT_DURATION)]
        if layer is None or not layer.features:
            return choices
        for name in layer.feature_names:
            values = [row.get(name) for row in layer.features[:50] if row.get(name) is not None]
            if values and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
                choices.append((name, name))
        return choices

    # ------------------------------------------------------------ what is shown
    def indices(self):
        """Event indices of the active layer as the Gallery shows them (filtered, sorted, grouped)."""
        layer = self.layer
        if layer is None:
            return np.empty(0, dtype=np.int64)
        compare = self.session.compare_filter
        key = ("indices", frozenset(self.labels), frozenset(self.statuses), self.sort, self.descending, self.group,
               compare)
        if key not in self._cache:
            index = np.arange(len(layer.starts), dtype=np.int64)
            if compare is not None:                              # 主窗口表格选了"与另一套对比"的筛选：这里跟着
                flags = self.session.compare_flags(compare[0]).get(compare[1])
                if flags is not None:
                    index = index[flags[index]]
            if self.statuses:
                flags = self.session.status_flags(layer)
                keep = np.zeros(len(layer.starts), dtype=bool)
                for name in self.statuses:
                    keep |= flags.get(name, keep)
                index = index[keep]
            if self.labels:
                codes = {layer.labels.index(label) if label is not None else -1
                         for label in self.labels if label is None or label in layer.labels}
                index = index[np.isin(layer.codes, list(codes))]
            column = None if self.sort == SORT_TIME else self.sort
            if column is not None or self.descending:
                index = sort_indices(layer, index, column or SORT_TIME, self.descending)
            if self.group and len(index):
                codes = layer.codes[index].astype(np.int64)
                codes[codes < 0] = len(layer.labels)                      # 没有类别的排在最后
                index = index[np.argsort(codes, kind="stable")]
            self._cache[key] = index
        return self._cache[key]

    def entries(self):
        """Rows of the Gallery: ("event", index), with ("header", label, count) before each group."""
        layer, index = self.layer, self.indices()
        if layer is None:
            return []
        if not self.group:
            return [("event", int(i)) for i in index]
        out, previous = [], object()
        codes = layer.codes[index]
        for i, code in zip(index, codes):
            if code != previous:
                previous = code
                out.append(("header", layer.labels[code] if code >= 0 else None, int((codes == code).sum())))
            out.append(("event", int(i)))
        return out

    # ------------------------------------------------------------ what a cell shows
    def windows(self):
        """(lo, hi) sample window of every event of the layer."""
        layer = self.layer
        key = ("windows", self.fixed_ms)
        if key not in self._cache:
            session = self.session
            fixed = None if self.fixed_ms is None else int(round(self.fixed_ms * session.sample_rate / 1000.0))
            self._cache[key] = thumbnails.event_windows(layer.starts, layer.ends, session.n_samples, fixed)
        return self._cache[key]

    def shared_range(self):
        """Vertical range covering every shown cell."""
        key = ("range", frozenset(self.labels), frozenset(self.statuses), self.fixed_ms, id(self.session.values))
        if key not in self._cache:
            lo, hi = self.windows()
            shown = self.indices()
            low, high = thumbnails.window_extremes(self.session.values, lo[shown], hi[shown])
            finite = np.isfinite(low) & np.isfinite(high)
            self._cache[key] = (thumbnails.padded_range(low[finite].min(), high[finite].max()) if finite.any()
                                else (-1.0, 1.0))
        return self._cache[key]

    def cell(self, index):
        """Everything needed to draw one event: its window, values, vertical range and texts."""
        layer, session = self.layer, self.session
        lo, hi = self.windows()
        a, b = int(lo[index]), int(hi[index])
        values = session.values[a:b]
        if self.shared_y:
            y_range = self.shared_range()
        else:
            finite = values[np.isfinite(values)]
            y_range = thumbnails.padded_range(finite.min(), finite.max()) if len(finite) else (-1.0, 1.0)
        code = int(layer.codes[index])
        start, end = int(layer.starts[index]), int(layer.ends[index])
        baseline = None
        segments = session.baseline_segments(layer)
        if segments:
            baseline = thumbnails.array_at(segments, [a, b - 1])
        extra = ""
        if self.sort not in (SORT_TIME, SORT_DURATION) and layer.features is not None:
            value = layer.features[index].get(self.sort)
            if value is not None:
                extra = f"{self.sort} {value:.4g}" if isinstance(value, float) else f"{self.sort} {value}"
        return {"index": int(index), "status": session.row_status(int(index)),
                "window": (a, b), "values": values, "event_offsets": (start - a, end - a),
                "y_range": y_range, "code": code, "label": layer.labels[code] if code >= 0 else None,
                "dur_ms": (end - start) * 1000.0 / session.sample_rate,
                "start_s": float(session.time_of(start)), "baseline": baseline, "extra": extra}

    def summary(self, n_selected=0):
        layer = self.layer
        if layer is None:
            return ""
        total, shown = len(layer.starts), len(self.indices())
        text = f"{total:,} events"
        if shown != total:
            text += f" · {shown:,} shown"
        if n_selected:
            text += f" · {n_selected:,} selected"
        compare = self.session.compare_filter
        if compare is not None and self.session.layer(compare[0]) is not None:
            text = f"{compare[1]} vs {self.session.layer(compare[0]).run_title} · " + text
        return text
