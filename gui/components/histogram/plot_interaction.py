#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Histogram 对话框 Main View 的鼠标交互：沿用主界面的 PlotInteractionController，
再加上本窗口自己的"选区"手势。Full Data 和 Highlighted Region 各用一个控制器，互不联动。

与主界面相同:
  滚轮 X 缩放            Shift+滚轮 Y 缩放（之后该子图 Y 为手动）
  左键拖拽 平移          右键单击 撤销上一步视图        双击左键 恢复全图
本窗口不同:
  右键拖拽 / Shift+左键拖拽 = 选择时间段（主界面是框选放大）。
    Full Data 中：设定高亮区域（Window… 拾取基线时为基线时间窗）；
    Highlighted Region 中：重新选定 / 收紧高亮区域。
  Highlighted Region 中在 cursor 线附近按下左键时拖动 cursor，不平移。
"""

import numpy as np
from matplotlib.patches import Rectangle

from core.plot_interaction_controller import PlotInteractionController

AUTO_Y_MARGIN = 0.06   # 与主界面 DataVisualizer.auto_y_margin 相同


class AxisView:
    """PlotInteractionController 需要的最小 visualizer 接口，只包含一个子图。"""

    def __init__(self, canvas, ax, auto_y=True):
        self.canvas = canvas
        self.fig = canvas.fig
        self.axes = [ax]
        self.sync_mode = False
        self.auto_y_enabled = auto_y
        self.controller = None
        self.current_time_axis = None   # 恢复全图的 X 范围（首尾两个值）
        self.original_data = None       # 控制器读数时会读取（主界面为 LdaRecording）

    def is_auto_y(self, ax):
        manual = self.controller.manual_y_axes if self.controller is not None else ()
        return ax not in manual


class RegionInteraction(PlotInteractionController):
    """一个子图上的主界面式交互 + 右键拖拽 / Shift+左键拖拽 选择时间段。"""

    SELECT_ALPHA = 0.3

    def __init__(self, view, on_select=None, can_pan=None, after_reset=None, color='#f2b705'):
        super().__init__(view)
        view.controller = self
        self.on_select = on_select        # callable(t0, t1)
        self.can_pan = can_pan            # callable(event) -> False 时不开始平移（让给 cursor 拖动）
        self.after_reset = after_reset    # 双击恢复后调用（例如重设 Y 范围）
        self.select_color = color
        self.selecting = False
        self._sel_button = None
        self._sel_x0 = None
        self._sel_px = None
        self._sel_patch = None

    # ------------------------------------------------------------------
    @property
    def ax(self):
        return self.visualizer.axes[0]

    def _ours(self, event):
        return event.inaxes is not None and event.inaxes is self.ax

    @staticmethod
    def _shift(event):
        return bool(event.key and 'shift' in event.key)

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
        self.manual_y_axes = {a for a in self.manual_y_axes if a is self.ax}
        self.on_plot_updated()

    def disconnect(self):
        for cid in self.cids:
            self.fig.canvas.mpl_disconnect(cid)
        self.cids = []

    def reset_full_view(self, target_ax=None):
        super().reset_full_view(target_ax)
        if self.after_reset is not None:
            self.after_reset()

    # ------------------------------------------------------------------
    def on_scroll(self, event):
        if self._ours(event) and not self.selecting:
            super().on_scroll(event)

    def on_button_press(self, event):
        if not self._ours(event) or self.is_toolbar_active():
            return
        dbl = getattr(event, 'dblclick', False)
        if self.on_select is not None and not dbl and (event.button == 3 or (event.button == 1 and self._shift(event))):
            self._start_select(event)
            return
        if event.button == 1 and not dbl and self.can_pan is not None and not self.can_pan(event):
            return   # 例如按在 cursor 上：交给 cursor 拖动
        super().on_button_press(event)

    def on_motion_notify(self, event):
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
            self._deferred_draw()
            if b > a and self.on_select is not None:
                self.on_select(a, b)
        elif button == 3:
            self.pop_view_history()   # 右键单击：撤销上一步视图（与主界面相同）
        else:
            self._deferred_draw()


def visible_range(y, fs, x0, x1):
    """均匀采样数据 y（第一个点时间为 0）在 [x0, x1] 内的 (min, max)；无数据返回 None。"""
    n = len(y)
    i0 = max(0, int(np.floor(min(x0, x1) * fs)))
    i1 = min(n, int(np.ceil(max(x0, x1) * fs)) + 1)
    if i1 <= i0:
        return None
    seg = y[i0:i1]
    with np.errstate(all='ignore'):
        lo, hi = np.nanmin(seg), np.nanmax(seg)
    if not (np.isfinite(lo) and np.isfinite(hi)):
        return None
    return float(lo), float(hi)


def padded_ylim(lo, hi, margin=AUTO_Y_MARGIN):
    span = hi - lo
    if span <= 0:
        span = abs(lo) * 0.1 if lo != 0 else 1.0
        lo, hi = lo - span / 2, hi + span / 2
    pad = span * margin
    return lo - pad, hi + pad
