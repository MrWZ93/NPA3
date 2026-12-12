#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Matplotlib 画布交互控制器 (连贯渐变缩放与全新鼠标按键映射优化版)
封装高级鼠标交互：
- 左键拖拽：平移移动视图 (Left-Click Drag Pan)
- 右键拖拽：直接框选区域放大 (Right-Click Drag Rubberband Box Zoom)
- 单击右键：逐级撤销视图历史 (Right-Click Undo)
- 双击左键：恢复 Full View
- 滚轮：以指针为中心缩放 X，同一帧内的输入合并绘制
- Shift+滚轮：Y 轴缩放
"""

import time
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from matplotlib.lines import Line2D
from PyQt6.QtCore import QObject, pyqtSignal, QTimer
from core.lda_recording import LdaRecording
from utils.plot_input import shift_pressed

ZOOM_PER_STEP = 0.98
TRACKPAD_PIXELS_PER_STEP = 10.0


class PlotInteractionController(QObject):
    """Matplotlib 画布交互控制器类"""
    
    def __init__(self, visualizer):
        super().__init__()
        self.visualizer = visualizer  # DataVisualizer (FigureCanvas)
        self.fig = visualizer.fig
        self.toolbar = None
        
        # 视图历史栈: 存放 snapshot [(ax, xlim, ylim), ...]
        self.history_stack = []
        # 与 history_stack 一一对应：当时哪些子图的 Y 轴处于手动状态
        self.manual_y_history = []
        self.max_history = 50
        
        # Y 轴被用户手动设定的子图（Shift+滚轮、右键框选）。这些子图不参与自动 Y 轴范围，
        # 双击恢复 Full View 后重新变为自动。
        self.manual_y_axes = set()
        self.last_history_push_time = 0
        
        # 防抖/延迟渲染控制
        self.draw_timer = QTimer()
        self.draw_timer.setSingleShot(True)
        self.draw_timer.timeout.connect(self._deferred_draw)
        
        # 交互状态 - 左键平移
        self.is_panning = False
        self.pan_start_event = None
        self.pan_start_pixel = None  # (pixel_x, pixel_y)
        self.pan_init_limits = {}
        self.pan_has_moved = False
        
        # 交互状态 - 右键直接框选放大
        self.is_rect_zooming = False
        self.rect_start_pos = None  # (xdata, ydata)
        self.rect_start_pixel = None  # (pixel_x, pixel_y)
        self.rect_ax = None
        self.rect_patch = None
        self.rect_has_moved = False  # 用于区分右键单击撤销与右键拖拽框选
        
        # 十字准星与坐标记录
        self.crosshair_lines = {}  # {ax: Line2D}
        self.last_cursor_time = None
        self.last_cursor_val = None
        
        # Blitting 背景缓存
        self.bg = None
        self._need_bg_update = True
        
        # 绑定的 matplotlib 事件 cid
        self.cids = []
        self._connect_events()

    def set_toolbar(self, toolbar):
        """设置绑定的 NavigationToolbar"""
        self.toolbar = toolbar

    def _connect_events(self):
        """连接 Matplotlib 事件"""
        canvas = self.fig.canvas
        self.cids.append(canvas.mpl_connect('draw_event', self.on_draw))
        self.cids.append(canvas.mpl_connect('scroll_event', self.on_scroll))
        self.cids.append(canvas.mpl_connect('button_press_event', self.on_button_press))
        self.cids.append(canvas.mpl_connect('motion_notify_event', self.on_motion_notify))
        self.cids.append(canvas.mpl_connect('button_release_event', self.on_button_release))
        self.cids.append(canvas.mpl_connect('axes_leave_event', self.on_leave))
        self.cids.append(canvas.mpl_connect('figure_leave_event', self.on_leave))

    def is_toolbar_active(self):
        """判断 Matplotlib Toolbar 是否启用了 Zoom 或 Pan 工具"""
        if self.toolbar is None:
            return False
        mode = getattr(self.toolbar, 'mode', '')
        return bool(mode)

    def on_plot_updated(self):
        """当 DataVisualizer 绘制了新的数据/Subplots 时调用"""
        self._setup_crosshairs()
        self._need_bg_update = True
        # 新的一次绘图：子图对象是新建的，手动 Y 状态不再适用
        self.manual_y_axes = {ax for ax in self.manual_y_axes if ax in self.visualizer.axes}
        if not self.history_stack and self.visualizer.axes:
            self.push_view_history()

    def on_draw(self, event):
        """画布重绘后捕获背景图像用于 Blitting 准星绘制"""
        if event.canvas != self.fig.canvas:
            return
        self.draw_timer.stop()  # An external draw also covers any queued navigation.
        self.bg = self.fig.canvas.copy_from_bbox(self.fig.bbox)
        self._need_bg_update = False

    def _setup_crosshairs(self):
        """为所有 Subplot 初始化淡色垂直 Crosshair 虚线"""
        self.crosshair_lines.clear()
        for ax in self.visualizer.axes:
            # 注意：不能用 ax.axvline(x=0)。它会把 x=0 计入坐标轴的数据范围，
            # 当数据的时间轴不从 0 开始时（例如 Trim 之后保留原始时间），
            # 自动缩放会把视图拉到包含 0，数据就只占窗口的一小部分。
            # add_artist 不参与数据范围计算。
            line = Line2D([0, 0], [0, 1], transform=ax.get_xaxis_transform(),
                          color='#888888', linestyle='--', linewidth=0.8, alpha=0.6, visible=False)
            line.set_animated(True)
            ax.add_artist(line)
            self.crosshair_lines[ax] = line

    def push_view_history(self):
        """保存当前所有 Subplot 的 xlim 和 ylim 到历史栈中"""
        if not self.visualizer.axes:
            return
        snapshot = []
        for ax in self.visualizer.axes:
            snapshot.append((ax, ax.get_xlim(), ax.get_ylim()))
        
        if self.history_stack:
            top_snapshot = self.history_stack[-1]
            is_same = True
            if len(top_snapshot) == len(snapshot):
                for (ax1, xlim1, ylim1), (ax2, xlim2, ylim2) in zip(top_snapshot, snapshot):
                    if ax1 != ax2 or xlim1 != xlim2 or ylim1 != ylim2:
                        is_same = False
                        break
            else:
                is_same = False
            if is_same:
                return

        self.history_stack.append(snapshot)
        self.manual_y_history.append(frozenset(self.manual_y_axes))
        if len(self.history_stack) > self.max_history:
            self.history_stack.pop(0)
            self.manual_y_history.pop(0)
        self.last_history_push_time = time.time()

    def pop_view_history(self):
        """弹出并恢复上一级视图历史"""
        if not self.history_stack:
            return False
        # A scale may have changed since the snapshot was saved.
        for ax, xlim, ylim in self.history_stack[-1]:
            if ax in self.visualizer.axes and (
                    (ax.get_xscale() == 'log' and not self._positive_finite(xlim)) or
                    (ax.get_yscale() == 'log' and not self._positive_finite(ylim))):
                return False
        
        snapshot = self.history_stack.pop()
        if self.manual_y_history:
            # 撤销时一并恢复当时的手动/自动 Y 状态（例如撤销框选后 Y 轴回到自动）
            self.manual_y_axes = set(self.manual_y_history.pop())
        for ax, xlim, ylim in snapshot:
            if ax in self.visualizer.axes:
                ax.set_xlim(xlim)
                ax.set_ylim(ylim)
        
        self._deferred_draw()
        return True

    def _schedule_frame(self):
        """Accumulate input in the live limits without postponing the next frame."""
        self._need_bg_update = True
        if not self.draw_timer.isActive():
            self.draw_timer.start(16)

    def _deferred_draw(self):
        """触发图形重绘"""
        self.draw_timer.stop()
        self._need_bg_update = True
        self.fig.canvas.draw_idle()

    @staticmethod
    def _positive_finite(values):
        return all(value is not None and np.isfinite(value) and value > 0 for value in values)

    def _valid_log_event(self, ax, event):
        """Ignore invalid log coordinates; other scale types retain legacy behavior."""
        return ((ax.get_xscale() != 'log' or self._positive_finite((*ax.get_xlim(), event.xdata)))
                and (ax.get_yscale() != 'log' or self._positive_finite((*ax.get_ylim(), event.ydata))))

    @classmethod
    def _zoom_limits(cls, limits, center, factor, scale):
        if scale != 'log':
            # Keep the original operation order for exact linear/symlog compatibility.
            return (center - (center - limits[0]) * factor,
                    center + (limits[1] - center) * factor)
        if not cls._positive_finite((*limits, center)):
            return None
        with np.errstate(over='ignore', under='ignore', invalid='ignore'):
            log_limits, log_center = np.log(limits), np.log(center)
            result = np.exp(log_center + (log_limits - log_center) * factor)
        return tuple(result) if cls._positive_finite(result) and result[0] != result[1] else None

    @classmethod
    def _pan_limits(cls, limits, pixels, size, scale):
        if scale != 'log':
            per_pixel = (limits[1] - limits[0]) / size
            return limits[0] - pixels * per_pixel, limits[1] - pixels * per_pixel
        if not cls._positive_finite(limits):
            return None
        with np.errstate(over='ignore', under='ignore', invalid='ignore'):
            log_limits = np.log(limits)
            per_pixel = (log_limits[1] - log_limits[0]) / size
            result = np.exp(log_limits - pixels * per_pixel)
        return tuple(result) if cls._positive_finite(result) and result[0] != result[1] else None

    def on_scroll(self, event):
        """鼠标滚轮事件处理：渐变连贯 X/Y 轴缩放"""
        if self.is_toolbar_active():
            return
        if event.inaxes is None or event.xdata is None or event.ydata is None:
            return
        if not self._valid_log_event(event.inaxes, event):
            return

        shift_active = shift_pressed(event)

        step = getattr(event, 'step', 0)
        if step == 0:
            step = 1.0 if event.button == 'up' else -1.0
        # QtAgg passes raw touchpad pixels as steps when available. Convert before
        # capping so small swipes don't immediately saturate at two wheel notches.
        pixel_delta = getattr(getattr(event, 'guiEvent', None), 'pixelDelta', None)
        if callable(pixel_delta) and pixel_delta().y() == step:
            step /= TRACKPAD_PIXELS_PER_STEP

        # Preserve fractional trackpad steps and reciprocal zoom-out.
        step_mag = min(abs(step), 2.0)
        scale_factor = (ZOOM_PER_STEP if step > 0 else 1.0 / ZOOM_PER_STEP) ** step_mag

        if time.time() - self.last_history_push_time > 0.4:
            self.push_view_history()

        ax = event.inaxes
        if shift_active:
            cur_ylim = ax.get_ylim()
            y_center = event.ydata
            limits = self._zoom_limits(cur_ylim, y_center, scale_factor, ax.get_yscale())
            if limits is None:
                return
            new_ymin, new_ymax = limits
            ax.set_ylim(new_ymin, new_ymax)
            self.manual_y_axes.add(ax)   # 手动缩放了 Y 轴，该子图不再自动调节
        else:
            cur_xlim = ax.get_xlim()
            x_center = event.xdata
            limits = self._zoom_limits(cur_xlim, x_center, scale_factor, ax.get_xscale())
            if limits is None:
                return
            new_xmin, new_xmax = limits

            if self.visualizer.sync_mode:
                if any(sub_ax.get_xscale() == 'log' and not self._positive_finite((*sub_ax.get_xlim(), *limits))
                       for sub_ax in self.visualizer.axes):
                    return
                for sub_ax in self.visualizer.axes:
                    # sharex may have propagated this change to the other plots already.
                    if sub_ax.get_xlim() != limits:
                        sub_ax.set_xlim(new_xmin, new_xmax)
            else:
                ax.set_xlim(new_xmin, new_xmax)

        self._schedule_frame()

    def _splitter_owns(self, event):
        """鼠标在子图分隔条上或正在拖动分隔条：交给 SubplotSplitter 处理"""
        splitter = getattr(self.visualizer, 'splitter', None)
        if splitter is None:
            return False
        return splitter.dragging or (event.button == 1 and splitter.hit_test(event) is not None)

    def on_button_press(self, event):
        """按键按下处理：左键拖拽平移、右键框选放大、双击恢复全图"""
        if self.is_toolbar_active():
            return
        if self._splitter_owns(event):
            return
        if event.inaxes is None:
            return
        if not self._valid_log_event(event.inaxes, event):
            return

        # 1. 左键双击 (button == 1 & dblclick)：恢复 Full View
        if event.button == 1 and getattr(event, 'dblclick', False):
            self.reset_full_view(target_ax=event.inaxes)
            return

        # 2. 按住左键拖动：平移移动视图
        if event.button == 1:
            self.is_panning = True
            self.pan_start_event = event
            self.pan_start_pixel = (event.x, event.y)
            self.pan_init_limits = {sub_ax: (sub_ax.get_xlim(), sub_ax.get_ylim()) for sub_ax in self.visualizer.axes}
            self.pan_has_moved = False
            return

        # 3. 按住右键拖动：矩形框选放大区域
        if event.button == 3:
            self.is_rect_zooming = True
            self.rect_ax = event.inaxes
            self.rect_start_pos = (event.xdata, event.ydata)
            self.rect_start_pixel = (event.x, event.y)
            self.rect_has_moved = False

            if self.rect_patch and self.rect_patch.axes:
                self.rect_patch.remove()
            self.rect_patch = Rectangle(
                (event.xdata, event.ydata), 0, 0,
                fill=True, facecolor='#0078d7', edgecolor='#0078d7',
                alpha=0.25, linestyle='--'
            )
            self.rect_patch.set_animated(True)
            self.rect_ax.add_patch(self.rect_patch)
            return

    def on_motion_notify(self, event):
        """鼠标移动处理：左键绝对像素 Pan 平移、右键框选显示、Crosshair 准星 Blitting 绘制"""
        splitter = getattr(self.visualizer, 'splitter', None)
        if splitter is not None and splitter.dragging:
            return   # 正在拖动子图分隔条：不画准星（blit 的背景是旧布局）
        if event.inaxes is None or event.xdata is None or event.ydata is None:
            self.on_leave(event)
            return
        if not self._valid_log_event(event.inaxes, event):
            return

        self.last_cursor_time = event.xdata
        self.last_cursor_val = event.ydata
        self._update_readout_status(event)

        if self.is_toolbar_active():
            return

        canvas = self.fig.canvas

        # 1. 处理左键拖拽平移 (Left-Click Drag Pan)
        if self.is_panning and self.pan_start_pixel and self.pan_start_event:
            dx_pix = event.x - self.pan_start_pixel[0]
            dy_pix = event.y - self.pan_start_pixel[1]

            # 只要像素移动大于 3px，就认定为拖拽
            if abs(dx_pix) > 3 or abs(dy_pix) > 3:
                if not self.pan_has_moved:
                    self.pan_has_moved = True
                    self.push_view_history()

            pan_ax = self.pan_start_event.inaxes
            if pan_ax in self.pan_init_limits:
                bbox = pan_ax.get_window_extent()
                if bbox.width > 0 and bbox.height > 0:
                    orig_xlim, orig_ylim = self.pan_init_limits[pan_ax]
                    targets = self.visualizer.axes if self.visualizer.sync_mode else [pan_ax]
                    x_updates = [(sub_ax, self._pan_limits(self.pan_init_limits[sub_ax][0],
                                                          dx_pix, bbox.width, sub_ax.get_xscale()))
                                 for sub_ax in targets if sub_ax in self.pan_init_limits]
                    manual_y = not self.visualizer.is_auto_y(pan_ax)
                    y_limits = self._pan_limits(orig_ylim, dy_pix, bbox.height, pan_ax.get_yscale()) if manual_y else orig_ylim
                    if y_limits is None or any(limits is None for _, limits in x_updates):
                        return

                    # Y 轴处于自动调节状态的子图，拖拽只平移 X，Y 范围跟随可见数据；
                    # Y 轴已手动设定（或关闭了 Auto Y）的子图保持原来的上下平移。
                    if manual_y:
                        pan_ax.set_ylim(*y_limits)
                    for sub_ax, limits in x_updates:
                        if sub_ax.get_xlim() != limits:
                            sub_ax.set_xlim(*limits)

                    self._schedule_frame()
            return

        # 2. 处理右键直接框选放大 (Right-Click Drag Rubberband Zoom)
        if self.is_rect_zooming and self.rect_patch and self.rect_start_pos:
            if self.rect_start_pixel:
                dx_pix = event.x - self.rect_start_pixel[0]
                dy_pix = event.y - self.rect_start_pixel[1]
                if abs(dx_pix) > 3 or abs(dy_pix) > 3:
                    self.rect_has_moved = True

            start_x, start_y = self.rect_start_pos
            width = event.xdata - start_x
            height = event.ydata - start_y

            rect_x = min(start_x, event.xdata)
            rect_y = min(start_y, event.ydata)
            rect_w = abs(width)
            rect_h = abs(height)

            self.rect_patch.set_xy((rect_x, rect_y))
            self.rect_patch.set_width(rect_w)
            self.rect_patch.set_height(rect_h)

            if self.bg is not None and not self._need_bg_update:
                canvas.restore_region(self.bg)
                self.rect_ax.draw_artist(self.rect_patch)
                canvas.blit(self.fig.bbox)
            else:
                self._schedule_frame()
            return

        # 3. 普通鼠标移动：Blitting 极速更新 Crosshair 准星
        if self.crosshair_lines:
            cur_x = event.xdata
            if self.bg is not None and not self._need_bg_update:
                canvas.restore_region(self.bg)
                for ax, line in self.crosshair_lines.items():
                    if ax in self.visualizer.axes:
                        line.set_xdata([cur_x, cur_x])
                        line.set_visible(True)
                        ax.draw_artist(line)
                canvas.blit(self.fig.bbox)
            else:
                for ax, line in self.crosshair_lines.items():
                    if ax in self.visualizer.axes:
                        line.set_xdata([cur_x, cur_x])
                        line.set_visible(True)
                self._schedule_frame()

    def on_button_release(self, event):
        """按键释放处理：左键完成平移、右键完成框选放大或判断为单击右键撤销"""
        # 左键释放：完成平移
        if self.is_panning and event.button == 1:
            self.is_panning = False
            if self.draw_timer.isActive():
                self._deferred_draw()
            self.pan_start_event = None
            self.pan_start_pixel = None
            self.pan_has_moved = False
            return

        # 右键释放：完成框选放大，若未拖拽（单击右键）则判定为撤销 (Undo)
        if self.is_rect_zooming and event.button == 3:
            self.is_rect_zooming = False
            if self.rect_patch:
                if self.rect_patch.axes:
                    self.rect_patch.remove()
                self.rect_patch = None

            did_zoom = False
            if (self.rect_has_moved and self.rect_start_pos and event.xdata is not None
                    and event.ydata is not None and self.rect_ax and self._valid_log_event(self.rect_ax, event)):
                start_x, start_y = self.rect_start_pos
                end_x, end_y = event.xdata, event.ydata

                targets = self.visualizer.axes if self.visualizer.sync_mode else [self.rect_ax]
                valid_x = all(sub_ax.get_xscale() != 'log' or
                              self._positive_finite((*sub_ax.get_xlim(), start_x, end_x))
                              for sub_ax in targets)
                valid_y = (self.rect_ax.get_yscale() != 'log' or
                           self._positive_finite((start_y, end_y)))
                if valid_x and valid_y and abs(end_x - start_x) > 1e-6 and abs(end_y - start_y) > 1e-6:
                    self.push_view_history()
                    x_min, x_max = min(start_x, end_x), max(start_x, end_x)
                    y_min, y_max = min(start_y, end_y), max(start_y, end_y)

                    self.rect_ax.set_ylim(y_min, y_max)
                    self.manual_y_axes.add(self.rect_ax)   # 框选指定了 Y 范围

                    if self.visualizer.sync_mode:
                        for sub_ax in self.visualizer.axes:
                            sub_ax.set_xlim(x_min, x_max)
                    else:
                        self.rect_ax.set_xlim(x_min, x_max)
                    did_zoom = True

            self.rect_start_pos = None
            self.rect_start_pixel = None
            self.rect_ax = None

            if not did_zoom and not self.rect_has_moved:
                # 没移动，视为右键单击撤销
                self.pop_view_history()
            else:
                self._deferred_draw()
            return

    def on_leave(self, event):
        """鼠标离开 subplot/figure 时隐藏 Crosshairs"""
        canvas = self.fig.canvas
        if self.bg is not None and not self._need_bg_update:
            canvas.restore_region(self.bg)
            for line in self.crosshair_lines.values():
                line.set_visible(False)
            canvas.blit(self.fig.bbox)
        else:
            for line in self.crosshair_lines.values():
                line.set_visible(False)
            self._deferred_draw()
        if self.toolbar:
            self.toolbar.set_message("")

    def _update_readout_status(self, event):
        """更新格式化的 Time 与 Value 信息到 Toolbar 消息区域"""
        if not self.toolbar or event.xdata is None or event.ydata is None:
            return
        
        t_sec = event.xdata
        val = event.ydata
        
        if abs(t_sec) < 1.0:
            time_str = f"{t_sec * 1000.0:.2f} ms"
        else:
            time_str = f"{t_sec:.4f} s ({t_sec * 1000.0:.1f} ms)"
            
        msg = f"Time: {time_str} | Value: {val:.4g}"
        recording = self.visualizer.original_data
        if isinstance(recording, LdaRecording):
            def nearest(times):
                right = min(int(times.searchsorted(t_sec)), len(times) - 1)
                left = max(0, right - 1)
                return min((left, right), key=lambda i: abs(times[i] - t_sec))

            signal_time = recording["Time"]
            parts = [f"Time: {time_str}"]
            if signal_time[0] <= t_sec <= signal_time[-1]:
                sample = nearest(signal_time)
                for name in self.visualizer.visible_channels:
                    if name in recording and name != "Time":
                        parts.append(f"{name}: {recording[name][sample]:.5g}")
            if len(recording.elapsed):
                row = nearest(recording.elapsed)
                for name, values in recording.positions.items():
                    if name in self.visualizer.visible_channels:
                        parts.append(f"{name}: {values[row]:.6g} @ {recording.elapsed[row]:.4f} s")
            msg = " | ".join(parts)
        self.toolbar.set_message(msg)

    def reset_full_view(self, target_ax=None):
        """重置恢复 Full View"""
        if not self.visualizer.axes:
            return
        
        full_x_min, full_x_max = float('inf'), float('-inf')
        if hasattr(self.visualizer, 'current_time_axis') and self.visualizer.current_time_axis is not None:
            t_axis = self.visualizer.current_time_axis
            full_x_min, full_x_max = np.min(t_axis), np.max(t_axis)

        for ax in self.visualizer.axes:
            if ax.get_xscale() == 'log':
                if not self._positive_finite(ax.get_xlim()):
                    return
                if full_x_min != float('inf') and not self._positive_finite((full_x_min, full_x_max)):
                    return
            if ax.get_yscale() == 'log' and not self._positive_finite(ax.get_ylim()):
                return
        self.push_view_history()

        self.manual_y_axes.clear()   # 恢复全图后，所有子图的 Y 轴重新自动调节
        for ax in self.visualizer.axes:
            ax.autoscale(enable=True, axis='y')
            if full_x_min != float('inf') and full_x_max != float('-inf'):
                ax.set_xlim(full_x_min, full_x_max)
            else:
                ax.autoscale(enable=True, axis='x')

        self._deferred_draw()

    def set_view_window(self, window_sec):
        """快捷按指定时间跨度窗口 (sec) 查看数据"""
        if not self.visualizer.axes:
            return

        if window_sec is None or window_sec == "full":
            self.reset_full_view()
            return

        self.push_view_history()

        center_t = self.last_cursor_time
        primary_ax = self.visualizer.axes[0]
        cur_xlim = primary_ax.get_xlim()

        if center_t is None or center_t < cur_xlim[0] or center_t > cur_xlim[1]:
            center_t = (cur_xlim[0] + cur_xlim[1]) / 2.0

        half_w = float(window_sec) / 2.0
        new_xmin = center_t - half_w
        new_xmax = center_t + half_w

        if self.visualizer.sync_mode:
            for ax in self.visualizer.axes:
                ax.set_xlim(new_xmin, new_xmax)
        else:
            primary_ax.set_xlim(new_xmin, new_xmax)

        self._deferred_draw()
