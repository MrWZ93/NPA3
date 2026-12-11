"""Editing with the mouse on the trace plots (phase-2 design doc 4.1, step 2D).

One mode at a time:
  boundaries  two lines in the zoom plot mark the selected event's start and end; drag them, then commit
  split       one click in the zoom plot: the event is cut there
  add         drag across the trace: a missed event
  exclude     drag across the trace: a range to leave out
The tools only report what the user picked; the main window turns it into a correction.
"""
from matplotlib.patches import Rectangle
from PyQt6.QtCore import QObject, pyqtSignal

from gui.styles import UI

GRAB_PIXELS = 8
HINTS = {"boundaries": "Drag the two lines in the lower plot to the event's start and end, then press Enter "
                       "(or click Boundaries again). Esc cancels.",
         "split": "Click in the lower plot where the event should be cut. Esc cancels.",
         "add": "Drag across the missed event on the trace. Esc cancels.",
         "exclude": "Drag across the range to leave out on the trace. Esc cancels."}


class EditTools(QObject):
    boundaries_picked = pyqtSignal(int, int)      # new start, new end (file samples)
    split_picked = pyqtSignal(int)                # cut position
    span_picked = pyqtSignal(str, int, int)       # "add" | "exclude", start, end
    mode_changed = pyqtSignal(str)                # "" when idle

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.mode = ""
        self.limits = None                        # (lowest start, highest end) for the boundary lines
        self.edges = None                         # [start sample, end sample] while moving boundaries
        self._lines, self._dragging, self._band, self._anchor = [], None, None, None
        canvas = panel.canvas
        canvas.mpl_connect("button_press_event", self._press)
        canvas.mpl_connect("motion_notify_event", self._motion)
        canvas.mpl_connect("button_release_event", self._release)

    # ------------------------------------------------------------ modes
    def start(self, mode, limits=None):
        self.cancel()
        session = self.panel.session
        if mode in ("boundaries", "split") and session.selected_span() is None:
            return False
        self.mode, self.limits = mode, limits
        if mode == "boundaries":
            self.edges = list(session.selected_span())
            self.redraw_lines()
        if mode in ("add", "exclude"):
            self.panel.controller.suspended = True          # 拖动时不平移 trace
        self.mode_changed.emit(mode)
        return True

    def cancel(self):
        if not self.mode:
            return
        self._clear()
        self.mode = ""
        self.mode_changed.emit("")

    def commit(self):
        """Boundaries mode: report the two lines' positions."""
        if self.mode != "boundaries" or self.edges is None:
            return
        start, end = sorted(self.edges)
        self._clear()
        self.mode = ""
        self.mode_changed.emit("")
        self.boundaries_picked.emit(int(start), int(end))

    def _clear(self):
        for artist in self._lines + ([self._band] if self._band is not None else []):
            try:
                artist.remove()
            except (ValueError, NotImplementedError):
                pass
        self._lines, self._band, self._dragging, self._anchor, self.edges = [], None, None, None, None
        self.panel.controller.suspended = False
        self.panel.canvas.draw_idle()

    # ------------------------------------------------------------ boundary lines in the zoom plot
    def redraw_lines(self):
        """(Re)create the two lines; the zoom plot is cleared whenever it is redrawn."""
        if self.mode != "boundaries" or self.edges is None or self.panel.zoom_ms_of is None:
            return
        self._lines = [self.panel.ax_zoom.axvline(float(self.panel.zoom_ms_of(sample)), color=UI["accent"],
                                                  linewidth=1.6, zorder=6) for sample in self.edges]
        self.panel.canvas.draw_idle()

    def move_edge(self, which, sample):
        """Put the start (0) or end (1) line at `sample`, inside the limits and not past the other line."""
        if self.edges is None:
            return
        low, high = self.limits or (0, self.panel.session.n_samples)
        sample = int(min(max(sample, low), high))
        sample = min(sample, self.edges[1] - 1) if which == 0 else max(sample, self.edges[0] + 1)
        self.edges[which] = sample
        if len(self._lines) == 2 and self.panel.zoom_ms_of is not None:
            x = float(self.panel.zoom_ms_of(sample))
            self._lines[which].set_xdata([x, x])
            self.panel.canvas.draw_idle()

    # ------------------------------------------------------------ mouse
    def _press(self, event):
        if not self.mode or event.button != 1 or event.xdata is None:
            return
        panel = self.panel
        if self.mode == "boundaries" and event.inaxes is panel.ax_zoom and self._lines:
            pixels = [abs(panel.ax_zoom.transData.transform((line.get_xdata()[0], 0))[0] - event.x) for line in self._lines]
            nearest = int(pixels[1] < pixels[0])
            self._dragging = nearest if pixels[nearest] <= GRAB_PIXELS else None
        elif self.mode == "split" and event.inaxes is panel.ax_zoom and panel.zoom_sample_of is not None:
            sample = int(panel.zoom_sample_of(event.xdata))
            self._clear()
            self.mode = ""
            self.mode_changed.emit("")
            self.split_picked.emit(sample)
        elif self.mode in ("add", "exclude") and event.inaxes is panel.ax_trace:
            self._anchor = event.xdata
            self._band = Rectangle((event.xdata, 0), 0, 1, transform=panel.ax_trace.get_xaxis_transform(),
                                   facecolor=UI["accent"] if self.mode == "add" else "#8a929c", alpha=0.25,
                                   edgecolor="none", zorder=5)
            panel.ax_trace.add_patch(self._band)

    def _motion(self, event):
        if event.xdata is None:
            return
        panel = self.panel
        if self.mode == "boundaries" and self._dragging is not None and event.inaxes is panel.ax_zoom:
            self.move_edge(self._dragging, int(panel.zoom_sample_of(event.xdata)))
        elif self._band is not None and self._anchor is not None and event.inaxes is panel.ax_trace:
            self._band.set_x(min(self._anchor, event.xdata))
            self._band.set_width(abs(event.xdata - self._anchor))
            panel.canvas.draw_idle()

    def _release(self, event):
        if self.mode == "boundaries":
            self._dragging = None
        elif self._band is not None and self._anchor is not None:
            end_x = event.xdata if event.xdata is not None and event.inaxes is self.panel.ax_trace else None
            mode, anchor = self.mode, self._anchor
            self._clear()
            self.mode = ""
            self.mode_changed.emit("")
            if end_x is not None:
                session = self.panel.session
                start, end = sorted((session.sample_of(anchor), session.sample_ceil(end_x)))
                if end - start >= 2:
                    self.span_picked.emit(mode, int(start), int(end))
