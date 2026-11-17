#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
应用程序样式定义 - 支持多主题
"""

# 主色调定义
COLORS = {
    # v3.5: 旧代码仍通过这些名字取色，这里统一映射到新的界面配色 (见下方 UI)
    "primary": "#1f2933",         # 标题 / 主要文字
    "primary_light": "#3b4754",
    "secondary": "#2f6fde",       # 主操作色
    "accent": "#2f6fde",
    "background": "#f5f6f8",      # 窗口背景
    "card": "#ffffff",            # 面板 / 图表背景
    "text": "#1f2933",
    "text_light": "#6b7480",
    "success": "#1c7d57",
    "warning": "#a8861c",
    "error": "#b3372f",
    "border": "#e1e4e9"
}

# 定义深色主题
DARK_COLORS = {
    "primary": "#1e3b52",         # 主要颜色（深调蓝色）
    "primary_light": "#2c5282",    # 主要颜色亮版
    "secondary": "#4a6fa5",       # 次要颜色（蓝色）
    "accent": "#38b2ac",          # 强调色（青绿色）
    "background": "#1a202c",      # 背景色（近黑色）
    "card": "#2d3748",            # 卡片背景色（深灰）
    "text": "#e2e8f0",            # 文本颜色（浅色）
    "text_light": "#a0aec0",      # 浅色文本（浅灰）
    "success": "#48bb78",         # 成功颜色（绿色）
    "warning": "#ecc94b",         # 警告颜色（黄色）
    "error": "#f56565",           # 错误颜色（红色）
    "border": "#4a5568"           # 边框颜色（深灰）
}

# 深色主题的图表样式
DARK_PLOT_STYLE = {
    "figure.facecolor": DARK_COLORS["card"],
    "axes.facecolor": DARK_COLORS["card"],
    "axes.edgecolor": DARK_COLORS["border"],
    "axes.labelcolor": DARK_COLORS["text"],
    "axes.grid": True,
    "grid.color": "#4a5568",
    "grid.linestyle": "--",
    "grid.alpha": 0.7,
    "xtick.color": DARK_COLORS["text"],
    "ytick.color": DARK_COLORS["text"],
    "text.color": DARK_COLORS["text"],
    "lines.linewidth": 2,
    "lines.markersize": 6,
    "font.family": "sans-serif",
    "font.sans-serif": ["SF Pro Display", "Helvetica Neue", "Arial", "DejaVu Sans"],
}

# 全局样式表
GLOBAL_STYLE = f"""
QWidget {{
    font-family: Helvetica Neue, Arial;
    color: {COLORS["text"]};
}}

QMainWindow, QDialog {{
    background-color: {COLORS["background"]};
}}

/* 标题栏样式 */
#titleBar {{
    background-color: {COLORS["primary"]};
    color: white;
    border-radius: 0px;
}}

/* 按钮样式 */
QPushButton {{
    background-color: {COLORS["secondary"]};
    color: white;
    border: none;
    padding: 8px 16px;
    border-radius: 4px;
    font-weight: bold;
}}

QPushButton:hover {{
    background-color: #2980b9;
}}

QPushButton:pressed {{
    background-color: #1c6ea4;
}}

QPushButton:disabled {{
    background-color: #bdc3c7;
    color: #7f8c8d;
}}

/* 次要按钮 */
QPushButton.secondary {{
    background-color: #ecf0f1;
    color: {COLORS["text"]};
    border: 1px solid #bdc3c7;
}}

QPushButton.secondary:hover {{
    background-color: #e0e6e8;
}}

/* 面板样式 */
QGroupBox {{
    border: 1px solid {COLORS["border"]};
    border-radius: 6px;
    margin-top: 12px;
    font-weight: bold;
    background-color: {COLORS["card"]};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: {COLORS["secondary"]};
}}

/* 输入框样式 */
QLineEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    border: 1px solid {COLORS["border"]};
    border-radius: 4px;
    padding: 6px;
    background-color: white;
    selection-background-color: {COLORS["secondary"]};
}}

QLineEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {COLORS["secondary"]};
}}

