#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Base Plot - 基础绘图功能
提供直方图的基本绘图能力
"""

import numpy as np
from gui.styles import MAIN_PLOT_COLOR
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import matplotlib.pyplot as plt
from matplotlib.widgets import SpanSelector
import matplotlib.gridspec as gridspec
from scipy import stats
from PyQt6.QtCore import pyqtSignal

from .plot_utils import RecursionGuard, DataCleaner, AxisCalculator


class BasePlot(FigureCanvas):
    """基础绘图画布"""
    
    # 定义信号
    region_selected = pyqtSignal(float, float)
    # 高亮区域变化后发出 (起始时间, 结束时间)，用于同步左侧 Start / End 输入框
    highlight_changed = pyqtSignal(float, float)
    
    def __init__(self, parent=None, width=8, height=6, dpi=100):
        self.fig = Figure(figsize=(width, height), dpi=dpi)
        super(BasePlot, self).__init__(self.fig)
        self.setParent(parent)
        
        # 保存父组件引用
        self.parent_dialog = parent
        # 曲线颜色：由 HistogramController 按所选通道设置（电流蓝 / 电压橙）
        self.trace_color = MAIN_PLOT_COLOR
        
        # 初始化防护机制
        self.guard = RecursionGuard()
        self.data_cleaner = DataCleaner()
        self.axis_calc = AxisCalculator()
        
        # 创建三个子图
        self.setup_subplots()
        
        # 初始化数据
        self.data = None
        self.sampling_rate = 1000.0
        self.highlight_min = 0
        self.highlight_max = 0
        self.highlight_region = None
        self.bins = 50
        
        # 显示选项
        self.log_x = False
        self.log_y = False
        self.show_kde = False
        self.kde_line = None
        self.invert_data = False
        self.file_name = ""
        
        # 初始化选择器优化定时器
        self._init_span_updater()
        
        # Full Data / Highlighted Region 的鼠标交互（主界面式，见 plot_interaction.py），
        # 在 plot_data 之后创建（histogram 模式的画布不创建）
        self._ax1_ctrl = None
        self._ax2_ctrl = None
        self._ax1_plot_y = None
    
    def setup_subplots(self):
        """设置三个子图的布局"""
        gs = self.fig.add_gridspec(2, 2, height_ratios=[1.2, 0.8], width_ratios=[3.5, 1], hspace=0.2)
        
        self.ax1 = self.fig.add_subplot(gs[0, :])  # 顶部跨列的子图
        self.ax2 = self.fig.add_subplot(gs[1, 0])  # 左下子图
        self.ax3 = self.fig.add_subplot(gs[1, 1])  # 右下子图
        
        # 旋转右下角子图90度，使X轴与左下角子图的Y轴对齐
        self.ax3.set_xticklabels([])
        self.ax3.set_xticks([])
        
        # 共享左下角子图的Y轴
        self.ax2.sharey(self.ax3)
        self.ax3.invert_xaxis()
        
        # 设置标题和标签
        self.ax1.set_title("Full Data", fontsize=10, pad=2)
        self.ax2.set_title("Highlighted Region", fontsize=10, pad=2)
        self.ax3.set_title("Histogram", fontsize=10, pad=2)
        
        self.ax1.set_xlabel("Time (s)", fontsize=9, labelpad=1)
        self.ax1.set_ylabel("Amplitude", fontsize=9, labelpad=2, rotation=90)
        self.ax2.set_xlabel("Time (s)", fontsize=9, labelpad=1)
        self.ax2.set_ylabel("Amplitude", fontsize=9, labelpad=2, rotation=90)
        self.ax3.set_xlabel("Count", fontsize=9, labelpad=1)
        
        # 减小刻度大小
        self.ax1.tick_params(labelsize=8, pad=1)
        self.ax2.tick_params(labelsize=8, pad=1)
        self.ax3.tick_params(labelsize=8, pad=1)
        
        # 调整布局
        self.fig.tight_layout(pad=0.5)
        self.fig.subplots_adjust(left=0.08, right=0.99, wspace=0.05)
    
    def plot_data(self, data, sampling_rate=1000.0, bins=50, log_x=False, log_y=False, 
                  show_kde=False, invert_data=False, file_name=""):
        """绘制数据并设置初始高亮区域"""
        if data is None or len(data) == 0:
            print("Warning: Empty or invalid data provided to plot_data")
            return
        
        # 清理数据
        data = self.data_cleaner.clean_data(data)
        if data is None or len(data) == 0:
            print("Warning: Data became empty after cleaning")
            return
        
        # 保存数据和参数
        self.data = data
        self.sampling_rate = sampling_rate
        self.bins = bins
        self.log_x = log_x
        self.log_y = log_y
        self.show_kde = show_kde
        self.invert_data = invert_data
        self.file_name = file_name
        
        # 清除子图
        self.ax1.clear()
        self.ax2.clear()
        self.ax3.clear()
        
        # 重新设置标题和标签
        self._reset_axes_labels()
        
        # 计算时间轴
        time_axis = np.arange(len(data)) / sampling_rate
        
        # 应用数据取反
        plot_data = -data if self.invert_data else data
        plot_data = self.data_cleaner.clean_data(plot_data)
        if plot_data is None or len(plot_data) == 0:
            print("Warning: Plot data became invalid after processing")
            return
        
        # 绘制全数据图（与主界面相同的 min-max 降采样：缩放 / 平移时只画当前视图需要的点）
        from core.plot_decimation import plot_line
        if len(plot_data) == len(data):
            # snap=True：Agg 按像素对齐绘制，密集的降采样曲线重画快约 2.5 倍，外观几乎不变
            plot_line(self.ax1, plot_data, sampling_rate=sampling_rate, linewidth=0.7, color=self.trace_color,
                      snap=True)
            self._ax1_plot_y = plot_data
        else:
            self.ax1.plot(np.arange(len(plot_data)) / sampling_rate, plot_data, linewidth=0.7, color=self.trace_color)
            self._ax1_plot_y = None
        
        # 设置初始高亮区域
        self._set_initial_highlight_region(data, time_axis)
        
        # 绘制高亮区域数据
        self._plot_highlighted_region(data, time_axis)
        
        # 绘制直方图
        self._plot_histogram()
        
        # 设置轴范围和比例
        self._configure_axes(plot_data, time_axis)
        
        # 基线 I₀ 标记（如有）
        self.draw_baseline_markers()
        
        # 鼠标交互（Full Data 与 Highlighted Region）
        self._setup_interaction()
        
        # 调整布局
        self.fig.tight_layout(pad=0.5)
        self.fig.subplots_adjust(left=0.08, right=0.99, wspace=0.05)
        
        self.guard.throttled_draw(self)
        self._emit_highlight_changed()
    
    def _reset_axes_labels(self):
        """重新设置轴标签和标题"""
        if self.file_name:
            self.ax1.set_title(self.file_name, fontsize=10, pad=2)
        else:
            self.ax1.set_title("Full Data", fontsize=10, pad=2)
        
        self.ax2.set_title("Highlighted Region", fontsize=10, pad=2)
        self.ax3.set_title("Histogram", fontsize=10, pad=2)
        
        self.ax1.set_xlabel("Time (s)", fontsize=9, labelpad=1)
        self.ax1.set_ylabel("Amplitude", fontsize=9, labelpad=2, rotation=90)
        self.ax2.set_xlabel("Time (s)", fontsize=9, labelpad=1)
        self.ax2.set_ylabel("Amplitude", fontsize=9, labelpad=2, rotation=90)
        self.ax3.set_xlabel("Count", fontsize=9, labelpad=1)
        
        self.ax1.tick_params(labelsize=8, pad=1)
        self.ax2.tick_params(labelsize=8, pad=1)
        self.ax3.tick_params(labelsize=8, pad=1)
    
    def _set_initial_highlight_region(self, data, time_axis):
        """设置初始高亮区域"""
        self.highlight_min = 0
        self.highlight_max = max(1, len(data) // 10)
        if self.highlight_max <= self.highlight_min or self.highlight_max > len(data):
            self.highlight_max = min(max(1, len(data) // 10), len(data))
        
        self._validate_highlight_indices()
        
        # 绘制高亮区域
        self.highlight_region = self.ax1.axvspan(
            time_axis[self.highlight_min], 
            time_axis[self.highlight_max], 
            alpha=0.3, color='yellow'
        )
    
    def _plot_highlighted_region(self, data, time_axis):
        """绘制高亮区域数据（带两侧上下文，见 _draw_ax2_trace）"""
        self._draw_ax2_trace()
    
    def _plot_histogram(self):
        """绘制直方图"""
        highlighted_data = -self.data[self.highlight_min:self.highlight_max] if self.invert_data else self.data[self.highlight_min:self.highlight_max]
        highlighted_data = self.data_cleaner.clean_data(highlighted_data)
        
        counts, bins, _ = self.ax3.hist(
            highlighted_data, 
            bins=self.bins, 
            orientation='horizontal',
            histtype='stepfilled',   # 一个填充形状代替 200 个矩形：外观相同，重画快得多
            alpha=0.7,
                color=self.trace_color
        )
        
        return counts, bins
    
    def _configure_axes(self, plot_data, time_axis):
        """配置轴的范围和比例"""
        # 计算Y轴范围
        y_min, y_max = self.axis_calc.calculate_safe_ylim(plot_data)
        
        self.ax1.set_xlim(time_axis[0], time_axis[-1])
        self.ax1.set_ylim(y_min, y_max)
        
        self.ax2.set_xlim(*self._ax2_view_range())
        
        # 修复：对于横向直方图，log_x 和 log_y 都控制 X 轴（count轴）
        # 只要任一启用，就使用对数刻度
        if self.log_x or self.log_y:
            self.ax3.set_xscale('log')
        else:
            self.ax3.set_xscale('linear')
        
        # 不要设置 ax3 的 Y 轴为对数刻度，因为这会影响与 ax2 共享的 amplitude 轴
        
        # 设置高亮区域Y轴范围
        highlighted_data = -self.data[self.highlight_min:self.highlight_max] if self.invert_data else self.data[self.highlight_min:self.highlight_max]
        highlighted_data = self.data_cleaner.clean_data(highlighted_data)
        if len(highlighted_data) > 0:
            h_y_min, h_y_max = self.axis_calc.calculate_safe_ylim(highlighted_data)
            self.ax2.set_ylim(h_y_min, h_y_max)
            self.ax3.set_ylim(h_y_min, h_y_max)
            
            # 添加KDE曲线
            if self.show_kde and len(highlighted_data) > 1:
                self.plot_kde(highlighted_data)
    
    def _create_span_selector(self):
        """（已不用）Full Data 的选区改由 RegionInteraction 的Shift+左键拖拽完成"""
        self.span_selector = None
    
    def update_highlighted_plots(self):
        """更新高亮区域和直方图"""
        if self.data is None:
            return
        
        if self.guard.is_updating("update_highlighted_plots"):
            return
            
        try:
            self.guard.set_updating("update_highlighted_plots", True)
            
            # 验证和修正高亮区域索引
            self._validate_highlight_indices()
            
            # 清除子图2和子图3
            self.ax2.clear()
            self.ax3.clear()
            
            # 重设标题和标签
            self.ax2.set_title("Highlighted Region", fontsize=10, pad=2)
            self.ax3.set_title("Histogram", fontsize=10, pad=2)
            self.ax2.set_xlabel("Time (s)", fontsize=9, labelpad=1)
            self.ax2.set_ylabel("Amplitude", fontsize=9, labelpad=2, rotation=90)
            self.ax3.set_xlabel("Count", fontsize=9, labelpad=1)
            self.ax2.tick_params(labelsize=8, pad=1)
            self.ax3.tick_params(labelsize=8, pad=1)
            
            # 获取高亮区域数据
            highlighted_data = -self.data[self.highlight_min:self.highlight_max] if self.invert_data else self.data[self.highlight_min:self.highlight_max]
            highlighted_data = self.data_cleaner.clean_data(highlighted_data)
            
            time_axis = np.arange(len(self.data)) / self.sampling_rate
            highlighted_time = time_axis[self.highlight_min:self.highlight_max]
            
            if highlighted_data is None or len(highlighted_data) == 0 or len(highlighted_time) == 0:
                print("Warning: Empty highlighted region detected, skipping plot update")
                self.ax2.set_xlim(0, 1)
                self.ax2.set_ylim(-1, 1)
                self.ax3.set_xlim(0, 1)
                self.ax3.set_ylim(-1, 1)
                return
            
            # 绘制高亮区域数据（带两侧上下文）
            self._draw_ax2_trace()
            
            # 绘制直方图
            counts, bins, _ = self.ax3.hist(
                highlighted_data, 
                bins=self.bins, 
                orientation='horizontal',
                histtype='stepfilled',
                alpha=0.7,
                color=self.trace_color
            )
            
            # 修复：使用更宽松的对数刻度有效性检查
            # 只要有任何一个bin有数据就可以使用对数刻度
            if self.log_y and not np.any(counts > 0):
                print("Warning: Disabling count axis log scale - no data in histogram")
                self.log_y = False
            
            # 修复：对于横向直方图，log_x 和 log_y 都控制 X 轴（count轴）
            # 只要任一启用，就使用对数刻度
            if (self.log_x or self.log_y) and np.any(counts > 0):
                self.ax3.set_xscale('log')
            else:
                self.ax3.set_xscale('linear')
            
            # 不要设置 ax3 的 Y 轴为对数刻度，因为这会影响与 ax2 共享的 amplitude 轴
            
            # 设置轴范围：选区两侧各留一段上下文
            self.ax2.set_xlim(*self._ax2_view_range())
            
            if len(highlighted_data) > 0:
                h_y_min, h_y_max = self.axis_calc.calculate_safe_ylim(highlighted_data)
                self.ax2.set_ylim(h_y_min, h_y_max)
                self.ax3.set_ylim(h_y_min, h_y_max)
                    
                # 绘制KDE曲线
                if self.show_kde and len(highlighted_data) > 1:
                    self.plot_kde(highlighted_data)
                    
            # ax2 被清空后重建交互（准星、"全图"范围）
            self._rebind_ax2()
            self._emit_highlight_changed()
                    
        except Exception as e:
            print(f"Error in update_highlighted_plots: {e}")
            import traceback
            traceback.print_exc()
        finally:
            self.guard.set_updating("update_highlighted_plots", False)
    
    def plot_kde(self, data):
        """绘制核密度估计曲线"""
        if hasattr(self, 'kde_line') and self.kde_line:
            try:
                self.kde_line.remove()
            except:
                pass
        
        try:
            if len(np.unique(data)) < 2:
                return
                
            density = stats.gaussian_kde(data)
            
            min_val = np.min(data)
            max_val = np.max(data)
            xs = np.linspace(min_val, max_val, 1000)
            ys = density(xs)
            
            bins_in_range = self.bins * (max_val - min_val) / (np.max(data) - np.min(data))
            bin_width = (max_val - min_val) / bins_in_range
            scaling_factor = bin_width * len(data)
            ys = ys * scaling_factor
            
            self.kde_line, = self.ax3.plot(ys, xs, 'r-', linewidth=2)
            
        except Exception as e:
            print(f"Error plotting KDE: {e}")
    
    def _init_span_updater(self):
        """初始化延时更新定时器"""
        self.span_update_timer = None
        try:
            from PyQt6.QtCore import QTimer
            self.span_update_timer = QTimer()
            self.span_update_timer.setSingleShot(True)
            self.span_update_timer.setInterval(50)
            self.span_update_timer.timeout.connect(self._delayed_span_update)
            self.pending_span = None
        except ImportError:
            pass
    
    def on_select_span(self, xmin, xmax):
        """处理用户在全数据图上选择的区域"""
        if self.guard.is_updating("cursor"):
            return
        # 单击（没有拖动）时 SpanSelector 也会回调一个零宽度区间：忽略，避免选区塌成一个点
        if self.data is None or (xmax - xmin) * self.sampling_rate < 2:
            return
        if getattr(self, '_baseline_pick', False):
            self._finish_baseline_pick(xmin, xmax)
            return
            
        try:
            min_idx = max(0, int(xmin * self.sampling_rate))
            max_idx = min(len(self.data) - 1, int(xmax * self.sampling_rate))
            
            if hasattr(self, 'span_update_timer') and self.span_update_timer:
                self.pending_span = (min_idx, max_idx)
                self.span_update_timer.start()
                return
            
            self._update_span(min_idx, max_idx)
        except Exception as e:
            print(f"Error in on_select_span: {e}")
    
    # ------------------------------------------------------------------
    # 基线 I₀：在全数据图上拖选一段只有基线的时间窗
    # ------------------------------------------------------------------
    BASELINE_PICK_COLOR = "#1c7d57"

    def start_baseline_pick(self):
        if self.data is None or self._ax1_ctrl is None:
            return False
        self._baseline_pick = True
        self._ax1_ctrl.select_color = self.BASELINE_PICK_COLOR
        return True

    def cancel_baseline_pick(self):
        if not getattr(self, '_baseline_pick', False):
            return
        self._baseline_pick = False
        self._restore_span_selector()

    def _restore_span_selector(self):
        if self._ax1_ctrl is not None:
            self._ax1_ctrl.select_color = self.REGION_SELECT_COLOR
        self.draw_idle()

    def _finish_baseline_pick(self, xmin, xmax):
        self._baseline_pick = False
        self._restore_span_selector()
        if self.data is None:
            return
        n = len(self.data)
        i0 = max(0, int(round(xmin * self.sampling_rate)))
        i1 = min(n, int(round(xmax * self.sampling_rate)))
        samples = self.data[i0:i1]
        if self.invert_data:
            samples = -samples
        dialog = self.parent_dialog
        if dialog is not None and hasattr(dialog, 'on_baseline_window_picked'):
            dialog.on_baseline_window_picked(i0 / self.sampling_rate, i1 / self.sampling_rate, samples)

    def draw_baseline_markers(self):
        """画出基线 I₀（虚线），按需把幅值轴换成相对 I₀ 的读数。

        每次重画子图后都要调用（子图被 clear 后标记会消失）。
        不改变任何坐标轴的范围：I₀ 在视图之外时只在边上标注。"""
        from matplotlib.ticker import AutoLocator, ScalarFormatter
        from .baseline import BASELINE_COLOR, OffsetLocator, relative_formatter

        for a in getattr(self, '_baseline_artists', []):
            try:
                a.remove()
            except Exception:
                pass
        self._baseline_artists = []

        dialog = self.parent_dialog
        model = getattr(dialog, 'baseline', None)
        shared = getattr(dialog, 'shared_fit_data', None)
        fits = shared.get_fits()[0] if shared is not None else []
        r = model.resolve(fits) if model is not None else None
        value = r[0] if r is not None else None
        rel = bool(model is not None and model.relative_axis and value is not None)

        hist_ax = getattr(self, 'ax', None)
        if getattr(self, 'is_histogram_mode', False) and hist_ax is not None and hist_ax in self.fig.axes:
            line_axes = [(hist_ax, 'x')]
            fmt_axes = [(hist_ax, 'x')]
        elif hasattr(self, 'ax1') and self.ax1 in self.fig.axes:
            line_axes = [(self.ax1, 'y'), (self.ax2, 'y'), (self.ax3, 'y')]
            fmt_axes = [(self.ax1, 'y'), (self.ax2, 'y')]   # ax3 与 ax2 共用 Y 轴
        else:
            return

        style = dict(color=BASELINE_COLOR, linestyle=(0, (4, 3)), linewidth=1.0, zorder=12)
        for ax, which in line_axes:
            if value is None:
                break
            xlim, ylim = ax.get_xlim(), ax.get_ylim()
            if which == 'x':
                line = ax.axvline(value, **style)
                lo, hi = sorted(xlim)
            else:
                line = ax.axhline(value, **style)
                lo, hi = sorted(ylim)
            ax.set_xlim(xlim)
            ax.set_ylim(ylim)
            self._baseline_artists.append(line)
            if ax is getattr(self, 'ax3', None):
                continue
            # 标注
            inside = lo <= value <= hi
            if which == 'x':
                if inside:
                    txt = ax.annotate("I₀", xy=(value, 1.0), xycoords=('data', 'axes fraction'),
                                      xytext=(3, -12), textcoords='offset points',
                                      fontsize=8, color=BASELINE_COLOR)
                else:
                    left = value < lo
                    txt = ax.annotate(("◀ " if left else "") + f"I₀ = {value:.4g}" + ("" if left else " ▶"),
                                      xy=(0.0 if left else 1.0, 0.97), xycoords='axes fraction',
                                      ha='left' if left else 'right', va='top', fontsize=8, color=BASELINE_COLOR)
            else:
                if inside:
                    txt = ax.annotate("I₀", xy=(0.0, value), xycoords=('axes fraction', 'data'),
                                      xytext=(3, 2), textcoords='offset points',
                                      fontsize=8, color=BASELINE_COLOR)
                else:
                    below = value < lo
                    txt = ax.annotate(f"I₀ = {value:.4g} " + ("▼" if below else "▲"),
                                      xy=(0.995, 0.02 if below else 0.98), xycoords='axes fraction',
                                      ha='right', va='bottom' if below else 'top', fontsize=8, color=BASELINE_COLOR)
            self._baseline_artists.append(txt)

        # 来源为时间窗时，在全数据图上标出该时间窗
        if (model is not None and model.mode == 'fixed' and model.window is not None
                and hasattr(self, 'ax1') and self.ax1 in self.fig.axes):
            t0, t1 = model.window
            xlim = self.ax1.get_xlim()
            span = self.ax1.axvspan(t0, t1, color=self.BASELINE_PICK_COLOR, alpha=0.15, zorder=0)
            self.ax1.set_xlim(xlim)
            self._baseline_artists.append(span)

        # 幅值轴：相对 I₀ 的读数（只换刻度位置和文字，不改数据）
        for ax, which in fmt_axes:
            axis = ax.xaxis if which == 'x' else ax.yaxis
            scale = ax.get_xscale() if which == 'x' else ax.get_yscale()
            set_label = ax.set_xlabel if which == 'x' else ax.set_ylabel
            label = (ax.get_xlabel() if which == 'x' else ax.get_ylabel()).replace(" − I₀", "")
            if rel and scale == 'linear':
                axis.set_major_locator(OffsetLocator(value))
                axis.set_major_formatter(relative_formatter(value))
                set_label(f"{label} − I₀")
                ax._npa_rel_axis = True
            elif getattr(ax, '_npa_rel_axis', False):
                axis.set_major_locator(AutoLocator())
                axis.set_major_formatter(ScalarFormatter())
                set_label(label)
                ax._npa_rel_axis = False

    # ------------------------------------------------------------------
    # 高亮区域的选择与细调
    # ------------------------------------------------------------------
    CONTEXT_FRACTION = 0.5      # Highlighted Region 中选区两侧各显示选区宽度的这一比例
    CONTEXT_COLOR = "#b8bec6"

    def _ax2_view_range(self):
        """Highlighted Region 的显示范围（时间）：选区 ± 上下文"""
        n = len(self.data) if self.data is not None else 0
        if n == 0:
            return (0.0, 1.0)
        w = max(1, self.highlight_max - self.highlight_min)
        pad = int(round(w * self.CONTEXT_FRACTION))
        a = max(0, self.highlight_min - pad)
        b = min(n - 1, self.highlight_max + pad)
        if b <= a:
            b = min(n - 1, a + 1)
        return (a / self.sampling_rate, b / self.sampling_rate)

    def _draw_ax2_trace(self):
        """选区用曲线颜色画，两侧上下文用浅灰画，选区背景淡黄。直方图仍只用选区内的数据。"""
        from core.plot_decimation import plot_line
        n = len(self.data)
        w = max(1, self.highlight_max - self.highlight_min)
        pad = int(round(w * self.CONTEXT_FRACTION))
        a = max(0, self.highlight_min - pad)
        b = min(n, self.highlight_max + pad)
        sign = -1.0 if self.invert_data else 1.0
        fs = self.sampling_rate

        def seg(i0, i1, **kw):
            if i1 - i0 < 2:
                return
            y = self.data_cleaner.clean_data(sign * self.data[i0:i1])
            if y is None or len(y) != i1 - i0:
                # 清理后长度变化（去掉了 NaN）时退回普通绘制
                t = np.arange(i0, i0 + (0 if y is None else len(y))) / fs
                if y is not None and len(y):
                    self.ax2.plot(t, y, **kw)
                return
            plot_line(self.ax2, y, time_data=np.arange(i0, i1) / fs, sampling_rate=fs, snap=True, **kw)

        seg(a, self.highlight_min + 1, linewidth=0.6, color=self.CONTEXT_COLOR)
        seg(self.highlight_max - 1, b, linewidth=0.6, color=self.CONTEXT_COLOR)
        seg(self.highlight_min, self.highlight_max, linewidth=0.7, color=self.trace_color)
        self.ax2.axvspan(self.highlight_min / fs, self.highlight_max / fs,
                         color='#fff3b0', alpha=0.45, zorder=0, lw=0)

    def set_region_times(self, t0, t1):
        """按时间设置高亮区域（Start / End 输入框、Highlighted Region 拖选共用）"""
        if self.data is None or len(self.data) == 0:
            return
        if t1 < t0:
            t0, t1 = t1, t0
        n = len(self.data)
        i0 = max(0, min(int(round(t0 * self.sampling_rate)), n - 2))
        i1 = max(i0 + 2, min(int(round(t1 * self.sampling_rate)), n))
        if (i0, i1) == (self.highlight_min, self.highlight_max):
            return
        self._update_span(i0, i1)

    def _emit_highlight_changed(self):
        if self.data is not None and len(self.data):
            self.highlight_changed.emit(self.highlight_min / self.sampling_rate,
                                        self.highlight_max / self.sampling_rate)

    # ---- Full Data 图的缩放 / 平移 ----

    # ------------------------------------------------------------------
    # 鼠标交互（与主界面相同的缩放 / 平移，另加右键拖拽框选放大）
    # ------------------------------------------------------------------
    REGION_SELECT_COLOR = "#f2b705"

    def _full_data_axes_ok(self):
        return (not getattr(self, 'is_histogram_mode', False) and self.data is not None
                and hasattr(self, 'ax1') and self.ax1 in self.fig.axes)

    def _data_time_range(self):
        return (0.0, (len(self.data) - 1) / self.sampling_rate)


    def _setup_interaction(self):
        """plot_data 之后调用：为 Full Data 和 Highlighted Region 各建一个交互控制器"""
        if getattr(self, 'is_histogram_mode', False) or self.data is None:
            return
        from .plot_interaction import AxisView, RegionInteraction
        if self._ax1_ctrl is None:
            self._ax1_ctrl = RegionInteraction(AxisView(self, self.ax1), on_select=self._on_drag_select,
                                               can_render=self._navigation_can_render,
                                               color=self.REGION_SELECT_COLOR)
            self._ax2_ctrl = RegionInteraction(AxisView(self, self.ax2), on_select=self._on_drag_select,
                                               can_render=self._navigation_can_render,
                                               can_pan=self._can_pan_ax2, after_reset=self._reset_ax2_y,
                                               color=self.REGION_SELECT_COLOR)
            toolbar = getattr(self.parent_dialog, 'plot_toolbar', None)
            for c in (self._ax1_ctrl, self._ax2_ctrl):
                c.set_toolbar(toolbar)
        if getattr(self, '_baseline_pick', False):
            self._ax1_ctrl.select_color = self.BASELINE_PICK_COLOR
        lo, hi = self._data_time_range()
        self._ax1_ctrl.rebind(lo, hi)
        # ax1.clear() 会清掉坐标轴回调：重新连接自动 Y
        self.ax1.callbacks.connect('xlim_changed', self._on_ax1_xlim_changed)
        self._apply_ax1_auto_y()
        self._rebind_ax2()

    def _rebind_ax2(self):
        if self._ax2_ctrl is None or self.data is None:
            return
        self._ax2_ctrl.rebind(*self._ax2_view_range())

    def _navigation_can_render(self):
        manager = getattr(self, 'cursor_manager', None)
        return manager is None or not manager.dragging

    def _can_pan_ax2(self, event):
        """在 cursor 线附近按下时不平移，交给 cursor 拖动"""
        cm = getattr(self, 'cursor_manager', None)
        try:
            return cm is None or cm._find_cursor_near_click(event) is None
        except Exception:
            return True

    def _reset_ax2_y(self):
        """Highlighted Region 双击恢复后：Y 回到按选区数据计算的范围（与直方图共用 Y 轴）"""
        if self.data is None:
            return
        seg = self.data[self.highlight_min:self.highlight_max]
        seg = -seg if self.invert_data else seg
        seg = self.data_cleaner.clean_data(seg)
        if seg is not None and len(seg):
            lo, hi = self.axis_calc.calculate_safe_ylim(seg)
            self.ax2.set_ylim(lo, hi)
        self.draw_idle()

    def _on_ax1_xlim_changed(self, ax):
        try:
            self._apply_ax1_auto_y()
        except Exception as e:
            print(f"Full Data auto Y failed: {e}")

    def _apply_ax1_auto_y(self):
        """Full Data 的 Y 自动贴合当前可见范围内的数据（与主界面相同）；Shift+滚轮后为手动"""
        from .plot_interaction import visible_range, padded_ylim
        if self._ax1_ctrl is None or self._ax1_plot_y is None:
            return
        if self.ax1 in self._ax1_ctrl.manual_y_axes:
            return
        x0, x1 = self.ax1.get_xlim()
        rng = visible_range(self._ax1_plot_y, self.sampling_rate, x0, x1)
        if rng is not None:
            self.ax1.set_ylim(padded_ylim(*rng))

    def _on_drag_select(self, t0, t1):
        """Shift+左键拖拽选出的时间段：拾取基线时为基线窗，否则为新的高亮区域"""
        if self.data is None or (t1 - t0) * self.sampling_rate < 2:
            return
        if getattr(self, '_baseline_pick', False):
            self._finish_baseline_pick(t0, t1)
            return
        self.set_region_times(t0, t1)

    def _set_full_data_xlim(self, x0, x1):
        lo, hi = self._data_time_range()
        span = min(max(x1 - x0, 20.0 / self.sampling_rate), hi - lo if hi > lo else 1.0)
        x0 = min(max(x0, lo), hi - span)
        self.ax1.set_xlim(x0, x0 + span)
        self.draw_idle()

    def wheelEvent(self, event):
        """触控板左右滑动：平移 Full Data 或 Highlighted Region（matplotlib 只处理上下滚动）"""
        try:
            d = event.angleDelta()
            pd = event.pixelDelta()
            horizontal = abs(d.x()) > abs(d.y()) or (not pd.isNull() and abs(pd.x()) > abs(pd.y()))
            if horizontal and self._full_data_axes_ok():
                x, y = self.mouseEventCoords(event.position())
                for ax, ctrl in ((self.ax1, self._ax1_ctrl), (self.ax2, self._ax2_ctrl)):
                    if ctrl is None or not ax.bbox.contains(x, y):
                        continue
                    x0, x1 = ax.get_xlim()
                    width_px = ax.bbox.width / max(self.device_pixel_ratio, 1.0)
                    if not pd.isNull() and width_px > 0:
                        shift = -pd.x() * (x1 - x0) / width_px     # 跟随手指
                    else:
                        shift = -max(-2.0, min(2.0, d.x() / 120.0)) * 0.08 * (x1 - x0)
                    import time as _t
                    if _t.time() - ctrl.last_history_push_time > 0.4:
                        ctrl.push_view_history()
                    if ax is self.ax1:
                        self._set_full_data_xlim(x0 + shift, x1 + shift)
                    else:
                        ax.set_xlim(x0 + shift, x1 + shift)
                        self.draw_idle()
                    event.accept()
                    return
        except Exception as e:
            print(f"wheel pan failed: {e}")
        super().wheelEvent(event)

    def zoom_to_region(self):
        """Full Data 图缩放到选区（两侧各留选区宽度）；可右键单击撤销"""
        if not self._full_data_axes_ok():
            return
        if self._ax1_ctrl is not None:
            self._ax1_ctrl.push_view_history()
        t0, t1 = self.highlight_min / self.sampling_rate, self.highlight_max / self.sampling_rate
        w = max(t1 - t0, 20.0 / self.sampling_rate)
        self._set_full_data_xlim(t0 - w, t1 + w)

    def full_view(self):
        if not self._full_data_axes_ok():
            return
        if self._ax1_ctrl is not None:
            self._ax1_ctrl.reset_full_view()
        else:
            lo, hi = self._data_time_range()
            self.ax1.set_xlim(lo, hi)
            self.draw_idle()

    def _delayed_span_update(self):
        """延时更新span选择器的改变"""
        if self.pending_span:
            self._update_span(*self.pending_span)
            self.pending_span = None
    
    def _update_span(self, min_idx, max_idx):
        """实际更新span选择器的改变"""
        if self.data is None or len(self.data) == 0:
            return
        
        try:
            # 验证和修正索引
            data_len = len(self.data)
            min_idx = max(0, min(min_idx, data_len - 1))
            max_idx = max(min_idx + 1, min(max_idx, data_len))
            
            # 更新高亮区域
            self.highlight_min = min_idx
            self.highlight_max = max_idx
            
            # 更新高亮区域绘图
            if self.highlight_region:
                self.highlight_region.remove()
            
            time_axis = np.arange(len(self.data)) / self.sampling_rate
            self.highlight_region = self.ax1.axvspan(
                time_axis[self.highlight_min], 
                time_axis[self.highlight_max], 
                alpha=0.3, color='yellow'
            )
            
            # 清除拟合数据（因为选择了新的高亮区域）
            if hasattr(self, 'shared_fit_data') and self.shared_fit_data and self.shared_fit_data.has_fits():
                print("[Fix] Clearing shared fit data due to region selection")
                self.shared_fit_data.clear_fits()
                
                # 通知父组件清除相关显示
                if hasattr(self, 'parent_dialog') and self.parent_dialog:
                    if hasattr(self.parent_dialog, '_clear_shared_fits_on_data_change'):
                        print("[Fix] Calling parent dialog clear method from region selection")
                        self.parent_dialog._clear_shared_fits_on_data_change()
            
            # 更新子图2和子图3（传递clear_fits=True以确保清除拟合显示）
            if hasattr(self, 'update_highlighted_plots'):
                # 检查是否有clear_fits参数支持
                import inspect
                if 'clear_fits' in inspect.signature(self.update_highlighted_plots).parameters:
                    self.update_highlighted_plots(clear_fits=True)
                else:
                    self.update_highlighted_plots()
            
            self.guard.throttled_draw(self)
            
        except Exception as e:
            print(f"Error in _update_span: {e}")
    
    def _validate_highlight_indices(self):
        """验证和修正高亮区域索引"""
        if self.data is None or len(self.data) == 0:
            self.highlight_min = 0
            self.highlight_max = 0
            return
        
        data_len = len(self.data)
        
        self.highlight_min = max(0, min(self.highlight_min, data_len - 1))
        self.highlight_max = max(0, min(self.highlight_max, data_len))
        
        if self.highlight_min >= self.highlight_max:
            default_size = min(max(1, data_len // 10), 100)
            self.highlight_min = 0
            self.highlight_max = min(default_size, data_len)
            print(f"Warning: Invalid highlight indices corrected to {self.highlight_min}-{self.highlight_max}")
    
    def update_bins(self, bins):
        """更新直方图箱数"""
        self.bins = bins
        self.update_highlighted_plots()
        self.draw()
    
    def set_log_x(self, enabled):
        """设置X轴对数显示"""
        if self.log_x != enabled:
            self.log_x = enabled
            
            # 修复：对于横向直方图，log_x 和 log_y 都控制 X 轴（count轴）
            # 只要任一启用，就使用对数刻度
            if self.log_x or self.log_y:
                self.ax3.set_xscale('log')
            else:
                self.ax3.set_xscale('linear')
            
            self.draw()
    
    def set_log_y(self, enabled):
        """设置Y轴对数显示"""
        if self.log_y != enabled:
            self.log_y = enabled
            
            if self.log_y and enabled:
                can_use_log = self._check_log_scale_validity()
                if not can_use_log:
                    print("Warning: Cannot apply log scale - data contains zero or negative values")
                    self.log_y = False
                    return
            
            # 修复：对于横向直方图，log_x 和 log_y 都控制 X 轴（count轴）
            # 只要任一启用，就使用对数刻度
            if self.log_x or self.log_y:
                self.ax3.set_xscale('log')
            else:
                self.ax3.set_xscale('linear')
            
            self.draw()
    
    def set_kde(self, enabled):
        """设置KDE显示"""
        if self.show_kde != enabled:
            self.show_kde = enabled
            self.update_highlighted_plots()
            self.draw()
    
    def set_invert_data(self, enabled):
        """设置数据取反"""
        if self.invert_data != enabled:
            self.invert_data = enabled
            
            if self.data is not None:
                self.plot_data(
                    self.data,
                    sampling_rate=self.sampling_rate,
                    bins=self.bins,
                    log_x=self.log_x,
                    log_y=self.log_y,
                    show_kde=self.show_kde,
                    invert_data=self.invert_data,
                    file_name=self.file_name
                )
    
    def update_highlight_size(self, size_percent):
        """更新高亮区域大小"""
        if self.data is None or len(self.data) == 0:
            return
        
        self._validate_highlight_indices()
        
        center_idx = (self.highlight_min + self.highlight_max) // 2
        
        if size_percent >= 100:
            new_min = 0
            new_max = len(self.data) - 1
        else:
            half_size = int(len(self.data) * size_percent / 100) // 2
            new_min = max(0, center_idx - half_size)
            new_max = min(len(self.data) - 1, center_idx + half_size)
        
        if new_min == self.highlight_min and new_max == self.highlight_max:
            return
            
        self.highlight_min = new_min
        self.highlight_max = new_max
        
        # 清除拟合数据（因为高亮区域大小变化了）
        if hasattr(self, 'shared_fit_data') and self.shared_fit_data and self.shared_fit_data.has_fits():
            print("[Fix] Clearing shared fit data due to highlight size change")
            self.shared_fit_data.clear_fits()
            
            # 通知父组件清除相关显示
            if hasattr(self, 'parent_dialog') and self.parent_dialog:
                if hasattr(self.parent_dialog, '_clear_shared_fits_on_data_change'):
                    print("[Fix] Calling parent dialog clear method from highlight size change")
                    self.parent_dialog._clear_shared_fits_on_data_change()
        
        if self.highlight_region:
            self.highlight_region.remove()
        
        time_axis = np.arange(len(self.data)) / self.sampling_rate
        self.highlight_region = self.ax1.axvspan(
            time_axis[self.highlight_min], 
            time_axis[self.highlight_max], 
            alpha=0.3, color='yellow'
        )
        
        # 更新高亮区域显示（传递clear_fits=True以确保清除拟合显示）
        if hasattr(self, 'update_highlighted_plots'):
            # 检查是否有clear_fits参数支持
            import inspect
            if 'clear_fits' in inspect.signature(self.update_highlighted_plots).parameters:
                self.update_highlighted_plots(clear_fits=True)
            else:
                self.update_highlighted_plots()
        
        self.guard.throttled_draw(self)
    
    def _check_log_scale_validity(self):
        """检查数据是否适合对数刻度"""
        try:
            if not hasattr(self, 'hist_counts') or self.hist_counts is None:
                if self.data is None:
                    return False
                
                highlighted_data = -self.data[self.highlight_min:self.highlight_max] if self.invert_data else self.data[self.highlight_min:self.highlight_max]
                highlighted_data = self.data_cleaner.clean_data(highlighted_data)
                
                if highlighted_data is None or len(highlighted_data) == 0:
                    return False
                
                try:
                    counts, _ = np.histogram(highlighted_data, bins=self.bins)
                    # 修复：只要有任何一个bin有数据就可以使用对数刻度
                    # matplotlib可以正确处理包含0值的直方图
                    return np.any(counts > 0)
                except:
                    return False
            else:
                # 修复：对于已有的hist_counts也使用更宽松的条件
                return np.any(self.hist_counts > 0)
            
        except Exception as e:
            print(f"Error checking log scale validity: {e}")
            return False
