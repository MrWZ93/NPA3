#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把主界面的缩放 / 平移交互 (core/plot_interaction_controller.py) 用到 Spikes Detector 的
I-t Trace 子图上，只作用于这一个子图（下方的事件放大图不受影响）。

操作与主界面相同:
  左键拖拽 平移（Y 自动时只平移 X）    右键拖拽 框选放大    右键单击 撤销上一步
  双击左键 恢复全图                    滚轮 X 缩放          Shift+滚轮 Y 缩放（之后 Y 变为手动）
另外: 左键单击（不拖动）选中所点位置的事件。

PlotInteractionController 需要一个 "visualizer" 对象（fig / axes / sync_mode /
current_time_axis / is_auto_y）。这里用 TraceView 提供，axes 只包含 trace 子图。
控制器本身不改；子类只把落在其它子图里的鼠标事件过滤掉。
"""

import numpy as np

from core.plot_interaction_controller import PlotInteractionController

AUTO_Y_MARGIN = 0.06   # 与主界面 DataVisualizer.auto_y_margin 相同


class TraceView:
    """PlotInteractionController 需要的最小 visualizer 接口，只暴露 trace 子图。"""

    def __init__(self, canvas, ax):
        self.canvas = canvas
        self.fig = canvas.fig
        self.axes = [ax]
        self.sync_mode = False
        self.auto_y_enabled = True
        self.controller = None
        self.current_time_axis = None   # 只需要首尾两个值（恢复全图用）
        self.original_data = None       # 控制器的读数会读取（主界面为 LdaRecording）；没有它鼠标移动时报错

    def is_auto_y(self, ax):
        manual = self.controller.manual_y_axes if self.controller is not None else ()
        return self.auto_y_enabled and ax not in manual


class TraceInteractionController(PlotInteractionController):
    """只响应 trace 子图内的鼠标事件。"""

    suspended = False            # True：暂时不响应（正在 trace 上拖选一段，见 edit_tools.py）

    def _ours(self, event):
        return not self.suspended and event.inaxes is not None and event.inaxes in self.visualizer.axes

    def on_scroll(self, event):
        if self._ours(event):
            super().on_scroll(event)

    def on_button_press(self, event):
        if self._ours(event):
            super().on_button_press(event)

    def on_motion_notify(self, event):
        # 拖拽进行中时即使移出子图也交给父类处理；否则只在 trace 子图内显示准星
        if (not self.suspended and (self.is_panning or self.is_rect_zooming)) or self._ours(event):
            super().on_motion_notify(event)
        elif any(line.get_visible() for line in self.crosshair_lines.values()):
            self.on_leave(event)

    def rebind_axes(self, ax, t_first, t_last):
        """trace 子图被 clear() 重画后调用：重建准星、清空视图历史。"""
        self.visualizer.axes = [ax]
        self.visualizer.current_time_axis = np.array([t_first, t_last], dtype=float)
        self.history_stack.clear()
        self.manual_y_history.clear()
        self.manual_y_axes = {a for a in self.manual_y_axes if a is ax}
        self.on_plot_updated()

    def disconnect(self):
        for cid in self.cids:
            self.fig.canvas.mpl_disconnect(cid)
        self.cids = []


def visible_range(y, fs, t0, x0, x1):
    """均匀采样数据 y（第一个点的时间为 t0）在 [x0, x1] 内的 (min, max)；无数据返回 None。"""
    n = len(y)
    i0 = max(0, int(np.floor((min(x0, x1) - t0) * fs)))
    i1 = min(n, int(np.ceil((max(x0, x1) - t0) * fs)) + 1)
    if i1 <= i0:
        return None
    seg = y[i0:i1]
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