/* 列表和树样式 */
QListWidget, QTreeView {{
    border: 1px solid {COLORS["border"]};
    border-radius: 4px;
    background-color: white;
    alternate-background-color: #f9f9f9;
}}

QListWidget::item, QTreeView::item {{
    padding: 4px;
    border-bottom: 1px solid #f0f0f0;
}}

QListWidget::item:selected, QTreeView::item:selected {{
    background-color: {COLORS["secondary"]};
    color: white;
}}

/* 标签页样式 */
QTabWidget::pane {{
    border: 1px solid {COLORS["border"]};
    border-radius: 4px;
    background-color: {COLORS["card"]};
}}

QTabBar::tab {{
    background-color: #e6e6e6;
    padding: 8px 16px;
    margin-right: 2px;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
}}

QTabBar::tab:selected {{
    background-color: {COLORS["card"]};
    border-bottom: 3px solid {COLORS["accent"]};
    color: {COLORS["accent"]};
    font-weight: bold;
}}

QTabBar::tab:!selected {{
    color: {COLORS["text_light"]};
}}

QTabBar::tab:hover {{
    background-color: #f0f0f0;
}}

/* 状态栏样式 */
QStatusBar {{
    background-color: {COLORS["primary"]};
    color: white;
}}

/* 滚动条样式 */
QScrollBar:vertical {{
    border: none;
    background-color: #f0f0f0;
    width: 8px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background-color: #c0c0c0;
    min-height: 30px;
    border-radius: 4px;
}}

QScrollBar::handle:vertical:hover {{
    background-color: #a0a0a0;
}}

QScrollBar:horizontal {{
    border: none;
    background-color: #f0f0f0;
    height: 8px;
    margin: 0px;
}}

QScrollBar::handle:horizontal {{
    background-color: #c0c0c0;
    min-width: 30px;
    border-radius: 4px;
}}

QScrollBar::handle:horizontal:hover {{
    background-color: #a0a0a0;
}}

/* 去除滚动条上下按钮 */
QScrollBar::add-line, QScrollBar::sub-line {{
    background: none;
    border: none;
}}

QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
}}

/* 图表样式 */
QLabel#visualization_title {{
    color: {COLORS["primary"]};
    font-size: 16px;
    font-weight: bold;
    margin: 10px 0;
}}

/* 自定义标签头样式 */
QLabel.header {{
    color: {COLORS["primary"]};
    font-size: 14px;
    font-weight: bold;
    padding: 5px;
    background-color: #f8f9fa;
    border-radius: 4px;
}}

/* 卡片样式 */
QWidget.card {{
    background-color: {COLORS["card"]};
    border-radius: 6px;
    border: 1px solid {COLORS["border"]};
}}

/* 分割器样式 */
QSplitter::handle {{
    background-color: {COLORS["border"]};
}}

QSplitter::handle:horizontal {{
    width: 1px;
}}

QSplitter::handle:vertical {{
    height: 1px;
}}

