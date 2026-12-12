#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cursor Manager - Cursor管理器（性能优化版本）
负责管理直方图中的cursor功能，集成blitting优化技术
🚀 性能提升：像subplot1高亮区域一样流畅的cursor拖拽
"""

import logging
import numpy as np
from PyQt6.QtCore import pyqtSignal, Qt, QObject
from .plot_utils import ColorManager, RecursionGuard
from utils.plot_input import shift_pressed

from .error_handler import safe_exc_info

logger = logging.getLogger(__name__)


_AXIS_LABELS = {'ax2': 'trace', 'ax3': 'histogram'}
_MAIN_LINES = (('ax2', 'line_ax2'), ('ax3', 'line_ax3'))
_AXIS_LINES = _MAIN_LINES + (('ax', 'histogram_line'),)
_LINE_KEYS = tuple(key for _, key in _AXIS_LINES)


def _cursor_lines(cursor):
    """Existing main-view lines in draw order, excluding the standalone histogram."""
    for name, key in _MAIN_LINES:
        line = cursor.get(key)
        if line:
            yield name, line


class CursorManager(QObject):
    """Cursor管理器类 - 性能优化版本"""
    
    # 定义信号
    cursor_deselected = pyqtSignal()
    cursor_selected = pyqtSignal(int)
    cursor_position_updated = pyqtSignal(int, float)  # cursor位置更新信号
    
    def __init__(self, plot_canvas):
        super().__init__()
        self.plot_canvas = plot_canvas
        self.guard = RecursionGuard()
        
        # Cursor 功能相关变量
        self.cursors = []
        self.selected_cursor = None
        self.dragging = False
        self.drag_start_y = None
        self.cursor_counter = 0
        
        # 添加cursor可见性控制
        self.cursors_visible = True
        
        # 🚀 性能优化：拖拽时的blitting重绘（参考subplot1高亮区域）
        from PyQt6.QtCore import QTimer
        self._drag_update_timer = QTimer()
        self._drag_update_timer.setSingleShot(True)
        self._drag_update_timer.timeout.connect(self._delayed_drag_update)
        self._pending_drag_position = None
        
        # 🎯 Blitting优化变量 - 关键性能提升
        self._drag_backgrounds = {}  # 保存各个axes的背景
        self._is_blitting = False
        self._last_drag_position = None
        
        # 连接鼠标事件
        self.plot_canvas.mpl_connect('button_press_event', self.on_cursor_mouse_press)
        self.plot_canvas.mpl_connect('motion_notify_event', self.on_cursor_mouse_move)
        self.plot_canvas.mpl_connect('button_release_event', self.on_cursor_mouse_release)
        
        # 设置焦点策略以接收键盘事件
        self.plot_canvas.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _create_cursor_lines(self, cursor):
        selected = cursor.get('selected', False)
        for name, key in _MAIN_LINES:
            if hasattr(self.plot_canvas, name):
                axis = getattr(self.plot_canvas, name)
                cursor[key] = axis.axhline(
                    y=cursor['y_position'], color=cursor['color'], linestyle='--',
                    linewidth=1.5 if selected else 0.8, alpha=0.9 if selected else 0.6,
                    zorder=20, visible=self.cursors_visible,
                )

    def add_cursor(self, y_position=None, color=None):
        """添加一个cursor - 添加防护"""
        # 防止递归调用
        if self.guard.is_updating("add_cursor"):
            return None
            
        try:
            self.guard.set_updating("add_cursor", True)
            
            # 确定Y位置
            if y_position is None:
                if hasattr(self.plot_canvas, 'ax2') and len(self.plot_canvas.ax2.get_ylim()) == 2:
                    y_min, y_max = self.plot_canvas.ax2.get_ylim()
                    y_position = (y_min + y_max) / 2
                else:
                    y_position = 0
            
            cursor_id = self.cursor_counter
            auto_color = color is None
            if auto_color:
                color = ColorManager.get_color_by_index(cursor_id, 'cursor')
            
            # 创建cursor对象（在histogram模式下不创建可视化线）
            cursor = {
                'id': cursor_id,
                'y_position': y_position,
                'color': color,
                'auto_color': auto_color,
                'line_ax2': None,
                'line_ax3': None,
                'selected': False,
                'histogram_line': None  # 在histogram模式下不创建可视化cursor
            }
            self._create_cursor_lines(cursor)
            self.cursors.append(cursor)
            self.cursor_counter += 1
            
            # 重绘
            if not self.guard.is_updating("draw"):
                self.plot_canvas.draw()
            
            return cursor_id
            
        except Exception:
            logger.exception("Could not add a cursor", exc_info=safe_exc_info())
            return None
        finally:
            self.guard.set_updating("add_cursor", False)
    
    # 🚀 ========== 性能优化核心方法 ==========
    
    def _setup_blitting(self):
        """设置blitting优化 - 保存干净背景（不包含要拖拽的cursor）🎯 解决双cursor问题"""
        try:
            self._is_blitting = False
            self._drag_backgrounds.clear()
            
            if not self.selected_cursor:
                return
            
            # 🎯 关键修复：先隐藏要拖拽的cursor，保存干净背景
            original_visibility = {}
            
            for name, line in _cursor_lines(self.selected_cursor):
                original_visibility[name] = line.get_visible()
                line.set_visible(False)
            
            # 确保 canvas 已经绘制完成（现在背景是干净的）
            self.plot_canvas.draw()
            
            # 每个轴独立缓存，一个失败时仍可使用另一个。
            for name, _ in _MAIN_LINES:
                axis = getattr(self.plot_canvas, name, None)
                if axis:
                    try:
                        self._drag_backgrounds[name] = self.plot_canvas.copy_from_bbox(axis.bbox)
                    except Exception as exc:
                        logger.warning("Could not cache the %s background (%s)", _AXIS_LABELS[name], type(exc).__name__)

            for name, line in _cursor_lines(self.selected_cursor):
                line.set_visible(original_visibility.get(name, True))
            
            self._is_blitting = len(self._drag_backgrounds) > 0
            
        except Exception as exc:
            logger.warning("Could not prepare cursor blitting (%s)", type(exc).__name__)
            self._is_blitting = False
    
    def _update_cursor_with_blitting(self, new_y):
        """使用blitting优化更新cursor位置 - 🎯 高性能模式（只显示一个cursor）"""
        try:
            # 更新数据
            self.selected_cursor['y_position'] = new_y
            
            updated_any = False
            
            for name, line in _cursor_lines(self.selected_cursor):
                if name not in self._drag_backgrounds:
                    continue
                try:
                    self.plot_canvas.restore_region(self._drag_backgrounds[name])
                    line.set_ydata([new_y, new_y])
                    axis = getattr(self.plot_canvas, name)
                    axis.draw_artist(line)
                    self.plot_canvas.blit(axis.bbox)
                    updated_any = True
                except Exception as exc:
                    logger.warning("Could not redraw the %s cursor (%s)", _AXIS_LABELS[name], type(exc).__name__)

            if not updated_any:
                # 如果blitting失败，降级到普通更新
                self._update_cursor_fallback(new_y)
                
        except Exception as exc:
            logger.warning("Cursor blit failed, using a regular redraw (%s)", type(exc).__name__)
            # 如果blitting失败，降级到普通更新
            self._update_cursor_fallback(new_y)
    
    def _update_cursor_fallback(self, new_y):
        """普通更新模式（降级版本）- 优化后的节流更新"""
        try:
            # 更新数据
            self.selected_cursor['y_position'] = new_y
            
            # 更新线条位置
            for _, line in _cursor_lines(self.selected_cursor):
                line.set_ydata([new_y, new_y])
            
            # 使用较低频率的节流重绘（参考subplot1的50ms）
            self._pending_drag_position = new_y
            if not self._drag_update_timer.isActive():
                self._drag_update_timer.start(50)  # 50ms ≈ 20fps，参考subplot1
                
        except Exception as exc:
            logger.warning("Could not schedule a cursor redraw (%s)", type(exc).__name__)
    
    def _cleanup_blitting(self):
        """清理blitting状态"""
        try:
            self._is_blitting = False
            self._drag_backgrounds.clear()
            self._last_drag_position = None
        except Exception as exc:
            logger.warning("Could not clear cursor blit state (%s)", type(exc).__name__)
    
    def _delayed_drag_update(self):
        """延迟的拖拽更新，用于节流重绘"""
        if self._pending_drag_position is not None and self.dragging:
            try:
                # 使用matplotlib的最优化重绘方式
                self.plot_canvas.draw_idle()
                    
                # 清除待处理位置
                self._pending_drag_position = None
            except Exception as exc:
                logger.warning("Could not redraw the dragged cursor (%s)", type(exc).__name__)
                self._pending_drag_position = None
    
    # 🎯 ========== 优化的鼠标事件处理 ==========
    
    def on_cursor_mouse_press(self, event):
        """处理鼠标按下事件 - 添加防护，在histogram模式下不响应"""
        if event.button != 1 or getattr(event, 'dblclick', False) or shift_pressed(event):
            return
        if getattr(getattr(self.plot_canvas, 'toolbar', None), 'mode', ''):
            return
        if not event.inaxes or self.guard.is_updating("mouse_press"):
            return
        
        # 在histogram模式下不响应cursor点击，因为cursor不可见
        if (hasattr(self.plot_canvas, 'is_histogram_mode') and 
            self.plot_canvas.is_histogram_mode and 
            hasattr(self.plot_canvas, 'ax') and 
            event.inaxes == self.plot_canvas.ax):
            return
        
        try:
            self.guard.set_updating("mouse_press", True)
            
            # 检查是否点击在cursor附近
            clicked_cursor = self._find_cursor_near_click(event)
            
            if clicked_cursor:
                # 选中cursor并开始拖拽
                self.select_cursor(clicked_cursor['id'])
                self.dragging = True
                self.drag_start_y = event.ydata
                # 🚀 初始化blitting优化
                self._setup_blitting()
            else:
                # 点击空白处，取消选择
                self.select_cursor(None)
                
        except Exception as exc:
            logger.warning("Could not handle the cursor press (%s)", type(exc).__name__)
        finally:
            self.guard.set_updating("mouse_press", False)
    
    def on_cursor_mouse_move(self, event):
        """处理鼠标移动事件 - 🚀 Blitting优化版（高性能）"""
        if getattr(getattr(self.plot_canvas, 'toolbar', None), 'mode', ''):
            return
        near = (self.cursors_visible and event.inaxes is getattr(self.plot_canvas, 'ax2', None)
                and not shift_pressed(event)
                and self._find_cursor_near_click(event) is not None)
        self.plot_canvas.setCursor(Qt.CursorShape.SizeVerCursor if near else Qt.CursorShape.ArrowCursor)
        if not self.dragging or not self.selected_cursor or not event.inaxes:
            return
        
        # 在histogram模式下不响应cursor拖拽，因为cursor不可见
        if (hasattr(self.plot_canvas, 'is_histogram_mode') and 
            self.plot_canvas.is_histogram_mode and 
            hasattr(self.plot_canvas, 'ax') and 
            event.inaxes == self.plot_canvas.ax):
            return
        
        try:
            new_y = event.ydata
            if new_y is not None and new_y != self._last_drag_position:
                self._last_drag_position = new_y
                
                # 🎯 使用blitting优化的拖拽更新
                if self._is_blitting:
                    self._update_cursor_with_blitting(new_y)
                else:
                    # 降级到普通更新模式
                    self._update_cursor_fallback(new_y)
                
        except Exception as exc:
            logger.warning("Could not update the dragged cursor (%s)", type(exc).__name__)
    
    def on_cursor_mouse_release(self, event):
        """处理鼠标释放事件 - 拖拽结束后进行完整更新和信号发射"""
        if self.dragging:
            # 停止节流定时器
            self._drag_update_timer.stop()
            self._pending_drag_position = None
            
            # 🧹 清理blitting状态
            self._cleanup_blitting()
            
            # 拖拽结束，进行一次完整更新确保状态正确
            if self.selected_cursor and event.ydata is not None:
                cursor_id = self.selected_cursor['id']
                final_position = event.ydata
                
                # 确保数据一致性
                self.selected_cursor['y_position'] = final_position
                
                # 更新线条位置到最终位置
                for _, line in _cursor_lines(self.selected_cursor):
                    line.set_ydata([final_position, final_position])
                
                # 只在拖拽结束时发射信号和重绘
                self.cursor_position_updated.emit(cursor_id, final_position)
                
                # 使用轻量级重绘
                self.plot_canvas.draw_idle()
                
            
            self.dragging = False
            self.drag_start_y = None
            self._last_drag_position = None
    
    # ========== 原有的Cursor管理方法（保持不变）==========
    
    def set_cursors_visible(self, visible):
        """设置cursor的可见性"""
        try:
            self.cursors_visible = visible
            
            # 更新所有cursor的可见性
            for cursor in self.cursors:
                for _, line in _cursor_lines(cursor):
                    line.set_visible(visible)
                
                # 在直方图模式下不显示cursor，无论可见性设置如何
                if 'histogram_line' in cursor and cursor['histogram_line']:
                    cursor['histogram_line'].set_visible(False)  # 在histogram模式下总是隐藏
            
            # 重绘
            if not self.guard.is_updating("draw"):
                self.plot_canvas.draw()
            
            return True
            
        except Exception:
            logger.exception("Could not change cursor visibility", exc_info=safe_exc_info())
            return False
    
    def toggle_cursors_visibility(self):
        """切换cursor的可见性"""
        new_visibility = not self.cursors_visible
        success = self.set_cursors_visible(new_visibility)
        return new_visibility if success else self.cursors_visible
    
    def get_cursors_visible(self):
        """获取cursor的可见性状态"""
        return self.cursors_visible
    
    def remove_cursor(self, cursor_id):
        """删除指定的cursor"""
        try:
            for i, cursor in enumerate(self.cursors):
                if cursor['id'] == cursor_id:
                    # 移除绘图元素
                    for key in _LINE_KEYS:
                        if cursor.get(key):
                            cursor[key].remove()
                    
                    # 从列表中移除
                    self.cursors.pop(i)
                    
                    # 如果删除的是选中的cursor，清除选择
                    if self.selected_cursor and self.selected_cursor['id'] == cursor_id:
                        self.selected_cursor = None
                    
                    # 重新编号cursor
                    self._reorder_cursor_ids()
                    
                    # 重绘
                    self.plot_canvas.draw()
                    
                    return True
            
            return False
            
        except Exception:
            logger.exception("Could not remove a cursor", exc_info=safe_exc_info())
            return False
    
    def clear_all_cursors(self):
        """清除所有cursor"""
        try:
            for cursor in self.cursors:
                for key in _LINE_KEYS:
                    if cursor.get(key):
                        try:
                            cursor[key].remove()
                        except (ValueError, NotImplementedError):
                            # 重绘清空坐标轴后，旧图元可能已脱离坐标轴。
                            pass
            
            self.cursors.clear()
            self.selected_cursor = None
            self.cursor_counter = 0
            
            # 重绘
            self.plot_canvas.draw()
            
            return True
            
        except Exception:
            logger.exception("Could not clear the cursors", exc_info=safe_exc_info())
            return False
    
    def select_cursor(self, cursor_id):
        """选中cursor - 添加递归防护"""
        # 防止递归调用
        if self.guard.is_updating("select_cursor"):
            return True
            
        try:
            self.guard.set_updating("select_cursor", True)
            
            # 先取消所有cursor的选中状态
            for cursor in self.cursors:
                cursor['selected'] = False
                # 恢复正常线宽
                for line_key in _LINE_KEYS:
                    if line_key in cursor and cursor[line_key]:
                        cursor[line_key].set_linewidth(0.8)
                        cursor[line_key].set_alpha(0.6)
            
            # 设置选中的cursor
            if cursor_id is not None:
                for cursor in self.cursors:
                    if cursor['id'] == cursor_id:
                        cursor['selected'] = True
                        self.selected_cursor = cursor
                        # 高亮选中的cursor
                        for line_key in _LINE_KEYS:
                            if line_key in cursor and cursor[line_key]:
                                cursor[line_key].set_linewidth(1.5)
                                cursor[line_key].set_alpha(0.9)
                        break
                        
                # 发送选中信号
                if not self.guard.is_signal_emitting("cursor_selected"):
                    self.guard.set_signal_emitting("cursor_selected", True)
                    try:
                        self.cursor_selected.emit(cursor_id)
                    finally:
                        self.guard.set_signal_emitting("cursor_selected", False)
            else:
                self.selected_cursor = None
                # 发送取消选中信号
                if not self.guard.is_signal_emitting("cursor_deselected"):
                    self.guard.set_signal_emitting("cursor_deselected", True)
                    try:
                        self.cursor_deselected.emit()
                    finally:
                        self.guard.set_signal_emitting("cursor_deselected", False)
            
            # 重绘
            if not self.guard.is_updating("draw"):
                self.plot_canvas.draw()
            
            return True
            
        except Exception:
            logger.exception("Could not select a cursor", exc_info=safe_exc_info())
            return False
        finally:
            self.guard.set_updating("select_cursor", False)
    
    def update_cursor_position(self, cursor_id, new_position, fast_update=False):
        """更新cursor位置 - 优化版，支持快速更新模式"""
        try:
            for cursor in self.cursors:
                if cursor['id'] == cursor_id:
                    cursor['y_position'] = new_position
                    
                    if fast_update:
                        for name, line in _cursor_lines(cursor):
                            try:
                                line.set_ydata([new_position, new_position])
                            except Exception as exc:
                                logger.warning("Fast %s cursor update failed (%s)", _AXIS_LABELS[name], type(exc).__name__)
                                fast_update = False
                    
                    if not fast_update:
                        # 完整更新模式：重建线条（用于非拖拽场景或快速更新失败）
                        self._clear_single_cursor_lines(cursor)
                        self._create_cursor_lines(cursor)
                        cursor['histogram_line'] = None
                    
                    # 发射cursor位置更新信号（简化版，无防护）
                    self.cursor_position_updated.emit(cursor_id, new_position)
                    
                    return True
            
            return False
            
        except Exception:
            logger.exception("Could not update the cursor position", exc_info=safe_exc_info())
            return False
    
    def get_cursor_info(self):
        """获取所有cursor的信息"""
        try:
            cursor_info = []
            for cursor in self.cursors:
                info = {
                    'id': cursor['id'],
                    'y_position': cursor['y_position'],
                    'color': cursor['color'],
                    'selected': cursor.get('selected', False)
                }
                cursor_info.append(info)
            
            return cursor_info
            
        except Exception:
            logger.exception("Could not read cursor information", exc_info=safe_exc_info())
            return []
    
    def refresh_cursors_after_plot_update(self):
        """在主视图plot更新后刷新cursor显示 - 彻底清理旧线条"""
        try:
            # 添加防护，避免重复调用
            if self.guard.is_updating("refresh_cursors_after_plot_update"):
                return
                
            self.guard.set_updating("refresh_cursors_after_plot_update", True)
            
            # 加强版：每次刷新时都进行强制清理，防止残留虚线
            self._clear_all_cursor_lines_from_axes()
            
            # 第1步：重新创建所有cursor线条
            for cursor in self.cursors:
                self._create_cursor_lines(cursor)
        except Exception:
            logger.exception("Could not refresh the cursor lines", exc_info=safe_exc_info())
        finally:
            self.guard.set_updating("refresh_cursors_after_plot_update", False)
    
    def _clear_single_cursor_lines(self, cursor):
        """清理单个cursor的所有线条"""
        try:
            for name, key in _AXIS_LINES:
                line = cursor.get(key)
                if line:
                    self._remove_cursor_line(name, line)
                    cursor[key] = None
        except Exception:
            logger.exception("Could not clear the lines for a cursor", exc_info=safe_exc_info())

    def _remove_cursor_line(self, name, line):
        try:
            line.remove()
            axis = getattr(self.plot_canvas, name, None)
            if hasattr(axis, 'lines') and line in axis.lines:
                axis.lines.remove(line)
        except (ValueError, NotImplementedError):
            # 重绘清空坐标轴后，旧图元可能已脱离坐标轴。
            pass

    def _clear_all_cursor_lines_from_axes(self):
        """彻底清理axes中所有cursor线条 - 强制清理方法"""
        try:
            for name, _ in _AXIS_LINES:
                if name == 'ax' and not getattr(self.plot_canvas, 'is_histogram_mode', False):
                    continue
                axis = getattr(self.plot_canvas, name, None)
                if not hasattr(axis, 'lines'):
                    continue
                lines_to_remove = [
                    line for line in axis.lines[:]
                    if hasattr(line, 'get_linestyle') and line.get_linestyle() in ('--', 'dashed')
                    and hasattr(line, 'get_zorder') and line.get_zorder() >= 20
                ]
                for line in lines_to_remove:
                    self._remove_cursor_line(name, line)

            # 清理cursor对象中的所有线条引用
            for cursor in self.cursors:
                for key in _LINE_KEYS:
                    cursor[key] = None
            
            
        except Exception:
            logger.exception("Could not clear the cursor lines from the axes", exc_info=safe_exc_info())
    
    def refresh_cursors_for_histogram_mode(self):
        """在直方图模式下刷新cursor显示 - 修改为不显示cursor但保留数据"""
        try:
            for cursor in self.cursors:
                # 移除之前的线（如果存在）
                if 'histogram_line' in cursor and cursor['histogram_line']:
                    try:
                        cursor['histogram_line'].remove()
                    except (ValueError, NotImplementedError):
                        # 重绘清空坐标轴后，旧图元可能已脱离坐标轴。
                        pass
                    cursor['histogram_line'] = None
                
                # 在直方图模式下不创建可视化cursor，只保留数据
                # 这样cursor list中的信息会保留，但不会在histogram中显示
                        
        except Exception:
            logger.exception("Could not refresh cursors in the analysis histogram", exc_info=safe_exc_info())
    
    def force_clear_on_tab_switch(self):
        """在tab切换时强制清理所有cursor线条 - 修复bug专用"""
        try:
            
            # 调用强制清理方法
            self._clear_all_cursor_lines_from_axes()
            
            # 确保所有cursor对象中的线条引用都被清除
            for cursor in self.cursors:
                for key in _LINE_KEYS:
                    cursor[key] = None
            
            
        except Exception:
            logger.exception("Could not clear the cursor lines on tab change", exc_info=safe_exc_info())
    
    def _reorder_cursor_ids(self):
        """Internal IDs are zero-based. Keep the selected cursor object and explicit colors."""
        for index, cursor in enumerate(self.cursors):
            if cursor['id'] == index:
                continue
            cursor['id'] = index
            if cursor['auto_color']:
                cursor['color'] = ColorManager.get_color_by_index(index, 'cursor')
                for key in _LINE_KEYS:
                    if cursor[key] is not None:
                        cursor[key].set_color(cursor['color'])
        self.cursor_counter = len(self.cursors)
        
    
    CURSOR_HIT_RADIUS = 8.0  # Qt logical pixels: stable on Retina and normal displays.

    def _find_cursor_near_click(self, event):
        """Hit only a visible cursor artist within eight logical screen pixels."""
        if not self.cursors_visible or event.inaxes is None or event.ydata is None:
            return None
        ax = event.inaxes
        if ax is getattr(self.plot_canvas, "ax2", None):
            line_key = "line_ax2"
        elif ax is getattr(self.plot_canvas, "ax3", None):
            line_key = "line_ax3"
        else:
            return None  # The standalone histogram has no visible cursor lines.
        low, high = sorted(ax.get_ylim())
        ratio = max(float(self.plot_canvas.device_pixel_ratio), 1.0)
        closest, distance = None, self.CURSOR_HIT_RADIUS
        for cursor in self.cursors:
            line = cursor.get(line_key)
            value = cursor["y_position"]
            if (line is None or line.axes is not ax or line not in ax.lines
                    or not line.get_visible() or not np.isfinite(value) or not low <= value <= high):
                continue
            screen_y = ax.transData.transform((event.xdata, value))[1]
            delta = abs(event.y - screen_y) / ratio
            if delta <= distance:
                closest, distance = cursor, delta
        return closest
