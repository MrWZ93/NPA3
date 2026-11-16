#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
处理文件组件
"""

import os
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QListWidget,
                            QListWidgetItem, QInputDialog, QLineEdit, QMessageBox,
                            QApplication, QPushButton)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QFont, QIcon

from gui.styles import COLORS, StyleHelper
from utils.file_utils import show_file_context_menu

class ProcessedFilesWidget(QWidget):
    """处理后文件显示区域"""
    def __init__(self, parent=None):
        super(ProcessedFilesWidget, self).__init__(parent)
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
        
        self.files_list = QListWidget()
        self.files_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.files_list.itemDoubleClicked.connect(self.rename_file)
        self.files_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.files_list.customContextMenuRequested.connect(self._on_files_list_context_menu)
        
        # 启用工具提示和文件名缩略（外观由主界面样式表统一控制）
        self.files_list.setMouseTracking(True)
        self.files_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        
        self.layout.addLayout(header_layout)
        self.layout.addWidget(self.files_list)
        
        self.setLayout(self.layout)
        
        # 存储文件路径的字典
        self.file_paths = {}
        
        # 连接按钮信号
        self.refresh_button.clicked.connect(self.refresh_files)
        self.clear_button.clicked.connect(self.clear_files)
    
    def add_file(self, file_path):
        """添加处理后文件"""
        file_name = os.path.basename(file_path)
        item = QListWidgetItem(file_name)
        item.setToolTip(file_path)  # 设置完整路径为工具提示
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
        file_path = item.data(Qt.ItemDataRole.UserRole) or self.file_paths.get(file_name) or item.toolTip()
        if file_path:
            main_window = QApplication.activeWindow()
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
                
                # 更新路径字典
                del self.file_paths[old_name]
                self.file_paths[new_name] = new_path
                
                QMessageBox.information(self, "Success", f"File renamed to {new_name}")
                
                # 更新主窗口的状态栏
                # 首先获取父窗口
                main_window = QApplication.activeWindow()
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
        from gui.main_window import FileExplorerApp
        main_window = QApplication.activeWindow()
        if isinstance(main_window, FileExplorerApp):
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
                main_window = QApplication.activeWindow()
                if isinstance(main_window, FileExplorerApp):
                    main_window.statusBar.showMessage("File list cleared")