/* 工具提示样式 */
QToolTip {{
    background-color: {COLORS["primary"]};
    color: white;
    border: none;
    padding: 5px;
    opacity: 200;
}}
"""

# 定义图表样式（所有窗口里的 matplotlib 图共用）
PLOT_STYLE = {
    "figure.facecolor": COLORS["card"],
    "axes.facecolor": COLORS["card"],
    "savefig.facecolor": COLORS["card"],
    "axes.edgecolor": "#cfd4dc",
    "axes.labelcolor": COLORS["text_light"],
    "axes.titlecolor": COLORS["text"],
    "axes.titlesize": 11,
    "axes.labelsize": 10,
    "axes.grid": True,
    "axes.axisbelow": True,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "grid.color": "#e9ebef",
    "grid.linestyle": "-",
    "grid.linewidth": 0.6,
    "grid.alpha": 1.0,
    "xtick.color": COLORS["text_light"],
    "ytick.color": COLORS["text_light"],
    "xtick.labelsize": 9,
    "ytick.labelsize": 9,
    "text.color": COLORS["text"],
    "legend.frameon": False,
    "legend.fontsize": 9,
    "lines.linewidth": 1.0,
    "lines.markersize": 6,
    "path.simplify": True,
    "path.simplify_threshold": 1.0,
    "agg.path.chunksize": 20000,
    "font.family": "sans-serif",
    "font.sans-serif": ["SF Pro Display", "Helvetica Neue", "Arial", "DejaVu Sans"],
}

# 定义图表颜色循环（与主界面曲线颜色一致，见下方 MAIN_PLOT_PALETTE）
PLOT_COLORS = ["#2181a8", "#d0794a", "#5a68b5", "#a8861c", "#1c7d57", "#c56d9a", "#a9423f"]

# 工具类：用于创建统一的组件样式
class StyleHelper:
    @staticmethod
    def card_widget():
        """返回一个带有卡片样式的QWidget"""
        from PyQt6.QtWidgets import QWidget
        widget = QWidget()
        widget.setObjectName("card")
        widget.setProperty("class", "card")
        widget.setStyleSheet("""
            QWidget#card {
                background-color: """ + COLORS["card"] + """;
                border-radius: 6px;
                border: 1px solid """ + COLORS["border"] + """;
            }
        """)
        return widget
    
    @staticmethod
    def header_label(text):
        """返回一个带有标题样式的QLabel"""
        from PyQt6.QtWidgets import QLabel
        from PyQt6.QtGui import QFont
        label = QLabel(text)
        label.setProperty("class", "header")
        font = QFont()
        font.setPointSize(12)
        font.setBold(True)
        label.setFont(font)
        return label
    
    @staticmethod
    def apply_plot_style():
        """应用图表样式到matplotlib"""
        import matplotlib.pyplot as plt
        for key, value in PLOT_STYLE.items():
            plt.rcParams[key] = value
        plt.rcParams['axes.prop_cycle'] = plt.cycler(color=PLOT_COLORS)


# ============================================================================
# 主界面样式 (v3.3)
# 只作用于主窗口的中央区域 (FileExplorerApp.central_widget) 和状态栏。
# 各分析对话框 (Histogram / PSD / Spikes / Fitter) 仍使用上面的 GLOBAL_STYLE。
# ============================================================================
UI = {
    "bg": "#f5f6f8",            # 窗口背景
    "surface": "#ffffff",       # 面板 / 卡片
    "border": "#e1e4e9",        # 分隔线、卡片边框
    "border_strong": "#cfd4dc", # 输入框、按钮边框
    "text": "#1f2933",          # 正文
    "muted": "#6b7480",         # 次要文字
    "accent": "#2f6fde",        # 主操作 / 选中状态
    "accent_hover": "#255fc4",
    "accent_soft": "#e7effd",   # 选中项背景
    "accent_text": "#1d4fa8",   # 选中项文字
    "hover": "#eceef2",         # 悬停背景
}

# 主界面曲线线宽（只在 DataVisualizer 中使用，不改全局 PLOT_STYLE）
MAIN_PLOT_LINEWIDTH = 0.8
# 主界面曲线颜色：低饱和的蓝青色，白底上对比度约 4.3:1，长时间观看不刺眼。
# MAIN_PLOT_PALETTE 是与之配套的一组颜色（已用色觉障碍可分辨性检查过相邻配色），
# 目前所有通道都用第一个颜色；如需每个通道不同颜色，可按通道序号取用。
MAIN_PLOT_PALETTE = ["#2181a8", "#d0794a", "#5a68b5", "#a8861c", "#1c7d57", "#c56d9a", "#a9423f"]
MAIN_PLOT_COLOR = MAIN_PLOT_PALETTE[0]
MAIN_PLOT_GRID_COLOR = "#e9ebef"

MAIN_WINDOW_STYLE = f"""
QWidget#npaRoot {{
    background-color: {UI["bg"]};
}}

QWidget {{
    color: {UI["text"]};
    font-size: 13px;
}}

QLabel {{
    background: transparent;
}}

QLabel[role="section"], QLabel[class="header"] {{
    color: {UI["muted"]};
    font-size: 11px;
    font-weight: 600;
    background: transparent;
    padding: 0px;
    border-radius: 0px;
}}

