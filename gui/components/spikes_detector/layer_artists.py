"""Matplotlib artists for layers on the trace (design doc 9.4).

Interval layers are drawn as a lane along the top of the axes. On every draw the lane takes only
the events inside the current view; when there are more than MAX_EXACT of them they are merged
per pixel column first, so the cost does not grow with the size of the layer.
"""
import numpy as np
from matplotlib.collections import PolyCollection

from core.analysis import intervals

MAX_EXACT = 2000
LANE_HEIGHT = 0.034        # 轴坐标（0–1）里一条横带的高度
LANE_GAP = 0.010
LANE_TOP = 0.012


def lane_band(lane):
    """(bottom, top) of lane number `lane` (0 = topmost) in axes coordinates."""
    top = 1.0 - LANE_TOP - lane * (LANE_HEIGHT + LANE_GAP)
    return top - LANE_HEIGHT, top


def lanes_fraction(n_lanes):
    """Fraction of the axes height taken by `n_lanes` lanes at the top."""
    return 0.0 if n_lanes <= 0 else LANE_TOP + n_lanes * (LANE_HEIGHT + LANE_GAP)


def lane_rectangles(starts, ends, lo, hi, n_columns, max_exact=MAX_EXACT):
    """Sample-coordinate rectangles to draw for the view [lo, hi): (left, right, merged)."""
    index = intervals.visible(starts, ends, lo, hi)
    if len(index) > max_exact:
        left, right = intervals.merge_to_columns(starts, ends, lo, hi, n_columns)
        return left, right, True
    return np.asarray(starts)[index].astype(float), np.asarray(ends)[index].astype(float), False


class LaneCollection(PolyCollection):
    """One interval layer as a row of rectangles; refreshed for the visible range on each draw."""

    def __init__(self, layer, lane, time_of, sample_of, **kwargs):
        kwargs.setdefault("facecolors", layer.color)
        kwargs.setdefault("edgecolors", "none")
        kwargs.setdefault("linewidths", 0)
        kwargs.setdefault("zorder", 3)
        super().__init__([], **kwargs)
        self.layer, self.lane = layer, lane
        self._time_of, self._sample_of = time_of, sample_of
        self._key = None
        self.n_visible = 0
        self.merged = False

    def refresh_for_view(self):
        ax = self.axes
        if ax is None or self.layer.starts is None:
            return
        x0, x1 = sorted(ax.get_xlim())
        width_px = max(int(ax.bbox.width), 1)
        lo, hi = self._sample_of(x0), self._sample_of(x1) + 1
        key = (lo, hi, width_px, self.lane, len(self.layer.starts))
        if key == self._key:
            return
        self._key = key
        left, right, self.merged = lane_rectangles(self.layer.starts, self.layer.ends, lo, hi, width_px)
        self.n_visible = len(left)
        if len(left) == 0:
            self.set_verts([])
            return
        ta = np.asarray(self._time_of(np.round(left).astype(np.int64)), dtype=float)
        tb = np.asarray(self._time_of(np.round(right).astype(np.int64)), dtype=float)
        tb = np.maximum(tb, ta + (x1 - x0) / width_px)           # 至少一个像素宽，短事件缩小后也看得见
        y0, y1 = lane_band(self.lane)
        verts = np.empty((len(ta), 4, 2))
        verts[:, 0, 0] = verts[:, 3, 0] = ta
        verts[:, 1, 0] = verts[:, 2, 0] = tb
        verts[:, 0, 1] = verts[:, 1, 1] = y0
        verts[:, 2, 1] = verts[:, 3, 1] = y1
        self.set_verts(verts, closed=True)

    def draw(self, renderer):
        try:
            self.refresh_for_view()
        except Exception as error:            # 出错时保留上一次的图形，不影响界面
            print(f"Layer lane refresh failed: {error}")
        super().draw(renderer)
