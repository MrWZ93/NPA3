"""Trace view of the Spikes Detector: the signal, layer lanes, array layers and the event zoom."""
import logging

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.plot_decimation import DecimatedLine, MinMaxDecimator
from gui.styles import MAIN_PLOT_GRID_COLOR, UI, trace_color

from .edit_tools import EditTools
from .review_panel import REVIEW_COLORS
from .layer_artists import LaneCollection, lane_band, lane_decorations, lanes_fraction
from .modules.trace_interaction import TraceInteractionController, TraceView, padded_ylim

logger = logging.getLogger(__name__)

SELECTED_COLOR = "#d0794a"          # 与旧版 Event Detection 的事件色相同
MAX_ARRAY_POINTS = 20000
# 类别名可能是中文，而图表默认字体没有中文字形；标题用"默认字体 + 系统里有的中文字体"逐个回退
CJK_FONTS = ("PingFang SC", "Hiragino Sans GB", "Heiti TC", "STHeiti", "Arial Unicode MS", "Microsoft YaHei",
             "SimHei", "Noto Sans CJK SC", "WenQuanYi Micro Hei")
_caption_fonts = None


def caption_fonts():
    """Font families for text that may contain CJK characters: the plot font first, then installed CJK fonts."""
    global _caption_fonts
    if _caption_fonts is None:
        import matplotlib
        from matplotlib import font_manager
        installed = {font.name for font in font_manager.fontManager.ttflist}
        base = [name for name in matplotlib.rcParams["font.sans-serif"] if name in installed] or ["DejaVu Sans"]
        _caption_fonts = base + [name for name in CJK_FONTS if name in installed]
    return _caption_fonts


class _OffsetDecimator(MinMaxDecimator):
    """Min-max decimation of evenly sampled data whose first point is at time t0 (no time array)."""

    def __init__(self, y, sampling_rate, t0):
        super().__init__(y, None, sampling_rate)
        self.t0 = float(t0)

    def view_key(self, x0, x1, width_px):
        return super().view_key(x0 - self.t0, x1 - self.t0, width_px)

    def select(self, key):
        xs, ys = super().select(key)
        return xs + self.t0, ys


class _Readout:
    """Stands in for the Matplotlib toolbar: the interaction controller writes cursor readouts to it."""
    mode = ""

    def __init__(self, label):
        self._label = label

    def set_message(self, message):
        self._label.setText(message)


class _Canvas(FigureCanvas):
    def __init__(self):
        self.fig = Figure(figsize=(8, 5), dpi=100)
        super().__init__(self.fig)
        self.fig.patch.set_facecolor(UI["surface"])
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def contextMenuEvent(self, event):       # 右键用于撤销视图，不弹菜单
        event.accept()