QLabel[role="hint"] {{
    color: {UI["muted"]};
    font-size: 11px;
}}

/* ---------------- 按钮 ---------------- */
QPushButton {{
    background-color: {UI["surface"]};
    color: {UI["text"]};
    border: 1px solid {UI["border_strong"]};
    border-radius: 6px;
    padding: 5px 12px;
    font-weight: normal;
    min-height: 18px;
}}

QPushButton:hover {{
    background-color: {UI["hover"]};
}}

QPushButton:pressed {{
    background-color: #dfe3e9;
}}

QPushButton:disabled {{
    background-color: {UI["bg"]};
    color: #a3aab4;
    border-color: {UI["border"]};
}}

QPushButton[variant="primary"] {{
    background-color: {UI["accent"]};
    color: white;
    border: 1px solid {UI["accent"]};
    font-weight: 600;
}}

QPushButton[variant="primary"]:hover {{
    background-color: {UI["accent_hover"]};
    border-color: {UI["accent_hover"]};
}}

QPushButton[variant="tool"] {{
    background-color: transparent;
    border: 1px solid transparent;
    padding: 5px 10px;
}}

QPushButton[variant="tool"]:hover {{
    background-color: {UI["hover"]};
}}

QPushButton[variant="tool"]:pressed {{
    background-color: #dfe3e9;
}}

QPushButton[variant="icon"] {{
    background-color: transparent;
    border: 1px solid transparent;
    padding: 2px;
    min-width: 22px;
    max-width: 22px;
    min-height: 22px;
    max-height: 22px;
    color: {UI["muted"]};
}}

QPushButton[variant="icon"]:hover {{
    background-color: {UI["hover"]};
    color: {UI["text"]};
}}

/* ---------------- 顶部工具栏 ---------------- */
QWidget#appToolbar {{
    background-color: {UI["surface"]};
    border-bottom: 1px solid {UI["border"]};
}}

QFrame#toolbarSeparator {{
    background-color: {UI["border"]};
    border: none;
    max-width: 1px;
    min-width: 1px;
}}

/* ---------------- 绘图区域 ---------------- */
QFrame#plotCard {{
    background-color: {UI["surface"]};
    border: 1px solid {UI["border"]};
    border-radius: 8px;
}}

QToolBar {{
    background-color: {UI["bg"]};
    border: none;
    spacing: 2px;
    padding: 0px;
}}

QToolBar QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 3px;
}}

QToolBar QToolButton:hover {{
    background-color: {UI["hover"]};
}}

QToolBar QToolButton:checked {{
    background-color: {UI["accent_soft"]};
    border-color: #c5d6f7;
}}

QToolBar QLabel {{
    color: {UI["muted"]};
    font-size: 12px;
}}

/* ---------------- 输入控件 ---------------- */
QLineEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    border: 1px solid {UI["border_strong"]};
    border-radius: 6px;
    padding: 4px 8px;
    background-color: {UI["surface"]};
    selection-background-color: {UI["accent"]};
    selection-color: white;
}}

QLineEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {UI["accent"]};
}}

QSpinBox, QDoubleSpinBox {{
    padding: 4px 22px 4px 6px;
}}

QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 18px;
    border: none;
    border-left: 1px solid {UI["border"]};
    border-top-right-radius: 5px;
    background: transparent;
}}

QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 18px;
    border: none;
    border-left: 1px solid {UI["border"]};
    border-bottom-right-radius: 5px;
    background: transparent;
}}

QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url("__ARROW_UP__");
    width: 8px;
    height: 8px;
}}

QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url("__ARROW_DOWN__");
    width: 8px;
    height: 8px;
}}

QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: {UI["hover"]};
}}

QLineEdit:disabled, QTextEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
    background-color: {UI["bg"]};
    color: #a3aab4;
}}

QLineEdit:read-only {{
    background-color: {UI["bg"]};
    color: {UI["muted"]};
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 22px;
    border: none;
}}

