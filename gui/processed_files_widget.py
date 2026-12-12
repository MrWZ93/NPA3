#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
处理文件组件
"""

import os
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QListWidget,
                            QListWidgetItem, QInputDialog, QLineEdit, QMessageBox,
                            QApplication, QPushButton)
from PyQt6.QtCore import Qt, QSize, QTimer, pyqtSignal
from PyQt6.QtGui import QFont, QIcon

from gui.styles import empty_state
from utils.file_utils import show_file_context_menu

class _ProcessedFilesList(QListWidget):
    keyboardActivated = pyqtSignal(QListWidgetItem)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentItem():
            self.keyboardActivated.emit(self.currentItem())
            event.accept()
            return
        super().keyPressEvent(event)


class ProcessedFilesWidget(QWidget):
    """处理后文件显示区域"""
    file_selected = pyqtSignal(QListWidgetItem)
    empty_changed = pyqtSignal(bool)

    def __init__(self, parent=None):
        super(ProcessedFilesWidget, self).__init__(parent)
        self._main_window = parent
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(6)
        
        # 标题和操作按钮
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(2, 0, 0, 0)
        self.title_label = QLabel("PROCESSED FILES")
        self.title_label.setProperty("role", "section")
        header_layout.addWidget(self.title_label)
        header_layout.addStretch(1)
        
        # 清理文件和操作按钮
        self.actions_layout = QHBoxLayout()
        
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setProperty("variant", "tool")
        self.refresh_button.setToolTip("Rescan the current folder for .h5 files")
        
        self.clear_button = QPushButton("Clear")
        self.clear_button.setProperty("variant", "tool")
        self.clear_button.setToolTip("Clear this list (files on disk are not deleted)")
        self.actions_layout.setSpacing(0)
        
        self.actions_layout.addWidget(self.refresh_button)
        self.actions_layout.addWidget(self.clear_button)
        
        header_layout.addLayout(self.actions_layout)
        
        self.files_list = _ProcessedFilesList()
        self.files_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._pending_item = None
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._load_pending_item)
        self.files_list.itemClicked.connect(self._queue_load)
        self.files_list.itemDoubleClicked.connect(self._rename_without_loading)
        self.files_list.keyboardActivated.connect(self._activate_immediately)
        self.files_list.model().modelAboutToBeReset.connect(self._cancel_pending_load)
        self.files_list.model().rowsAboutToBeRemoved.connect(self._cancel_pending_load)
        self.files_list.currentItemChanged.connect(self._cancel_pending_load)
        self.files_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.files_list.customContextMenuRequested.connect(self._on_files_list_context_menu)
        
        # 启用工具提示和文件名缩略（外观由主界面样式表统一控制）
        self.files_list.setMouseTracking(True)
        self.files_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        
        # Keep the list and its context menu active underneath the empty hint.
        self.empty_hint = empty_state("Processed files will appear here")
        self.empty_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        overlay = QVBoxLayout(self.files_list.viewport())
        overlay.setContentsMargins(0, 0, 0, 0)
        overlay.addWidget(self.empty_hint)
        model = self.files_list.model()
        model.rowsInserted.connect(self._sync_empty_state)
        model.rowsRemoved.connect(self._sync_empty_state)
        model.modelReset.connect(self._sync_empty_state)

        self.layout.addLayout(header_layout)
        self.layout.addWidget(self.files_list)
        
        self.setLayout(self.layout)
        
        # 存储文件路径的字典
        self.file_paths = {}
        
        # 连接按钮信号
        self.refresh_button.clicked.connect(self.refresh_files)
        self.clear_button.clicked.connect(self.clear_files)

    def _sync_empty_state(self):
        empty = self.files_list.count() == 0
        if empty == self.empty_hint.isHidden():
            self.empty_hint.setVisible(empty)
            self.empty_changed.emit(empty)

    def _cancel_pending_load(self, *args):
        self._click_timer.stop()
        self._pending_item = None

    def cancel_pending_load(self):
        """Cancel a deferred mouse activation when another action takes precedence."""
        self._cancel_pending_load()

    def closeEvent(self, event):
        self.cancel_pending_load()
        super().closeEvent(event)

    def _queue_load(self, item):
        self._pending_item = item
        self._click_timer.start(QApplication.doubleClickInterval())

    def _load_pending_item(self):
        item = self._pending_item
        self._pending_item = None
        if item is not None:
            self.file_selected.emit(item)

    def _rename_without_loading(self, item):
        self._cancel_pending_load()
        self.rename_file(item)

    def _activate_immediately(self, item):
        self._cancel_pending_load()
        self.file_selected.emit(item)

    def hideEvent(self, event):
        self._cancel_pending_load()
        super().hideEvent(event)
    
    def add_file(self, file_path):
        """添加处理后文件"""
        file_name = os.path.basename(file_path)
        item = QListWidgetItem(file_name)
        item.setToolTip(f"{file_path}\nDouble-click to rename.")
        item.setData(Qt.ItemDataRole.UserRole, file_path)
        self.files_list.addItem(item)
        self.file_paths[file_name] = file_path

    def _on_files_list_context_menu(self, pos):
        """右侧处理后文件列表右键菜单"""
        item = self.files_list.itemAt(pos)
        if not item:
            return
        self.files_list.setCurrentItem(item)
        file_name = item.text()
        file_path = item.data(Qt.ItemDataRole.UserRole) or self.file_paths.get(file_name)
        if file_path:
            main_window = self._main_window
            from gui.main_window import FileExplorerApp
            status_bar = main_window.statusBar if isinstance(main_window, FileExplorerApp) else None
            show_file_context_menu(self.files_list, pos, file_path, status_bar=status_bar)
    
    def rename_file(self, item):
        """重命名文件"""
        old_name = item.text()
        old_path = self.file_paths[old_name]
        
        new_name, ok = QInputDialog.getText(
            self, "Rename File", "Enter new filename:", 
            QLineEdit.EchoMode.Normal, old_name
        )
        
        if ok and new_name:
            dir_path = os.path.dirname(old_path)
            new_path = os.path.join(dir_path, new_name)
            
            try:
                # 如果新文件名没有扩展名，添加.h5扩展名
                if not os.path.splitext(new_name)[1]:
                    new_path += '.h5'
                    new_name += '.h5'
                
                os.rename(old_path, new_path)
                item.setText(new_name)
                item.setData(Qt.ItemDataRole.UserRole, new_path)
                item.setToolTip(f"{new_path}\nDouble-click to rename.")
                
                # 更新路径字典
                del self.file_paths[old_name]
                self.file_paths[new_name] = new_path
                
                QMessageBox.information(self, "Success", f"File renamed to {new_name}")
                
                # 更新主窗口的状态栏
                # 首先获取父窗口
                main_window = self._main_window
                from gui.main_window import FileExplorerApp
                if isinstance(main_window, FileExplorerApp):
                    main_window.statusBar.showMessage(f"File renamed: {old_name} → {new_name}")
            
            except Exception as e:
                QMessageBox.warning(self, "Error", f"Rename failed: {str(e)}")
    
    def get_selected_file(self):
        """获取选中的文件路径"""
        items = self.files_list.selectedItems()
        if items:
            return self.file_paths[items[0].text()]
        return None
        
    def refresh_files(self):
        """刷新文件列表"""
        main_window = self._main_window
        if hasattr(main_window, 'scan_processed_files'):
            main_window.scan_processed_files()
            main_window.statusBar.showMessage("File list refreshed")
    
    def clear_files(self):
        """清空文件列表"""
        if self.files_list.count() > 0:
            result = QMessageBox.question(
                self, "Clear List", 
                "Do you want to clear the file list? This won't delete the actual files.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            
            if result == QMessageBox.StandardButton.Yes:
                self.files_list.clear()
                self.file_paths = {}
                
                # 更新状态栏
                from gui.main_window import FileExplorerApp
                main_window = self._main_window
                if isinstance(main_window, FileExplorerApp):
                    main_window.statusBar.showMessage("File list cleared")
