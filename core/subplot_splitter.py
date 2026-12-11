#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
主界面子图之间的拖动分隔条

- 鼠标移到两个子图之间的空隙（或子图上/下边缘 ±5 px）时光标变为上下箭头；
- 按住左键上下拖动，调整这两个子图的高度比例（两者高度之和不变，其余子图不动）；
- 在分隔处双击：所有子图恢复等高。

只改变 GridSpec 的 height_ratios 并重新定位子图，不重新绘制数据。松开鼠标后，
比例写回 DataVisualizer.subplot_heights（按通道名），之后重绘、切换文件时沿用，
View 标签页的 Configure… 对话框和导出图也读取同一份数值。
"""

from PyQt6.QtCore import Qt


class SubplotSplitter:
    MIN_HEIGHT_PX = 48   # 每个子图的最小高度（逻辑像素）
    GRAB_PX = 5          # 分隔处上下各多少逻辑像素可以抓取

    def __init__(self, visualizer):
        self.vis = visualizer            # DataVisualizer (FigureCanvas)
        self.fig = visualizer.fig
        self.enabled = True
        self.dragging = False
        self._drag = None                # 拖动开始时的状态
        self._hover = False
        canvas = self.fig.canvas
        canvas.mpl_connect('motion_notify_event', self._on_motion)
        canvas.mpl_connect('button_press_event', self._on_press)
        canvas.mpl_connect('button_release_event', self._on_release)
        canvas.mpl_connect('figure_leave_event', self._on_leave)

    # ------------------------------------------------------------------
    # 几何
    # ------------------------------------------------------------------
    def _dpr(self):
        return float(getattr(self.fig.canvas, 'device_pixel_ratio', 1.0) or 1.0)

    def _stack(self):
        """按行排好的 (row, ax) 列表；子图不是同一个单列 GridSpec 时返回 []"""
        axes = list(self.vis.axes)
        if len(axes) < 2:
            return []
        gs = None
        rows = []
        for ax in axes:
            spec = ax.get_subplotspec() if hasattr(ax, 'get_subplotspec') else None
            if spec is None:
                return []
            g = spec.get_gridspec()
            if gs is None:
                gs = g
            elif g is not gs:
                return []
            if g.ncols != 1 or spec.rowspan.stop - spec.rowspan.start != 1:
                return []
            rows.append((spec.rowspan.start, ax))
        rows.sort(key=lambda t: t[0])
        return rows

    def hit_test(self, event):
        """event 位于第 k 和第 k+1 个子图（按从上到下）之间的分隔处时返回 k，否则 None"""
        if not self.enabled or event.x is None or event.y is None:
            return None
        controller = getattr(self.vis, 'controller', None)
        if controller is not None and controller.is_toolbar_active():
            return None
        stack = self._stack()
        tol = self.GRAB_PX * self._dpr()
        for k in range(len(stack) - 1):
            up = stack[k][1].get_window_extent()
            lo = stack[k + 1][1].get_window_extent()
            if not (min(up.x0, lo.x0) <= event.x <= max(up.x1, lo.x1)):
                continue
            # 显示坐标 y 向上增大：上面子图的下沿 up.y0 在下面子图的上沿 lo.y1 之上
            if lo.y1 - tol <= event.y <= up.y0 + tol:
                return k
        return None

    def _relayout(self, gs, ratios):
        gs.set_height_ratios(ratios)
        for ax in self.vis.axes:
            spec = ax.get_subplotspec()
            if spec is None:
                continue
            pos = spec.get_position(self.fig)
            if hasattr(ax, '_set_position'):
                ax._set_position(pos)     # 不改变 in_layout，下次 tight_layout 仍正常
            else:
                ax.set_position(pos)

    # ------------------------------------------------------------------
    # 光标
    # ------------------------------------------------------------------
    def _set_hover(self, on):
        if on == self._hover:
            return
        self._hover = on
        canvas = self.fig.canvas
        if on:
            canvas.setCursor(Qt.CursorShape.SplitVCursor)
            toolbar = getattr(getattr(self.vis, 'controller', None), 'toolbar', None)
            if toolbar is not None:
                toolbar.set_message("Drag to resize plots · double-click to make them equal")
        else:
            canvas.unsetCursor()

    # ------------------------------------------------------------------
    # 事件
    # ------------------------------------------------------------------
    def _on_motion(self, event):
        if self.dragging:
            self._drag_to(event)
            return
        self._set_hover(self.hit_test(event) is not None)

    def _on_leave(self, event):
        if not self.dragging:
            self._set_hover(False)

    def _on_press(self, event):
        if event.button != 1:
            return
        k = self.hit_test(event)
        if k is None:
            return
        stack = self._stack()
        gs = stack[0][1].get_subplotspec().get_gridspec()
        if getattr(event, 'dblclick', False):
            self.equalize()
            return
        ratios = [float(r) for r in (gs.get_height_ratios() or [1.0] * gs.nrows)]
        (r_up, ax_up), (r_lo, ax_lo) = stack[k], stack[k + 1]
        self._drag = {
            'gs': gs,
            'ratios': ratios,
            'rows': (r_up, r_lo),
            'y0': event.y,
            'h_up': ax_up.get_window_extent().height,
            'h_lo': ax_lo.get_window_extent().height,
        }
        self.dragging = True

    def _drag_to(self, event):
        d = self._drag
        if d is None or event.y is None:
            return
        total_px = d['h_up'] + d['h_lo']
        if total_px <= 0:
            return
        min_px = min(self.MIN_HEIGHT_PX * self._dpr(), total_px / 2)
        dy = event.y - d['y0']           # 向上拖为正：上面子图变矮
        h_up = min(max(d['h_up'] - dy, min_px), total_px - min_px)
        r_up, r_lo = d['rows']
        ratios = list(d['ratios'])
        pair = ratios[r_up] + ratios[r_lo]
        ratios[r_up] = pair * h_up / total_px
        ratios[r_lo] = pair - ratios[r_up]
        self._relayout(d['gs'], ratios)
        self.vis.draw_idle()

    def _on_release(self, event):
        if not self.dragging or event.button != 1:
            return
        self.dragging = False
        self._drag = None
        self._store()
        self._set_hover(self.hit_test(event) is not None)
        self.vis.draw_idle()

    # ------------------------------------------------------------------
    # 比例
    # ------------------------------------------------------------------
    def equalize(self):
        stack = self._stack()
        if not stack:
            return
        gs = stack[0][1].get_subplotspec().get_gridspec()
        self._relayout(gs, [1.0] * gs.nrows)
        self._store()
        self.vis.draw_idle()

    def _store(self):
        """把当前显示中各子图的比例写回 visualizer.subplot_heights（平均值归一为 1）"""
        stack = self._stack()
        if not stack:
            return
        gs = stack[0][1].get_subplotspec().get_gridspec()
        ratios = gs.get_height_ratios() or [1.0] * gs.nrows
        names = getattr(self.vis, 'axes_channels', {})
        shown = [(names.get(ax), float(ratios[row])) for row, ax in stack]
        shown = [(n, r) for n, r in shown if n]
        if not shown:
            return
        mean = sum(r for _, r in shown) / len(shown)
        for name, r in shown:
            self.vis.subplot_heights[name] = round(r / mean, 2)