QComboBox::down-arrow {{
    image: url("__ARROW_DOWN__");
    width: 8px;
    height: 8px;
}}

QComboBox QAbstractItemView {{
    border: 1px solid {UI["border_strong"]};
    background-color: {UI["surface"]};
    selection-background-color: {UI["accent_soft"]};
    selection-color: {UI["accent_text"]};
    outline: none;
}}

/* ---------------- 列表 ---------------- */
QListWidget {{
    border: 1px solid {UI["border"]};
    border-radius: 8px;
    background-color: {UI["surface"]};
    padding: 3px;
    outline: none;
}}

QListWidget::item {{
    padding: 4px 6px;
    border: none;
    border-radius: 5px;
}}

QListWidget::item:hover {{
    background-color: {UI["hover"]};
}}

QListWidget::item:selected {{
    background-color: {UI["accent_soft"]};
    color: {UI["accent_text"]};
}}

/* ---------------- 标签页 ---------------- */
QTabWidget::pane {{
    border: none;
    border-top: 1px solid {UI["border"]};
    background-color: transparent;
}}

QTabBar {{
    background: transparent;
}}

QTabBar::tab {{
    background-color: transparent;
    color: {UI["muted"]};
    padding: 7px 4px;
    margin: 0px;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 0px;
    font-weight: normal;
    min-width: 56px;
}}

QTabBar::tab:hover {{
    background-color: transparent;
    color: {UI["text"]};
}}

QTabBar::tab:selected {{
    background-color: transparent;
    color: {UI["accent"]};
    border-bottom: 2px solid {UI["accent"]};
    font-weight: 600;
}}

/* ---------------- 分组 ---------------- */
QGroupBox {{
    border: 1px solid {UI["border"]};
    border-radius: 8px;
    margin-top: 0px;
    background-color: {UI["surface"]};
    font-weight: normal;
}}

QCheckBox {{
    spacing: 6px;
}}

QScrollArea {{
    border: none;
    background: transparent;
}}

/* ---------------- 分割器 ---------------- */
QSplitter::handle {{
    background-color: transparent;
}}

QSplitter::handle:horizontal {{
    width: 7px;
}}

QSplitter::handle:vertical {{
    height: 7px;
}}

QToolTip {{
    background-color: {UI["text"]};
    color: white;
    border: none;
    padding: 4px 6px;
}}
"""

STATUS_BAR_STYLE = f"""
QStatusBar {{
    background-color: {UI["surface"]};
    color: {UI["muted"]};
    border-top: 1px solid {UI["border"]};
    font-size: 12px;
}}
QStatusBar::item {{
    border: none;
}}
QStatusBar QLabel {{
    color: {UI["muted"]};
    font-size: 12px;
    padding: 0 8px;
}}
"""


def _ensure_arrow_icons():
    """
    生成下拉框 / 数字框使用的小箭头图标（样式表自定义这些控件后必须提供箭头图片）。
    图标保存在 ~/.npa/ui_icons，返回 (up_path, down_path)；失败时返回空路径（只是不显示箭头）。
    """
    import os
    try:
        from PyQt6.QtGui import QImage, QPainter, QColor, QPolygonF
        from PyQt6.QtCore import QPointF, Qt

        icon_dir = os.path.join(os.path.expanduser("~"), ".npa", "ui_icons")
        os.makedirs(icon_dir, exist_ok=True)
        paths = {}
        for name in ("up", "down"):
            for scale, suffix in ((1, ""), (2, "@2x")):
                path = os.path.join(icon_dir, f"arrow_{name}{suffix}.png")
                if not suffix:
                    paths[name] = path
                if os.path.exists(path):
                    continue
                size = 8 * scale
                img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
                img.fill(Qt.GlobalColor.transparent)
                painter = QPainter(img)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(UI["muted"]))
                m, lo, hi = size / 2.0, size * 0.28, size * 0.72
                if name == "up":
                    pts = [QPointF(size * 0.1, hi), QPointF(m, lo), QPointF(size * 0.9, hi)]
                else:
                    pts = [QPointF(size * 0.1, lo), QPointF(m, hi), QPointF(size * 0.9, lo)]
                painter.drawPolygon(QPolygonF(pts))
                painter.end()
                img.save(path)
        return paths["up"].replace("\\", "/"), paths["down"].replace("\\", "/")
    except Exception as e:
        print(f"Could not create arrow icons: {e}")
        return "", ""


def main_window_style():
    """返回主界面样式表（填入箭头图标路径）。"""
    up, down = _ensure_arrow_icons()
    return MAIN_WINDOW_STYLE.replace("__ARROW_UP__", up).replace("__ARROW_DOWN__", down)


# ============================================================================
# 分析对话框样式 (v3.4)：与主界面同一套配色，用于 Histogram / Curve Fit 对话框
# ============================================================================
DIALOG_EXTRA_STYLE = f"""
QDialog {{
    background-color: {UI["bg"]};
}}

