#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
应用程序样式定义 - 支持多主题
"""

import logging

logger = logging.getLogger(__name__)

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
PLOT_COLORS = ["#2370cd", "#e0601f", "#00876f", "#6a4ce2", "#d0457f", "#a8861c", "#a9423f"]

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
# 分析对话框由 dialog_style() 统一提供样式。
# ============================================================================
UI = {
    "bg": "#f5f6f8",            # 窗口背景
    "surface": "#ffffff",       # 面板 / 卡片
    "border": "#e1e4e9",        # 分隔线、卡片边框
    "border_strong": "#cfd4dc", # 输入框、按钮边框
    "text": "#1f2933",          # 正文
    "muted": "#6b7480",         # 次要文字
    "accent": COLORS["accent"], # 主操作 / 选中状态
    "accent_hover": "#255fc4",
    "accent_pressed": "#1d4fa8",
    "accent_disabled": "#a3b9de",
    "accent_soft": "#e7effd",   # 选中项背景
    "accent_text": "#1d4fa8",   # 选中项文字
    "hover": "#eceef2",         # 悬停背景
}

# 主界面曲线线宽（只在 DataVisualizer 中使用，不改全局 PLOT_STYLE）
MAIN_PLOT_LINEWIDTH = 0.8
# ----------------------------------------------------------------------------
# 曲线配色（全应用统一，2026-12-09）
# 电流 = 蓝 CURRENT_COLOR，电压 = 橙 VOLTAGE_COLOR：主界面、Histogram、PSD、Curve Fit、
# Spikes Detector、State Label、滤波对比、导出图的 "NPA" 配色都按此取色。
# 按通道名判断用 trace_color(name)；认不出名字的单条曲线默认按电流（蓝）。
# 色板顺序经过检查：白底对比度均 >= 3:1；相邻两色在三种色觉障碍模拟下 ΔE(OKLab×100) >= 8。
# ----------------------------------------------------------------------------
CURRENT_COLOR = "#2370cd"
VOLTAGE_COLOR = "#e0601f"
# 主界面每个通道的颜色：认出的电流/电压通道用前两色，其余通道按顺序取后面的颜色
# （DataVisualizer._assign_colors）。颜色跟随通道而不是显示序号。
MAIN_TRACE_PALETTE = [CURRENT_COLOR, VOLTAGE_COLOR, "#00876f", "#6a4ce2", "#d0457f", "#a8861c"]
# 对比 / 固定 / 叠加曲线用的颜色：不含电流蓝和电压橙，避免被误认为电流或电压
COMPARE_PALETTE = ["#00876f", "#6a4ce2", "#d0457f", "#a8861c", "#a9423f"]
MAIN_PLOT_PALETTE = MAIN_TRACE_PALETTE + ["#a9423f"]
MAIN_PLOT_COLOR = CURRENT_COLOR
MAIN_PLOT_GRID_COLOR = "#e9ebef"

CURRENT_KEYWORDS = ("current", "(na)", "(pa)", "(μa)", "(µa)")
VOLTAGE_KEYWORDS = ("voltage", "(mv)", "(v)")


def channel_kind(name):
    """从通道名判断物理量：'current' / 'voltage' / None（认不出）"""
    n = str(name or "").lower()
    if any(kw in n for kw in CURRENT_KEYWORDS):
        return "current"
    if any(kw in n for kw in VOLTAGE_KEYWORDS):
        return "voltage"
    return None


def trace_color(name, default=CURRENT_COLOR):
    """单条曲线按通道名取色：电压 → 橙，电流 → 蓝，认不出 → default"""
    kind = channel_kind(name)
    if kind == "voltage":
        return VOLTAGE_COLOR
    if kind == "current":
        return CURRENT_COLOR
    return default

# Shared spacing and geometry in logical pixels.
GAP_SMALL, GAP, GAP_LARGE = 4, 8, 12
CONTROL_RADIUS, CARD_RADIUS = 6, 8

DETAIL_ROW = f"""
<tr><td style="padding: 4px 0 1px 0; color: {UI['muted']}; font-size: 11px;">{{key}}</td></tr>
<tr><td style="padding: 0 0 7px 0; color: {UI['text']}; font-size: 13px;
border-bottom: 1px solid {UI['hover']};">{{value}}</td></tr>
"""
DURATION_STYLE = "font-weight: bold; padding: 2px 0; color: " + COLORS["success"]
INVALID_DURATION_STYLE = "font-weight: bold; padding: 2px 0; color: " + COLORS["error"]


def empty_state(message, *, title=None, action=None):
    """Centered guidance with an optional heading and (label, callback) action."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

    panel = QWidget()
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(GAP)
    layout.addStretch()
    for text, role in ((title, "emptyTitle"), (message, "emptyHint")):
        if text:
            label = QLabel(text)
            label.setProperty("role", role)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(label)
    if action:
        text, callback = action
        button = QPushButton(text)
        button.setProperty("variant", "primary")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(callback)
        layout.addSpacing(GAP_SMALL)
        layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
    layout.addStretch()
    return panel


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

