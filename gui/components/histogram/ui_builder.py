#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
UI Builder - UI构建器
专门负责直方图对话框的UI布局构建
"""

from PyQt6.QtWidgets import (QVBoxLayout, QHBoxLayout, QGroupBox, QWidget, 
                            QSplitter, QPushButton, QTabWidget, QStatusBar, QLabel)
from PyQt6.QtCore import Qt
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar

from .histogram_plot import HistogramPlot
from .controls import HistogramControlPanel, FileChannelControl
from .export_tools import ExportToolsPanel
from .fit_info_panel import FitInfoPanel
from .cursor_info_panel import CursorInfoPanel
from .dialog_config import DialogConfig, UITexts
from gui.styles import StyleSheets, GESTURE_HINT_STYLE


# Histogram 样式统一来自 gui.styles.StyleSheets


class HistogramUIBuilder:
    """直方图UI构建器"""
    
    def __init__(self, dialog):
        self.dialog = dialog
        self.config = DialogConfig()
    
    def build_main_layout(self):
        """构建主布局"""
        # 创建主分割器
        main_splitter = QSplitter(Qt.Orientation.Horizontal)
        
        # 构建三个面板
        left_panel = self._build_left_panel()
        central_area = self._build_central_area()
        right_panel = self._build_right_panel()
        
        # 添加到分割器
        main_splitter.addWidget(left_panel)
        main_splitter.addWidget(central_area)
        main_splitter.addWidget(right_panel)
        
        # 优化分割器比例
        main_splitter.setSizes(DialogConfig.SPLITTER_SIZES)
        main_splitter.setStretchFactor(0, 0)  # 左侧固定
        main_splitter.setStretchFactor(1, 1)  # 中央可伸缩
        main_splitter.setStretchFactor(2, 0)  # 右侧固定
        
        # 添加到主布局
        self.dialog.main_layout.addWidget(main_splitter)
        
        # 添加状态栏
        status_bar = QStatusBar()
        status_bar.showMessage("Ready")
        # 限制状态栏高度，避免窗口最大化时过宽
        status_bar.setMaximumHeight(DialogConfig.STATUS_BAR_HEIGHT)
        status_bar.setStyleSheet(f"""
            QStatusBar {{
                border-top: 1px solid #d0d0d0;
                background-color: {DialogConfig.STATUS_BAR_BACKGROUND};
                font-size: 11px;
                padding: 2px 8px;
                color: {DialogConfig.STATUS_BAR_TEXT_COLOR};
            }}
        """)
        self.dialog.main_layout.addWidget(status_bar)
        
        # 保存引用
        self.dialog.status_bar = status_bar
        
        return main_splitter
    
    def _build_left_panel(self):
        """构建左侧控制面板"""
        panel = QWidget()
        panel.setFixedWidth(DialogConfig.SIDE_PANEL_WIDTH)
        
        layout = QVBoxLayout()
        layout.setContentsMargins(*DialogConfig.PANEL_MARGINS)
        layout.setSpacing(DialogConfig.PANEL_SPACING)
        
        # File Control组 - 最常用，放在最上面
        file_group = self._create_file_control_group()
        layout.addWidget(file_group)
        
        # Histogram Settings组
        settings_group = self._create_histogram_settings_group()
        layout.addWidget(settings_group)
        
        # State Label组
        state_label_group = self._create_state_label_group()
        layout.addWidget(state_label_group)
        
        # Export Tools组 - 使用较少，放在最下面
        export_group = self._create_export_tools_group()
        layout.addWidget(export_group)
        
        # 添加弹性空间
        layout.addStretch()
        
        panel.setLayout(layout)
        return panel
    
    def _create_fit_results_section(self):
        """创建拟合结果区域 - 上半部分"""
        section = QWidget()
        
        layout = QVBoxLayout()
        layout.setContentsMargins(*DialogConfig.PANEL_MARGINS)
        layout.setSpacing(DialogConfig.PANEL_SPACING)
        
        # 标题组框
        group = QGroupBox(UITexts.FIT_RESULTS)
        group.setStyleSheet(StyleSheets.get_groupbox_style())
        
        group_layout = QVBoxLayout()
        group_layout.setContentsMargins(*DialogConfig.GROUP_MARGINS)
        group_layout.setSpacing(DialogConfig.GROUP_SPACING_MEDIUM)
        
        # 创建拟合信息面板（让它占据更多空间）
        fit_info_panel = FitInfoPanel(self.dialog)
        group_layout.addWidget(fit_info_panel, 1)  # 给予伸缩权重
        
        # Clear All按钮（固定尺寸）
        clear_btn = QPushButton(UITexts.CLEAR_ALL_FITS)
        clear_btn.setStyleSheet(StyleSheets.get_button_style('danger'))
        clear_btn.setToolTip("Clear all Gaussian fits from the histogram")
        group_layout.addWidget(clear_btn, 0)  # 不给予伸缩权重，保持固定尺寸
        
        group.setLayout(group_layout)
        layout.addWidget(group)
        
        section.setLayout(layout)
        
        # 保存引用
        self.dialog.fit_info_panel = fit_info_panel
        self.dialog.clear_all_btn = clear_btn
        
        return section
    
    def _create_cursor_section(self):
        """创建cursor管理区域 - 下半部分"""
        section = QWidget()
        
        layout = QVBoxLayout()
        layout.setContentsMargins(*DialogConfig.PANEL_MARGINS)
        layout.setSpacing(DialogConfig.PANEL_SPACING)
        
        # 标题组框
        group = QGroupBox(UITexts.CURSOR_MANAGEMENT)
        group.setStyleSheet(StyleSheets.get_groupbox_style())
        
        group_layout = QVBoxLayout()
        group_layout.setContentsMargins(*DialogConfig.GROUP_MARGINS)
        group_layout.setSpacing(DialogConfig.GROUP_SPACING_MEDIUM)
        
        # 创建cursor信息面板（让它占据更多空间）
        cursor_info_panel = CursorInfoPanel(self.dialog)
        group_layout.addWidget(cursor_info_panel, 1)  # 给予伸缩权重
        
        group.setLayout(group_layout)
        layout.addWidget(group)
        
        section.setLayout(layout)
        
        # 保存引用
        self.dialog.cursor_info_panel = cursor_info_panel
        
        return section
    
    def _create_file_control_group(self):
        """创建文件控制组"""
        group = QGroupBox(UITexts.FILE_CONTROL)
        group.setStyleSheet(StyleSheets.get_groupbox_style())
        
        layout = QVBoxLayout()
        layout.setContentsMargins(*DialogConfig.GROUP_MARGINS)
        layout.setSpacing(DialogConfig.GROUP_SPACING_SMALL)
        
        # 创建文件控制面板
        file_control = FileChannelControl(self.dialog)
        layout.addWidget(file_control)
        
        group.setLayout(layout)
        
        # 保存引用
        self.dialog.file_channel_control = file_control
        
        return group
    
    def _create_histogram_settings_group(self):
        """创建直方图设置组"""
        group = QGroupBox(UITexts.DISPLAY_SETTINGS)
        group.setStyleSheet(StyleSheets.get_groupbox_style())
        
        layout = QVBoxLayout()
        layout.setContentsMargins(*DialogConfig.GROUP_MARGINS)
        layout.setSpacing(DialogConfig.GROUP_SPACING_SMALL)
        
        # 创建直方图控制面板
        histogram_control = HistogramControlPanel(self.dialog)
        layout.addWidget(histogram_control)
        
        group.setLayout(layout)
        
        # 保存引用
        self.dialog.histogram_control = histogram_control
        
        return group
    
    def _create_export_tools_group(self):
        """创建导出工具组"""
        group = QGroupBox(UITexts.EXPORT_TOOLS)
        group.setStyleSheet(StyleSheets.get_groupbox_style())
        
        layout = QVBoxLayout()
        layout.setContentsMargins(*DialogConfig.GROUP_MARGINS)
        layout.setSpacing(DialogConfig.GROUP_SPACING_SMALL)
        
        # 创建导出工具面板
        export_tools = ExportToolsPanel(self.dialog)
        layout.addWidget(export_tools)
        
        group.setLayout(layout)
        
        # 保存引用
        self.dialog.export_tools = export_tools
        
        return group
    
    def _create_state_label_group(self):
        """创建 State Label 工具组"""
        group = QGroupBox("State Label")
        group.setStyleSheet(StyleSheets.get_groupbox_style())
        
        layout = QVBoxLayout()
        layout.setContentsMargins(*DialogConfig.GROUP_MARGINS)
        layout.setSpacing(DialogConfig.GROUP_SPACING_SMALL)
        
        state_label_btn = QPushButton("State Label View")
        state_label_btn.setStyleSheet(StyleSheets.get_button_style('primary'))
        state_label_btn.setToolTip("Open State Label window displaying Main view subplots with matching proportions")
        state_label_btn.clicked.connect(self._on_state_label_clicked)
            
        layout.addWidget(state_label_btn)
        group.setLayout(layout)
        
        self.dialog.state_label_btn = state_label_btn
        return group

    def _on_state_label_clicked(self):
        """State Label 按钮点击回调"""
        if hasattr(self.dialog, 'open_state_label_dialog'):
            self.dialog.open_state_label_dialog()
    
    def _build_central_area(self):
        """构建中央图表显示区域"""
        central_area = QWidget()
        
        layout = QVBoxLayout()
        layout.setContentsMargins(*DialogConfig.CENTRAL_MARGINS)
        layout.setSpacing(DialogConfig.CENTRAL_SPACING)
        
        # 创建标签页控件
        tab_widget = QTabWidget()
        tab_widget.setStyleSheet(StyleSheets.get_tabwidget_style())
        
        # 主视图标签页
        main_tab = self._create_main_view_tab()
        tab_widget.addTab(main_tab, UITexts.MAIN_VIEW_TAB)
        
        # 直方图标签页
        histogram_tab = self._create_histogram_tab()
        tab_widget.addTab(histogram_tab, UITexts.HISTOGRAM_TAB)
        
        layout.addWidget(tab_widget)
        central_area.setLayout(layout)
        
        # 保存引用
        self.dialog.tab_widget = tab_widget
        self.dialog.central_area = central_area
        
        return central_area
    
    def _create_main_view_tab(self):
        """创建主视图标签页"""
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(*DialogConfig.TAB_MARGINS)
        layout.setSpacing(DialogConfig.TAB_SPACING)
        
        # 创建绘图画布
        plot_canvas = HistogramPlot(self.dialog, 
                                   width=DialogConfig.PLOT_WIDTH, 
                                   height=DialogConfig.PLOT_HEIGHT, 
                                   dpi=DialogConfig.PLOT_DPI)
        plot_canvas.set_shared_fit_data(self.dialog.shared_fit_data)
        
        # 创建工具栏
        toolbar = NavigationToolbar(plot_canvas, self.dialog)
        toolbar.setStyleSheet(StyleSheets.get_toolbar_style())
        
        layout.addWidget(toolbar)
        layout.addWidget(plot_canvas)
        for name, text in (
            ("full_data_gesture_hint", "Full Data - Shift+drag: select | Right-drag: zoom | Double-click: reset"),
            ("highlighted_gesture_hint", "Highlighted Region - Shift+drag: select | Right-drag: zoom | Double-click: reset | Drag line: move cursor"),
        ):
            hint = QLabel(text)
            hint.setObjectName(name)
            hint.setStyleSheet(GESTURE_HINT_STYLE)
            hint.setWordWrap(True)
            layout.addWidget(hint)
        
        # 保存引用
        self.dialog.plot_canvas = plot_canvas
        self.dialog.plot_toolbar = toolbar
        
        return tab
    
    def _create_histogram_tab(self):
        """创建直方图标签页"""
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(*DialogConfig.TAB_MARGINS)
        layout.setSpacing(DialogConfig.TAB_SPACING)
        
        # 创建绘图画布
        subplot3_canvas = HistogramPlot(self.dialog, 
                                       width=DialogConfig.PLOT_WIDTH, 
                                       height=DialogConfig.PLOT_HEIGHT, 
                                       dpi=DialogConfig.PLOT_DPI)
        subplot3_canvas.set_shared_fit_data(self.dialog.shared_fit_data)
        
        # 创建工具栏
        toolbar = NavigationToolbar(subplot3_canvas, self.dialog)
        toolbar.setStyleSheet(StyleSheets.get_toolbar_style())
        
        layout.addWidget(toolbar)
        layout.addWidget(subplot3_canvas)
        
        # 保存引用
        self.dialog.subplot3_canvas = subplot3_canvas
        self.dialog.subplot3_toolbar = toolbar
        
        return tab
    
    def _build_right_panel(self):
        """构建右侧面板 - 优化版，上下分割布局"""
        panel = QWidget()
        # 右侧比左侧略宽：拟合表格有 μ / σ / Δ / Δ std 四列数值
        panel.setFixedWidth(DialogConfig.SIDE_PANEL_WIDTH + 30)
        
        # 使用垂直分割器将右侧面板分为上下两部分
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setHandleWidth(8)  # 设置分割柄宽度
        
        # 设置分割器样式，使其更美观
        splitter.setStyleSheet("")
        
        # 上半部分：Gaussian Fit Results
        fit_results_section = self._create_fit_results_section()
        splitter.addWidget(fit_results_section)
        
        # 下半部分：Cursor Management
        cursor_section = self._create_cursor_section()
        splitter.addWidget(cursor_section)
        
        # 初始比例：拟合结果（含基线和表格）约 2/3，cursor 约 1/3；不允许把某一部分压到最小尺寸以下
        splitter.setChildrenCollapsible(False)
        splitter.setSizes([640, 300])
        
        # 设置伸缩因子，使两部分都可以随窗口拉伸
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 1)
        
        # 主布局：窗口高度不够时右侧整体滚动，而不是把控件压扁
        from PyQt6.QtWidgets import QScrollArea, QFrame
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(splitter)
        # 视口底色用调色板的窗口色（main.py 设置了固定浅色调色板）。
        # 注意：不要给视口设无选择器的样式表，那会作用到里面所有控件，把白色卡片也染成灰色。
        scroll.viewport().setAutoFillBackground(True)
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        main_layout.addWidget(scroll)
        
        panel.setLayout(main_layout)
        return panel
    
    def _create_fit_results_group(self):
        """创建拟合结果组"""
        group = QGroupBox(UITexts.FIT_RESULTS)
        group.setStyleSheet(StyleSheets.get_groupbox_style())
        
        layout = QVBoxLayout()
        layout.setContentsMargins(*DialogConfig.GROUP_MARGINS)
        layout.setSpacing(DialogConfig.GROUP_SPACING_MEDIUM)
        
        # 创建拟合信息面板
        fit_info_panel = FitInfoPanel(self.dialog)
        layout.addWidget(fit_info_panel)
        
        # Clear All按钮
        clear_btn = QPushButton(UITexts.CLEAR_ALL_FITS)
        clear_btn.setStyleSheet(StyleSheets.get_button_style('danger'))
        clear_btn.setToolTip("Clear all Gaussian fits from the histogram")
        layout.addWidget(clear_btn)
        
        group.setLayout(layout)
        
        # 保存引用
        self.dialog.fit_info_panel = fit_info_panel
        self.dialog.clear_all_btn = clear_btn
        
        return group
    
    def _create_cursor_control_group(self):
        """创建Cursor控制组"""
        group = QGroupBox(UITexts.CURSOR_MANAGEMENT)
        group.setStyleSheet(StyleSheets.get_groupbox_style())
        
        layout = QVBoxLayout()
        layout.setContentsMargins(*DialogConfig.GROUP_MARGINS)
        layout.setSpacing(DialogConfig.GROUP_SPACING_MEDIUM)
        
        # 创建cursor信息面板
        cursor_info_panel = CursorInfoPanel(self.dialog)
        layout.addWidget(cursor_info_panel)
        
        group.setLayout(layout)
        
        # 保存引用
        self.dialog.cursor_info_panel = cursor_info_panel
        
        return group