QGroupBox {{
    margin-top: 20px;
    padding: 6px 4px 4px 4px;
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 2px;
    top: 3px;
    padding: 0px;
    color: {UI["muted"]};
    font-size: 11px;
    font-weight: 600;
    background: transparent;
}}

QGroupBox[flat="true"] {{
    border: none;
    background: transparent;
    padding: 2px 0px 0px 0px;
}}

QTabWidget QToolBar {{
    background-color: {UI["surface"]};
}}

QPushButton[variant="danger"] {{
    background-color: {UI["surface"]};
    color: #b3372f;
    border: 1px solid #e3b4b0;
}}

QPushButton[variant="danger"]:hover {{
    background-color: #fbeceb;
}}

QToolButton {{
    background-color: {UI["surface"]};
    color: {UI["text"]};
    border: 1px solid {UI["border_strong"]};
    border-radius: 5px;
    padding: 2px 6px;
}}

QToolButton:hover {{
    background-color: {UI["hover"]};
}}

QTabWidget::pane {{
    border: 1px solid {UI["border"]};
    border-radius: 8px;
    background-color: {UI["surface"]};
    top: -1px;
}}

QTabBar::tab {{
    padding: 6px 12px;
}}

QSlider::groove:horizontal {{
    height: 4px;
    background: {UI["border"]};
    border-radius: 2px;
}}

QSlider::sub-page:horizontal {{
    background: {UI["accent"]};
    border-radius: 2px;
}}

QSlider::handle:horizontal {{
    background: {UI["surface"]};
    border: 1px solid {UI["border_strong"]};
    width: 12px;
    height: 12px;
    margin: -5px 0;
    border-radius: 6px;
}}

QSplitter::handle:horizontal {{
    width: 5px;
}}

QSplitter::handle:vertical {{
    height: 5px;
}}

QStatusBar {{
    background-color: {UI["surface"]};
    color: {UI["muted"]};
    border-top: 1px solid {UI["border"]};
    font-size: 12px;
}}

QScrollBar:vertical {{
    border: none;
    background: transparent;
    width: 8px;
}}

QScrollBar::handle:vertical {{
    background-color: #c9ced6;
    min-height: 30px;
    border-radius: 4px;
}}

