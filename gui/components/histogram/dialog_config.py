#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Dialog Configuration - 对话框配置文件
存储UI常量、样式和配置项
"""


class DialogConfig:
    """对话框配置类"""
    
    # 窗口配置
    WINDOW_TITLE = "Histogram Analysis"
    WINDOW_ICON = ""  # 移除emoji，使用空字符串或实际图标路径
    INITIAL_SIZE = (1200, 850)
    MINIMUM_SIZE = (900, 600)
    
    # 布局配置
    MAIN_MARGINS = (5, 5, 5, 5)
    MAIN_SPACING = 5
    
    # 面板宽度
    SIDE_PANEL_WIDTH = 270
    
    # 分割器比例 (左:中:右)
    SPLITTER_SIZES = [270, 880, 270]
    
    # 面板样式
    PANEL_MARGINS = (6, 6, 6, 6)
    PANEL_SPACING = 8
    GROUP_SPACING = 6
    
    # 组框内边距
    GROUP_MARGINS = (6, 6, 6, 6)
    GROUP_SPACING_SMALL = 4
    GROUP_SPACING_MEDIUM = 6
    
    # 中央区域样式
    CENTRAL_MARGINS = (3, 3, 3, 3)
    CENTRAL_SPACING = 3
    
    # 标签页内边距
    TAB_MARGINS = (2, 2, 2, 2)
    TAB_SPACING = 2
    
    # 绘图配置
    PLOT_DPI = 100
    PLOT_WIDTH = 10
    PLOT_HEIGHT = 8
    
    # 状态栏配置
    STATUS_BAR_HEIGHT = 24
    STATUS_BAR_BACKGROUND = "#ffffff"  # 改为Main window一致的颜色
    STATUS_BAR_TEXT_COLOR = "#6b7480"  # 改为白色字体
    
    # 状态消息
    STATUS_MESSAGES = {
        'ready': 'Ready',
        'loading': 'Loading file...',
        'main_view': 'Main View - Signal analysis and region selection',
        'histogram_view': 'Histogram Analysis - Click and drag to select regions for Gaussian fitting',
        'fit_cleared': 'Cleared all Gaussian fits',
        'cursors_cleared': 'Cleared all cursors',
        'export_success': 'Export completed successfully',
        'images_copied': 'Images copied to clipboard successfully'
    }
    
    # 颜色配置
    COLORS = {
        'danger': '#f44336',
        'danger_hover': '#da190b',
        'danger_pressed': '#c62828',
        'primary': '#2196F3',
        'primary_hover': '#1976D2',
        'primary_pressed': '#0D47A1',
        'normal_bg': '#f5f5f5',
        'normal_hover': '#e8e8e8',
        'normal_pressed': '#d4d4d4',
        'border': '#cccccc',
        'border_hover': '#999999',
        'disabled_bg': '#cccccc',
        'disabled_text': '#666666'
    }


class UITexts:
    """UI文本常量"""
    
    # 组标题
    FILE_CONTROL = "Data"
    DISPLAY_SETTINGS = "Display Settings"
    EXPORT_TOOLS = "Export"
    FIT_RESULTS = "Gaussian Fit Results"
    CURSOR_MANAGEMENT = "Cursor Management"
    
    # 按钮文本
    CLEAR_ALL_FITS = "Clear All Fits"
    LOAD_FILE = "Load File"
    EXPORT_DATA = "Export Data"
    COPY_IMAGES = "Copy Images"
    ADD_CURSOR = "Add Cursor"
    CLEAR_CURSORS = "Clear All"
    
    # 标签页标题
    MAIN_VIEW_TAB = "Main View"
    HISTOGRAM_TAB = "Histogram Analysis"
    
    # 工具提示
    CLEAR_FITS_TOOLTIP = "Clear all Gaussian fits from the histogram"
    LOG_X_TOOLTIP = "Apply logarithmic scale to X-axis"
    LOG_Y_TOOLTIP = "Apply logarithmic scale to Y-axis"
    KDE_TOOLTIP = "Show Kernel Density Estimation curve"
    INVERT_DATA_TOOLTIP = "Invert data values (multiply by -1)"


class StyleSheets:
    """样式表常量。外观统一由 gui.styles.dialog_style() 控制，这里只保留按钮的三种类型。"""
    
    @staticmethod
    def get_button_style(button_type='normal'):
        """获取按钮样式"""
        from gui.styles import button_css
        return button_css(button_type)
    
    @staticmethod
    def get_groupbox_style():
        return ""
    
    @staticmethod
    def get_tabwidget_style():
        return ""
    
    @staticmethod
    def get_toolbar_style():
        return ""
