#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""直方图对话框消息和状态提示。"""

from PyQt6.QtWidgets import QMessageBox


class DialogEventHandler:
    """对话框事件处理器"""
    
    def __init__(self, dialog):
        self.dialog = dialog
    
    def show_error_message(self, title, message):
        """显示错误消息"""
        QMessageBox.critical(self.dialog, title, message)
    
    def show_info_message(self, title, message):
        """显示信息消息"""
        QMessageBox.information(self.dialog, title, message)
    
    def show_warning_message(self, title, message):
        """显示警告消息"""
        QMessageBox.warning(self.dialog, title, message)
    
    def ask_confirmation(self, title, message):
        """询问确认"""
        reply = QMessageBox.question(
            self.dialog, title, message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        return reply == QMessageBox.StandardButton.Yes
    
    def update_status(self, message):
        """更新状态栏"""
        if hasattr(self.dialog, 'status_bar'):
            self.dialog.status_bar.showMessage(message)
