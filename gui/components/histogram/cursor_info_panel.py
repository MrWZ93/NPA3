#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cursor Info Panel - Cursor信息面板
提供cursor信息的显示、选择和删除功能
"""

import logging
from gui.styles import button_css
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QListWidget, 
                            QListWidgetItem, QPushButton, QLabel, QDoubleSpinBox,
                            QMessageBox)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor

from .error_handler import safe_exc_info

logger = logging.getLogger(__name__)


class CursorInfoPanel(QWidget):
    """Cursor信息面板，支持多选删除功能"""
    
    # 定义信号
    cursor_selected = pyqtSignal(int)  # cursor被选中
    cursor_deleted = pyqtSignal(int)  # 单个cursor被删除
    cursors_deleted = pyqtSignal(list)  # 多个cursor被删除
    cursor_position_changed = pyqtSignal(int, float)  # cursor位置变化
    add_cursor_requested = pyqtSignal()  # 请求添加cursor
    clear_cursors_requested = pyqtSignal()  # 请求清除所有cursor
    toggle_cursors_visibility_requested = pyqtSignal()  # 请求切换cursor可见性
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent_dialog = parent
        self.selected_cursor_id = None
        # None preserves the single retry on the first empty forced refresh.
        self._delayed_refresh_attempted = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self._delayed_refresh)
        self._updating_data = False
        self._skip_updates_during_tab_change = False  # 用于控制tab切换时是否跳过更新
        
        self.setup_ui()
    
    def setup_ui(self):
        """设置用户界面"""
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)  # 减小间距
        
        buttons = QHBoxLayout()
        buttons.setSpacing(5)
        for attr, title, action in (
            ("add_btn", "Add", self.add_cursor_requested.emit),
            ("delete_selected_btn", "Delete", self.delete_selected_cursors),
            ("clear_btn", "Clear", self.clear_cursors_requested.emit),
            ("toggle_visibility_btn", "Hide", self.toggle_cursors_visibility_requested.emit),
        ):
            button = QPushButton(title)
            button.setStyleSheet(button_css("normal"))
            button.clicked.connect(action)
            setattr(self, attr, button)
            buttons.addWidget(button, 1)
        self.delete_selected_btn.setEnabled(False)
        layout.addLayout(buttons)

        self.cursor_list = QListWidget()
        self.cursor_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.cursor_list.itemSelectionChanged.connect(self.on_selection_changed)
        self.cursor_list.itemClicked.connect(self.on_cursor_item_clicked)
        self.cursor_list.setMinimumHeight(70)
        layout.addWidget(self.cursor_list, 1)

        pos_row = QHBoxLayout()
        self.pos_label = QLabel("Y Position:")
        pos_row.addWidget(self.pos_label)
        self.position_spinbox = QDoubleSpinBox()
        self.position_spinbox.setDecimals(4)
        self.position_spinbox.setRange(-999999, 999999)
        self.position_spinbox.setSingleStep(0.01)
        self.position_spinbox.valueChanged.connect(self.on_position_changed)
        self.position_spinbox.setEnabled(False)  # 初始状态为禁用
        pos_row.addWidget(self.position_spinbox, 1)
        layout.addLayout(pos_row)
        self.stats_label = QLabel("Total Cursors: 0  ·  Selected: 0")
        self.stats_label.setProperty("role", "hint")
        layout.addWidget(self.stats_label)

        # 设置整个面板的大小策略，确保能够适应父容器
        from PyQt6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        
        self.setLayout(layout)
    
    def _should_skip_update(self):
        """判断是否应该跳过更新"""
        # 在tab切换时跳过更新
        if hasattr(self.parent_dialog, '_changing_tab') and self.parent_dialog._changing_tab:
            return True
        return self._skip_updates_during_tab_change
    
    def set_skip_updates(self, skip=True):
        """设置是否跳过更新"""
        self._skip_updates_during_tab_change = skip
    
    def cancel_pending_refresh(self):
        self._refresh_timer.stop()

    def _delayed_refresh(self):
        """延迟刷新cursor列表"""
        try:
            self._delayed_refresh_attempted = False  # 重置标志
            if self.parent_dialog and hasattr(self.parent_dialog, 'get_current_canvas'):
                canvas = self.parent_dialog.get_current_canvas()
                if canvas and hasattr(canvas, 'get_cursor_info'):
                    self.refresh_cursor_list(canvas.get_cursor_info(), force_update=True)
        except Exception as exc:
            logger.warning("Could not retry the cursor list refresh (%s)", type(exc).__name__)
            self._delayed_refresh_attempted = False
    
    def refresh_cursor_list(self, cursor_info_list, force_update=True):
        """刷新cursor列表显示"""
        if self._updating_data or (not force_update and self._should_skip_update()):
            return
            
        # Clear immediately, then recheck the active canvas once in case a tab is still syncing.
        if force_update and not cursor_info_list and self._delayed_refresh_attempted is None:
            self._delayed_refresh_attempted = True
            self._refresh_timer.start(100)
            
        try:
            self._updating_data = True
            if not cursor_info_list:
                self.clear_all_cursors()
                return

            if len(cursor_info_list) < self.cursor_list.count():
                # Deleted rows can give a different cursor the old selection's ID.
                selected = next((c for c in cursor_info_list if c.get('selected')), None)
                self.selected_cursor_id = selected['id'] if selected else None
                selected_ids = [self.selected_cursor_id] if selected else []
                self.delete_selected_btn.setEnabled(bool(selected))
                if selected:
                    self.position_spinbox.setValue(selected['y_position'])
                tabs = getattr(self.parent_dialog, 'tab_widget', None)
                self.position_spinbox.setEnabled(bool(selected) and (tabs is None or tabs.currentIndex() == 0))
            else:
                selected_ids = [item.data(Qt.ItemDataRole.UserRole)
                                for item in self.cursor_list.selectedItems()]
            
            # 清空列表
            self.cursor_list.clear()
            
            # 按照cursor ID排序
            sorted_info = sorted(cursor_info_list, key=lambda x: x['id'])
            
            # 添加cursor项
            for i, info in enumerate(sorted_info):
                cursor_id = info['id']
                y_pos = info['y_position']
                color = info['color']
                is_selected = info.get('selected', False)
                
                # 创建列表项 - 统一显示Y坐标（因为histogram中不显示cursor）
                display_num = i + 1
                item_text = f"Cursor {display_num}: Y = {y_pos:.4f}"
                item = QListWidgetItem(item_text)
                item.setData(Qt.ItemDataRole.UserRole, cursor_id)
                
                # 设置颜色指示
                color_obj = QColor(color)
                
                # 根据选中状态设置背景颜色
                if is_selected:
                    item.setBackground(color_obj.lighter(140))
                    item.setForeground(QColor('#1976d2'))
                else:
                    item.setBackground(color_obj.lighter(180))
                    
                self.cursor_list.addItem(item)
                
                # 恢复多选状态
                if cursor_id in selected_ids:
                    item.setSelected(True)
            
            # 更新统计信息
            self.update_statistics()
            
        except Exception as exc:
            logger.warning("Could not refresh the cursor list (%s)", type(exc).__name__)
        finally:
            self._updating_data = False
    
    def on_selection_changed(self):
        """处理列表选择变化 - 增加防护"""
        if self._updating_data:
            return
            
        try:
            selected_items = self.cursor_list.selectedItems()
            
            # 更新删除按钮状态
            self.delete_selected_btn.setEnabled(len(selected_items) > 0)
            
            # 如果只选中一个项目，显示其位置信息
            if len(selected_items) == 1:
                cursor_id = selected_items[0].data(Qt.ItemDataRole.UserRole)
                if cursor_id is not None:
                    self.selected_cursor_id = cursor_id
                    # 在发送信号前增加防护
                    if not self._updating_data:
                        self.cursor_selected.emit(cursor_id)
                    
                    # 获取cursor位置并更新position_spinbox
                    if self.parent_dialog and hasattr(self.parent_dialog, 'get_current_canvas'):
                        canvas = self.parent_dialog.get_current_canvas()
                        if canvas and hasattr(canvas, 'get_cursor_info'):
                            cursor_info = canvas.get_cursor_info()
                            for info in cursor_info:
                                if info['id'] == cursor_id:
                                    self.position_spinbox.setValue(info['y_position'])
                                    
                                    # 检查是否在histogram tab，如果是则不启用position control
                                    is_histogram_tab = False
                                    if (hasattr(self.parent_dialog, 'tab_widget') and 
                                        hasattr(self.parent_dialog.tab_widget, 'currentIndex')):
                                        is_histogram_tab = (self.parent_dialog.tab_widget.currentIndex() == 1)
                                    
                                    if not is_histogram_tab:
                                        self.position_spinbox.setEnabled(True)
                                    # 在histogram tab中保持禁用状态
                                    break
            else:
                # 多选或无选择时禁用位置控制
                self.selected_cursor_id = None
                # 检查是否在histogram tab，如果不是才禁用position control
                is_histogram_tab = False
                if (hasattr(self.parent_dialog, 'tab_widget') and 
                    hasattr(self.parent_dialog.tab_widget, 'currentIndex')):
                    is_histogram_tab = (self.parent_dialog.tab_widget.currentIndex() == 1)
                
                if not is_histogram_tab:
                    self.position_spinbox.setEnabled(False)
                # 在histogram tab中保持原有的禁用状态
                
                if len(selected_items) == 0 and not self._updating_data:
                    self.cursor_selected.emit(-1)  # 发送无选择信号
            
            self.update_statistics()
            
        except Exception:
            logger.exception("Could not update the cursor panel selection", exc_info=safe_exc_info())
    
    def on_cursor_item_clicked(self, item):
        """处理cursor列表项被点击"""
        cursor_id = item.data(Qt.ItemDataRole.UserRole)
        if cursor_id is not None:
            self.cursor_selected.emit(cursor_id)
    
    def on_position_changed(self, value):
        """处理位置输入框值变化"""
        if self.selected_cursor_id is not None and not self._updating_data:
            self.cursor_position_changed.emit(self.selected_cursor_id, value)
    
    def delete_selected_cursors(self):
        """删除选中的cursor"""
        selected_items = self.cursor_list.selectedItems()
        if not selected_items:
            return
        
        # 获取选中的cursor ID列表
        cursor_ids = []
        for item in selected_items:
            cursor_id = item.data(Qt.ItemDataRole.UserRole)
            if cursor_id is not None:
                cursor_ids.append(cursor_id)
        
        if not cursor_ids:
            return
        
        # 确认删除
        if len(cursor_ids) == 1:
            reply = QMessageBox.question(
                self, "Confirm", f"Delete cursor {cursor_ids[0]}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
        else:
            reply = QMessageBox.question(
                self, "Confirm", f"Delete {len(cursor_ids)} cursors?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
        
        if reply == QMessageBox.StandardButton.Yes:
            if len(cursor_ids) == 1:
                self.cursor_deleted.emit(cursor_ids[0])
            else:
                self.cursors_deleted.emit(cursor_ids)
    
    def update_statistics(self):
        """更新统计信息"""
        total_count = self.cursor_list.count()
        selected_count = len(self.cursor_list.selectedItems())
        
        self.stats_label.setText(f"Total Cursors: {total_count}  ·  Selected: {selected_count}")
    
    def clear_all_cursors(self):
        """清除所有cursor"""
        self.cursor_list.clear()
        self.selected_cursor_id = None
        self.position_spinbox.setEnabled(False)
        self.delete_selected_btn.setEnabled(False)
        self.update_statistics()
    
    def select_cursor(self, cursor_id):
        """选中指定的cursor"""
        for i in range(self.cursor_list.count()):
            item = self.cursor_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == cursor_id:
                self.cursor_list.setCurrentItem(item)
                item.setSelected(True)
                break
    
    def deselect_all_cursors(self):
        """取消选中所有cursor"""
        self.cursor_list.clearSelection()
        self.selected_cursor_id = None
        self.position_spinbox.setEnabled(False)
        self.delete_selected_btn.setEnabled(False)
        self.update_statistics()
    
    def update_visibility_button_text(self, cursors_visible):
        """更新隐藏/显示按钮的文本"""
        if cursors_visible:
            self.toggle_visibility_btn.setText("Hide")
        else:
            self.toggle_visibility_btn.setText("Show")
    
    def update_position_label_for_tab(self, is_histogram_tab=False):
        """根据当前tab更新position control状态"""
        if is_histogram_tab:
            # 在histogram tab中，由于cursor不可见，禁用Position Control
            self.pos_label.setText("Position (Hidden):")
            self.position_spinbox.setEnabled(False)

        else:
            # 在main view中，cursor可见，正常显示Y Position
            self.pos_label.setText("Y Position:")
