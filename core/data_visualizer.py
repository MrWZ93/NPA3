#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据可视化组件
"""

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure

# 导入自定义样式
from gui.styles import (PLOT_STYLE, PLOT_COLORS, COLORS, UI,
                        MAIN_PLOT_LINEWIDTH, MAIN_PLOT_GRID_COLOR, MAIN_PLOT_COLOR,
                        MAIN_TRACE_PALETTE, channel_kind)

# 引入信号机制
from PyQt6.QtCore import pyqtSignal, QObject
from core.plot_interaction_controller import PlotInteractionController
from core.plot_decimation import plot_line
from core.subplot_splitter import SubplotSplitter
from core.lda_recording import LdaRecording

class DataVisualizer(FigureCanvas):
    """数据可视化组件"""
    # 定义频道列表更新信号
    channels_updated = pyqtSignal(list)
    
    def __init__(self, parent=None, width=8, height=6, dpi=100, *, data_source=None):
        self.fig = Figure(figsize=(width, height), dpi=dpi)
        self.axes = []  # Will hold multiple axes for subplots
        
        super(DataVisualizer, self).__init__(self.fig)
        self.setParent(parent)
        
        # 初始化后绑定事件响应
        self.fig.canvas.mpl_connect('draw_event', self.on_draw)
        self.fig.canvas.mpl_connect('button_release_event', self.on_button_release)
        
        self.fig.tight_layout()
        self._data_source = data_source
        self._standalone_data = None
        self.subplot_heights = {}  # Store custom heights for subplots
        self.sampling_rate = 1.0  # Default sampling rate
        self.sync_mode = True  # Default to synchronized X-axis
        self.current_title = "Data"  # Store the current title
        self.visible_channels = []  # 存储需要显示的通道
        self.current_time_axis = None  # 存储当前显示的时间轴，供trim操作使用
        # 大数据量时使用 min-max 降采样绘图（只影响显示，self.data 始终是完整数据）。
        # 设为 False 可恢复为全量绘制。
        self.decimation_enabled = True
        # 自动 Y 轴：X 范围变化（缩放、平移、其它子图框选）后，每个子图的 Y 范围
        # 自动贴合当前可见区间内的数据。用户手动设定过 Y 的子图除外（见交互控制器）。
        self.auto_y_enabled = True
        self.auto_y_margin = 0.06   # 上下各留出的空白，占可见数据范围的比例
        
        # 子图 -> 通道名（拖动分隔条后按通道名保存高度比例）
        self.axes_channels = {}
        self.channel_infos = {}
        # 每个通道的曲线颜色按通道在文件中的位置取（隐藏其它通道时颜色不变）
        self._color_order = []
        
        # 初始化交互控制器
        self.controller = PlotInteractionController(self)
        # 子图之间的拖动分隔条（调整各通道显示高度）
        self.splitter = SubplotSplitter(self)
    
    # 按通道名固定颜色：电流用第 1 色（蓝），电压用第 2 色（橙），与文件中的通道顺序无关
    @staticmethod
    def _named_slot(channel):
        return {"current": 0, "voltage": 1}.get(channel_kind(channel))

    def _assign_colors(self):
        """按 self._color_order 为每个通道分配颜色。
        能从名字认出的电流/电压通道用固定颜色（同类多个通道时只有第一个用固定色）；
        其余通道按文件中的顺序依次取剩下的颜色。"""
        n = len(MAIN_TRACE_PALETTE)
        colors, used = {}, set()
        for ch in self._color_order:
            slot = self._named_slot(ch)
            if slot is not None and slot not in used:
                colors[ch] = slot
                used.add(slot)
        free = [i for i in range(n) if i not in used]
        k = 0
        for ch in self._color_order:
            if ch not in colors:
                colors[ch] = free[k % len(free)] if free else k % n
                k += 1
        self._channel_slots = colors

    def channel_color(self, channel):
        """主界面中该通道的曲线颜色"""
        slot = getattr(self, '_channel_slots', {}).get(channel)
        if slot is None:
            slot = self._named_slot(channel) or 0
        return MAIN_TRACE_PALETTE[slot % len(MAIN_TRACE_PALETTE)]
    
    @staticmethod
    def _style_axes(ax):
        """主界面子图的统一外观：浅色实线网格、细边框"""
        ax.grid(True, linestyle='-', linewidth=0.6, color=MAIN_PLOT_GRID_COLOR, alpha=1.0)
        ax.set_axisbelow(True)
        for side in ('left', 'bottom'):
            ax.spines[side].set_color(UI["border_strong"])
            ax.spines[side].set_linewidth(0.8)
    
    # ------------------------------------------------------------------
    # 自动 Y 轴范围
    # ------------------------------------------------------------------
    def is_auto_y(self, ax):
        """该子图的 Y 轴当前是否由程序自动调节"""
        controller = getattr(self, 'controller', None)
        manual = controller.manual_y_axes if controller is not None else ()
        return self.auto_y_enabled and ax not in manual
    
    def set_auto_y(self, enabled):
        """开启/关闭自动 Y 轴范围"""
        self.auto_y_enabled = bool(enabled)
        if self.auto_y_enabled and hasattr(self, 'controller'):
            self.controller.manual_y_axes.clear()
        self.draw_idle()
    
    def _visible_y_range(self, ax):
        """当前 X 可见范围内数据的 (ymin, ymax)；没有可见数据时返回 None"""
        x0, x1 = ax.get_xlim()
        if x0 > x1:
            x0, x1 = x1, x0
        lo, hi = np.inf, -np.inf
        for line in ax.get_lines():
            if line.get_animated() or not line.get_visible():
                continue   # 十字准星等辅助线
            if hasattr(line, 'refresh_for_view'):
                line.refresh_for_view()   # 降采样曲线：先按当前视图取数，极值点都在其中
            x = np.asarray(line.get_xdata(orig=True), dtype=float)
            y = np.asarray(line.get_ydata(orig=True), dtype=float)
            if x.shape != y.shape or x.size == 0:
                continue
            y = y[(x >= x0) & (x <= x1)]
            y = y[np.isfinite(y)]
            if y.size:
                lo, hi = min(lo, float(y.min())), max(hi, float(y.max()))
        return (lo, hi) if lo <= hi else None
    
    def _apply_auto_y(self):
        if not self.auto_y_enabled:
            return
        for ax in self.axes:
            if not self.is_auto_y(ax) or ax.get_yscale() != 'linear':
                continue
            y_range = self._visible_y_range(ax)
            if y_range is None:
                continue
            lo, hi = y_range
            span = hi - lo
            if span <= 0:   # 可见数据是常数：给一个合理的固定高度
                span = abs(lo) * 0.1 if lo != 0 else 1.0
                lo, hi = lo - span / 2, hi + span / 2
            pad = span * self.auto_y_margin
            new = (lo - pad, hi + pad)
            cur = ax.get_ylim()
            tol = (new[1] - new[0]) * 1e-6
            if abs(cur[0] - new[0]) > tol or abs(cur[1] - new[1]) > tol:
                ax.set_ylim(new)
    
    def draw(self):
        """每次重绘前先让自动 Y 轴贴合可见数据"""
        try:
            self._apply_auto_y()
        except Exception as e:
            print(f"Auto Y range failed: {e}")
        super().draw()
    
    def contextMenuEvent(self, event):
        """拦截 Qt 右键上下文菜单，使用户可以右键单步撤销视图"""
        event.accept()
    
    def _time_extent(self):
        """Use the recording clock, even if only sparse LDA positions are visible."""
        times = self.current_time_axis
        if times is not None and len(times) > 1:
            start, end = times[0], times[-1]
            if np.isfinite(start) and np.isfinite(end) and start < end:
                return start, end
        return None

    def _restore_view(self, views, previous_extent):
        extent = self._time_extent()
        shared_x = next(iter(views.values()))[0]
        for ax in self.axes:
            # A newly displayed channel shares the time window, never another signal's Y.
            xlim, ylim = views.get(self.axes_channels.get(ax), (shared_x, None))
            # Let Matplotlib autoscale a single remaining sample.
            if extent and (not self.sync_mode or ax is self.axes[0]):
                left, right = max(xlim[0], extent[0]), min(xlim[1], extent[1])
                if left >= right:
                    xlim = extent
                elif extent != previous_extent:
                    # Clip after Trim. An unchanged recording keeps its plot margins.
                    xlim = (left, right)
                ax.set_xlim(xlim)
            if not self.auto_y_enabled and ylim is not None:
                ax.set_ylim(ylim)

    @property
    def data(self):
        """Current recording. Only standalone canvases keep a local reference."""
        return self._data_source() if self._data_source is not None else self._standalone_data

    original_data = data

    @property
    def visible_data(self):
        """Projection for figure export and legacy tools, never the source of a replay."""
        return self._project_channels(self.data)[0]

    def _channel_label(self, name):
        info = self.channel_infos.get(name)
        if name == "Data" and isinstance(self.data, np.ndarray) and self.data.ndim == 1:
            info = self.channel_infos.get("Channel 1")
        return info.label(name) if info else name

    def refresh_unit_labels(self):
        for ax, name in self.axes_channels.items():
            ax.set_ylabel(self._channel_label(name))
        self.draw_idle()

    def _project_channels(self, data):
        if not self.visible_channels:
            return data, None
        if isinstance(data, dict):
            available = {**data, **data.positions} if isinstance(data, LdaRecording) else data
            shown = {k: v for k, v in available.items()
                     if k in self.visible_channels or k.lower() == "time"}
            if data and all(k.lower() == "time" for k in shown):
                first = next((k for k in data if k.lower() != "time"), next(iter(data)))
                shown[first] = data[first]
                if first not in self.visible_channels:
                    self.visible_channels.append(first)
            return shown, None
        if isinstance(data, np.ndarray) and data.ndim == 2:
            columns = {f"Channel {i+1}": i for i in range(data.shape[1])}
            indices = [columns[ch] for ch in self.visible_channels if ch in columns]
            if not indices and columns:
                indices = [0]
                self.visible_channels = ["Channel 1"]
            return data[:, indices], indices
        return data, None

    def plot_data(self, data, title="Data", xlabel="Time (s)", ylabel="Value", sampling_rate=None,
                  channels_to_plot=None, *, preserve_view=False):
        """绘制数据 - 使用美化样式"""
        if preserve_view:
            previous_extent = self._time_extent()
            views = {self.axes_channels.get(ax): (ax.get_xlim(), ax.get_ylim()) for ax in self.axes}
        print(f"Plotting data: {type(data)}")
        if isinstance(data, dict):
            print(f"Data keys: {list(data.keys())}")
            for key, value in data.items():
                if isinstance(value, np.ndarray):
                    print(f"Channel {key} shape: {value.shape}")
                else:
                    print(f"Channel {key} type: {type(value)}")
        
        # 设置图表样式
        for key, value in PLOT_STYLE.items():
            plt.rcParams[key] = value
        plt.rcParams['axes.prop_cycle'] = plt.cycler(color=PLOT_COLORS)
        self.fig.patch.set_facecolor(UI["surface"])
        
        if self._data_source is None:
            self._standalone_data = data
        positions = data.positions if isinstance(data, LdaRecording) else {}
        if isinstance(data, LdaRecording):
            self.current_time_axis = data["Time"]
        
        # 处理需要显示的通道
        if channels_to_plot is not None:
            self.visible_channels = channels_to_plot
        elif not self.visible_channels and data is not None:
            # 如果没有指定通道且visible_channels为空，则显示所有通道
            if isinstance(data, dict):
                # 过滤掉"Time"通道，因为它会单独处理为X轴
                self.visible_channels = [ch for ch in data.keys() if ch.lower() != "time"]
                # 如果过滤后没有通道，添加所有通道
                if not self.visible_channels:
                    self.visible_channels = list(data.keys())
            elif isinstance(data, np.ndarray) and data.ndim == 2:
                self.visible_channels = [f"Channel {i+1}" for i in range(data.shape[1])]
            elif isinstance(data, np.ndarray) and data.ndim == 1:
                self.visible_channels = ["Data"]
        
        display, channel_indices = self._project_channels(data)
        self.current_title = title  # Store the title
        self.fig.clear()
        self.axes = []
        self.axes_channels = {}
        self.channel_infos = {}
        if isinstance(data, dict):
            self._color_order = [k for k in data.keys() if k.lower() != "time"] + list(positions)
        elif isinstance(data, np.ndarray) and data.ndim == 2:
            self._color_order = [f"Channel {i+1}" for i in range(data.shape[1])]
        else:
            self._color_order = []
        self._assign_colors()
        
        # Update sampling rate if provided
        if sampling_rate is not None and sampling_rate > 0:
            self.sampling_rate = sampling_rate
        
        if display is not None:
            if isinstance(display, dict):
                # 处理多通道数据 - Create a subplot for each channel
                channels = list(display.keys())
                
                # 如果有Time通道，将其作为X轴数据而不是独立的通道
                time_data = None
                plot_channels = []
                
                for ch in channels:
                    if ch.lower() == "time":
                        # 提取时间数据
                        time_data = display[ch]
                    else:
                        plot_channels.append(ch)
                
                # 如果过滤后没有通道，但有Time通道，显示Time通道
                if not plot_channels and "Time" in channels:
                    plot_channels = ["Time"]
                    time_data = None
                
                num_channels = len(plot_channels)
                
                # 发出通道更新信号
                if isinstance(data, dict):
                    all_channels = [*data, *positions]
                    if isinstance(data, LdaRecording):
                        all_channels.remove("Time")
                    self.channels_updated.emit(all_channels)
                
                if num_channels == 0:
                    print("Warning: No channels to plot")
                    return
                
                # Set default subplot heights if not configured
                for channel in channels:
                    if channel not in self.subplot_heights:
                        self.subplot_heights[channel] = 1
                
                # Calculate total height ratio
                total_height = sum(self.subplot_heights.get(ch, 1) for ch in plot_channels)
                
                # Create subplots with appropriate heights
                height_ratios = [self.subplot_heights.get(ch, 1) for ch in plot_channels]
                gs = self.fig.add_gridspec(num_channels, 1, height_ratios=height_ratios)
                
                prev_ax = None
                for i, channel in enumerate(plot_channels):
                    values = display[channel]
                    
                    # 检查通道数据是否有效
                    if not isinstance(values, np.ndarray) or (len(values) == 0 and channel not in positions):
                        print(f"Warning: Invalid data for channel {channel}")
                        continue
                    
                    # 创建第一个子图，或根据同步设置决定是否共享X轴
                    if i == 0 or not self.sync_mode:
                        ax = self.fig.add_subplot(gs[i, 0])
                    else:
                        ax = self.fig.add_subplot(gs[i, 0], sharex=prev_ax)
                    
                    prev_ax = ax
                    self.axes.append(ax)
                    self.axes_channels[ax] = channel
                    color = self.channel_color(channel)
                    
                    # 使用时间数据作为X轴（如果有），否则生成时间轴
                    try:
                        if channel in positions:
                            ax.plot(data.elapsed, values, linestyle="none", marker=".",
                                    markersize=4, color=color)
                            if i == num_channels - 1 or not self.sync_mode:
                                ax.set_xlabel("Time (s)", fontsize=10, color=UI["muted"])
                        elif time_data is not None and len(time_data) == len(values):
                            # **修复**: 直接使用时间数据，不要重置时间轴
                            # 这样trim后的数据会保持用户选择的时间范围
                            plot_line(ax, values, time_data=time_data,
                                      sampling_rate=self.sampling_rate,
                                      enabled=self.decimation_enabled,
                                      linewidth=MAIN_PLOT_LINEWIDTH, color=color)
                            
                            # **关键修复**: 存储当前使用的时间轴，供trim操作参考
                            if i == 0:  # 只在第一个通道时存储时间轴
                                self.current_time_axis = time_data
                            
                            # 使用真实时间数据时，需要设置X轴标签
                            if i == num_channels - 1 or not self.sync_mode:  # 只在底部图或非同步图中显示X轴标签
                                ax.set_xlabel("Time (s)", fontsize=10, color=UI["muted"])
                        else:
                            # 基于采样率的时间轴（大数据量时曲线本身不需要完整时间轴）
                            _, time_axis = plot_line(ax, values,
                                                     sampling_rate=self.sampling_rate,
                                                     enabled=self.decimation_enabled,
                                                     linewidth=MAIN_PLOT_LINEWIDTH, color=color)
                            
                            # **关键修复**: 存储当前使用的时间轴，供trim操作参考
                            if i == 0:  # 只在第一个通道时存储时间轴
                                if time_axis is None:
                                    time_axis = np.arange(len(values)) / self.sampling_rate
                                self.current_time_axis = time_axis
                            
                            # 同步时，只在底部子图显示X轴标签
                            if self.sync_mode and i < num_channels - 1:
                                ax.tick_params(labelbottom=False)
                            else:
                                ax.set_xlabel("Time (s)", fontsize=10, color=UI["muted"])
                    except Exception as e:
                        print(f"Error plotting channel {channel}: {str(e)}")
                        
                    # 美化轴标签
                    ax.set_ylabel(self._channel_label(channel), fontsize=10, color=UI["muted"])
                    ax.tick_params(labelsize=9, colors=UI["muted"], length=3)
                    self._style_axes(ax)
                    ax.spines['top'].set_visible(False)
                    ax.spines['right'].set_visible(False)
                
                
                # X轴已经在创建子图时共享，这里不需要再共享
                # 只需要设置标签可见性
                if self.sync_mode and len(self.axes) > 1:
                    # 隐藏中间子图的 x 轴标签
                    for i in range(len(self.axes)-1):
                        plt.setp(self.axes[i].get_xticklabels(), visible=False)
                
            elif isinstance(display, np.ndarray):
                if display.ndim == 1:
                    # 发出通道更新信号 - 单通道数据
                    self.channels_updated.emit(["Data"])
                    # Single channel data
                    ax = self.fig.add_subplot(111)
                    self.axes = [ax]
                    self.axes_channels[ax] = "Data"
                    
                    # Generate time axis
                    _, time_axis = plot_line(ax, display,
                                             sampling_rate=self.sampling_rate,
                                             enabled=self.decimation_enabled,
                                             linewidth=MAIN_PLOT_LINEWIDTH, color=MAIN_TRACE_PALETTE[0])
                    if time_axis is None:
                        time_axis = np.arange(len(display)) / self.sampling_rate
                    
                    # **关键修复**: 存储当前使用的时间轴，供trim操作参考
                    self.current_time_axis = time_axis
                    
                    ax.set_xlabel(xlabel, fontsize=10, color=UI["muted"])
                    ax.set_ylabel(self._channel_label("Data") if self.channel_infos else ylabel, fontsize=10, color=UI["muted"])
                    ax.tick_params(labelsize=9, colors=UI["muted"], length=3)
                    self._style_axes(ax)
                    ax.spines['top'].set_visible(False)
                    ax.spines['right'].set_visible(False)
                    
                elif display.ndim == 2:
                    # Multiple channels in columns
                    num_channels = display.shape[1]
                    
                    # 发出通道更新信号
                    if isinstance(data, np.ndarray) and data.ndim == 2:
                        all_channels = [f"Channel {i+1}" for i in range(data.shape[1])]
                        self.channels_updated.emit(all_channels)
                    
                    # Keep the source column's identity when other channels are hidden.
                    channels = [f"Channel {i+1}" for i in (channel_indices or range(num_channels))]
                    height_ratios = [self.subplot_heights.setdefault(ch, 1) for ch in channels]
                    gs = self.fig.add_gridspec(num_channels, 1, height_ratios=height_ratios)
                    
                    prev_ax = None
                    for i, channel in enumerate(channels):
                        # 创建子图，并根据同步模式决定是否共享X轴
                        if i == 0 or not self.sync_mode:
                            ax = self.fig.add_subplot(gs[i, 0])
                        else:
                            ax = self.fig.add_subplot(gs[i, 0], sharex=prev_ax)
                        
                        prev_ax = ax
                        self.axes.append(ax)
                        self.axes_channels[ax] = channel
                        
                        # Generate time axis
                        _, time_axis = plot_line(ax, display[:, i],
                                                 sampling_rate=self.sampling_rate,
                                                 enabled=self.decimation_enabled,
                                                 linewidth=MAIN_PLOT_LINEWIDTH,
                                                 color=self.channel_color(channel))
                        
                        # **关键修复**: 存储当前使用的时间轴，供trim操作参考
                        if i == 0:  # 只在第一个通道时存储时间轴
                            if time_axis is None:
                                time_axis = np.arange(display.shape[0]) / self.sampling_rate
                            self.current_time_axis = time_axis
                        
                        # 美化轴标签
                        ax.set_ylabel(self._channel_label(channel), fontsize=10, color=UI["muted"])
                        ax.tick_params(labelsize=9, colors=UI["muted"], length=3)
                        self._style_axes(ax)
                        ax.spines['top'].set_visible(False)
                        ax.spines['right'].set_visible(False)
                        
                        # Only show x-label on bottom subplot
                        if self.sync_mode and i < num_channels - 1:
                            ax.tick_params(labelbottom=False)
                        else:
                            ax.set_xlabel(xlabel, fontsize=10, color=UI["muted"])
                    
        else:
            # 如果没有数据，显示空白图表和提示
            ax = self.fig.add_subplot(111)
            self.axes = [ax]
            ax.text(0.5, 0.5, 'No data to display', 
                    horizontalalignment='center',
                    verticalalignment='center',
                    transform=ax.transAxes,
                    fontsize=14,
                    color='gray')
            ax.set_xticks([])
            ax.set_yticks([])
        
        if preserve_view and views:
            self._restore_view(views, previous_extent)
        self.fig.tight_layout()
        if len(self.axes) > 1:
            self.fig.align_ylabels(self.axes)   # 各子图的 Y 轴标签左右对齐
        # Navigation snapshots refer to the old Axes. Seed history with the restored view.
        self.controller.history_stack.clear()
        self.controller.manual_y_history.clear()
        self.controller.on_plot_updated()
        if preserve_view:
            self.draw_idle()
        else:
            self.draw()
    
    def set_sync_mode(self, sync):
        """设置X轴同步模式"""
        # 如果状态没有改变，不做任何事
        if self.sync_mode == sync:
            return
            
        self.sync_mode = sync
        
        # 如果有数据，重新绘制以应用新的同步设置
        if self.original_data is not None:
            # 保存当前的X轴范围，以便在重绘后恢复
            x_ranges = []
            for ax in self.axes:
                x_ranges.append(ax.get_xlim())
            
            # 重新绘制数据
            self.plot_data(
                self.original_data,
                title=self.current_title,
                sampling_rate=self.sampling_rate,
                channels_to_plot=self.visible_channels
            )
            
            # 如果取消同步，恢复每个轴的原始范围
            if not sync and len(x_ranges) == len(self.axes):
                for i, ax in enumerate(self.axes):
                    ax.set_xlim(x_ranges[i])
                self.draw()
    
    def sync_x_axes(self):
        """同步所有子图的X轴范围"""
        if not self.axes:
            return
            
        # 获取所有子图的X轴范围
        x_min, x_max = float('inf'), float('-inf')
        for ax in self.axes:
            x_limits = ax.get_xlim()
            x_min = min(x_min, x_limits[0])
            x_max = max(x_max, x_limits[1])
        
        # 应用统一的X轴范围
        for ax in self.axes:
            ax.set_xlim(x_min, x_max)

    def apply_subplot_heights(self):
        """按 subplot_heights 重新排列当前子图的高度（不重绘数据、不改缩放）。
        当前图不是单列多子图时返回 False，由调用方改为重新绘制。"""
        stack = self.splitter._stack()
        if not stack:
            return False
        gs = stack[0][1].get_subplotspec().get_gridspec()
        ratios = [float(r) for r in (gs.get_height_ratios() or [1.0] * gs.nrows)]
        for row, ax in stack:
            name = self.axes_channels.get(ax)
            if name is not None:
                ratios[row] = float(self.subplot_heights.get(name, 1.0))
        self.splitter._relayout(gs, ratios)
        self.draw_idle()
        return True
    
    def set_subplot_height(self, channel, height_ratio):
        """设置子图高度比例"""
        if height_ratio > 0:
            self.subplot_heights[channel] = height_ratio
    
    def set_sampling_rate(self, rate):
        """设置采样率并重绘"""
        if rate > 0:
            self.sampling_rate = rate
            # Redraw with new sampling rate if we have data
            if self.original_data is not None:
                self.plot_data(self.original_data, title=self.current_title, channels_to_plot=self.visible_channels)

    def get_subplot_heights(self):
        """获取所有子图高度设置"""
        return self.subplot_heights
    
    def set_visible_channels(self, channels):
        """设置需要显示的通道"""
        if channels:
            self.visible_channels = channels.copy()
            # 重绘图表以应用新的通道选择
            if self.original_data is not None:
                self.plot_data(self.original_data, title=self.current_title, preserve_view=True)
    
    def get_sampling_rate(self):
        """获取当前采样率"""
        return self.sampling_rate

    def create_linked_axes(self):
        """创建具有链接 X 轴的子图"""
        if len(self.axes) <= 1:
            return
            
        # 获取所有子图
        for i in range(1, len(self.axes)):
            # 将其余子图的 x 轴与第一个子图的 x 轴关联
            if self.sync_mode:
                # 共享 x 轴
                self.axes[i].sharex(self.axes[0])
            else:
                # 取消共享
                self.axes[i].get_shared_x_axes().remove(self.axes[0])
                self.axes[i].autoscale(enable=True, axis='x')

    def on_draw(self, event):
        """在图形重绘时调用的回调"""
        pass

    def on_button_release(self, event):
        """在鼠标松开时调用"""
        pass
    
    def get_current_time_axis(self):
        """获取当前显示的时间轴，供trim操作使用"""
        return self.current_time_axis
    
    def get_visible_xlim(self):
        """获取当前显示的 X 轴范围（时间范围）
        
        Returns:
            tuple: (start_time, end_time) 当前可见的时间范围
                   如果没有图表或轴，返回 (None, None)
        """
        if not self.axes or len(self.axes) == 0:
            return (None, None)
        
        # 获取第一个子图的 X 轴范围
        # 因为在同步模式下所有子图的 X 轴范围是一致的
        x_min, x_max = self.axes[0].get_xlim()
        return (x_min, x_max)
    
    def clear(self):
        """清除图表"""
        self.fig.clear()
        self.axes = []
        self.current_time_axis = None  # 清空时间轴
        self.draw()