QLabel[role="emptyTitle"] {{
    font-size: 18px;
    font-weight: 600;
}}

QLabel[role="emptyHint"] {{
    color: {UI["muted"]};
}}

QTextEdit#fileDetails {{
    border: none;
    background: transparent;
    padding: 0;
}}

/* ---------------- 按钮 ---------------- */
QPushButton {{
    background-color: {UI["surface"]};
    color: {UI["text"]};
    border: 1px solid {UI["border_strong"]};
    border-radius: {CONTROL_RADIUS}px;
    padding: 5px {GAP_LARGE}px;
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

QPushButton[variant="primary"]:pressed {{
    background-color: {UI["accent_pressed"]};
    border-color: {UI["accent_pressed"]};
}}

QPushButton[variant="primary"]:disabled {{
    background-color: {UI["accent_disabled"]};
    border-color: {UI["accent_disabled"]};
}}

QPushButton[variant="compact"] {{
    padding: 5px 2px;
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

/* Process sidebar */
QWidget#processingTab QPushButton {{
    padding: 4px {GAP}px;
    font-size: 12px;
}}
QWidget#processingTab QPushButton[segment] {{
    border-radius: 0px;
    border-color: {UI["border"]};
    padding: 3px 2px;
}}
QWidget#processingTab QPushButton[segment="0"] {{
    border-top-left-radius: {CONTROL_RADIUS}px;
}}
QWidget#processingTab QPushButton[segment="2"] {{
    border-top-right-radius: {CONTROL_RADIUS}px;
}}
QWidget#processingTab QPushButton[segment="1"], QWidget#processingTab QPushButton[segment="2"],
QWidget#processingTab QPushButton[segment="4"], QWidget#processingTab QPushButton[segment="5"] {{
    border-left: none;
}}
QWidget#processingTab QPushButton[segment="3"], QWidget#processingTab QPushButton[segment="4"],
QWidget#processingTab QPushButton[segment="5"], QWidget#processingTab QPushButton[segment="6"] {{
    border-top: none;
}}
QWidget#processingTab QPushButton[segment="6"] {{
    border-bottom-left-radius: {CONTROL_RADIUS}px;
    border-bottom-right-radius: {CONTROL_RADIUS}px;
}}
QWidget#processingTab QPushButton[segment]:checked {{
    background-color: {UI["accent_soft"]};
    color: {UI["accent_text"]};
    font-weight: 600;
}}
QWidget#processingTab QPushButton[variant="chainAction"] {{
    padding: 2px {GAP}px;
    min-height: 17px;
    border-color: {UI["border"]};
}}
QWidget#processingTab QComboBox, QWidget#processingTab QSpinBox,
QWidget#processingTab QDoubleSpinBox, QWidget#processingTab QLineEdit {{
    padding: 3px 5px;
    font-size: 12px;
}}
QWidget#processingTab QLabel, QWidget#processingTab QCheckBox {{
    font-size: 12px;
}}
QWidget#processingTab QLabel[class="header"], QWidget#processingTab QLabel[role="hint"] {{
    font-size: 11px;
}}
QFrame#processChip {{
    background: {UI["accent_soft"]};
    border-radius: {CONTROL_RADIUS}px;
}}
QWidget#processingTab QFrame#processChip QPushButton, QWidget#processingTab QLabel#stepLabel {{
    background: transparent;
    border: none;
    color: {UI["accent_text"]};
    font-size: 11px;
    padding: 3px 1px 3px {GAP}px;
    min-height: 18px;
}}
QWidget#processingTab QFrame#processChip QPushButton#deletePreset,
QWidget#processingTab QFrame#processChip QPushButton#removeStep {{
    padding: 3px 4px;
    font-size: 14px;
}}
QWidget#processingTab QFrame#processChip QPushButton:hover {{
    color: {UI["surface"]};
    background: {UI["accent"]};
}}
QScrollArea#chipRow QScrollBar:horizontal {{
    background: transparent;
    height: 6px;
    margin: 0;
}}
QScrollArea#chipRow QScrollBar::handle:horizontal {{
    background: {UI["border_strong"]};
    border-radius: 3px;
    min-width: 20px;
}}
QScrollArea#chipRow QScrollBar::add-line:horizontal,
QScrollArea#chipRow QScrollBar::sub-line:horizontal {{
    width: 0;
}}

