#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
标签页UI组件 - Updated with AC Notch Filter Support
"""

import numpy as np
from core.lda_recording import LdaRecording, channel_unit
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTextEdit, 
                            QPushButton, QLabel, QMessageBox, QGroupBox,
                            QFormLayout, QComboBox, QSpinBox, QDoubleSpinBox, 
                            QScrollArea, QCheckBox, QListWidget, QListWidgetItem,
                            QLineEdit)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QIcon, QFont

import os
import h5py

from gui.styles import COLORS, StyleHelper

class FileDetailsTab(QWidget):
    """文件详情标签页"""
    def __init__(self, parent=None):
        super(FileDetailsTab, self).__init__(parent)
        self.layout = QVBoxLayout(self)
        
        self.info_label = QTextEdit()
        self.info_label.setReadOnly(True)
        # 使用QScrollArea让文本编辑框可滚动
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setWidget(self.info_label)
        scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        
        self.info_label.setStyleSheet("QTextEdit { border: none; background: transparent; padding: 0px; }")
        self.info_label.setPlaceholderText("Select a file to see its details")
        self.layout.setContentsMargins(4, 10, 4, 4)
        
        self.layout.addWidget(scroll_area)
        self.setLayout(self.layout)
    
    def update_info(self, info_dict):
        """更新文件信息"""
        from html import escape
        info_text = "<table width='100%' cellspacing='0' cellpadding='0'>\n"
        
        for key, value in info_dict.items():
            # Translate keys to English
            translated_key = escape(str(self.translate_key(key)))
            info_text += (
                f"<tr><td style='padding: 4px 0 1px 0; color: #6b7480; font-size: 11px;'>{translated_key}</td></tr>\n"
                f"<tr><td style='padding: 0 0 7px 0; color: #1f2933; font-size: 13px; "
                f"border-bottom: 1px solid #eceef2;'>{escape(str(value))}</td></tr>\n"
            )
            
        info_text += "</table>"
        
        self.info_label.setHtml(info_text)
    
    def translate_key(self, key):
        """Translate Chinese key names to English"""
        translations = {
            "文件类型": "File Type",
            "文件路径": "File Path",
            "文件大小": "File Size",
            "修改时间": "Modified Time",
            "行数": "Rows",
            "列数": "Columns",
            "列名": "Column Names",
            "数值列": "Numeric Columns",
            "时间列": "Time Column",
            "错误": "Error",
            "通道数": "Channels",
            "采样率": "Sampling Rate",
            "采样点数": "Sample Points",
            "协议": "Protocol",
            "创建时间": "Creation Time",
            "数据集数量": "Dataset Count"
        }
        return translations.get(key, key)


class NotesTab(QWidget):
    """笔记标签页"""
    def __init__(self, notes_manager, parent=None):
        super(NotesTab, self).__init__(parent)
        self.notes_manager = notes_manager
        self.current_file = None
        
        self.layout = QVBoxLayout(self)
        
        # 标题和信息区域
        self.info_area = QWidget()
        self.info_layout = QHBoxLayout(self.info_area)
        self.info_layout.setContentsMargins(2, 0, 2, 0)
        self.layout.setContentsMargins(0, 10, 0, 0)
        self.layout.setSpacing(8)
        
        self.info_label = QLabel("No file selected")
        self.info_label.setProperty("role", "hint")
        
        self.storage_info = QLabel("")
        self.storage_info.setProperty("role", "hint")
        
        self.info_layout.addWidget(self.info_label)
        self.info_layout.addStretch(1)
        self.info_layout.addWidget(self.storage_info)
        
        # 笔记编辑区域
        self.notes_edit = QTextEdit()
        
        # 创建滚动区域
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setWidget(self.notes_edit)
        scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        
        self.notes_edit.setPlaceholderText("Notes for the selected file…")
        
        # 按钮区域
        self.button_area = QWidget()
        self.button_layout = QHBoxLayout(self.button_area)
        self.button_layout.setContentsMargins(0, 0, 0, 0)
        
        # 使用漂亮的按钮
        self.save_button = QPushButton()
        self.save_button.setText("Save Notes")
        self.save_button.setProperty("variant", "primary")
        self.save_button.clicked.connect(self.save_note)
        
        self.delete_button = QPushButton()
        self.delete_button.setText("Clear Notes")
        self.delete_button.clicked.connect(self.clear_note)
        
        self.button_layout.addWidget(self.save_button)
        self.button_layout.addWidget(self.delete_button)
        
        # 组装布局
        self.layout.addWidget(self.info_area)
        self.layout.addWidget(scroll_area)
        self.layout.addWidget(self.button_area)
        self.setLayout(self.layout)
    
    def load_file_note(self, file_path):
        """加载文件笔记"""
        self.current_file = file_path
        file_name = os.path.basename(file_path)
        self.info_label.setText(f"Notes for: {file_name}")
        
        note_text = self.notes_manager.load_note(file_path)
        self.notes_edit.setText(note_text)
        
        # 检查存储位置，更新信息标签
        ext = os.path.splitext(file_path)[1].lower()
        if ext == '.h5':
            try:
                with h5py.File(file_path, 'r') as h5file:
                    if 'metadata' in h5file and 'note' in h5file['metadata'].attrs:
                        self.storage_info.setText("(Stored in file and backup)")
                        return
            except Exception:
                pass
        
        # 如果不在文件中存储或检查失败
        self.storage_info.setText("(Stored in backup)")
    
    def save_note(self):
        """保存笔记"""
        if self.current_file:
            note_text = self.notes_edit.toPlainText()
            result = self.notes_manager.save_note(self.current_file, note_text)
            
            if result:
                QMessageBox.information(self, "Success", "Notes saved successfully")
                
                # 更新存储位置信息
                ext = os.path.splitext(self.current_file)[1].lower()
                if ext == '.h5':
                    try:
                        with h5py.File(self.current_file, 'r') as h5file:
                            if 'metadata' in h5file and 'note' in h5file['metadata'].attrs:
                                self.storage_info.setText("(Stored in file and backup)")
                                return
                    except Exception:
                        pass
                
                self.storage_info.setText("(Stored in backup)")
            else:
                QMessageBox.warning(self, "Error", "Failed to save notes")
        else:
            QMessageBox.warning(self, "Error", "No file selected")
    
    def clear_note(self):
        """清除笔记"""
        if not self.current_file:
            return
            
        if self.notes_edit.toPlainText().strip():
            result = QMessageBox.question(
                self, "Clear Notes", 
                "Are you sure you want to clear all notes for this file?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            
            if result == QMessageBox.StandardButton.Yes:
                self.notes_edit.clear()
                self.notes_manager.delete_note(self.current_file)
                self.storage_info.setText("")
                QMessageBox.information(self, "Success", "Notes cleared")
        else:
            # 如果文本已经为空，但笔记文件可能存在
            self.notes_manager.delete_note(self.current_file)
            self.storage_info.setText("")



class VisualizationControlsTab(QWidget):
    # 添加显示通道变化的信号
    from PyQt6.QtCore import pyqtSignal
    channel_selection_changed = pyqtSignal(list)
    view_window_requested = pyqtSignal(object)
    """可视化控制标签页"""
    def __init__(self, parent=None):
        super(VisualizationControlsTab, self).__init__(parent)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 10, 0, 0)
        self.layout.setSpacing(8)
        
        # 存储当前可用通道
        self.available_channels = []
        # 存储选中的通道
        self.selected_channels = []
        
        # 采样率设置 - 使用更现代的标题
        sampling_rate_header = StyleHelper.header_label("Sampling Rate")
        self.sampling_rate_group = QGroupBox()
        self.sampling_rate_layout = QHBoxLayout()
        
        self.sampling_rate_label = QLabel("Rate (Hz)")
        self.sampling_rate_input = QDoubleSpinBox()
        self.sampling_rate_input.setRange(0.1, 1000000.0)
        self.sampling_rate_input.setValue(50000.0)  # Default to 50 kHz
        self.sampling_rate_input.setDecimals(1)
        self.sampling_rate_input.setSingleStep(100.0)
        
        self.sampling_rate_layout.addWidget(self.sampling_rate_label)
        self.sampling_rate_layout.addWidget(self.sampling_rate_input)
        self.sampling_rate_layout.addStretch()
        
        rate_layout = QVBoxLayout()
        rate_layout.addWidget(sampling_rate_header)
        rate_layout.addLayout(self.sampling_rate_layout)
        self.sampling_rate_group.setLayout(rate_layout)

        # 设置采样率输入框的最小宽度
        self.sampling_rate_input.setMinimumWidth(120)
        
        # 子图高度设置 - 使用更现代的标题
        subplot_header = StyleHelper.header_label("Subplot Configuration")
        self.subplot_group = QGroupBox()
        self.subplot_layout = QVBoxLayout()  # 改为垂直布局以容纳新控件
        
        # 添加配置按钮（与高度配置同行）
        height_layout = QHBoxLayout()
        self.subplot_label = QLabel("Subplot heights")
        self.subplot_button = QPushButton("Configure…")
        _height_tip = ("Drag the gap between two plots on the main view to resize them;\n"
                       "double-click the gap to make all plots equal height.")
        self.subplot_label.setToolTip(_height_tip)
        self.subplot_button.setToolTip(_height_tip)
        
        height_layout.addWidget(self.subplot_label)
        height_layout.addWidget(self.subplot_button)
        height_layout.addStretch()
        self.subplot_layout.addLayout(height_layout)
        
        # 添加通道选择功能
        self.channel_layout = QVBoxLayout()
        self.channel_select_label = QLabel("Channels to display")
        self.channel_layout.addWidget(self.channel_select_label)
        
        self.channel_list = QListWidget()
        self.channel_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        self.channel_list.setMinimumHeight(100)  # 设置列表最小高度
        self.channel_layout.addWidget(self.channel_list)
        
        # 添加全选/取消全选按钮
        self.channel_buttons_layout = QHBoxLayout()
        self.select_all_button = QPushButton("All")
        self.select_all_button.setToolTip("Select all channels")
        self.select_all_button.clicked.connect(self.select_all_channels)
        self.deselect_all_button = QPushButton("None")
        self.deselect_all_button.setToolTip("Deselect all channels")
        self.deselect_all_button.clicked.connect(self.deselect_all_channels)
        self.apply_channel_button = QPushButton("Apply")
        self.apply_channel_button.setProperty("variant", "primary")
        self.apply_channel_button.clicked.connect(self.apply_channel_selection)
        
        self.channel_buttons_layout.addWidget(self.select_all_button)
        self.channel_buttons_layout.addWidget(self.deselect_all_button)
        self.channel_buttons_layout.addWidget(self.apply_channel_button)
        self.channel_layout.addLayout(self.channel_buttons_layout)
        
        # 添加通道选择到子图配置布局
        self.subplot_layout.addLayout(self.channel_layout)
        
        subplot_wrapper = QVBoxLayout()
        subplot_wrapper.addWidget(subplot_header)
        subplot_wrapper.addLayout(self.subplot_layout)
        self.subplot_group.setLayout(subplot_wrapper)
        
        # X轴同步设置
        sync_header = StyleHelper.header_label("Axes")
        self.sync_group = QGroupBox()
        self.sync_layout = QHBoxLayout()

        # 添加同步复选框
        self.sync_check = QCheckBox("Sync X-Axis between channels")
        self.sync_check.setChecked(True)  # 默认同步
        self.sync_layout.addWidget(self.sync_check)
        
        # 自动 Y 轴范围
        self.auto_y_check = QCheckBox("Auto-fit Y axis to visible data")
        self.auto_y_check.setChecked(True)
        self.auto_y_check.setToolTip(
            "When the time range changes, each plot's Y range follows the data in view.\n"
            "Shift+scroll or right-drag box zoom sets Y by hand for that plot;\n"
            "double-click the plot to return to automatic.")

        # 默认仅加载前两个数据通道（保留 Time 轴）
        self.limit_channels_check = QCheckBox("Load only first 2 data channels")
        self.limit_channels_check.setChecked(True)
        self.limit_channels_check.setToolTip(
            "Read only Time and the first 2 data channels (e.g. Voltage & Current) when loading files.\n"
            "Uncheck to load all electrical channels. Recorded XE positions are always available in Channels to display.")

        # 添加标题和设置到布局
        sync_wrapper = QVBoxLayout()
        sync_wrapper.addWidget(sync_header)
        sync_wrapper.addLayout(self.sync_layout)
        sync_wrapper.addWidget(self.auto_y_check)
        sync_wrapper.addWidget(self.limit_channels_check)
        self.sync_group.setLayout(sync_wrapper)

        # 快速时间窗口 View Window 设置
        view_win_header = StyleHelper.header_label("View Window")
        self.view_win_group = QGroupBox()
        view_win_wrapper = QVBoxLayout()
        view_win_wrapper.addWidget(view_win_header)

        self.view_win_buttons_layout = QHBoxLayout()
        windows = [
            ("Full", "full"),
            ("1 s", 1.0),
            ("100 ms", 0.1),
            ("10 ms", 0.01),
            ("1 ms", 0.001)
        ]
        for label, val in windows:
            btn = QPushButton(label)
            btn.setStyleSheet("padding: 5px 2px;")
            btn.clicked.connect(lambda checked, v=val: self.view_window_requested.emit(v))
            self.view_win_buttons_layout.addWidget(btn)

        view_win_wrapper.addLayout(self.view_win_buttons_layout)
        self.view_win_group.setLayout(view_win_wrapper)

        # 添加到主布局
        self.layout.addWidget(self.sampling_rate_group)
        self.layout.addWidget(self.subplot_group)
        self.layout.addWidget(self.sync_group)  # 添加同步设置组
        self.layout.addWidget(self.view_win_group)  # 添加 View Window 设置组
        self.layout.addStretch()
        
        # 添加通道选择相关的方法
    def update_available_channels(self, channels):
        """更新可用通道列表"""
        # 如果之前应用过的通道选择在新列表中仍然有效，则保留；否则默认全选
        previous = [ch for ch in self.selected_channels if ch in channels]
        selected = previous if previous else list(channels)
        
        self.available_channels = channels
        blocked = self.channel_list.blockSignals(True)
        self.channel_list.clear()
        
        for channel in channels:
            item = QListWidgetItem(channel)
            self.channel_list.addItem(item)
            item.setSelected(channel in selected)  # 必须在加入列表之后设置才生效
        self.channel_list.blockSignals(blocked)
        
        # 更新选中的通道
        self.selected_channels = selected
    
    def select_all_channels(self):
        """选中所有通道"""
        self.channel_list.selectAll()
    
    def deselect_all_channels(self):
        """取消选中所有通道"""
        self.channel_list.clearSelection()
    
    def apply_channel_selection(self):
        """应用通道选择"""
        # 获取选中的通道
        selected_channels = []
        for i in range(self.channel_list.count()):
            item = self.channel_list.item(i)
            if item.isSelected():
                selected_channels.append(item.text())
        
        # 如果未选择任何通道，至少保留一个默认通道
        if not selected_channels and self.available_channels:
            selected_channels = [self.available_channels[0]]
            # 更新UI上的选择
            self.channel_list.item(0).setSelected(True)
        
        # 保存选中的通道
        self.selected_channels = selected_channels
        
        # 发出信号通知通道选择改变
        self.channel_selection_changed.emit(selected_channels)


class ProcessingTab(QWidget):
    """数据处理标签页"""
    def __init__(self, parent=None):
        super(ProcessingTab, self).__init__(parent)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 10, 0, 0)
        self.layout.setSpacing(8)
        
        # 存储可视化组件的引用
        self.visualizer = None
        
        # 处理操作选择 - 使用更现代的标题
        operation_header = StyleHelper.header_label("Processing Operations")
        self.operation_group = QGroupBox()
        self.operation_layout = QVBoxLayout()
        
        self.operation_combo = QComboBox()
        # ADD AC Notch Filter to the list
        self.operation_combo.addItems([
            "Select operation...", 
            "Trim", 
            "Low-pass Filter", 
            "High-pass Filter", 
            "AC Notch Filter",  # NEW: Add AC Notch Filter option
            "Combo Filter (60Hz + 10kHz)",  # NEW: 60Hz Harmonics Fit + Zero-phase 10kHz Low-pass
            "Baseline Correction",
            "Conductance"   # 电流 -> 电导 (G = I / V)
        ])
        self.operation_combo.currentIndexChanged.connect(self.on_operation_changed)
        
        self.operation_layout.addWidget(self.operation_combo)
        # 添加标题和操作选择器到布局
        operation_wrapper = QVBoxLayout()
        operation_wrapper.addWidget(operation_header)
        operation_wrapper.addLayout(self.operation_layout)
        self.operation_group.setLayout(operation_wrapper)
        
        # 通道选择区域 - 新增
        channel_header = StyleHelper.header_label("Channel Selection")
        self.channel_group = QGroupBox()
        self.channel_layout = QVBoxLayout()
        
        # 添加通道选择说明标签
        channel_description = QLabel("Process one channel, or all channels.")
        channel_description.setProperty("role", "hint")
        channel_description.setWordWrap(True)
        self.channel_layout.addWidget(channel_description)
        
        self.channel_combo = QComboBox()
        self.channel_combo.addItem("All Channels")
        
        self.channel_layout.addWidget(self.channel_combo)
        # 添加标题和通道选择器到布局
        channel_wrapper = QVBoxLayout()
        channel_wrapper.addWidget(channel_header)
        channel_wrapper.addLayout(self.channel_layout)
        self.channel_group.setLayout(channel_wrapper)
        
        # 参数设置区域 - 使用更现代的标题
        params_header = StyleHelper.header_label("Parameters")
        self.params_group = QGroupBox()
        self.params_layout = QFormLayout()
        # 侧栏较窄：标签在上、控件在下，控件占满整行
        self.params_layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.params_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.params_layout.setVerticalSpacing(4)
        # 添加标题和参数设置到布局
        params_wrapper = QVBoxLayout()
        params_wrapper.addWidget(params_header)
        params_wrapper.addLayout(self.params_layout)
        self.params_group.setLayout(params_wrapper)

        # 设置下拉框的最小宽度
        self.operation_combo.setMinimumWidth(160)
        self.channel_combo.setMinimumWidth(160)

        # ── 输出文件名设置区域 ────────────────────────────────────────────
        output_header = StyleHelper.header_label("Output File Name")
        self.output_group = QGroupBox()
        output_inner = QVBoxLayout()

        output_desc = QLabel("File name for the saved result (without extension).")
        output_desc.setProperty("role", "hint")
        output_desc.setWordWrap(True)
        output_inner.addWidget(output_desc)

        filename_row = QHBoxLayout()
        self.filename_input = QLineEdit()
        self.filename_input.setPlaceholderText("e.g. proc_0001")

        self.ext_label = QLabel(".h5")
        self.ext_label.setProperty("role", "hint")
        filename_row.addWidget(self.filename_input)
        filename_row.addWidget(self.ext_label)
        output_inner.addLayout(filename_row)

        output_wrapper = QVBoxLayout()
        output_wrapper.addWidget(output_header)
        output_wrapper.addLayout(output_inner)
        self.output_group.setLayout(output_wrapper)
        # ─────────────────────────────────────────────────────────────────

        # 操作按钮
        # 预览/对比按钮
        self.preview_button = QPushButton("Preview / Compare")

        self.preview_button.setToolTip("Compare raw and filtered signals with difference residual and Welch PSD")


        # 创建美观的按钮
        self.process_button = QPushButton("Process Data")
        self.process_button.setProperty("variant", "primary")
        
        self.save_button = QPushButton("Save Results")
        
        # 按钮组合布局
        action_buttons_layout = QHBoxLayout()
        action_buttons_layout.addWidget(self.preview_button)
        action_buttons_layout.addWidget(self.process_button)

        # 布局添加
        self.layout.addWidget(self.operation_group)
        self.layout.addWidget(self.channel_group)  # 添加通道选择区域
        self.layout.addWidget(self.params_group)
        self.layout.addWidget(self.output_group)   # 输出文件名
        self.layout.addLayout(action_buttons_layout)
        self.layout.addWidget(self.save_button)
        self.layout.addStretch()
        
        self.setLayout(self.layout)
        
        # 参数控件字典
        self.param_widgets = {}
        self.current_operation = None
        
        # Operation name mappings (English to Chinese for backend compatibility)
        self.operation_mappings = {
            "Trim": "裁切",
            "Low-pass Filter": "低通滤波",
            "High-pass Filter": "高通滤波", 
            "AC Notch Filter": "AC_Notch_Filter",  # NEW: Add AC Notch Filter mapping
            "Combo Filter (60Hz + 10kHz)": "Combo_Filter",  # NEW: Combo Filter mapping
            "Baseline Correction": "基线校正",
            "Conductance": "Conductance"
        }

    
    def on_operation_changed(self, index):
        """操作类型变更处理"""
        # 清空参数区域
        while self.params_layout.count():
            item = self.params_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        
        self.param_widgets = {}
        
        # Conductance 自带电流/电压通道选择，不使用通用的通道选择和滤波对比预览
        is_conductance = self.operation_combo.currentText() == "Conductance"
        self.channel_group.setVisible(not is_conductance)
        self.preview_button.setEnabled(not is_conductance)
        
        if index == 0:  # "Select operation..."
            self.current_operation = None
            return
        
        operation_display = self.operation_combo.currentText()
        # Map English UI name to Chinese backend name
        self.current_operation = self.operation_mappings.get(operation_display, operation_display)
        
        # 根据操作类型添加相应参数控件
        if self.current_operation == "裁切":  # Trim
            # 添加时间范围说明标签
            time_range_label = QLabel("Time range in x-axis values. Trims that change the data length "
                                      "(Positive Trim, Delete && Shift) always apply to all channels.")
            time_range_label.setProperty("role", "hint")
            time_range_label.setWordWrap(True)
            self.params_layout.addRow("", time_range_label)
            
            # 添加 "使用当前窗口" 按钮
            use_window_button = QPushButton("Use Current Window Range")
            use_window_button.setToolTip("Set start/end time to match the current visible window in the plot")
            use_window_button.clicked.connect(self.use_current_window_range)
            self.params_layout.addRow("", use_window_button)
            # 不将按钮添加到 param_widgets，因为它不是参数控件
            # self.param_widgets["use_window_button"] = use_window_button
            # 保存为单独的成员变量以便后续访问
            self.use_window_button = use_window_button
            
            # 剪切模式选择
            trim_mode_combo = QComboBox()
            trim_mode_combo.addItems(["Positive Trim (Keep interval)", "Negative Trim (Remove interval)"])
            trim_mode_combo.setCurrentIndex(0)  # 默认正剪切
            trim_mode_combo.setMinimumWidth(200)
            trim_mode_combo.currentIndexChanged.connect(self._on_trim_mode_changed)
            self.params_layout.addRow("Trim Mode:", trim_mode_combo)
            self.param_widgets["trim_mode"] = trim_mode_combo
            
            # 负剪切策略选择（初始隐藏）
            negative_strategy_combo = QComboBox()
            negative_strategy_combo.addItems(["Smart Fill (Default)", "Delete & Shift"])
            negative_strategy_combo.setCurrentIndex(0)  # 默认智能填补
            negative_strategy_combo.setMinimumWidth(200)
            negative_strategy_combo.setVisible(False)  # 初始隐藏
            
            # 创建标签用于控制显示/隐藏
            self.negative_strategy_label = QLabel("Negative Strategy:")
            self.negative_strategy_label.setVisible(False)  # 初始隐藏
            
            self.params_layout.addRow(self.negative_strategy_label, negative_strategy_combo)
            self.param_widgets["negative_strategy"] = negative_strategy_combo
            
            # 时间范围输入控件
            start_spin = QDoubleSpinBox()
            start_spin.setRange(0, 1000000)
            start_spin.setValue(0)
            start_spin.setSuffix(" s")  # Add seconds suffix
            start_spin.setDecimals(6)  # Allow microsecond precision (6 decimal places)
            start_spin.setMinimumWidth(200)  # Set minimum width
            
            end_spin = QDoubleSpinBox()
            end_spin.setRange(0, 1000000)
            end_spin.setValue(10)  # **修复**: 设置一个合理的默认结束时间10秒
            end_spin.setSuffix(" s")  # Add seconds suffix
            end_spin.setDecimals(6)  # Allow microsecond precision (6 decimal places)
            end_spin.setMinimumWidth(200)  # Set minimum width
            
            self.params_layout.addRow("Start Time:", start_spin)
            self.params_layout.addRow("End Time:", end_spin)
            
            # Duration display label
            self.trim_duration_label = QLabel()
            self.trim_duration_label.setStyleSheet(
                "color: #2ecc71; font-weight: bold; padding: 2px 0;"
            )
            self.trim_duration_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            self.params_layout.addRow("Duration:", self.trim_duration_label)
            
            self.param_widgets["start_time"] = start_spin
            self.param_widgets["end_time"] = end_spin
            
            # Connect signals to update duration display
            start_spin.valueChanged.connect(self._update_trim_duration)
            end_spin.valueChanged.connect(self._update_trim_duration)
            self._update_trim_duration()  # Initialize display
            
        elif self.current_operation in ["低通滤波", "高通滤波"]:  # Filters
            cutoff_spin = QDoubleSpinBox()
            cutoff_spin.setRange(0.1, 100000)  # Wide range in Hz
            cutoff_spin.setValue(1000)  # Default to 1000 Hz
            cutoff_spin.setSuffix(" Hz")
            cutoff_spin.setDecimals(1)
            cutoff_spin.setSingleStep(100)
            cutoff_spin.setMinimumWidth(200)  # Set minimum width
            
            self.params_layout.addRow("Cutoff Frequency:", cutoff_spin)
            self.param_widgets["cutoff_hz"] = cutoff_spin
        
        # NEW: Add AC Notch Filter parameter setup
        elif self.current_operation == "AC_Notch_Filter":  # AC Notch Filter
            # Add description label
            ac_desc_label = QLabel("Remove AC power line interference and harmonics")
            ac_desc_label.setProperty("role", "hint")
            ac_desc_label.setWordWrap(True)
            self.params_layout.addRow("", ac_desc_label)
            
            # Power frequency selector
            power_freq_combo = QComboBox()
            power_freq_combo.addItems(["60 Hz (US Standard)", "50 Hz (China Standard)"])
            power_freq_combo.setCurrentIndex(0)  # Default to 60Hz as requested
            power_freq_combo.setMinimumWidth(200)
            
            self.params_layout.addRow("Power Frequency:", power_freq_combo)
            self.param_widgets["power_frequency"] = power_freq_combo
            
            # Quality factor
            quality_spin = QSpinBox()
            quality_spin.setRange(10, 100)
            quality_spin.setValue(30)
            quality_spin.setToolTip("Higher values create narrower notches")
            quality_spin.setMinimumWidth(200)
            
            self.params_layout.addRow("Quality Factor:", quality_spin)
            self.param_widgets["quality_factor"] = quality_spin
            
            # Remove harmonics checkbox
            harmonics_check = QCheckBox()
            harmonics_check.setChecked(True)
            harmonics_check.setText("Also remove 2nd–5th harmonics")
            
            self.params_layout.addRow("Remove Harmonics:", harmonics_check)
            self.param_widgets["remove_harmonics"] = harmonics_check
            
            # Max harmonic
            max_harmonic_spin = QSpinBox()
            max_harmonic_spin.setRange(2, 10)
            max_harmonic_spin.setValue(5)
            max_harmonic_spin.setMinimumWidth(200)
            
            self.params_layout.addRow("Max Harmonic:", max_harmonic_spin)
            self.param_widgets["max_harmonic"] = max_harmonic_spin
            
        # NEW: Add Combo Filter (60Hz Harmonics + 10kHz Low-pass) parameter setup
        elif self.current_operation == "Conductance":
            self._build_conductance_params()
        
        elif self.current_operation == "Combo_Filter":
            combo_desc_label = QLabel("Harmonic Sin/Cos Fit (60 Hz + 10 Harmonics) & Zero-Phase Low-pass Filter")
            combo_desc_label.setProperty("role", "hint")
            combo_desc_label.setWordWrap(True)
            self.params_layout.addRow("", combo_desc_label)
            
            # --- Harmonic Hum Removal Section ---
            apply_hum_check = QCheckBox("Enable (sin/cos fit, no ringing)")
            apply_hum_check.setChecked(True)
            self.params_layout.addRow("Harmonic Hum Fit:", apply_hum_check)
            self.param_widgets["apply_hum_removal"] = apply_hum_check
            
            power_freq_combo = QComboBox()
            power_freq_combo.addItems(["60 Hz (US Standard)", "50 Hz (Standard)"])
            power_freq_combo.setCurrentIndex(0)
            power_freq_combo.setMinimumWidth(200)
            self.params_layout.addRow("Power Frequency:", power_freq_combo)
            self.param_widgets["power_frequency"] = power_freq_combo
            
            harmonics_spin = QSpinBox()
            harmonics_spin.setRange(1, 20)
            harmonics_spin.setValue(10)
            harmonics_spin.setToolTip("Fit fundamental and up to N harmonics")
            harmonics_spin.setMinimumWidth(200)
            self.params_layout.addRow("Harmonics Count:", harmonics_spin)
            self.param_widgets["harmonics_count"] = harmonics_spin
            
            seg_duration_spin = QDoubleSpinBox()
            seg_duration_spin.setRange(0.1, 10.0)
            seg_duration_spin.setValue(1.0)
            seg_duration_spin.setSingleStep(0.5)
            seg_duration_spin.setSuffix(" s")
            seg_duration_spin.setToolTip("Segment length for least-squares harmonic regression")
            seg_duration_spin.setMinimumWidth(200)
            self.params_layout.addRow("Segment Duration:", seg_duration_spin)
            self.param_widgets["segment_duration"] = seg_duration_spin
            
            # --- Zero-Phase Low-pass Section ---
            apply_lp_check = QCheckBox("Enable (zero-phase, sosfiltfilt)")
            apply_lp_check.setChecked(True)
            self.params_layout.addRow("Low-pass Filter:", apply_lp_check)
            self.param_widgets["apply_lowpass"] = apply_lp_check
            
            cutoff_spin = QDoubleSpinBox()
            cutoff_spin.setRange(10, 200000)
            cutoff_spin.setValue(10000.0)  # Default 10 kHz (10000 Hz)
            cutoff_spin.setSuffix(" Hz")
            cutoff_spin.setDecimals(1)
            cutoff_spin.setSingleStep(1000)
            cutoff_spin.setMinimumWidth(200)
            self.params_layout.addRow("Cutoff Frequency:", cutoff_spin)
            self.param_widgets["cutoff_hz"] = cutoff_spin
            
            order_spin = QSpinBox()
            order_spin.setRange(1, 8)
            order_spin.setValue(4)
            order_spin.setMinimumWidth(200)
            self.params_layout.addRow("Filter Order:", order_spin)
            self.param_widgets["filter_order"] = order_spin
            
        elif self.current_operation == "基线校正":  # Baseline Correction
            # 添加基线校正说明标签
            baseline_desc_label = QLabel("Select initial stable period for baseline fitting (relative time from start)")
            baseline_desc_label.setProperty("role", "hint")
            baseline_desc_label.setWordWrap(True)
            self.params_layout.addRow("", baseline_desc_label)
            
            # 基线校正方法选择
            correction_method_combo = QComboBox()
            correction_method_combo.addItems(["Select first N seconds (like reference code)", "Select time range (advanced)"])
            correction_method_combo.setCurrentIndex(0)  # 默认选择参考代码方式
            correction_method_combo.setMinimumWidth(200)
            correction_method_combo.currentIndexChanged.connect(self._on_baseline_method_changed)
            
            self.params_layout.addRow("Baseline Method:", correction_method_combo)
            self.param_widgets["baseline_method"] = correction_method_combo
            
            # 方法1：选择前N秒（参考代码方式）
            first_n_seconds_spin = QDoubleSpinBox()
            first_n_seconds_spin.setRange(0.1, 100.0)
            first_n_seconds_spin.setValue(4.0)  # 默认前4秒，与用户参考代码一致
            first_n_seconds_spin.setSuffix(" s (from start)")
            first_n_seconds_spin.setDecimals(3)
            first_n_seconds_spin.setMinimumWidth(200)
            
            self.params_layout.addRow("Use First:", first_n_seconds_spin)
            self.param_widgets["first_n_seconds"] = first_n_seconds_spin
            
            # 方法2：时间范围（高级方式）- 初始隐藏
            fit_start_spin = QDoubleSpinBox()
            fit_start_spin.setRange(0, 1000000)
            fit_start_spin.setValue(0.0)
            fit_start_spin.setSuffix(" s (relative)")
            fit_start_spin.setDecimals(3)
            fit_start_spin.setMinimumWidth(200)
            fit_start_spin.setVisible(False)  # 初始隐藏
            
            fit_end_spin = QDoubleSpinBox()
            fit_end_spin.setRange(0, 1000000)
            fit_end_spin.setValue(4.0)
            fit_end_spin.setSuffix(" s (relative)")
            fit_end_spin.setDecimals(3)
            fit_end_spin.setMinimumWidth(200)
            fit_end_spin.setVisible(False)  # 初始隐藏
            
            # 创建标签用于控制显示/隐藏
            self.fit_start_label = QLabel("Fit Start Time:")
            self.fit_end_label = QLabel("Fit End Time:")
            self.fit_start_label.setVisible(False)
            self.fit_end_label.setVisible(False)
            
            self.params_layout.addRow(self.fit_start_label, fit_start_spin)
            self.params_layout.addRow(self.fit_end_label, fit_end_spin)
            
            # 多项式拟合方法选择
            poly_method_combo = QComboBox()
            poly_method_combo.addItems(["Linear Fit", "Polynomial Fit (degree 2)", "Polynomial Fit (degree 3)"])
            poly_method_combo.setCurrentIndex(0)  # 默认线性拟合
            poly_method_combo.setMinimumWidth(200)
            
            # 是否保持数据均值
            preserve_mean_check = QCheckBox()
            preserve_mean_check.setChecked(True)  # 默认保持均值，参考用户脚本
            preserve_mean_check.setText("Preserve original data mean after correction")
            
            self.params_layout.addRow("Fitting Method:", poly_method_combo)
            self.params_layout.addRow("Preserve Mean:", preserve_mean_check)
            
            self.param_widgets["fit_start_time"] = fit_start_spin
            self.param_widgets["fit_end_time"] = fit_end_spin
            self.param_widgets["correction_method"] = poly_method_combo
            self.param_widgets["preserve_mean"] = preserve_mean_check
    
    def _on_baseline_method_changed(self, index):
        """基线校正方法变更处理"""
        if index == 0:  # 前N秒方式
            # 显示前N秒控件，隐藏时间范围控件
            self.param_widgets["first_n_seconds"].setVisible(True)
            self.param_widgets["fit_start_time"].setVisible(False)
            self.param_widgets["fit_end_time"].setVisible(False)
            self.fit_start_label.setVisible(False)
            self.fit_end_label.setVisible(False)
        else:  # 时间范围方式
            # 隐藏前N秒控件，显示时间范围控件
            self.param_widgets["first_n_seconds"].setVisible(False)
            self.param_widgets["fit_start_time"].setVisible(True)
            self.param_widgets["fit_end_time"].setVisible(True)
            self.fit_start_label.setVisible(True)
            self.fit_end_label.setVisible(True)
    
    def _update_trim_duration(self):
        """Update the duration display based on current start/end time values."""
        if not hasattr(self, 'trim_duration_label'):
            return
        start = self.param_widgets.get("start_time")
        end = self.param_widgets.get("end_time")
        if start is None or end is None:
            return
        duration = end.value() - start.value()
        if duration < 0:
            self.trim_duration_label.setText("⚠ Invalid range")
            self.trim_duration_label.setStyleSheet(
                "color: #e74c3c; font-weight: bold; padding: 2px 0;"
            )
        else:
            # Format nicely: show ms when < 1s, otherwise seconds
            if duration < 1.0:
                display = f"{duration * 1000:.3f} ms"
            elif duration < 60.0:
                display = f"{duration:.6f} s"
            else:
                minutes = int(duration) // 60
                seconds = duration - minutes * 60
                display = f"{minutes} min {seconds:.3f} s"
            self.trim_duration_label.setText(display)
            self.trim_duration_label.setStyleSheet(
                "color: #2ecc71; font-weight: bold; padding: 2px 0;"
            )

    def _on_trim_mode_changed(self, index):
        """剪切模式变更处理"""
        if index == 0:  # 正剪切模式
            # 隐藏负剪切策略选择
            if hasattr(self, 'negative_strategy_label'):
                self.negative_strategy_label.setVisible(False)
                self.param_widgets["negative_strategy"].setVisible(False)
        else:  # 负剪切模式
            # 显示负剪切策略选择
            if hasattr(self, 'negative_strategy_label'):
                self.negative_strategy_label.setVisible(True)
                self.param_widgets["negative_strategy"].setVisible(True)
    
    # ------------------------------------------------------------------
    # Conductance (G = I / V)
    # ------------------------------------------------------------------
    @staticmethod
    def _guess_unit(channel_name, units, default):
        """从通道名里的 "(nA)" 之类的标注猜测单位"""
        name = str(channel_name).replace("µ", "μ")
        for unit in sorted(units, key=len, reverse=True):
            if f"({unit})" in name or f"[{unit}]" in name:
                return unit
        return default
    
    def _data_channel_names(self):
        """当前数据里的通道名（不含 All Channels 和时间轴通道）"""
        names = [self.channel_combo.itemText(i) for i in range(self.channel_combo.count())]
        return [n for n in names
                if n != "All Channels" and n.split("/")[-1].strip().lower() != "time"]
    
    def set_channel_data(self, data):
        """主窗口载入/处理数据后调用：记录当前数据，用于在通道下拉框里显示数值提示"""
        self._channel_data = data if isinstance(data, dict) else None
    
    def _channel_hint(self, name):
        """通道数值提示，例如 "mean 1.002, SD 0.05"，帮助分辨没有命名的通道"""
        data = getattr(self, "_channel_data", None)
        values = data.get(name) if data else None
        if not isinstance(values, np.ndarray) or values.ndim != 1 or len(values) == 0:
            return ""
        step = max(1, len(values) // 200_000)   # 只取样本估计，避免大数据卡顿
        sample = np.asarray(values[::step], dtype=float)
        sample = sample[np.isfinite(sample)]
        if sample.size == 0:
            return ""
        return f"mean {np.mean(sample):.4g}, SD {np.std(sample):.3g}"
    
    def refresh_channel_dependent_params(self):
        """
        数据的通道变了（打开了另一个文件、或处理后多了通道）时调用。
        只有 Conductance 的参数依赖通道列表，需要重建；保留用户当前的选择。
        """
        if self.current_operation != "Conductance" or "current_channel" not in self.param_widgets:
            return
        self._remember_conductance_settings()
        self.on_operation_changed(self.operation_combo.currentIndex())
    
    def _build_conductance_params(self):
        desc = QLabel("G = I / V. Adds a conductance channel; existing channels are not changed. "
                      "Use Save Results to store it.")
        desc.setProperty("role", "hint")
        desc.setWordWrap(True)
        self.params_layout.addRow("", desc)
        
        channels = self._data_channel_names()
        saved = getattr(self, "_conductance_settings", {})
        calibrated = isinstance(getattr(self, "_channel_data", None), LdaRecording)
        self._conductance_lda = calibrated
        
        def keyword_match(keywords):
            for kw in keywords:
                for ch in channels:
                    if kw in ch.lower() and "conductance" not in ch.lower():
                        return ch
            return None
        
        def by_position(index):
            if isinstance(index, int) and 0 <= index < len(channels):
                return channels[index]
            return None
        
        def choose(saved_name, keywords, saved_index, fallback_index, avoid=None):
            """
            默认通道的选择顺序：
            1. 上次用的通道名（同一种命名的文件）
            2. 通道名里的关键字（新格式数据，如 "Current (nA)"）
            3. 上次所选通道的位置（旧格式数据没有可识别的名字，但通道顺序通常不变）
            4. 固定位置
            """
            for candidate in (saved_name if saved_name in channels else None,
                              keyword_match(keywords),
                              by_position(saved_index),
                              by_position(fallback_index)):
                if candidate and candidate != avoid:
                    return candidate
            others = [ch for ch in channels if ch != avoid]
            return others[0] if others else (channels[0] if channels else "")
        
        def fill_channels(combo, units):
            for ch in channels:
                if calibrated and channel_unit(ch) not in units:
                    continue
                hint = self._channel_hint(ch)
                combo.addItem(f"{ch}   ·   {hint}" if hint else ch, ch)
                if hint:
                    combo.setItemData(combo.count() - 1, f"{ch}\n{hint}", Qt.ItemDataRole.ToolTipRole)
        
        def select(combo, name):
            index = combo.findData(name)
            if index >= 0:
                combo.setCurrentIndex(index)
        
        # --- 电流 ---
        current_units = {"pA": 1e-12, "nA": 1e-9, "μA": 1e-6, "mA": 1e-3, "A": 1.0}
        current_combo = QComboBox()
        fill_channels(current_combo, current_units)
        default_current = choose(saved.get("current_channel"),
                                 ["current", "(na)", "(pa)", "(μa)", "(µa)"],
                                 saved.get("current_index"), 0)
        select(current_combo, default_current)
        self.params_layout.addRow("Current Channel:", current_combo)
        self.param_widgets["current_channel"] = current_combo
        
        current_unit = QComboBox()
        for unit, scale in current_units.items():
            current_unit.addItem(unit, scale)
        # 通道名里写了单位（新格式）就用它，否则沿用上次的单位
        current_unit.setCurrentText(self._guess_unit(default_current, current_units, "") or
                                    saved.get("current_unit") or "nA")
        if calibrated:
            def set_current_unit():
                current_unit.setCurrentText(channel_unit(current_combo.currentData()))
            set_current_unit()
            current_combo.currentIndexChanged.connect(set_current_unit)
            current_unit.setEnabled(False)
        self.params_layout.addRow("Current Unit:", current_unit)
        self.param_widgets["current_scale"] = current_unit
        
        # --- 电压 ---
        source_combo = QComboBox()
        source_combo.addItem("Constant value", "constant")
        source_combo.addItem("Mean of a channel", "channel_mean")
        source_combo.addItem("Channel, point by point", "channel")
        self.params_layout.addRow("Voltage From:", source_combo)
        self.param_widgets["voltage_source"] = source_combo
        
        voltage_value = QDoubleSpinBox()
        voltage_value.setRange(-1e6, 1e6)
        voltage_value.setDecimals(4)
        voltage_value.setValue(saved.get("voltage_value", 100.0))
        voltage_value_label = QLabel("Voltage Value:")
        self.params_layout.addRow(voltage_value_label, voltage_value)
        self.param_widgets["voltage_value"] = voltage_value
        
        voltage_units = {"mV": 1e-3, "V": 1.0}
        voltage_combo = QComboBox()
        fill_channels(voltage_combo, voltage_units)
        default_voltage = choose(saved.get("voltage_channel"), ["voltage", "(mv)", "(v)"],
                                 saved.get("voltage_index"), 1, avoid=default_current)
        select(voltage_combo, default_voltage)
        voltage_channel_label = QLabel("Voltage Channel:")
        self.params_layout.addRow(voltage_channel_label, voltage_combo)
        self.param_widgets["voltage_channel"] = voltage_combo
        
        voltage_unit = QComboBox()
        for unit, scale in voltage_units.items():
            voltage_unit.addItem(unit, scale)
        self.params_layout.addRow("Voltage Unit:", voltage_unit)
        self.param_widgets["voltage_scale"] = voltage_unit
        
        # 电压倍数因子：实际电压 = 记录值 ÷ 因子（与 Curve Fit 共用同一个设置）
        from utils.config_manager import get_voltage_gain
        voltage_gain = QDoubleSpinBox()
        voltage_gain.setRange(0.0001, 100000.0)
        voltage_gain.setDecimals(4)
        voltage_gain.setValue(1.0 if calibrated else get_voltage_gain())
        voltage_gain.setEnabled(not calibrated)
        voltage_gain.setToolTip("Actual voltage = recorded value ÷ this factor.\n"
                                "Example: Axopatch 200B 10 Vm output → 10.\n"
                                "Shared with the Curve Fit window.")
        voltage_gain_label = QLabel("Voltage Gain (V = recorded ÷ gain):")
        self.params_layout.addRow(voltage_gain_label, voltage_gain)
        self.param_widgets["voltage_gain"] = voltage_gain
        
        # --- 输出 ---
        output_units = {"pS": 1e12, "nS": 1e9, "μS": 1e6, "mS": 1e3, "S": 1.0}
        output_unit = QComboBox()
        for unit, scale in output_units.items():
            output_unit.addItem(unit, scale)
        output_unit.setCurrentText(saved.get("output_unit", "nS"))
        self.params_layout.addRow("Conductance Unit:", output_unit)
        self.param_widgets["output_scale"] = output_unit
        
        keep_check = QCheckBox("Keep the current channel")
        keep_check.setChecked(saved.get("keep_current", True))
        self.params_layout.addRow("", keep_check)
        self.param_widgets["keep_current"] = keep_check
        
        # 电压单位按"恒定值 / 通道"分别记忆：恒定值常用 mV，通道的单位取决于采集设置，
        # 两者混用会让结果差 1000 倍。
        unit_choice = {
            "constant": saved.get("voltage_unit_constant", "mV"),
            "channel": saved.get("voltage_unit_channel"),   # None = 按通道名猜测
        }
        self._conductance_unit_choice = unit_choice
        
        def source_kind():
            return "constant" if source_combo.currentData() == "constant" else "channel"
        
        def on_unit_chosen(_):
            unit_choice[source_kind()] = voltage_unit.currentText()
        
        voltage_unit.activated.connect(on_unit_chosen)
        
        def update_voltage_rows():
            constant = source_kind() == "constant"
            voltage_value_label.setVisible(constant)
            voltage_value.setVisible(constant)
            voltage_channel_label.setVisible(not constant)
            voltage_combo.setVisible(not constant)
            # 倍数因子只修正电压通道的记录值；恒定值直接填实际电压
            voltage_gain_label.setVisible(not constant)
            voltage_gain.setVisible(not constant)
            voltage_unit.setEnabled(constant or not calibrated)
            if constant:
                voltage_unit.setCurrentText(unit_choice["constant"])
            elif calibrated:
                voltage_unit.setCurrentText(channel_unit(voltage_combo.currentData()))
            else:
                voltage_unit.setCurrentText(
                    unit_choice["channel"] or
                    self._guess_unit(voltage_combo.currentData() or "", voltage_units, "V"))
        
        source_index = source_combo.findData(saved.get("voltage_source", "constant"))
        source_combo.setCurrentIndex(max(source_index, 0))
        source_combo.currentIndexChanged.connect(lambda _: update_voltage_rows())
        voltage_combo.currentIndexChanged.connect(lambda _: update_voltage_rows())
        update_voltage_rows()
        
        if len(channels) < 2:
            source_combo.model().item(1).setEnabled(False)
            source_combo.model().item(2).setEnabled(False)
    
    def _remember_conductance_settings(self):
        """记住当前 Conductance 设置（用于下次选择该操作、或数据换了之后重建）"""
        w = self.param_widgets
        channels = self._data_channel_names()
        current = w["current_channel"].currentData()
        voltage = w["voltage_channel"].currentData()
        previous = getattr(self, "_conductance_settings", {})
        self._conductance_settings = {
            "current_channel": current,
            "current_index": channels.index(current) if current in channels else None,
            "current_unit": previous.get("current_unit") if self._conductance_lda else w["current_scale"].currentText(),
            "voltage_source": w["voltage_source"].currentData(),
            "voltage_value": w["voltage_value"].value(),
            "voltage_channel": voltage,
            "voltage_index": channels.index(voltage) if voltage in channels else None,
            "voltage_unit_constant": self._conductance_unit_choice["constant"],
            "voltage_unit_channel": self._conductance_unit_choice["channel"],
            "output_unit": w["output_scale"].currentText(),
            "keep_current": w["keep_current"].isChecked(),
        }
    
    def _conductance_parameters(self, params):
        """补充 Conductance 需要的单位名称，并记住本次设置供下次使用"""
        w = self.param_widgets
        params["output_unit"] = w["output_scale"].currentText()
        if params.get("voltage_source") != "constant" and not self._conductance_lda:
            from utils.config_manager import set_voltage_gain
            set_voltage_gain(w["voltage_gain"].value())
        self._remember_conductance_settings()
        return params
    
    def get_parameters(self):
        """获取当前参数设置"""
        if not self.current_operation:
            return None
        
        params = {}
        
        # 添加所有通用参数
        for key, widget in self.param_widgets.items():
            # QComboBox需要特殊处理来获取数据值
            if isinstance(widget, QComboBox):
                if key == "power_frequency":  # Special handling for AC notch filter
                    freq_text = widget.currentText()
                    if "60 Hz" in freq_text:
                        params[key] = 60
                    elif "50 Hz" in freq_text:
                        params[key] = 50
                    else:
                        params[key] = 60  # Default fallback
                elif key == "correction_method":  # Special handling for baseline correction method
                    method_text = widget.currentText()
                    if "Linear Fit" in method_text:
                        params[key] = "linear"
                    elif "Polynomial Fit (degree 2)" in method_text:
                        params[key] = "poly2"
                    elif "Polynomial Fit (degree 3)" in method_text:
                        params[key] = "poly3"
                    else:
                        params[key] = "linear"  # Default fallback
                elif key == "baseline_method":  # Special handling for baseline method selection
                    method_index = widget.currentIndex()
                    params[key] = "first_n_seconds" if method_index == 0 else "time_range"
                elif key == "trim_mode":  # Special handling for trim mode selection
                    mode_index = widget.currentIndex()
                    params[key] = "positive" if mode_index == 0 else "negative"
                elif key == "negative_strategy":  # Special handling for negative strategy selection
                    strategy_index = widget.currentIndex()
                    params[key] = "smart_fill" if strategy_index == 0 else "delete_shift"
                else:
                    data_index = widget.currentIndex()
                    params[key] = widget.itemData(data_index)
            elif isinstance(widget, QCheckBox):
                params[key] = widget.isChecked()
            else:
                params[key] = widget.value()
        
        # **调试**: 打印参数信息
        print(f"**DEBUG UI**: Operation: {self.current_operation}")
        print(f"**DEBUG UI**: Parameters from UI: {params}")
        print(f"**DEBUG UI**: param_widgets keys: {list(self.param_widgets.keys())}")
        
        # **增加详细调试**: 检查每个参数控件的值
        for key, widget in self.param_widgets.items():
            if hasattr(widget, 'value'):
                widget_value = widget.value()
                print(f"**DEBUG UI**: Widget {key} value: {widget_value} (type: {type(widget).__name__})")
        
        if self.current_operation == "Conductance":
            return self._conductance_parameters(params)
        
        # 添加通道选择参数
        selected_channel = self.channel_combo.currentText()
        if selected_channel != "All Channels":
            params["channel"] = selected_channel
        
        return params
    
    def set_visualizer(self, visualizer):
        """设置可视化组件的引用"""
        self.visualizer = visualizer

    def get_output_filename(self):
        """获取用户在 UI 中输入的输出文件名（不含扩展名）"""
        name = self.filename_input.text().strip()
        return name if name else None

    def set_default_filename(self, name: str):
        """当输入框为空时自动填入建议的文件名（不覆盖用户已填的内容）"""
        if not self.filename_input.text().strip():
            self.filename_input.setText(name)


    def use_current_window_range(self):
        """使用当前可视化窗口的时间范围设置 trim 参数"""
        if self.visualizer is None:
            QMessageBox.warning(self, "Error", "Visualizer not available")
            return
        
        # 检查当前操作是否是 Trim
        if self.current_operation != "裁切":
            QMessageBox.warning(
                self, 
                "Error", 
                "This function is only available for Trim operation.\nPlease select 'Trim' first."
            )
            return
        
        # 获取当前可见的 X 轴范围
        x_min, x_max = self.visualizer.get_visible_xlim()
        
        if x_min is None or x_max is None:
            QMessageBox.warning(self, "Error", "No visible plot range available.\nPlease load and display data first.")
            return
        
        # 验证时间范围的有效性
        if x_min >= x_max:
            QMessageBox.warning(self, "Error", f"Invalid time range: start ({x_min:.3f}s) >= end ({x_max:.3f}s)")
            return
        
        # 设置开始/结束时间输入框
        if "start_time" in self.param_widgets and "end_time" in self.param_widgets:
            self.param_widgets["start_time"].setValue(x_min)
            self.param_widgets["end_time"].setValue(x_max)
            
            # 显示成功消息
            QMessageBox.information(
                self, 
                "Success", 
                f"Time range set to current window:\nStart: {x_min:.3f}s\nEnd: {x_max:.3f}s"
            )
        else:
            QMessageBox.warning(self, "Error", "Trim parameters not available")