class TracePanel(QWidget):
    event_clicked = pyqtSignal(int, int)     # file sample, tolerance in samples
    lane_clicked = pyqtSignal(str, int, int) # layer id, file sample, tolerance: a click on one layer's lane
    view_changed = pyqtSignal()

    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self._slice = None                   # (start, end) of the data currently drawn
        self._t0 = 0.0
        self._layer_artists = []
        self._selection_artists = []
        self._click_px = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        header = QHBoxLayout()
        header.setContentsMargins(10, 6, 10, 0)
        self.title = QLabel("I-t trace")
        self.title.setStyleSheet(f"font-weight: 600; font-size: 12px; color: {UI['text']};")
        self.readout = QLabel("")
        self.readout.setStyleSheet(f"color: {UI['muted']}; font-size: 11px;")
        header.addWidget(self.title)
        header.addStretch(1)
        header.addWidget(self.readout)
        layout.addLayout(header)

        self.canvas = _Canvas()
        self.canvas.setMinimumSize(520, 300)
        layout.addWidget(self.canvas, 1)
        grid = self.canvas.fig.add_gridspec(2, 1, height_ratios=[3, 1.3])
        self.ax_trace = self.canvas.fig.add_subplot(grid[0])
        self.ax_zoom = self.canvas.fig.add_subplot(grid[1])
        self.canvas.fig.subplots_adjust(left=0.075, right=0.985, top=0.975, bottom=0.095, hspace=0.36)

        self.view = TraceView(self.canvas, self.ax_trace)
        self.controller = TraceInteractionController(self.view)
        self.view.controller = self.controller
        self.controller.set_toolbar(_Readout(self.readout))
        self.canvas.mpl_connect("button_press_event", self._on_press)
        self.canvas.mpl_connect("button_release_event", self._on_release)
        self.zoom_ms_of, self.zoom_sample_of = None, None     # 放大图横轴（毫秒）与文件采样点的换算
        self.tools = EditTools(self)
        self._draw_empty()

    # ------------------------------------------------------------ drawing
    @staticmethod
    def _style(ax):
        ax.set_facecolor(UI["surface"])
        ax.grid(True, linestyle="-", linewidth=0.6, color=MAIN_PLOT_GRID_COLOR)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(UI["border_strong"])
            ax.spines[side].set_linewidth(0.8)
        ax.tick_params(labelsize=9, colors=UI["muted"], length=3)

    def _message(self, ax, text):
        ax.clear()
        ax.set_xticks([])
        ax.set_yticks([])
        for side in ("top", "right", "left", "bottom"):
            ax.spines[side].set_visible(False)
        ax.text(0.5, 0.5, text, ha="center", va="center", transform=ax.transAxes, fontsize=10, color=UI["muted"])

    def _draw_empty(self):
        self._slice = None
        self._layer_artists, self._selection_artists = [], []
        self._message(self.ax_trace, "Open a recording in the main window to see it here.")
        self._message(self.ax_zoom, "Select an event to see it here.")
        self.canvas.draw_idle()

    def _channel_label(self):
        name = (self.session.channel_key or "").split("/")[-1]
        return f"{name} ({self.session.unit})" if self.session.unit else name

    def _plot_values(self, ax, values, start_sample, step=1, **kwargs):
        """Plot evenly spaced values whose first point is file sample `start_sample`."""
        session = self.session
        fs = session.sample_rate / step
        if session.time_base.gaps:
            samples = start_sample + np.arange(len(values), dtype=np.int64) * step
            stride = max(1, len(values) // MAX_ARRAY_POINTS) if step > 1 else 1
            if step == 1 and len(values) > 50000:
                times = np.asarray(session.time_of(samples), dtype=float)
                line = DecimatedLine(MinMaxDecimator(values, times, fs), **kwargs)
                ax.add_line(line)
                return line
            return ax.plot(session.time_of(samples[::stride]), values[::stride], **kwargs)[0]
        t0 = float(session.time_of(start_sample))
        decimator = _OffsetDecimator(values, fs, t0)
        if decimator.active:
            line = DecimatedLine(decimator, **kwargs)
            ax.add_line(line)
            return line
        return ax.plot(t0 + np.arange(len(values)) / fs, values, **kwargs)[0]

    def rebuild(self, keep_view=False):
        """Redraw the trace for the session's current channel and range."""
        session = self.session
        if not session.linked or session.values is None:
            self._draw_empty()
            return
        previous = self.ax_trace.get_xlim() if (keep_view and self._slice is not None) else None
        manual_y = keep_view and self.ax_trace in self.controller.manual_y_axes
        previous_y = self.ax_trace.get_ylim()
        item = session.range
        self._slice = (item.start, item.end)
        ax = self.ax_trace
        ax.clear()
        self._layer_artists, self._selection_artists = [], []
        self._style(ax)
        label = self._channel_label()
        self._plot_values(ax, session.values[item.start:item.end], item.start, color=trace_color(label), linewidth=0.7)
        t_first, t_last = (float(v) for v in session.time_of([item.start, item.end]))
        self._t0 = t_first
        ax.set_ylabel(label, fontsize=9, color=UI["muted"])
        ax.set_xlabel("Time (s)", fontsize=9, color=UI["muted"])
        ax.ticklabel_format(axis="x", useOffset=False)
        ax.set_xlim(previous if previous is not None else (t_first, t_last))
        ax.callbacks.connect("xlim_changed", self._on_xlim_changed)
        self.controller.rebind_axes(ax, t_first, t_last)
        if manual_y:
            ax.set_ylim(previous_y)
            self.controller.manual_y_axes.add(ax)
        self.refresh_layers(draw=False)
        self.refresh_selection(draw=False)
        self._apply_auto_y()
        self.canvas.draw_idle()

    def refresh_layers(self, draw=True):
        """Layer visibility changed: rebuild the lanes and array-layer lines on the trace."""
        if self._slice is None:
            return
        for artist in self._layer_artists:
            try:
                artist.remove()
            except (ValueError, NotImplementedError):
                pass
        self._layer_artists = []
        session, ax = self.session, self.ax_trace
        for lane, layer in enumerate(session.visible_interval_layers()):
            artist = LaneCollection(layer, lane, session.time_of, session.sample_of,
                                    transform=ax.get_xaxis_transform())
            ax.add_collection(artist, autolim=False)
            self._layer_artists.append(artist)
            for extra in lane_decorations(layer, lane, session.time_of, session.sample_of, ax.get_xaxis_transform()):
                ax.add_collection(extra, autolim=False)
                self._layer_artists.append(extra)
        for a, b in session.excluded_ranges():           # 排除区间：灰色斜纹
            t0, t1 = (float(v) for v in session.time_of([a, b]))
            patch = Rectangle((t0, 0), t1 - t0, 1, transform=ax.get_xaxis_transform(), facecolor="#8a929c", alpha=0.18,
                              edgecolor="#8a929c", hatch="///", linewidth=0, zorder=1.2)
            patch._npa_excluded = True
            ax.add_patch(patch)
            self._layer_artists.append(patch)
        for a, b, selection in session.reviewed_ranges():        # 已审核的范围：trace 下沿的细带
            t0, t1 = (float(v) for v in session.time_of([a, b]))
            band = Rectangle((t0, 0), t1 - t0, 0.014, transform=ax.get_xaxis_transform(), linewidth=0, zorder=3.2,
                             facecolor=REVIEW_COLORS[selection], alpha=0.9 if selection == "complete" else 0.55)
            band._npa_reviewed = selection
            ax.add_patch(band)
            self._layer_artists.append(band)
        start, end = self._slice
        for layer in session.visible_array_layers():
            style = dict(color=layer.color, linewidth=1.0, zorder=2.5)
            if layer.kind == "baseline":
                style["linestyle"] = "--"
            for seg_start, step, values in layer.segments or []:
                first = max(0, -(-(start - seg_start) // step))
                last = min(len(values), -(-(end - seg_start) // step))
                if last > first:
                    line = self._plot_values(ax, values[first:last], seg_start + first * step, step, **style)
                    line._npa_layer = True
                    self._layer_artists.append(line)
        if draw:
            self._apply_auto_y()
            self.refresh_selection(draw=False)
            self.canvas.draw_idle()

    def refresh_selection(self, draw=True):
        """Selection changed: move the highlight on the trace and redraw the zoom plot."""
        for artist in self._selection_artists:
            try:
                artist.remove()
            except (ValueError, NotImplementedError):
                pass
        self._selection_artists = []
        session = self.session
        span = session.selected_span() if self._slice is not None else None
        if span is None:
            self._message(self.ax_zoom, "Select an event to see it here." if session.active is not None
                          else "Tick an event layer on the left, then select an event.")
        else:
            t0, t1 = (float(v) for v in session.time_of(span))
            transform = self.ax_trace.get_xaxis_transform()
            band = Rectangle((t0, 0), t1 - t0, 1, transform=transform, facecolor=SELECTED_COLOR, alpha=0.22,
                             edgecolor="none", zorder=1.5)
            edge = Line2D([t0, t0], [0, 1], transform=transform, color=SELECTED_COLOR, linewidth=1.0, alpha=0.9, zorder=1.6)
            self.ax_trace.add_patch(band)
            self.ax_trace.add_artist(edge)
            self._selection_artists = [band, edge]
            self._draw_zoom(span)
            self.tools.redraw_lines()
        if draw:
            self.canvas.draw_idle()

    def _draw_zoom(self, span):
        session, ax = self.session, self.ax_zoom
        z0, z1 = session.zoom_window()
        ax.clear()
        self._style(ax)
        values = session.values[z0:z1]
        origin = float(session.time_of(span[0]))

        def to_ms(samples):                      # 横轴：距事件起点的毫秒数
            return (np.asarray(session.time_of(samples), dtype=float) - origin) * 1000.0

        def from_ms(x):
            return session.sample_of(x / 1000.0 + origin)

        self.zoom_ms_of, self.zoom_sample_of = to_ms, from_ms
        times = to_ms(np.arange(z0, z1, dtype=np.int64))
        ax.plot(times, values, color=trace_color(self._channel_label()), linewidth=0.9)
        lo, hi = float(np.nanmin(values)), float(np.nanmax(values))
        for layer in session.visible_array_layers():
            for seg_start, step, seg_values in layer.segments or []:
                first = max(0, -(-(z0 - seg_start) // step))
                last = min(len(seg_values), -(-(z1 - seg_start) // step))
                if last > first:
                    seg = np.asarray(seg_values[first:last], dtype=float)
                    ax.plot(to_ms(seg_start + np.arange(first, last, dtype=np.int64) * step), seg,
                            color=layer.color, linewidth=1.0, linestyle="--" if layer.kind == "baseline" else "-")
                    if np.isfinite(seg).any():
                        lo, hi = min(lo, float(np.nanmin(seg))), max(hi, float(np.nanmax(seg)))
        t0, t1 = (float(v) for v in to_ms(np.asarray(span)))
        ax.axvspan(t0, t1, facecolor=SELECTED_COLOR, alpha=0.16, edgecolor="none", zorder=0.5)
        lanes = session.visible_interval_layers()
        for lane, layer in enumerate(lanes):
            ax.add_collection(LaneCollection(layer, lane, to_ms, from_ms,
                                             transform=ax.get_xaxis_transform()), autolim=False)
        ax.set_xlim(times[0], times[-1] + 1000.0 / session.sample_rate)
        ax.ticklabel_format(axis="x", useOffset=False)
        ax.set_xlabel("Time from event start (ms)", fontsize=8, color=UI["muted"], labelpad=1)
        lo, hi = padded_ylim(lo, hi)
        ax.set_ylim(lo, lo + (hi - lo) / max(1.0 - lanes_fraction(len(lanes)) * 2.2, 0.3))    # 放大图更矮，横带占比更大
        row = session.event_row(session.selected)
        order = session.order()
        position = np.flatnonzero(order == session.selected)
        where = f"Event {int(position[0]) + 1} of {len(order)}" if len(position) else f"Event #{row['index'] + 1}"
        text = " · ".join(part for part in (where, row["label"], f"{row['dur_ms']:.3g} ms") if part)
        ax.set_title(text, fontsize=9, loc="left", color=UI["text"], pad=3, fontfamily=caption_fonts())

    # ------------------------------------------------------------ view
    def _visible_range(self):
        """(min, max) of the drawn signal inside the current x range, or None."""
        session = self.session
        start, end = self._slice
        x0, x1 = sorted(self.ax_trace.get_xlim())
        i0 = max(start, session.sample_of(x0))
        i1 = min(end, session.sample_of(x1) + 2)
        if i1 <= i0:
            return None
        segment = session.values[i0:i1]
        lo, hi = np.nanmin(segment), np.nanmax(segment)
        if not (np.isfinite(lo) and np.isfinite(hi)):
            return None
        return float(lo), float(hi), x0, x1

    def _apply_auto_y(self):
        if self._slice is None or not self.view.is_auto_y(self.ax_trace):
            return
        found = self._visible_range()
        if found is None:
            return
        lo, hi, x0, x1 = found
        for line in self.ax_trace.get_lines():
            if not getattr(line, "_npa_layer", False) or not line.get_visible():
                continue
            if hasattr(line, "refresh_for_view"):
                line.refresh_for_view()
            xd, yd = np.asarray(line.get_xdata(), dtype=float), np.asarray(line.get_ydata(), dtype=float)
            inside = yd[(xd >= x0) & (xd <= x1)]
            inside = inside[np.isfinite(inside)]
            if inside.size:
                lo, hi = min(lo, float(inside.min())), max(hi, float(inside.max()))
        lo, hi = padded_ylim(lo, hi)
        lanes = lanes_fraction(len(self.session.visible_interval_layers()))
        self.ax_trace.set_ylim(lo, lo + (hi - lo) / max(1.0 - lanes, 0.3))       # 给顶部的横带留出位置

    def _on_xlim_changed(self, ax):
        try:
            self._apply_auto_y()
        except Exception as error:
            logger.warning("Auto Y failed (%s)", type(error).__name__)
        self.view_changed.emit()

    def view_samples(self):
        """Visible range as file samples [start, end), or None when nothing is drawn."""
        if self._slice is None:
            return None
        x0, x1 = sorted(self.ax_trace.get_xlim())
        start = max(self._slice[0], self.session.sample_of(x0))
        end = min(self._slice[1], self.session.sample_ceil(x1))
        return (start, max(end, start + 1))

    def set_view_samples(self, start, end, record=True):
        if self._slice is None:
            return
        if record:
            self.controller.push_view_history()
        t0, t1 = (float(v) for v in self.session.time_of([start, end]))
        self.ax_trace.set_xlim(t0, t1)
        self.canvas.draw_idle()

    def reset_view(self):
        if self._slice is not None:
            self.controller.reset_full_view()

    def zoom_to_selected(self):
        window = self.session.zoom_window(margin_factor=2.0, min_margin_s=0.005)
        if window is not None:
            self.set_view_samples(*window)

    def ensure_selected_visible(self):
        """Pan (keeping the zoom width) so that the selected event is inside the view."""
        span = self.session.selected_span()
        view = self.view_samples()
        if span is None or view is None or (view[0] <= span[0] and span[1] <= view[1]):
            return
        width = view[1] - view[0]
        if span[1] - span[0] >= width:
            self.zoom_to_selected()
            return
        center = (span[0] + span[1]) // 2
        start = min(max(self._slice[0], center - width // 2), max(self._slice[1] - width, self._slice[0]))
        self.set_view_samples(start, start + width)

    # ------------------------------------------------------------ mouse
    def _on_press(self, event):
        single = event.button == 1 and not getattr(event, "dblclick", False) and event.inaxes is self.ax_trace
        self._click_px = (event.x, event.y) if single else None

    def _on_release(self, event):
        """A left click without dragging selects the event at that position."""
        press, self._click_px = self._click_px, None
        if press is None or event.button != 1 or event.xdata is None or self._slice is None or self.tools.mode:
            return
        if abs(event.x - press[0]) > 3 or abs(event.y - press[1]) > 3:
            return
        x0, x1 = sorted(self.ax_trace.get_xlim())
        tolerance = int(abs(x1 - x0) * 0.005 * self.session.sample_rate)        # 视图宽度的 0.5% 以内算点中
        sample = self.session.sample_of(event.xdata)
        if event.inaxes is self.ax_trace:                # 点在某一排横带上：选那个图层的事件
            height = self.ax_trace.transAxes.inverted().transform((event.x, event.y))[1]
            for lane, layer in enumerate(self.session.visible_interval_layers()):
                bottom, top = lane_band(lane)
                if bottom - 0.009 <= height <= top + 0.004:
                    self.lane_clicked.emit(layer.id, sample, tolerance)
                    return
        self.event_clicked.emit(sample, tolerance)