/* ---------------- 顶部工具栏 ---------------- */
QWidget#appToolbar {{
    background-color: {UI["surface"]};
    border-bottom: 1px solid {UI["border"]};
}}

QWidget#appToolbar QPushButton[variant="tool"] {{
    padding: 5px {GAP}px;
}}

QWidget#appToolbar QToolBar {{
    background: transparent;
}}

QWidget#appToolbar QSlider::handle:horizontal {{
    margin: -4px 0;
}}

QFrame#toolbarSeparator {{
    background-color: {UI["border"]};
    border: none;
    max-width: 1px;
    min-width: 1px;
}}

/* ---------------- 绘图区域 ---------------- */
QFrame#plotCard, QFrame#processSection, QGroupBox {{
    background-color: {UI["surface"]};
    border: 1px solid {UI["border"]};
    border-radius: {CARD_RADIUS}px;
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
    border-radius: {CONTROL_RADIUS}px;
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

/* Fusion's menu popup can clip a row when a dynamic combo inherits
   smaller padding. List mode also respects maxVisibleItems. */
QComboBox {{
    combobox-popup: 0;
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

QComboBox QAbstractItemView::item {{
    padding: {GAP_SMALL}px 6px;
}}

/* ---------------- 列表 ---------------- */
QListWidget {{
    border: 1px solid {UI["border"]};
    border-radius: {CARD_RADIUS}px;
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
    margin-top: 0px;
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
    /* 浅底深字：macOS 上 border: none 时 Qt 常常不画背景色，深底白字会变成浅底白字看不清 */
    background-color: {UI["surface"]};
    color: {UI["text"]};
    border: 1px solid {UI["border_strong"]};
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
PREVIEW_VERSION_STYLE = f"color: {COLORS['warning']};"


def _ensure_arrow_icons():
    """
    生成下拉框 / 数字框使用的小箭头图标（样式表自定义这些控件后必须提供箭头图片）。
    图标保存在配置目录的 ui_icons，返回 (up_path, down_path)；失败时返回空路径。
    """
    import os
    try:
        from PyQt6.QtGui import QImage, QPainter, QColor, QPolygonF
        from PyQt6.QtCore import QPointF, Qt

        from utils.config_manager import config_directory
        icon_dir = os.path.join(config_directory(), "ui_icons")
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
        logger.warning("Arrow icon creation failed (%s)", type(e).__name__)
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


def light_palette():
    """固定的浅色调色板（main.py 启动时设置）。

    样式表按浅色界面写，但 Fusion 风格的底色取自系统：macOS 深色模式下，样式表没有覆盖到的部分
    （滚动区域的底色、复选框的方框、matplotlib 工具栏图标的颜色等）会变成深色，出现黑底、
    黑色方块、看不见的图标。Qt 只在启动时读取系统外观，所以切换系统外观后要重启程序才会变。
    固定使用浅色调色板后，与系统外观无关。"""
    from PyQt6.QtGui import QPalette, QColor
    p = QPalette()
    roles = {
        QPalette.ColorRole.Window: UI["bg"],
        QPalette.ColorRole.WindowText: UI["text"],
        QPalette.ColorRole.Base: UI["surface"],
        QPalette.ColorRole.AlternateBase: "#f7f8fa",
        QPalette.ColorRole.ToolTipBase: UI["surface"],
        QPalette.ColorRole.ToolTipText: UI["text"],
        QPalette.ColorRole.PlaceholderText: "#9aa3ad",
        QPalette.ColorRole.Text: UI["text"],
        QPalette.ColorRole.Button: UI["surface"],
        QPalette.ColorRole.ButtonText: UI["text"],
        QPalette.ColorRole.BrightText: "#ffffff",
        QPalette.ColorRole.Light: "#ffffff",
        QPalette.ColorRole.Midlight: "#eceef2",
        QPalette.ColorRole.Mid: UI["border_strong"],
        QPalette.ColorRole.Dark: "#a0a7b1",
        QPalette.ColorRole.Shadow: "#6b7480",
        QPalette.ColorRole.Highlight: UI["accent"],
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.Link: UI["accent"],
    }
    for role, color in roles.items():
        p.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor("#9aa3ad"))
    return p


class StyleSheets:
    """样式表常量。外观统一由 gui.styles.dialog_style() 控制，这里只保留按钮的三种类型。"""

    @staticmethod
    def get_button_style(button_type='normal'):
        """获取按钮样式"""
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


# State Label legacy visual values, centralized without recoloring.
STATE_LABEL_PALETTE = ['#e74c3c',
 '#2ecc71',
 '#3498db',
 '#f39c12',
 '#9b59b6',
 '#1abc9c',
 '#d35400',
 '#34495e',
 '#e67e22',
 '#7f8c8d']
STATE_LABEL_COLORS = {'level': '#e74c3c', 'annotation': 'white', 'legend_edge': '#cccccc'}
STATE_LABEL_CSS = {'summary_table': '<style>table {width:100%; border-collapse:collapse;} td,th {padding:4px; '
                  'border-bottom:1px solid #ddd; font-size:9pt;} th {background-color:#f2f2f2; '
                  'text-align:left;}</style>',
 'summary_title': "<h4 style='margin-bottom:4px; color:#2c3e50;'>Active Parameters & Summary</h4>",
 'source_auto': 'color: #7f8c8d; font-size: 8.5pt; font-style: italic;',
 'source_imported': 'color: #27ae60; font-size: 8.5pt; font-weight: bold;',
 'summary_box': "<div style='font-size:9pt; margin-bottom:8px; color:#444; "
                'background-color:#f8f9fa; padding:6px; border-radius:4px; border:1px solid '
                "#e9ecef;'>",
 'transition_title': "<h4 style='margin-top:10px; margin-bottom:4px; color:#2c3e50;'>Transition "
                     'Rates Matrix (s<sup>-1</sup>)</h4>'}


# Persistent, unobtrusive navigation hints below analysis canvases.
GESTURE_HINT_STYLE = (
    f"QLabel {{ color: {COLORS['text_light']}; font-size: 11px; "
    "padding: 2px 4px; background: transparent; }"
)


# Local styles for compact controls and readouts in the analysis dialogs.
ANALYSIS_CSS = {
    "toolbar": f"QToolBar {{ background-color: {UI['surface']}; }}",
    "text": f"color: {UI['text']};",
    "muted": f"color: {UI['muted']};",
    "value": "font-size: 18px; font-weight: 600;",
    "error": "color: #b3372f;",
    "small": "font-size: 10px;",
    "note": f"font-size: 10px; color: {UI['muted']};",
    "empty": f"color: {UI['muted']}; font-style: italic; font-size: 10px;",
    "compact_group": "QGroupBox { font-size: 10px; }",
    "baseline": "font-size: 11px;",
    "invalid": "font-size: 10px; border: 1px solid #b3372f;",
    "tool": "QToolButton { font-size: 10px; padding: 2px 6px; }",
    "copy": "QToolButton { font-size: 11px; padding: 3px 8px; }"
            "QToolButton::menu-indicator { image: none; width: 0px; }",
    "fit_table": "QTableWidget { font-size: 11px; } "
                 "QHeaderView::section { font-size: 10px; padding: 2px 4px; }",
    "heading": "font-weight: bold;",
    "divider": f"color: {UI['border']};",
}

HELP_CSS = f"""
body {{ color: {UI['text']}; font-size: 13px; }}
h2 {{ color: {UI['accent_text']}; font-size: 24px; margin-bottom: 4px; }}
h3 {{ color: {UI['text']}; font-size: 16px; margin-top: 18px; margin-bottom: 6px; }}
p {{ margin: 6px 0; line-height: 130%; }}
th {{ color: {UI['accent_text']}; background-color: {UI['accent_soft']}; }}
tr.alt td {{ background-color: {UI['bg']}; }}
code {{ color: {UI['accent_text']}; background-color: {UI['accent_soft']}; font-family: monospace; }}
"""

CHANGE_BANNER_STYLE = f"""
QFrame#dataChangeBanner {{
    background: {COLORS['background']};
    border: 1px solid {COLORS['border']};
    border-left: 3px solid {COLORS['accent']};
    border-radius: 4px;
}}
QFrame#dataChangeBanner QLabel {{ color: {COLORS['text']}; background: transparent; }}
"""
