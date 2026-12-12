"""Shared analysis-plot navigation, with Shift+left analysis selection."""
import numpy as np
from matplotlib.patches import Rectangle
from matplotlib.widgets import RectangleSelector
from core.plot_interaction_controller import PlotInteractionController
from utils.plot_input import shift_pressed


class AnalysisRectangleSelector(RectangleSelector):
    """Keep the histogram fitting rectangle, entered with Shift+left only."""

    def press(self, event):
        if not shift_pressed(event):
            return False
        return super().press(event)

class AxisView:
    """Minimal visualizer interface for one axis or a group with paired history."""

    def __init__(self, canvas, ax, auto_y=True):
        self.canvas = canvas
        self.fig = canvas.figure
        self.axes = list(ax) if isinstance(ax, (list, tuple)) else [ax]
        self.sync_mode = False
        self.auto_y_enabled = auto_y
        self.controller = None
        self.current_time_axis = None   # 恢复全图的 X 范围（首尾两个值）
        self.original_data = None       # 控制器读数时会读取（主界面为 LdaRecording）

    def is_auto_y(self, ax):
        manual = self.controller.manual_y_axes if self.controller is not None else ()
        return self.auto_y_enabled and ax not in manual


class RegionInteraction(PlotInteractionController):
    """一个子图上的主界面式交互 + Shift+左键拖拽 选择时间段。"""

    SELECT_ALPHA = 0.3

    def __init__(self, view, on_select=None, can_pan=None, after_reset=None, color='#f2b705', minspan=0,
                 can_render=None):
        super().__init__(view)
        view.controller = self
        self.on_select = on_select        # callable(t0, t1)
        self.can_pan = can_pan            # callable(event) -> False 时不开始平移（让给 cursor 拖动）
        self.can_render = can_render      # external drag owns the canvas blit until release
        self.after_reset = after_reset    # 双击恢复后调用（例如重设 Y 范围）
        self.select_color = color
        self.minspan = minspan
        self.selecting = False
        self._sel_button = None
        self._sel_x0 = None
        self._sel_px = None
        self._sel_patch = None
        self._selection_ax = None

    # ------------------------------------------------------------------
    @property
    def ax(self):
        return self._selection_ax if self._selection_ax is not None else self.visualizer.axes[0]

    def _ours(self, event):
        return event.inaxes is not None and event.inaxes in self.visualizer.axes

    def is_toolbar_active(self):
        # Some windows construct their toolbar after the canvas/controller.
        self.toolbar = getattr(self.visualizer.canvas, 'toolbar', None)
        return super().is_toolbar_active()

    def _update_readout_status(self, event):
        # Keep Matplotlib's existing coordinate formatter for frequency / I-V axes.
        if not getattr(self.visualizer, 'preserve_toolbar_readout', False):
            super()._update_readout_status(event)

    @staticmethod
    def _shift(event):
        return shift_pressed(event)

    def _render_available(self):
        if self.can_render is not None and not self.can_render():
            self.draw_timer.stop()
            # The cached full-figure background excludes the cursor while it is dragged.
            self._need_bg_update = True
            return False
        return True

    def on_leave(self, event):
        if self._render_available():
            super().on_leave(event)

    def _deferred_draw(self):
        if self._render_available():
            super()._deferred_draw()

    def _xdata(self, event):
        """事件的 X 数据坐标；移出子图时按像素换算并限制在当前视图内"""
        x0, x1 = sorted(self.ax.get_xlim())
        if event.inaxes is self.ax and event.xdata is not None:
            x = event.xdata
        else:
            x = self.ax.transData.inverted().transform((event.x, event.y))[0]
        return min(max(x, x0), x1)

    def rebind(self, t_first, t_last, keep_history=False):
        """子图被 clear() 重画或数据变化后调用：重建准星，更新"全图"范围。"""
        self.visualizer.current_time_axis = np.array([t_first, t_last], dtype=float)
        if not keep_history:
            self.history_stack.clear()
            self.manual_y_history.clear()
        self.manual_y_axes = {a for a in self.manual_y_axes if a in self.visualizer.axes}
        self.on_plot_updated()

    def disconnect_events(self):
        self.disconnect()

    def disconnect(self):
        self.draw_timer.stop()
        for cid in self.cids:
            self.fig.canvas.mpl_disconnect(cid)
        self.cids = []

    def reset_full_view(self, target_ax=None):
        super().reset_full_view(target_ax)
        if self.after_reset is not None:
            self.after_reset()

    # ------------------------------------------------------------------
    def on_scroll(self, event):
        if self._render_available() and self._ours(event) and not self.selecting:
            super().on_scroll(event)

    def on_button_press(self, event):
        if not self._render_available() or not self._ours(event) or self.is_toolbar_active():
            return
        dbl = getattr(event, 'dblclick', False)
        if self.on_select is not None and not dbl and (event.button == 1 and self._shift(event)):
            self._start_select(event)
            return
        if event.button == 1 and not dbl and self.can_pan is not None and not self.can_pan(event):
            return   # 例如按在 cursor 上：交给 cursor 拖动
        super().on_button_press(event)

    def on_motion_notify(self, event):
        if not self._render_available():
            return
        if self.selecting:
            self._update_select(event)
            if self._ours(event):
                self._update_readout_status(event)
            return
        if self.is_panning or self.is_rect_zooming or self._ours(event):
            super().on_motion_notify(event)
        elif any(line.get_visible() for line in self.crosshair_lines.values()):
            self.on_leave(event)

    def on_button_release(self, event):
        if self.selecting and event.button == self._sel_button:
            self._finish_select(event)
            return
        super().on_button_release(event)

    # ------------------------------------------------------------------
    # 选择时间段
    # ------------------------------------------------------------------
    def _start_select(self, event):
        self._selection_ax = event.inaxes
        self.selecting = True
        self._sel_button = event.button
        self._sel_x0 = self._xdata(event)
        self._sel_px = event.x
        if self._sel_patch is not None and self._sel_patch.axes is not None:
            self._sel_patch.remove()
        self._sel_patch = Rectangle((self._sel_x0, 0), 0, 1, transform=self.ax.get_xaxis_transform(),
                                    facecolor=self.select_color, edgecolor=self.select_color,
                                    alpha=self.SELECT_ALPHA, linewidth=1.0)
        self._sel_patch.set_animated(True)
        self.ax.add_patch(self._sel_patch)

    def _update_select(self, event):
        x = self._xdata(event)
        self._sel_patch.set_x(min(self._sel_x0, x))
        self._sel_patch.set_width(abs(x - self._sel_x0))
        canvas = self.fig.canvas
        if self.bg is not None and not self._need_bg_update:
            canvas.restore_region(self.bg)
            self.ax.draw_artist(self._sel_patch)
            canvas.blit(self.fig.bbox)
        else:
            self.draw_timer.start(16)

    def _finish_select(self, event):
        self.selecting = False
        button, self._sel_button = self._sel_button, None
        if self._sel_patch is not None and self._sel_patch.axes is not None:
            self._sel_patch.remove()
        self._sel_patch = None
        moved = abs(event.x - self._sel_px) > 4
        if moved:
            x1 = self._xdata(event)
            a, b = sorted((self._sel_x0, x1))
            self._selection_ax = None
            self._deferred_draw()
            if b > a and b - a >= self.minspan and self.on_select is not None:
                self.on_select(a, b)
        elif button == 3:
            self.pop_view_history()   # 右键单击：撤销上一步视图（与主界面相同）
        else:
            self._selection_ax = None
            self._deferred_draw()


def bind_navigation(canvas, ax, on_select=None, previous=None, color='#f2b705', minspan=0):
    """Rebind after axes.clear(), leaving data and analysis callbacks unchanged."""
    if previous is not None:
        previous.disconnect_events()
    view = AxisView(canvas, ax, auto_y=False)
    view.preserve_toolbar_readout = True
    controller = RegionInteraction(view, on_select=on_select, color=color, minspan=minspan)
    controller.set_toolbar(getattr(canvas, 'toolbar', None))
    controller.rebind(*view.axes[0].get_xlim())
    return controller