QTextEdit, QPlainTextEdit {{
    border: 1px solid {UI["border"]};
    border-radius: 8px;
    background-color: {UI["surface"]};
}}
"""


def dialog_style():
    """分析对话框使用的样式表：主界面样式 + 对话框补充。"""
    return main_window_style() + DIALOG_EXTRA_STYLE


def button_css(kind="normal"):
    """给仍然通过 setStyleSheet 设置外观的按钮用的样式片段（与 UI 配色一致）。"""
    base = f"""
        QPushButton {{
            border-radius: 6px;
            padding: 5px 10px;
            font-weight: normal;
            font-size: 12px;
            background-color: {UI["surface"]};
            color: {UI["text"]};
            border: 1px solid {UI["border_strong"]};
        }}
        QPushButton:hover {{ background-color: {UI["hover"]}; }}
        QPushButton:pressed {{ background-color: #dfe3e9; }}
        QPushButton:checked {{ background-color: {UI["accent_soft"]}; border-color: #c5d6f7; color: {UI["accent_text"]}; }}
        QPushButton:disabled {{ background-color: {UI["bg"]}; color: #a3aab4; border-color: {UI["border"]}; }}
    """
    if kind == "primary":
        base += f"""
        QPushButton {{ background-color: {UI["accent"]}; color: white; border: 1px solid {UI["accent"]}; font-weight: 600; }}
        QPushButton:hover {{ background-color: {UI["accent_hover"]}; }}
        QPushButton:pressed {{ background-color: {UI["accent_hover"]}; }}
        """
    elif kind == "danger":
        base += """
        QPushButton { color: #b3372f; border: 1px solid #e3b4b0; }
        QPushButton:hover { background-color: #fbeceb; }
        """
    return base


# ============================================================================
# 全应用样式 (v3.5)：所有窗口、对话框、消息框、菜单都使用同一套外观
# ============================================================================
APP_EXTRA_STYLE = f"""
QMainWindow, QDialog, QMessageBox, QInputDialog, QProgressDialog {{
    background-color: {UI["bg"]};
}}

QWidget {{
    font-family: Helvetica Neue, Arial;
}}

QMenuBar {{
    background-color: {UI["surface"]};
    border-bottom: 1px solid {UI["border"]};
}}

QMenuBar::item {{
    background: transparent;
    padding: 4px 10px;
    border-radius: 5px;
}}

QMenuBar::item:selected {{
    background-color: {UI["hover"]};
}}

QMenu {{
    background-color: {UI["surface"]};
    border: 1px solid {UI["border_strong"]};
    border-radius: 8px;
    padding: 4px;
}}

QMenu::item {{
    padding: 5px 18px 5px 12px;
    border-radius: 5px;
    background: transparent;
}}

QMenu::item:selected {{
    background-color: {UI["accent_soft"]};
    color: {UI["accent_text"]};
}}

QMenu::item:disabled {{
    color: #a3aab4;
}}

QMenu::separator {{
    height: 1px;
    background: {UI["border"]};
    margin: 4px 6px;
}}

QMessageBox QLabel {{
    font-size: 13px;
}}

QDialogButtonBox QPushButton, QMessageBox QPushButton {{
    min-width: 64px;
}}

QMessageBox QPushButton:default, QDialogButtonBox QPushButton:default {{
    background-color: {UI["accent"]};
    color: white;
    border: 1px solid {UI["accent"]};
    font-weight: 600;
}}

QMessageBox QPushButton:default:hover, QDialogButtonBox QPushButton:default:hover {{
    background-color: {UI["accent_hover"]};
}}

QProgressBar {{
    border: 1px solid {UI["border_strong"]};
    border-radius: 5px;
    background-color: {UI["surface"]};
    text-align: center;
    min-height: 14px;
}}

QProgressBar::chunk {{
    background-color: {UI["accent"]};
    border-radius: 4px;
}}

QTableWidget, QTableView, QTreeWidget, QTreeView {{
    border: 1px solid {UI["border"]};
    border-radius: 8px;
    background-color: {UI["surface"]};
    alternate-background-color: #fafbfc;
    gridline-color: {UI["border"]};
    selection-background-color: {UI["accent_soft"]};
    selection-color: {UI["accent_text"]};
}}

QHeaderView::section {{
    background-color: {UI["bg"]};
    color: {UI["muted"]};
    border: none;
    border-bottom: 1px solid {UI["border"]};
    padding: 5px 8px;
    font-size: 11px;
    font-weight: 600;
}}

QRadioButton {{
    spacing: 6px;
}}

QScrollBar:horizontal {{
    border: none;
    background: transparent;
    height: 8px;
}}

QScrollBar::handle:horizontal {{
    background-color: #c9ced6;
    min-width: 30px;
    border-radius: 4px;
}}

QScrollBar::add-line, QScrollBar::sub-line {{
    background: none;
    border: none;
    width: 0px;
    height: 0px;
}}

QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
}}
"""


def app_style():
    """整个应用使用的样式表（main.py 和主窗口都用它）。"""
    return dialog_style() + APP_EXTRA_STYLE
