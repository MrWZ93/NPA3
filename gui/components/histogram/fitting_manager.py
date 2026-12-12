#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Fitting Manager - 拟合管理器
负责管理高斯拟合功能
"""

import logging
import numpy as np
from matplotlib.text import Text
from matplotlib.transforms import Affine2D
from gui.plot_interaction import AnalysisRectangleSelector
from scipy.optimize import curve_fit
from PyQt6.QtCore import QTimer, QObject, pyqtSignal
from .plot_utils import ColorManager, DataHasher

logger = logging.getLogger(__name__)


class _FitLabel(Text):
    """Keep the label box within the axes at every display and export DPI."""

    def draw(self, renderer):
        if not self.get_visible():
            return
        axes = self.axes
        self.set_transform(axes.transData)
        bounds = self.get_window_extent(renderer)
        pad = renderer.points_to_pixels(5)
        frame = axes.bbox
        dx = max(frame.x0 + pad - bounds.x0, min(0, frame.x1 - pad - bounds.x1))
        dy = max(frame.y0 + pad - bounds.y0, min(0, frame.y1 - pad - bounds.y1))
        self.set_transform(axes.transData + Affine2D().translate(dx, dy))
        super().draw(renderer)


class FitDataManager:
    """拟合数据管理器，用于在不同的视图之间同步拟合结果"""
    
    def __init__(self):
        self.gaussian_fits = []
        self.fit_regions = []
        self.data_range = None
        self.data_hash = None
        # 拟合变化时的回调（例如基线需要按新的拟合重算 Δμ）
        self.listeners = []
    
    def _notify(self):
        for cb in list(self.listeners):
            try:
                cb()
            except Exception as exc:
                logger.warning("Fit change listener failed (%s)", type(exc).__name__)
    
    def save_fits(self, fits, regions, data_range=None, data_hash=None):
        """保存拟合结果"""
        self.gaussian_fits = [self._copy_fit(fit) for fit in fits]
        self.fit_regions = [(r[0], r[1]) for r in regions if len(r) >= 2] if regions else []
        self.data_range = data_range
        self.data_hash = data_hash
        self._notify()
    
    def get_fits(self):
        """获取拟合结果"""
        return self.gaussian_fits, self.fit_regions
    
    def has_fits(self):
        """检查是否有拟合结果"""
        has_fits = len(self.gaussian_fits) > 0
        return has_fits
    
    def clear_fits(self):
        """清除所有拟合结果"""
        self.gaussian_fits.clear()
        self.fit_regions.clear()
        self.data_range = None
        self.data_hash = None
        self._notify()
    
    def is_compatible_with_data(self, data_range, data_hash):
        """检查拟合结果是否与当前数据兼容"""
        if self.data_hash is None or data_hash is None:
            return False
        return self.data_hash == data_hash
    
    def _copy_fit(self, fit):
        """复制拟合数据（不包括绘图对象）"""
        return {
            'popt': fit.get('popt'),
            'mu_se': fit.get('mu_se'),
            'x_range': fit.get('x_range'),
            'color': fit.get('color')
        }


class FittingManager(QObject):
    """拟合管理器类"""
    
    # 定义信号
    region_selected = pyqtSignal(float, float)
    
    def __init__(self, plot_canvas):
        super().__init__()
        self.plot_canvas = plot_canvas
        
        # 拟合相关变量
        self.gaussian_fits = []
        self.fit_regions = []
        self.highlighted_fit_index = -1
        self.labels_visible = True
        self.fit_info_str = "No fits yet"
        
        # 矩形选择器优化定时器
        self.rect_select_timer = QTimer()
        self.rect_select_timer.setSingleShot(True)
        self.rect_select_timer.setInterval(800)
        self.rect_select_timer.timeout.connect(self._delayed_rect_select)
        self.rect_selector = None
        self.pending_rect_coords = None
        
        # 拟合数据管理器
        self.shared_fit_data = None
    
    def setup_for_histogram_mode(self):
        """为直方图模式设置拟合功能"""
        if not hasattr(self.plot_canvas, 'ax'):
            return
            
        if self.rect_selector is not None:
            self.rect_selector.disconnect_events()
        # 创建矩形选择器
        self.rect_selector = AnalysisRectangleSelector(
            self.plot_canvas.ax,
            self.on_rect_select,
            useblit=True,
            button=[1],  # 只使用左键
            state_modifier_keys={'square': 'not-applicable'},
            minspanx=10,
            minspany=10,
            spancoords='pixels',
            interactive=False,
            props=dict(facecolor='red', edgecolor='black', alpha=0.15, fill=True)
        )
    
    def set_shared_fit_data(self, shared_fit_data):
        """设置共享的拟合数据引用"""
        self.shared_fit_data = shared_fit_data
    
    def on_rect_select(self, eclick, erelease):
        """处理矩形选择器的框选区域"""
        try:
            x_min, x_max = sorted([eclick.xdata, erelease.xdata])
            
            # 使用延时定时器来减少卡顿
            self.pending_rect_coords = (x_min, x_max)
            self.rect_select_timer.start()
            
        except Exception as e:
            import traceback
            traceback.print_exc()
    
    def _delayed_rect_select(self):
        """延迟处理框选区域"""
        if not self.pending_rect_coords:
            return
            
        x_min, x_max = self.pending_rect_coords
        
        # 发送区域选择信号
        self.region_selected.emit(x_min, x_max)
        
        # 进行高斯拟合
        self.fit_gaussian_to_selected_region(x_min, x_max)
        
        # 重置坐标
        self.pending_rect_coords = None
    
    def highlight_selected_region(self, x_min, x_max):
        """高亮框选的区域"""
        region = self.plot_canvas.ax.axvspan(x_min, x_max, alpha=0.08, color='green', zorder=0)
        self.fit_regions.append((x_min, x_max, region))
    
    def _add_label(self, mu, amp, text, color):
        label = _FitLabel(mu, amp * 1.05, text, ha='center', va='bottom', fontsize=9,
                          bbox=dict(facecolor='white', alpha=0.9, edgecolor=color, boxstyle='round'),
                          color=color, zorder=20)
        label.set_in_layout(False)
        return self.plot_canvas.ax.add_artist(label)

    def fit_gaussian_to_selected_region(self, x_min, x_max):
        """对选择的区域进行高斯拟合"""
        try:
            # 获取直方图数据
            if not hasattr(self.plot_canvas, 'histogram_data'):
                return
                
            # 获取数据在选择区域内的部分
            mask = (self.plot_canvas.histogram_data >= x_min) & (self.plot_canvas.histogram_data <= x_max)
            selected_data = self.plot_canvas.histogram_data[mask]
            
            if len(selected_data) < 10:
                return
            
            # 获取直方图bin信息
            if not hasattr(self.plot_canvas, 'hist_bin_centers'):
                return
                
            bin_mask = (self.plot_canvas.hist_bin_centers >= x_min) & (self.plot_canvas.hist_bin_centers <= x_max)
            x_data = self.plot_canvas.hist_bin_centers[bin_mask]
            y_data = self.plot_canvas.hist_counts[bin_mask]
            
            if len(x_data) < 3:
                return
            
            # 高斯函数
            def gaussian(x, amp, mu, sigma):
                return amp * np.exp(-(x - mu)**2 / (2 * sigma**2))
            
            # 初始估计参数
            amp_init = y_data.max()
            mean_init = np.mean(selected_data)
            std_init = np.std(selected_data)
            
            # 添加边界约束
            bounds = (
                [0, x_min, 0],
                [amp_init*3, x_max, (x_max-x_min)]
            )
            
            p0 = [amp_init, mean_init, std_init]
            
            # 拟合高斯函数
            try:
                popt, pcov = curve_fit(gaussian, x_data, y_data, p0=p0, bounds=bounds, maxfev=2000)
                try:
                    mu_se = float(np.sqrt(pcov[1, 1]))
                    if not np.isfinite(mu_se):
                        mu_se = None
                except Exception as exc:
                    logger.warning("Could not estimate uncertainty in the fitted mean (%s)", type(exc).__name__)
                    mu_se = None
                
                # Reuse the same renderer when adding, restoring and editing.
                fit_num = len(self.gaussian_fits) + 1
                used = {fit['color'] for fit in self.gaussian_fits}
                fit_color = next((color for color in ColorManager.get_fit_colors() if color not in used),
                                 ColorManager.get_color_by_index(fit_num - 1, 'fit'))
                self._draw_fit_curve(popt, (x_min, x_max), fit_color, fit_num, mu_se)
                amp, mu, sigma = popt

                # 添加到拟合信息面板
                if (hasattr(self.plot_canvas, 'parent_dialog') and 
                    self.plot_canvas.parent_dialog and 
                    hasattr(self.plot_canvas.parent_dialog, 'fit_info_panel')):
                    
                    self.plot_canvas.parent_dialog.fit_info_panel.add_fit(
                        fit_num, amp, mu, sigma, (x_min, x_max), fit_color
                    )
                
                # 更新拟合信息字符串
                self.update_fit_info_string()
                
                # 重新绘制
                self.plot_canvas.draw()
                
                # 保存拟合结果并同步到主视图
                self.save_current_fits()
                self.immediate_sync_to_main_view()
                
            except RuntimeError as exc:
                logger.warning("Gaussian fitting or display failed (%s)", type(exc).__name__)
                
        except Exception as e:
            import traceback
            traceback.print_exc()
    
    def clear_fits(self):
        """清除所有高斯拟合"""
        try:
            self.rect_select_timer.stop()
            self.pending_rect_coords = None
            # 保存清空状态到共享数据
            if self.shared_fit_data is not None:
                self.shared_fit_data.clear_fits()
            
            # 删除所有拟合曲线和文本
            for fit in self.gaussian_fits:
                if 'line' in fit and fit['line']:
                    try:
                        if fit['line'] in self.plot_canvas.ax.lines:
                            fit['line'].remove()
                    except Exception as exc:
                        logger.warning("Could not remove a fit artist, hiding it (%s)", type(exc).__name__)
                        try:
                            fit['line'].set_visible(False)
                        except Exception as exc:
                            logger.warning("Could not hide the cleared fit line (%s)", type(exc).__name__)
                
                if 'text' in fit and fit['text']:
                    try:
                        if hasattr(self.plot_canvas.ax, 'texts') and fit['text'] in self.plot_canvas.ax.texts:
                            fit['text'].remove()
                        else:
                            fit['text'].set_visible(False)
                    except Exception as exc:
                        logger.warning("Could not remove a fit artist, hiding it (%s)", type(exc).__name__)
                        try:
                            fit['text'].set_visible(False)
                        except Exception as exc:
                            logger.warning("Could not hide the cleared fit label (%s)", type(exc).__name__)
            
            self.gaussian_fits.clear()
            
            # 删除所有区域高亮
            for _, _, region in self.fit_regions:
                if region in self.plot_canvas.ax.patches:
                    region.remove()
            
            self.fit_regions.clear()
            
            # 重置状态
            self.fit_info_str = "No fits yet"
            self.highlighted_fit_index = -1
            
            # 清除拟合信息面板
            if (hasattr(self.plot_canvas, 'parent_dialog') and 
                self.plot_canvas.parent_dialog and 
                hasattr(self.plot_canvas.parent_dialog, 'fit_info_panel')):
                
                self.plot_canvas.parent_dialog.fit_info_panel.clear_all_fits()
            
            # 立即同步清空状态到主视图
            self.immediate_sync_to_main_view()
            
            # 重绘
            self.plot_canvas.draw()
            
        except Exception as e:
            import traceback
            traceback.print_exc()
    
    def update_specific_fit(self, fit_index, params):
        """Rebuild both views with the manual values, discarding the old fit error."""
        if not 1 <= fit_index <= len(self.gaussian_fits):
            return False
        fits = self.gaussian_fits.copy()
        popt = np.array([params['amp'], params['mu'], params['sigma']])
        fits[fit_index - 1] = dict(fits[fit_index - 1], popt=popt, mu_se=None)
        self.apply_fits_to_plot(fits, self.fit_regions)
        self.save_current_fits()
        self.immediate_sync_to_main_view()
        self.plot_canvas.draw_idle()
        return True

    def delete_specific_fit(self, fit_index):
        """删除特定的拟合"""
        try:
            if not self.gaussian_fits:
                return False
            
            # 直接使用索引匹配（fit_index从1开始，数组索引从0开始）
            target_index = fit_index - 1
            
            # 检查索引是否有效
            if target_index < 0 or target_index >= len(self.gaussian_fits):
                return False
            
            fit = self.gaussian_fits[target_index]
            
            # 安全从图中移除元素
            if 'line' in fit and fit['line']:
                try:
                    if fit['line'] in self.plot_canvas.ax.lines:
                        fit['line'].remove()
                except Exception as exc:
                    logger.warning("Could not remove a fit artist, hiding it (%s)", type(exc).__name__)
                    try:
                        fit['line'].set_visible(False)
                    except Exception as exc:
                        logger.warning("Could not hide the deleted fit line (%s)", type(exc).__name__)
            
            if 'text' in fit and fit['text']:
                try:
                    if hasattr(self.plot_canvas.ax, 'texts') and fit['text'] in self.plot_canvas.ax.texts:
                        fit['text'].remove()
                    else:
                        fit['text'].set_visible(False)
                except Exception as exc:
                    logger.warning("Could not remove a fit artist, hiding it (%s)", type(exc).__name__)
                    try:
                        fit['text'].set_visible(False)
                    except Exception as exc:
                        logger.warning("Could not hide the deleted fit label (%s)", type(exc).__name__)
            
            # 移除相关的区域高亮
            if target_index < len(self.fit_regions):
                try:
                    _, _, region = self.fit_regions[target_index]
                    if region and hasattr(self.plot_canvas.ax, 'patches') and region in self.plot_canvas.ax.patches:
                        region.remove()
                except (ValueError, NotImplementedError):
                    # 重绘清空坐标轴后，旧图元可能已脱离坐标轴。
                    pass
                self.fit_regions.pop(target_index)
            
            # 从列表中移除
            self.gaussian_fits.pop(target_index)
            
            # 重新编号剩余的拟合并更新拟合信息面板
            self._renumber_fits_and_update_panel()
            
            # 重置高亮索引
            if self.highlighted_fit_index >= len(self.gaussian_fits):
                self.highlighted_fit_index = -1
            
            # 保存当前状态或清空共享数据
            if len(self.gaussian_fits) == 0:
                if self.shared_fit_data is not None:
                    self.shared_fit_data.clear_fits()
            else:
                self.save_current_fits()
            
            # 立即同步到主视图
            self.immediate_sync_to_main_view()
            
            # 重新绘制
            self.plot_canvas.draw()
            
            return True
            
        except Exception as e:
            import traceback
            traceback.print_exc()
            return False
    
    def _renumber_fits(self):
        """重新编号拟合"""
        for i, fit in enumerate(self.gaussian_fits):
            amp, mu, sigma = fit['popt']
            fit_num = i + 1
            new_text = self.fit_label(fit_num, mu, sigma, fit.get('mu_se'))
            
            if 'text' in fit and fit['text']:
                try:
                    fit['text'].set_text(new_text)
                except Exception as exc:
                    logger.warning("Could not renumber fit label, hiding it (%s)", type(exc).__name__)
                    try:
                        fit['text'].set_visible(False)
                    except Exception as exc:
                        logger.warning("Could not hide the renumbered fit label (%s)", type(exc).__name__)
    
    def _renumber_fits_and_update_panel(self):
        """重新编号拟合并更新信息面板"""
        
        # 首先清空拟合信息面板
        if (hasattr(self.plot_canvas, 'parent_dialog') and 
            self.plot_canvas.parent_dialog and 
            hasattr(self.plot_canvas.parent_dialog, 'fit_info_panel')):
            
            self.plot_canvas.parent_dialog.fit_info_panel.clear_all_fits()
        
        # 重新编号并重新添加所有拟合到信息面板
        for i, fit in enumerate(self.gaussian_fits):
            amp, mu, sigma = fit['popt']
            fit_num = i + 1
            x_range = fit['x_range']
            color = fit['color']
            
            # 更新文本标签
            new_text = self.fit_label(fit_num, mu, sigma, fit.get('mu_se'))
            if 'text' in fit and fit['text']:
                try:
                    fit['text'].set_text(new_text)
                except Exception as exc:
                    logger.warning("Could not renumber fit label, hiding it (%s)", type(exc).__name__)
                    try:
                        fit['text'].set_visible(False)
                    except Exception as exc:
                        logger.warning("Could not hide the renumbered fit label (%s)", type(exc).__name__)
            
            # 重新添加到信息面板
            if (hasattr(self.plot_canvas, 'parent_dialog') and 
                self.plot_canvas.parent_dialog and 
                hasattr(self.plot_canvas.parent_dialog, 'fit_info_panel')):
                
                self.plot_canvas.parent_dialog.fit_info_panel.add_fit(
                    fit_num, amp, mu, sigma, x_range, color
                )
        
        # 更新拟合信息字符串
        self.update_fit_info_string()
    
    # ------------------------------------------------------------------
    # 基线（I₀）相关
    # ------------------------------------------------------------------
    def _baseline_model(self):
        dialog = getattr(self.plot_canvas, 'parent_dialog', None)
        return getattr(dialog, 'baseline', None)

    def _baseline_value(self):
        """(I₀, se, 来源, 基线拟合下标) 或 None"""
        model = self._baseline_model()
        if model is None:
            return None
        return model.resolve(self.gaussian_fits)

    def fit_label(self, fit_num, mu, sigma, mu_se=None):
        text = f"G{fit_num}: μ={mu:.3f}, σ={sigma:.3f}"
        bl = self._baseline_value()
        if bl is not None:
            if bl.fit_index is not None and bl.fit_index == fit_num - 1:
                text += " [I₀]"
            else:
                text += f", Δ={mu - bl.value:.3f}"
        return text

    def refresh_labels(self):
        """基线变化后刷新所有拟合标签和拟合信息字符串"""
        for i, fit in enumerate(self.gaussian_fits):
            amp, mu, sigma = fit['popt']
            if fit.get('text') is not None:
                try:
                    fit['text'].set_text(self.fit_label(i + 1, mu, sigma, fit.get('mu_se')))
                except Exception as exc:
                    logger.warning("Could not refresh the baseline fit label (%s)", type(exc).__name__)
        self.update_fit_info_string()

    def update_fit_info_string(self):
        """更新拟合信息字符串"""
        if not self.gaussian_fits:
            self.fit_info_str = "No fits yet"
            return
        
        info_lines = ["===== Fitting Results ====="]
        bl = self._baseline_value()
        if bl is not None:
            se_txt = f" ± {bl.se:.4g} (SE)" if bl.se is not None else ""
            sig_txt = f", sigma0 {bl.sigma:.4g}" if bl.sigma is not None else ", sigma0 unknown"
            info_lines.append(f"Baseline I0: {bl.value:.6g}{se_txt}{sig_txt} ({bl.label})")
            info_lines.append("")
        for i, fit in enumerate(self.gaussian_fits):
            amp, mu, sigma = fit['popt']
            fwhm = 2.355 * sigma
            info_lines.append(f"Gaussian {i+1}:")
            info_lines.append(f"  Peak position: {mu:.4f}")
            if bl is not None:
                from .baseline import HistogramBaseline
                d = mu - bl.value
                d_std = HistogramBaseline.delta_std(sigma, bl.sigma)
                std_txt = f" ± {d_std:.4f} (std)" if d_std is not None else ""
                info_lines.append(f"  Delta from I0: {d:.4f}{std_txt}")
            info_lines.append(f"  Amplitude: {amp:.2f}")
            info_lines.append(f"  Sigma: {sigma:.4f}")
            info_lines.append(f"  FWHM: {fwhm:.4f}")
            info_lines.append(f"  Range: {fit['x_range'][0]:.3f}-{fit['x_range'][1]:.3f}")
            info_lines.append("")
        
        # 计算多峰分析
        if len(self.gaussian_fits) > 1:
            info_lines.append("==== Multi-Peak Analysis ====")
            peaks = [fit['popt'][1] for fit in self.gaussian_fits]
            sorted_peaks = sorted(peaks)
            for i in range(len(sorted_peaks)-1):
                delta = sorted_peaks[i+1] - sorted_peaks[i]
                info_lines.append(f"Peak{i+1} to Peak{i+2} distance: {delta:.4f}")
        
        self.fit_info_str = "\n".join(info_lines)
    
    def save_current_fits(self):
        """保存当前的拟合结果到共享数据"""
        try:
            # 计算数据哈希值
            data_hash = self._calculate_data_hash()
            data_range = (self.plot_canvas.histogram_data.min(), self.plot_canvas.histogram_data.max()) if hasattr(self.plot_canvas, 'histogram_data') and self.plot_canvas.histogram_data is not None else None
            
            # 获取当前的拟合结果
            current_fits = self.gaussian_fits if self.gaussian_fits else []
            current_regions = [(r[0], r[1]) for r in self.fit_regions if len(r) >= 2] if self.fit_regions else []
            
            # 保存到共享数据
            if self.shared_fit_data is not None:
                self.shared_fit_data.save_fits(current_fits, current_regions, data_range, data_hash)
                
        except Exception as e:
            import traceback
            traceback.print_exc()
    
    def immediate_sync_to_main_view(self):
        dialog = getattr(self.plot_canvas, 'parent_dialog', None)
        main = getattr(dialog, 'plot_canvas', None)
        if main is not None:
            main._update_ax3_fit_display()
            main.draw_idle()

    def restore_fits_from_shared_data(self):
        """从共享数据恢复拟合结果"""
        if self.shared_fit_data is None or not self.shared_fit_data.has_fits():
            return False
            
        try:
            # 获取共享的拟合数据
            fits, regions = self.shared_fit_data.get_fits()
            
            if not fits:
                return False
            
            
            # 应用到当前图表
            self.apply_fits_to_plot(fits, regions)
            
            return True
            
        except Exception as e:
            import traceback
            traceback.print_exc()
            return False
    
    def apply_fits_to_plot(self, fits, regions):
        """将拟合结果应用到当前图表"""
        try:
            
            # 清除现有的拟合
            self._clear_existing_fits()
            
            # 初始化拟合数据结构
            self.gaussian_fits.clear()
            self.fit_regions.clear()
            
            # 应用每个拟合
            for i, fit_data in enumerate(fits):
                if not fit_data or 'popt' not in fit_data:
                    continue
                    
                popt = fit_data['popt']
                x_range = fit_data['x_range']
                color = fit_data['color']
                
                # 绘制拟合曲线
                self._draw_fit_curve(popt, x_range, color, i + 1, fit_data.get('mu_se'))
                
            # 更新拟合信息面板
            if (hasattr(self.plot_canvas, 'parent_dialog') and 
                self.plot_canvas.parent_dialog and 
                hasattr(self.plot_canvas.parent_dialog, 'fit_info_panel')):
                
                self.plot_canvas.parent_dialog.fit_info_panel.clear_all_fits()
                for i, fit_data in enumerate(fits):
                    if fit_data and 'popt' in fit_data:
                        amp, mu, sigma = fit_data['popt']
                        self.plot_canvas.parent_dialog.fit_info_panel.add_fit(
                            i + 1, amp, mu, sigma, fit_data['x_range'], fit_data['color']
                        )
            else:
                pass
            
            # 更新拟合信息字符串
            self.update_fit_info_string()
                
        except Exception as e:
            import traceback
            traceback.print_exc()
    
    def _draw_fit_curve(self, popt, x_range, color, fit_num, mu_se=None):
        """绘制单个拟合曲线"""
        try:
            # 高斯函数
            def gaussian(x, amp, mu, sigma):
                return amp * np.exp(-(x - mu)**2 / (2 * sigma**2))
            
            # 创建拟合曲线数据
            x_fit = np.linspace(x_range[0], x_range[1], 150)
            y_fit = gaussian(x_fit, *popt)
            
            # 绘制曲线
            line, = self.plot_canvas.ax.plot(x_fit, y_fit, '-', linewidth=1.0, color=color, zorder=15)
            
            # 创建文本标签
            amp, mu, sigma = popt
            text = self.fit_label(fit_num, mu, sigma, mu_se)
            text_obj = self._add_label(mu, amp, text, color)
            # 检查标签可见性
            text_obj.set_visible(self.labels_visible)
            
            # 添加到拟合列表
            fit_data = {
                'popt': popt,
                'mu_se': mu_se,
                'x_range': x_range,
                'line': line,
                'text': text_obj,
                'color': color
            }
            self.gaussian_fits.append(fit_data)
            
            # 添加区域高亮
            self.highlight_selected_region(*x_range)
                
        except Exception as e:
            import traceback
            traceback.print_exc()
    
    def _clear_existing_fits(self):
        """清除现有的拟合绘图对象"""
        try:
            for fit in self.gaussian_fits:
                if 'line' in fit and fit['line']:
                    try:
                        if fit['line'] in self.plot_canvas.ax.lines:
                            fit['line'].remove()
                    except Exception as exc:
                        logger.warning("Could not remove a fit artist, hiding it (%s)", type(exc).__name__)
                        try:
                            fit['line'].set_visible(False)
                        except Exception as exc:
                            logger.warning("Could not hide the previous fit line (%s)", type(exc).__name__)
                
                if 'text' in fit and fit['text']:
                    try:
                        if hasattr(self.plot_canvas.ax, 'texts') and fit['text'] in self.plot_canvas.ax.texts:
                            fit['text'].remove()
                        else:
                            fit['text'].set_visible(False)
                    except Exception as exc:
                        logger.warning("Could not remove a fit artist, hiding it (%s)", type(exc).__name__)
                        try:
                            fit['text'].set_visible(False)
                        except Exception as exc:
                            logger.warning("Could not hide the previous fit label (%s)", type(exc).__name__)
            
            for region_data in self.fit_regions:
                if len(region_data) >= 3 and region_data[2]:
                    try:
                        if region_data[2] in self.plot_canvas.ax.patches:
                            region_data[2].remove()
                    except Exception as exc:
                        logger.warning("Could not remove a fit artist, hiding it (%s)", type(exc).__name__)
                        try:
                            region_data[2].set_visible(False)
                        except Exception as exc:
                            logger.warning("Could not hide the previous fit region (%s)", type(exc).__name__)
                        
        except Exception as e:
            import traceback
            traceback.print_exc()
    
    def _calculate_data_hash(self):
        """计算数据哈希值用于检测数据变化"""
        if hasattr(self.plot_canvas, 'histogram_data') and self.plot_canvas.histogram_data is not None:
            return DataHasher.calculate_data_hash(self.plot_canvas.histogram_data)
        return None
    
    def highlight_fit(self, fit_index):
        """高亮显示特定的拟合曲线（加粗）"""
        try:
            # 首先重置所有曲线的粗细
            for fit in self.gaussian_fits:
                if 'line' in fit and fit['line']:
                    try:
                        fit['line'].set_linewidth(1.0)  # 默认粗细
                    except Exception as exc:
                        logger.warning("Could not reset fit line width (%s)", type(exc).__name__)
                        
            # 如果fit_index为-1或无效，只重置所有曲线
            if fit_index <= 0:
                self.plot_canvas.draw()
                return
            
            # 直接使用索引匹配（fit_index从1开始，数组索引从0开始）
            target_index = fit_index - 1
            
            # 检查索引是否有效
            if target_index < 0 or target_index >= len(self.gaussian_fits):
                self.plot_canvas.draw()
                return
            
            # 获取目标拟合并高亮显示
            target_fit = self.gaussian_fits[target_index]
            
            if 'line' in target_fit and target_fit['line']:
                try:
                    target_fit['line'].set_linewidth(3.0)  # 加粗显示
                except Exception as exc:
                    logger.warning("Could not highlight the selected fit (%s)", type(exc).__name__)
            else:
                pass
            
            # 重绘图表
            self.plot_canvas.draw()
            
        except Exception as e:
            import traceback
            traceback.print_exc()
    
    def toggle_fit_labels(self, visible):
        """切换拟合标签可见性"""
        try:
            self.labels_visible = visible
            for fit in self.gaussian_fits:
                if 'text' in fit and fit['text']:
                    fit['text'].set_visible(visible)
            
            self.plot_canvas.draw()
            
        except Exception as exc:
            logger.warning("Could not toggle fit labels (%s)", type(exc).__name__)
