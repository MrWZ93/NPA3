#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
主窗口UI组件
"""

import os
import sys
import subprocess
import numpy as np

from PyQt6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
                            QTabWidget, QLabel, QLineEdit, QPushButton, QFileDialog, 
                            QListWidget, QListWidgetItem, QSplitter, QMessageBox,
                            QDialog, QApplication, QFormLayout, QSpinBox, QDoubleSpinBox, QToolBar,
                            QMenu, QSizePolicy, QFrame, QFileIconProvider, QStyle,
                            QScrollArea, QStackedWidget)
from PyQt6.QtGui import QFont, QIcon, QAction, QPainter, QPixmap, QColor, QPen
# 导入样式
from gui.styles import app_style, main_window_style, STATUS_BAR_STYLE, StyleHelper, COLORS, UI
from gui import APP_VERSION, APP_STAGE
from PyQt6.QtCore import Qt, QDir, QSize, QFileInfo, QTimer, QPointF, pyqtSignal, QEvent
from gui.background_job import BackgroundJob

from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar

from core.data_processor import FileDataProcessor
from core.lda_recording import LdaRecording
from core.data_visualizer import DataVisualizer
from core.figure_exporter import (
    FigureExportConfig,
    extract_visible_slices,
    render_figure_to_png_bytes,
    render_publication_figure,
)
from core.image_loader import DATA_EXTENSIONS, is_image_file, load_image
from utils.notes_manager import NotesManager
from gui.tabs import FileDetailsTab, NotesTab, VisualizationControlsTab, ProcessingTab
from gui.processed_files_widget import ProcessedFilesWidget
from gui.components.copy_figure_dialog import (
    CopyFigureDialog,
)
from gui.export_tools import copy_array_to_clipboard, copy_png_bytes_to_clipboard
from gui.components.image_viewer import ImageViewerWidget
from gui.components.psd_analyzer import PSDAnalyzerDialog
from utils.config_manager import ConfigManager, DEFAULT_CONFIG
from utils.file_utils import show_file_context_menu

from gui.components.fitter_dialog import SimpleFitterDialog
from gui.components.histogram import HistogramDialog
from gui.main_window_extension import setup_menu_bar, show_about

import logging

# 配置日志
logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')




def _detect_release_branch():
    """Best-effort startup probe, independent of the launch working directory."""
    try:
        result = subprocess.run(
            ['git', 'rev-parse', '--abbrev-ref', 'HEAD'],
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            capture_output=True, text=True, timeout=1,
        )
        if result.returncode != 0:
            return None
        branch = result.stdout.strip()
        return branch if branch and branch != 'HEAD' else None
    except Exception:
        return None


def _uses_spikes_workbench(path):
    """One routing predicate for the existing entry and its visible label."""
    try:
        from core.analysis import lda_file
        return bool(path) and lda_file.is_lda_tdms(path)
    except Exception:
        return False


class FileExplorerApp(QMainWindow):
    """主应用窗口"""
    load_finished = pyqtSignal(str, bool)
    processing_finished = pyqtSignal(str, bool)

    def closeEvent(self, event):
        """Window closing event - save configuration and clean up threads"""
        self.processed_files_widget.cancel_pending_load()
        if self._job is not None:
            self._close_pending = True
            self.statusBar.showMessage("Waiting for background task to finish before closing…")
            event.ignore()
            return
        # PSD may still be cancelling a calculation. Wait for its finished signal
        # before destroying the parent and its child windows.
        waiting = False
        for dialog in list(self._analysis_windows.values()):
            if not dialog.close():
                waiting = True
        if waiting:
            self._close_pending = True
            event.ignore()
            return
        self._close_pending = False
        # Save window size
        self.config_manager.update_config('window_size', [self.width(), self.height()])
        
        # Save splitter sizes
        self.config_manager.update_config('splitter_sizes', self.splitter.sizes())
        
        # Save right splitter sizes (for Processed Files vs Tabs ratio)
        if hasattr(self, 'right_splitter'):
            self.config_manager.update_config('right_splitter_sizes', self.right_splitter.sizes())
        
        # Save sampling rate
        self.config_manager.update_config('sampling_rate', self.viz_controls_tab.sampling_rate_input.value())
        
        # Save visible channels
        if hasattr(self.visualizer, 'visible_channels'):
            self.config_manager.update_config('visible_channels', self.visualizer.visible_channels)
        
        # Force release any resources that might be used by pandas or other libraries
        try:
            import gc
            gc.collect()  # 强制进行垃圾回收
            
            # 清理资源
            if hasattr(self, 'data_processor'):
                self.data_processor.current_data = None
            
            if hasattr(self, 'visualizer'):
                self.visualizer.current_data = None
                self.visualizer.data = None
                self.visualizer.original_data = None

            if hasattr(self, 'image_viewer'):
                self.image_viewer.clear()
            self.current_file_path = None
            self.processed_data = None
            self._update_data_ui()
            
            # 检查是否有活动的线程
            import threading
            import time
            
            # 等待其他线程结束，但最多只等待短时间
            threads = [t for t in threading.enumerate() if t != threading.current_thread() and not t.daemon]
            for t in threads:
                try:
                    if t.is_alive():
                        t.join(0.1)  # 等待最多100毫秒
                except:
                    pass
        except Exception as e:
            import traceback
            print(f"Error during cleanup: {str(e)}")
            traceback.print_exc()
        
        event.accept()
        
    def __init__(self):
        super(FileExplorerApp, self).__init__()
        self._job = None
        self._close_pending = False
        self._analysis_windows = {}
        self.setAcceptDrops(True)
        
        # 创建配置管理器
        self.config_manager = ConfigManager()
        
        # 设置应用图标
        self.setWindowIcon(QIcon.fromTheme("accessories-text-editor", QIcon.fromTheme("text-x-generic")))
        
        # 设置窗口标题和大小
        self.setWindowTitle("NPA")
        self.resize(*self._restored_window_size())
        
        # 应用全局样式（对话框沿用）；主界面自己的样式加在中央区域上
        self.setStyleSheet(app_style())
        
        # 创建主部件和布局
        self.central_widget = QWidget()
        self.central_widget.setObjectName("npaRoot")
        self.central_widget.setStyleSheet(main_window_style())
        self.setCentralWidget(self.central_widget)
        
        # 垂直布局：顶部工具栏 + 主内容
        central_layout = QVBoxLayout(self.central_widget)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)
        
        # 将主布局保存为类成员变量，以便在createToolbar中使用
        self.central_layout = central_layout
        
        # 创建工具栏并添加到布局中
        self.createToolbar()
        
        # 创建内容区域
        content_widget = QWidget()
        central_layout.addWidget(content_widget, 1)  # 1表示占用所有剩余空间
        
        # 对内容区域使用水平布局
        self.main_layout = QHBoxLayout(content_widget)
        self.main_layout.setContentsMargins(10, 10, 10, 8)
        
        # 创建左中右三个区域的分割器
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        # 启用分割器手柄能够折叠区域
        self.splitter.setChildrenCollapsible(True)
        
        # ---------------- 左侧：文件浏览 ----------------
        self.left_widget = QWidget()
        self.left_widget.setMinimumWidth(200)  # 设置最小宽度
        self.left_widget.setMaximumWidth(350)  # 设置最大宽度,防止过大
        self.left_layout = QVBoxLayout(self.left_widget)
        self.left_layout.setContentsMargins(0, 0, 0, 0)
        self.left_layout.setSpacing(6)
        
        # 标题行：FILES + 浏览按钮
        files_header = QHBoxLayout()
        files_header.setContentsMargins(2, 0, 0, 0)
        self.folder_label = QLabel("FILES")
        self.folder_label.setProperty("role", "section")
        self.browse_button = QPushButton("Browse…")
        self.browse_button.setProperty("variant", "tool")
        self.browse_button.setToolTip("Choose another folder")
        self.browse_button.clicked.connect(self.browse_folder)
        files_header.addWidget(self.folder_label)
        files_header.addStretch(1)
        files_header.addWidget(self.browse_button)
        
        # 当前文件夹路径（只读，悬停显示完整路径）
        self.folder_path = QLineEdit()
        self.folder_path.setReadOnly(True)
        self.folder_path.textChanged.connect(self._on_folder_path_changed)
        
        # 文件列表
        self.file_list = QListWidget()
        self.file_list.itemClicked.connect(self.on_file_selected)
        self.file_list.installEventFilter(self)
        self.file_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.file_list.setMinimumWidth(180)
        self.file_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_list.customContextMenuRequested.connect(self._on_file_list_context_menu)
        # 启用工具提示以显示完整文件名
        self.file_list.setToolTip("")
        self.file_list.setMouseTracking(True)
        self.file_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.file_list.setIconSize(QSize(16, 16))
        
        # 文件/文件夹图标（使用系统图标）
        icon_provider = QFileIconProvider()
        self._folder_icon = icon_provider.icon(QFileIconProvider.IconType.Folder)
        self._file_icon = icon_provider.icon(QFileIconProvider.IconType.File)
        if self._folder_icon.isNull():
            self._folder_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        if self._file_icon.isNull():
            self._file_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon)
        self._image_icon = self._create_image_icon()
        
        # 导航历史记录 - 记住从哪个文件夹进入当前文件夹（必须在load_folder_contents之前初始化）
        self.navigation_history = {}  # {parent_path: last_selected_child_path}
        
        # 设置初始文件夹路径
        self.current_folder = self.get_initial_folder()
        self.folder_path.setText(self.current_folder)
        # 加载当前文件夹内容
        self.load_folder_contents(self.current_folder)
        
        self.left_layout.addLayout(files_header)
        self.left_layout.addWidget(self.folder_path)
        self.left_layout.addWidget(self.file_list, 1)  # 文件列表占据全部剩余空间
        
        # 右侧标签页
        self.tabs = QTabWidget()
        
        # 创建笔记管理器
        self.notes_manager = NotesManager()
        
        # 创建文件信息、笔记和处理标签页
        self.details_tab = FileDetailsTab()
        self.notes_tab = NotesTab(self.notes_manager)
        self.processing_tab = ProcessingTab()
        
        # 创建可视化控制标签页
        self.viz_controls_tab = VisualizationControlsTab()
        
        def scrollable(widget):
            """内容超出面板高度时可以滚动，而不是把控件挤压在一起"""
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setWidget(widget)
            area.viewport().setAutoFillBackground(False)
            widget.setAutoFillBackground(False)
            return area
        
        self.tabs.addTab(self.details_tab, "Info")
        self.tabs.addTab(scrollable(self.processing_tab), "Process")
        self.tabs.addTab(scrollable(self.viz_controls_tab), "View")
        self.tabs.addTab(self.notes_tab, "Notes")
        self.tabs.tabBar().setExpanding(True)
        self.tabs.tabBar().setUsesScrollButtons(False)
        self.tabs.tabBar().setDrawBase(False)
        
        self.tabs.setTabToolTip(0, "File Details")
        self.tabs.setTabToolTip(1, "Process: transform or filter the loaded data")
        self.tabs.setTabToolTip(2, "View: adjust channels and display settings")
        self.tabs.setTabToolTip(3, "Notes")
        
        # ---------------- 中间：数据可视化 ----------------
        self.center_widget = QWidget()
        self.center_layout = QVBoxLayout(self.center_widget)
        self.center_layout.setContentsMargins(0, 0, 0, 0)
        self.center_layout.setSpacing(6)
        
        # 绘图卡片
        self.plot_card = QFrame()
        self.plot_card.setObjectName("plotCard")
        plot_card_layout = QVBoxLayout(self.plot_card)
        plot_card_layout.setContentsMargins(6, 6, 6, 6)
        plot_card_layout.setSpacing(0)
        
        # 创建数据可视化组件与图像预览组件
        self.visualizer = DataVisualizer(self.plot_card)
        self.image_viewer = ImageViewerWidget(self.plot_card)
        
        # 创建导航工具栏
        self.toolbar = NavigationToolbar(self.visualizer, self.center_widget)
        self.toolbar.setIconSize(QSize(18, 18))
        self.visualizer.controller.set_toolbar(self.toolbar)
        
        # 可视化区域最小尺寸
        self.visualizer.setMinimumSize(480, 320)
        self.center_stack = QStackedWidget()
        self.center_stack.addWidget(self.visualizer)
        self.center_stack.addWidget(self.image_viewer)
        self.empty_state = QLabel("No file loaded\nUse File → Open Folder, then select a file to begin.")
        self.empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_state.setWordWrap(True)
        self.center_stack.addWidget(self.empty_state)
        self.center_stack.setCurrentWidget(self.empty_state)
        plot_card_layout.addWidget(self.center_stack, 1)
        
        # 旧版的 "Data Visualization" 标题不再显示（文件名已显示在图上方），保留属性以兼容旧代码
        self.visualization_title = QLabel("Data Visualization")
        self.visualization_title.setVisible(False)
        
        # 工具行：[折叠左栏] 视图控制栏 ............ [折叠右栏]
        self.plot_header = QWidget()
        self.plot_header_layout = QHBoxLayout(self.plot_header)
        self.plot_header_layout.setContentsMargins(0, 0, 0, 0)
        self.plot_header_layout.setSpacing(4)
        self.header_stack = QStackedWidget()
        self.header_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.header_stack.addWidget(self.toolbar)
        self.header_stack.addWidget(self.image_viewer.toolbar)
        self.plot_header_layout.addWidget(self.header_stack, 1)
        
        self.center_layout.addWidget(self.plot_header)
        self.center_layout.addWidget(self.plot_card, 1)  # 可视化区域占据全部剩余空间
        self._view_mode = "timeseries"
        self._current_is_processed = False
        
        # 右侧区域 - 使用垂直分割器分为上下两部分
        self.right_widget = QWidget()
        self.right_widget.setMinimumWidth(260)  # 设置最小宽度
        self.right_widget.setMaximumWidth(400)  # 设置最大宽度，防止过大
        self.right_layout = QVBoxLayout(self.right_widget)
        self.right_layout.setContentsMargins(0, 0, 0, 0)
        self.right_layout.setSpacing(0)
        
        # 创建右侧的垂直分割器
        self.right_splitter = QSplitter(Qt.Orientation.Vertical)
        self.right_splitter.setChildrenCollapsible(False)  # 防止完全折叠
        
        # 处理后文件区域 (放在上半部分)
        self.processed_files_widget = ProcessedFilesWidget(self)
        
        # 数据操作标签页 (放在下半部分)
        # tabs已经在前面创建了，直接使用
        
        # 添加到右侧分割器
        self.right_splitter.addWidget(self.processed_files_widget)
        self.right_splitter.addWidget(self.tabs)
        
        # 设置右侧分割器的初始比例 (上:下 = 1:2，Processed Files更紧凑)
        self.right_splitter.setSizes(self._saved_sizes('right_splitter_sizes', 2))
        self.right_splitter.setStretchFactor(0, 0)
        self.right_splitter.setStretchFactor(1, 1)
        
        # 将分割器添加到右侧布局
        self.right_layout.addWidget(self.right_splitter)
        
        # 添加三个区域到主分割器，调整初始大小比例
        self.splitter.addWidget(self.left_widget)
        self.splitter.addWidget(self.center_widget)
        self.splitter.addWidget(self.right_widget)
        
        # 设置分割器的初始大小，给中间区域更多空间
        self.splitter.setSizes(self._saved_sizes('splitter_sizes', 3))
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        
        # 分割器手柄（透明，留出面板间距）
        self.splitter.setHandleWidth(9)
        self.right_splitter.setHandleWidth(9)
        
        # 添加侧边栏折叠按钮
        self.add_sidebar_toggle_buttons()
        
        # 将分割器添加到主布局
        self.main_layout.addWidget(self.splitter)
        
        # 创建数据处理器
        self.data_processor = FileDataProcessor()
        limit_two = bool(self.config_manager.config.get('limit_two_channels', True))
        self.data_processor.max_data_channels = 2 if limit_two else None
        
        # 扫描处理文件夹
        self.scan_processed_files()
        
        # 连接事件处理函数
        self.connect_signals()
        
        # 创建状态栏
        self.statusBar = self.statusBar()
        
        self.statusBar.setStyleSheet(STATUS_BAR_STYLE)
        self.statusBar.setSizeGripEnabled(False)
        
        # 状态栏右侧固定显示版本
        branch = _detect_release_branch()
        version_text = f"NPA v{APP_VERSION}"
        if branch == 'stable':
            version_text += f" · Stable {APP_STAGE}"
        elif branch:
            version_text += f" · Test {APP_STAGE}"
        else:
            version_text += f" · {APP_STAGE}"
        version_label = QLabel(version_text)
        if branch and branch != 'stable':
            version_label.setStyleSheet(f"color: {COLORS['warning']};")
        self.statusBar.addPermanentWidget(version_label)
        
        self.statusBar.showMessage("Ready")
        
        # 当前选中的文件路径
        self.current_file_path = None
        self.processed_data = None

        rate_input = self.viz_controls_tab.sampling_rate_input
        rate = self.config_manager.config.get('sampling_rate')
        if (type(rate) in (int, float)
                and rate_input.minimum() <= rate <= rate_input.maximum()):
            rate_input.setValue(rate)
        self.visualizer.set_sampling_rate(rate_input.value())
        channels = self._saved_visible_channels()
        self.visualizer.visible_channels = channels.copy()
        self.viz_controls_tab.selected_channels = channels.copy()
        self.setup_menu_bar()
        self._update_data_ui()

    def setup_menu_bar(self):
        return setup_menu_bar(self)

    def show_about(self):
        return show_about(self)

    def _update_data_ui(self, data_replaced=False):
        """Keep file-dependent titles, tool entries and empty state in sync."""
        path = self.current_file_path
        name = os.path.basename(path) if path else None
        self.setWindowTitle(f"NPA - {name}" if name else "NPA")
        if not path and self.visualizer.data is None:
            self.center_stack.setCurrentWidget(self.empty_state)
        label = ('Spikes Detector' if not path else
                 'Spikes Workbench' if _uses_spikes_workbench(path) else
                 'Spikes Detector (Legacy)')
        tooltip = ('LDA TDMS opens Spikes Workbench; other files open the legacy detector. '
                   'Workbench reviews trace layers; Legacy detects events in the current data.')
        self._timeseries_toolbar_tooltips[self.spikes_button] = tooltip
        is_image = self._view_mode == 'image'
        for entry in (self.spikes_button, self.spikes_action):
            entry.setText(label)
            entry.setToolTip('Available for time-series data files' if is_image else tooltip)
        for action in self._timeseries_menu_actions:
            action.setEnabled(not is_image)
        can_save = self.processed_data is not None and not is_image
        self.save_processed_action.setEnabled(can_save)
        self.save_results_button.setEnabled(can_save)
        if data_replaced:
            for dialog in self._analysis_windows.values():
                dialog.mark_data_stale()

    def _raise_analysis_window(self, kind):
        dialog = self._analysis_windows.get(kind)
        if dialog is None:
            return False
        if dialog.isMinimized():
            dialog.showNormal()
        else:
            dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return True

    def _show_analysis_window(self, kind, dialog):
        self._analysis_windows[kind] = dialog
        dialog.setWindowModality(Qt.WindowModality.NonModal)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        def release(*args):
            if self._analysis_windows.get(kind) is dialog:
                del self._analysis_windows[kind]
            if self._close_pending and self._job is None:
                QTimer.singleShot(0, self.close)

        dialog.finished.connect(release)
        dialog.destroyed.connect(release)
        self._raise_analysis_window(kind)

    def eventFilter(self, watched, event):
        if (watched is self.file_list and event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            item = self.file_list.currentItem()
            if item is not None:
                self.on_file_selected(item)
            return True
        return super().eventFilter(watched, event)

    @staticmethod
    def _drop_path(mime):
        # A drop is one request: choose the first local folder or supported file.
        for url in mime.urls():
            if url.isLocalFile():
                path = url.toLocalFile()
                if (os.path.isdir(path) or (os.path.isfile(path) and
                        (is_image_file(path) or os.path.splitext(path)[1].lower() in DATA_EXTENSIONS))):
                    return path
        return None

    def dragEnterEvent(self, event):
        if self._drop_path(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.processed_files_widget.cancel_pending_load()
        path = self._drop_path(event.mimeData())
        if path:
            event.acceptProposedAction()
            if os.path.isdir(path):
                self._open_recent_folder(path)
            elif is_image_file(path):
                self._start_file_load(path, image=True)
            else:
                self._load_timeseries_file(path)

    def _refresh_recent_folders(self):
        if not hasattr(self, 'recent_folders_menu'):
            return
        self.recent_folders_menu.clear()
        for folder in self.config_manager.get_recent_folders():
            action = self.recent_folders_menu.addAction(folder)
            action.triggered.connect(lambda checked=False, path=folder: self._open_recent_folder(path))
        self.recent_folders_menu.addSeparator()
        self.recent_folders_menu.addAction("Clear Recent Folders", self._clear_recent_folders)

    def _clear_recent_folders(self):
        self.config_manager.update_config('recent_folders', [])
        self._refresh_recent_folders()

    def _open_recent_folder(self, folder):
        self.processed_files_widget.cancel_pending_load()
        if self._busy():
            return
        if not os.path.isdir(folder):
            QMessageBox.warning(self, "Error", f"Folder no longer exists: {folder}")
            return
        self.current_folder = folder
        self.folder_path.setText(folder)
        self.load_folder_contents(folder)
        self.scan_processed_files()
        self.statusBar.showMessage(f"Browsing folder: {folder}")

    def _restored_window_size(self):
        size = self._saved_sizes('window_size', 2, allow_zero=False)
        screen = self.screen()
        if screen is not None:
            available = screen.availableGeometry()
            if available.width() > 0 and available.height() > 0:
                size = [min(size[0], available.width()), min(size[1], available.height())]
        return size

    def _saved_sizes(self, key, count, *, allow_zero=True):
        values = self.config_manager.config.get(key)
        if (isinstance(values, list) and len(values) == count
                and all(type(v) is int and (0 if allow_zero else 1) <= v <= 16777215 for v in values)
                and sum(values) > 0):
            return values
        return DEFAULT_CONFIG[key].copy()

    def _saved_visible_channels(self):
        channels = self.config_manager.config.get('visible_channels')
        if isinstance(channels, list) and all(isinstance(ch, str) and ch for ch in channels):
            return list(dict.fromkeys(channels))
        return []
    

    
    @staticmethod
    def _create_image_icon():
        """绘制 16x16 图像文件图标，确保在各平台下清晰区分图像与时序文件"""
        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(UI["accent"]), 1.2))
        painter.setBrush(QColor(UI["surface"]))
        painter.drawRoundedRect(1, 2, 14, 12, 2, 2)
        painter.setBrush(QColor(UI["accent"]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(5.0, 5.8), 1.4, 1.4)
        painter.drawPolygon(
            [QPointF(2.5, 12.5), QPointF(6.2, 8.2), QPointF(8.8, 10.6), QPointF(11.4, 7.2), QPointF(13.5, 12.5)]
        )
        painter.end()
        return QIcon(pixmap)

    def _set_view_mode(self, mode):
        """在时序绘图模式与图像预览模式之间切换中央画布和可用控制项"""
        is_image = (mode == "image")
        self._view_mode = "image" if is_image else "timeseries"
        idx = 1 if is_image else 0
        self.header_stack.setCurrentIndex(idx)
        self.center_stack.setCurrentIndex(idx)

        if is_image and self.tabs.currentIndex() in (1, 2):
            self.tabs.setCurrentIndex(0)  # Info
        self.tabs.setTabEnabled(1, not is_image)  # Process
        self.tabs.setTabEnabled(2, not is_image)  # View

        for btn in self._timeseries_toolbar_buttons:
            btn.setEnabled(not is_image)
            btn.setToolTip(
                "Available for time-series data files"
                if is_image
                else self._timeseries_toolbar_tooltips.get(btn, "")
            )

        if hasattr(self, "figure_style_btn"):
            self.figure_style_btn.setEnabled(not is_image)
            self.figure_style_btn.setToolTip(
                "Style settings apply to curve figures"
                if is_image
                else "Configure figure style, units and export PNG/SVG/PDF"
            )

    def _get_figure_export_config(self) -> FigureExportConfig:
        """从配置管理器读取出版/PPT 图形导出设置。"""
        saved = self.config_manager.config.get("figure_export")
        return FigureExportConfig.from_dict(saved if isinstance(saved, dict) else None)

    def copy_current_view(self) -> bool:
        """一键渲染并复制当前主视图（曲线或图像）到系统剪切板。"""
        if getattr(self, "_view_mode", "timeseries") == "image":
            arr = self.image_viewer.render_adjusted_array()
            if arr is None:
                QMessageBox.information(self, "Info", "No image loaded to copy")
                return False
            try:
                w, h = copy_array_to_clipboard(arr)
            except Exception as exc:
                QMessageBox.warning(self, "Copy Failed", str(exc))
                return False
            self.statusBar.showMessage(f"Copied adjusted image to clipboard ({w} × {h} px)", 4000)
            return True

        slices = extract_visible_slices(self.visualizer)
        if not slices:
            QMessageBox.information(self, "Info", "No plotted view to copy")
            return False

        cfg = self._get_figure_export_config()
        try:
            fig = render_publication_figure(slices, cfg)
            png_bytes = render_figure_to_png_bytes(fig, dpi=cfg.dpi)
            w, h = copy_png_bytes_to_clipboard(png_bytes)
        except Exception as exc:
            QMessageBox.warning(self, "Copy Failed", str(exc))
            return False

        self.statusBar.showMessage(
            f"Copied publication figure to clipboard ({cfg.dpi} DPI, {w} × {h} px)", 4000
        )
        return True

    def open_copy_figure_dialog(self) -> None:
        """打开出版/PPT 级图形样式设置与预览窗口。"""
        if getattr(self, "_view_mode", "timeseries") == "image":
            self.statusBar.showMessage("Style settings apply to curve figures", 3000)
            return

        slices = extract_visible_slices(self.visualizer)
        if not slices:
            QMessageBox.information(self, "Info", "No plotted view to configure")
            return

        cfg = self._get_figure_export_config()
        dlg = CopyFigureDialog(slices, cfg, parent=self)
        dlg.exec()

        if dlg.config_saved:
            saved_cfg = dlg.get_config()
            self.config_manager.update_config("figure_export", saved_cfg.to_dict())

        if dlg.copied_to_clipboard and dlg.last_copied_size is not None:
            w, h = dlg.last_copied_size
            final_cfg = dlg.get_config()
            self.statusBar.showMessage(
                f"Copied publication figure to clipboard ({final_cfg.dpi} DPI, {w} × {h} px)", 4000
            )
        elif dlg.config_saved:
            self.statusBar.showMessage("Figure export settings saved", 3000)

    def add_sidebar_toggle_buttons(self):
        """在绘图工具行两端添加左右侧边栏的折叠按钮"""
        self.left_toggle_btn = QPushButton("◀")
        self.left_toggle_btn.setProperty("variant", "icon")
        self.left_toggle_btn.setToolTip("Hide / show file browser")
        self.left_toggle_btn.clicked.connect(self.toggle_left_sidebar)
        
        self.right_toggle_btn = QPushButton("▶")
        self.right_toggle_btn.setProperty("variant", "icon")
        self.right_toggle_btn.setToolTip("Hide / show right panel")
        self.right_toggle_btn.clicked.connect(self.toggle_right_sidebar)
        
        self.plot_header_layout.insertWidget(0, self.left_toggle_btn)
        self.plot_header_layout.addWidget(self.right_toggle_btn)
        
        # 用户直接拖动分割条折叠/展开时，同步箭头方向
        self.splitter.splitterMoved.connect(self._sync_sidebar_toggle_icons)
    
    def _sync_sidebar_toggle_icons(self, *args):
        sizes = self.splitter.sizes()
        self.left_toggle_btn.setText("◀" if sizes[0] > 0 else "▶")
        self.right_toggle_btn.setText("▶" if sizes[2] > 0 else "◀")
    
    def _on_folder_path_changed(self, text):
        """路径过长时显示末尾（最有信息量的部分），完整路径放在工具提示里"""
        self.folder_path.setToolTip(text)
        self.folder_path.setCursorPosition(len(text))
    
    def toggle_left_sidebar(self):
        """切换左侧边栏显示/隐藏"""
        sizes = self.splitter.sizes()
        if sizes[0] > 0:  # 如果左侧边栏当前可见
            # 保存当前宽度并隐藏
            self._left_sidebar_width = sizes[0]
            sizes[1] += sizes[0]  # 将左侧边栏的宽度添加到中间区域
            sizes[0] = 0
            self.left_toggle_btn.setText("▶")  # 更改为右箭头形状
        else:  # 如果左侧边栏当前隐藏
            # 恢复到之前的宽度并显示
            width = getattr(self, "_left_sidebar_width", 220)  # 默认宽度如果没有保存
            sizes[1] -= width  # 从中间区域减去左侧边栏的宽度
            sizes[0] = width
            self.left_toggle_btn.setText("◀")  # 更改为左箭头形状
        
        self.splitter.setSizes(sizes)
        self.statusBar.showMessage("Left sidebar toggled", 2000)
    
    def toggle_right_sidebar(self):
        """切换右侧边栏显示/隐藏"""
        sizes = self.splitter.sizes()
        if sizes[2] > 0:  # 如果右侧边栏当前可见
            # 保存当前宽度并隐藏
            self._right_sidebar_width = sizes[2]
            sizes[1] += sizes[2]  # 将右侧边栏的宽度添加到中间区域
            sizes[2] = 0
            self.right_toggle_btn.setText("◀")  # 更改为左箭头形状
        else:  # 如果右侧边栏当前隐藏
            # 恢复到之前的宽度并显示
            width = getattr(self, "_right_sidebar_width", 320)  # 默认宽度如果没有保存
            sizes[1] -= width  # 从中间区域减去右侧边栏的宽度
            sizes[2] = width
            self.right_toggle_btn.setText("▶")  # 更改为右箭头形状
        
        self.splitter.setSizes(sizes)
        self.statusBar.showMessage("Right sidebar toggled", 2000)
    
    def createToolbar(self):
        """创建应用工具栏（紧凑的单行文字按钮）"""
        toolbar_widget = QWidget()
        toolbar_widget.setObjectName("appToolbar")
        toolbar_widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        toolbar_layout = QHBoxLayout(toolbar_widget)
        toolbar_layout.setContentsMargins(8, 5, 8, 5)
        toolbar_layout.setSpacing(2)
        
        def add_button(text, slot, tooltip=None):
            btn = QPushButton(text)
            btn.setProperty("variant", "tool")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if tooltip:
                btn.setToolTip(tooltip)
            btn.clicked.connect(slot)
            toolbar_layout.addWidget(btn)
            return btn
        
        def add_separator():
            sep = QFrame()
            sep.setObjectName("toolbarSeparator")
            sep.setFixedSize(1, 18)
            toolbar_layout.addSpacing(6)
            toolbar_layout.addWidget(sep)
            toolbar_layout.addSpacing(6)
        
        self._timeseries_toolbar_buttons = []
        self._timeseries_toolbar_tooltips = {}

        def add_ts_button(text, slot, tooltip=None):
            btn = add_button(text, slot, tooltip)
            self._timeseries_toolbar_buttons.append(btn)
            self._timeseries_toolbar_tooltips[btn] = btn.toolTip()
            return btn

        # 文件
        add_button("Open Folder", self.browse_folder, "Choose the folder shown in the file browser")
        add_separator()
        # 处理
        add_ts_button("Process Data", self.process_data, "Apply the operation selected in the Process tab")
        self.save_results_button = add_ts_button("Save Results", self.save_processed_data, "Save the processed data")
        add_separator()
        # 分析工具
        add_ts_button("PSD Analyzer", self.open_psd_analyzer)
        add_ts_button("Curve Fit", self.open_curve_fitter)
        self.spikes_button = add_ts_button("Spikes Detector", self.open_spikes_detector)
        add_ts_button("Histogram", self.open_histogram)
        add_separator()
        self.copy_figure_btn = add_button(
            "Copy Figure",
            self.copy_current_view,
            "Copy current view to clipboard as high-resolution PPT/paper figure (Ctrl+Shift+C)",
        )
        self.figure_style_btn = add_button(
            "Figure Style",
            self.open_copy_figure_dialog,
            "Configure figure style, units and export PNG/SVG/PDF",
        )
        # The menu action owns the shortcut; avoid two competing registrations.
        
        toolbar_layout.addStretch(1)
        
        add_button("Set Default Path", self.set_default_path, "Choose the folder opened at startup")
        add_button("Help", self.show_help)
        
        # 将工具栏添加到主布局
        self.central_layout.addWidget(toolbar_widget)
    
    def load_folder_contents(self, folder_path, highlight_path=None):
        """加载文件夹内容到列表小部件
        
        Args:
            folder_path: 要加载的文件夹路径
            highlight_path: 需要高亮的项目路径（可选）
        """
        self.file_list.clear()
        
        # 添加返回上级目录的选项
        if os.path.dirname(folder_path) != folder_path:  # 不是根目录
            parent_item = QListWidgetItem(self._folder_icon, "..")
            parent_item.setData(Qt.ItemDataRole.UserRole, os.path.dirname(folder_path))
            parent_item.setData(Qt.ItemDataRole.UserRole + 1, "parent")
            parent_item.setToolTip("Go to parent folder")
            self.file_list.addItem(parent_item)
        
        # 检查导航历史，看是否需要高亮某个项目
        if highlight_path is None and folder_path in self.navigation_history:
            highlight_path = self.navigation_history[folder_path]
        
        # 获取目录内容
        try:
            dirs = []
            files = []
            
            # 获取所有文件和目录
            for item in os.listdir(folder_path):
                full_path = os.path.join(folder_path, item)
                
                if os.path.isdir(full_path):
                    dirs.append((item, full_path))
                elif os.path.isfile(full_path):
                    ext = os.path.splitext(item)[1].lower()
                    if ext in DATA_EXTENSIONS or is_image_file(item):
                        files.append((item, full_path))
            
            # 先添加目录（按名称排序）
            for dir_name, dir_path in sorted(dirs, key=lambda x: x[0].lower()):
                list_item = QListWidgetItem(self._folder_icon, dir_name)
                list_item.setData(Qt.ItemDataRole.UserRole, dir_path)
                list_item.setToolTip(dir_path)  # 设置完整路径为工具提示
                self.file_list.addItem(list_item)
                
                # 如果这是需要高亮的项目，选中它
                if highlight_path and dir_path == highlight_path:
                    self.file_list.setCurrentItem(list_item)
            
            # 再添加文件（按名称排序）
            for file_name, file_path in sorted(files, key=lambda x: x[0].lower()):
                icon = self._image_icon if is_image_file(file_name) else self._file_icon
                list_item = QListWidgetItem(icon, file_name)
                list_item.setData(Qt.ItemDataRole.UserRole, file_path)
                list_item.setToolTip(file_path)  # 设置完整路径为工具提示
                self.file_list.addItem(list_item)
                
                # 如果这是需要高亮的项目，选中它
                if highlight_path and file_path == highlight_path:
                    self.file_list.setCurrentItem(list_item)

            self.config_manager.add_recent_folder(os.path.abspath(folder_path))
            self._refresh_recent_folders()
        except Exception as e:
            QMessageBox.warning(self, "Error", f"Failed to load folder contents: {str(e)}")

    def _on_file_list_context_menu(self, pos):
        """左侧文件列表右键菜单"""
        item = self.file_list.itemAt(pos)
        if not item:
            return
        self.file_list.setCurrentItem(item)
        file_path = item.data(Qt.ItemDataRole.UserRole)
        if file_path:
            show_file_context_menu(self.file_list, pos, file_path, status_bar=self.statusBar)

    def get_initial_folder(self):
        """获取初始文件夹路径"""
        # 从配置中获取默认路径
        default_path = self.config_manager.config.get('default_path')
        
        if default_path and os.path.exists(default_path):
            return default_path
        
        # 如果默认路径不存在，使用代码所在目录
        script_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if os.path.exists(script_dir):
            return script_dir
            
        # 最后的选择：当前工作目录
        return QDir.currentPath()
    
    def set_default_path(self):
        """设置默认路径"""
        current_default = self.config_manager.config.get('default_path', self.current_folder)
        
        folder = QFileDialog.getExistingDirectory(
            self, 
            "Set Default Folder", 
            current_default
        )
        
        if folder:
            # 保存到配置
            self.config_manager.update_config('default_path', folder)
            
            # 显示成功消息
            QMessageBox.information(
                self, 
                "Success", 
                f"Default path has been set to:\n{folder}\n\nThis will be used as the starting folder next time you open the application."
            )
            
            # 更新状态栏
            self.statusBar.showMessage(f"Default path set to: {folder}", 3000)
    
    def browse_folder(self):
        """浏览并选择文件夹"""
        self.processed_files_widget.cancel_pending_load()
        if self._busy():
            return
        folder = QFileDialog.getExistingDirectory(self, "Select Folder", self.current_folder)
        
        if folder:  # 如果用户没有取消对话框
            self.current_folder = folder
            self.folder_path.setText(folder)
            
            # 加载新文件夹内容
            self.load_folder_contents(folder)
            
            # 扫描新文件夹中的处理后文件
            self.scan_processed_files()
            
            # 更新状态栏
            self.statusBar.showMessage(f"Browsing folder: {folder}")
    
    def connect_signals(self):
        """连接信号和槽"""
        # 处理按钮点击
        self.processing_tab.preview_button.clicked.connect(self.preview_filter_comparison)
        self.processing_tab.process_button.clicked.connect(self.process_data)
        self.processing_tab.save_button.clicked.connect(self.save_processed_data)
        
        # 设置处理标签页的可视化组件引用
        self.processing_tab.set_visualizer(self.visualizer)
        
        # 右栏区分延迟单击加载与双击重命名；回车立即加载。
        self.processed_files_widget.file_selected.connect(self.on_processed_file_selected)
        
        # 可视化控制面板连接
        self.viz_controls_tab.sampling_rate_input.valueChanged.connect(self.on_sampling_rate_changed)
        self.viz_controls_tab.subplot_button.clicked.connect(self.configure_subplot_heights)
        self.viz_controls_tab.sync_check.stateChanged.connect(self.toggle_sync_mode)
        # 先恢复上次的设置，再连接信号（此时状态栏还没创建）
        auto_y = bool(self.config_manager.config.get('auto_y', True))
        self.viz_controls_tab.auto_y_check.setChecked(auto_y)
        self.visualizer.auto_y_enabled = auto_y
        self.viz_controls_tab.auto_y_check.toggled.connect(self.on_auto_y_toggled)

        limit_two = bool(self.config_manager.config.get('limit_two_channels', True))
        self.viz_controls_tab.limit_channels_check.setChecked(limit_two)
        self.data_processor.max_data_channels = 2 if limit_two else None
        self.viz_controls_tab.limit_channels_check.toggled.connect(self.on_limit_channels_toggled)

        self.viz_controls_tab.channel_list.itemSelectionChanged.connect(self._remember_channel_selection)
        self.viz_controls_tab.channel_selection_changed.connect(self.apply_channel_selection)
        self.viz_controls_tab.view_window_requested.connect(self.visualizer.controller.set_view_window)
        
        # 连接可视化器的通道更新信号到控制面板
        self.visualizer.channels_updated.connect(self.viz_controls_tab.update_available_channels)
    
    def on_sampling_rate_changed(self, value):
        """处理采样率变更"""
        if hasattr(self, 'visualizer'):
            self.visualizer.set_sampling_rate(value)
    
    def on_file_selected(self, item):
        """文件选中处理"""
        self.processed_files_widget.cancel_pending_load()
        item_path = item.data(Qt.ItemDataRole.UserRole)
        
        if os.path.isdir(item_path):
            if self._busy():
                return
            # 记录导航历史：从当前文件夹进入了哪个子文件夹
            parent_folder = self.current_folder
            
            # 如果选中的是返回上级目录的选项
            if item.data(Qt.ItemDataRole.UserRole + 1) == "parent":
                # 不记录"..",但是会使用之前记录的历史来高亮
                pass
            else:
                # 记录当前文件夹中选择的子文件夹
                self.navigation_history[parent_folder] = item_path
            
            # 如果选中的是目录，则进入该目录
            self.current_folder = item_path
            self.folder_path.setText(item_path)
            self.load_folder_contents(item_path)
            self.scan_processed_files()
        elif os.path.isfile(item_path):
            # 如果选中的是文件，则加载文件数据或图像
            file_path = item_path
            ext = os.path.splitext(file_path)[1].lower()

            if is_image_file(file_path):
                self._start_file_load(file_path, image=True)
            elif ext in DATA_EXTENSIONS:
                self._load_timeseries_file(file_path, is_processed=False)

    def _busy(self):
        if self._job is None:
            return False
        self.statusBar.showMessage("Busy: a background task is running; new request ignored")
        return True

    def _start_job(self, kind, work, apply, message, path=None):
        if self._busy():
            return False
        job = BackgroundJob(work, self)
        self._job = job
        self._job_context = (kind, apply, path)
        self._busy_controls = [
            (control, control.isEnabled()) for control in (
                self.processing_tab, self.viz_controls_tab.sampling_rate_input,
                self.viz_controls_tab.limit_channels_check)]
        for control, _ in self._busy_controls:
            control.setEnabled(False)
        self.setCursor(Qt.CursorShape.BusyCursor)
        self.statusBar.showMessage(message)
        job.finished.connect(self._finish_job, Qt.ConnectionType.QueuedConnection)
        job.start()
        return True

    def _finish_job(self):
        job = self._job
        kind, apply, path = self._job_context
        job.wait()  # run has returned; synchronize native thread cleanup too.
        success = False
        try:
            if not self._close_pending:
                if job.error is not None:
                    raise RuntimeError(job.error)
                self.unsetCursor()
                success = apply(job.result)
        except Exception as exc:
            self.statusBar.showMessage(f"Task failed: {exc}")
            QMessageBox.warning(self, "Error", str(exc))
        finally:
            self.unsetCursor()
            for control, enabled in self._busy_controls:
                control.setEnabled(enabled)
            self._job = None
            self._job_context = None
            job.deleteLater()
            if kind == "load":
                self.load_finished.emit(path, success)
            else:
                self.processing_finished.emit(kind, success)
            if self._close_pending:
                self._close_pending = False
                self.close()

    def _start_file_load(self, file_path, is_processed=False, image=False):
        # Cancel BEFORE rejecting: ignored requests also supersede pending clicks.
        self.processed_files_widget.cancel_pending_load()
        if self._busy():
            return False
        processor = FileDataProcessor()
        processor.max_data_channels = self.data_processor.max_data_channels
        # Legacy files without rate metadata retained the previous rate.
        processor.sampling_rate = self.data_processor.sampling_rate
        processor._update_processors_sampling_rate()

        def work():
            return load_image(file_path) if image else processor.load_file(file_path)

        def apply(result):
            success, data, info = result
            if not success:
                raise RuntimeError(f"Cannot load file: {info.get('Error', 'Unknown error')}")
            if image:
                self._apply_image(file_path, data, info)
            else:
                self.data_processor = processor
                self._apply_timeseries(file_path, data, info, is_processed)
            return True

        return self._start_job("load", work, apply,
                               f"Loading {os.path.basename(file_path)}…", file_path)

    def _apply_image(self, file_path, image_data, info):
        self.current_file_path = file_path
        self.processed_data = None
        self.data_processor.current_data = None
        self.visualizer.data = None
        self.visualizer.original_data = None
        self.visualizer.current_time_axis = None
        self._set_view_mode("image")
        self.image_viewer.set_image(image_data, title=os.path.basename(file_path))
        self.details_tab.update_info(info)
        self.notes_tab.load_file_note(file_path)
        self.statusBar.showMessage(
            f"Loaded image: {os.path.basename(file_path)} ({image_data.width}×{image_data.height})")
        self._update_data_ui(data_replaced=True)

    def _load_timeseries_file(self, file_path, is_processed=False):
        """True means accepted; load_finished reports completion on the GUI thread."""
        return self._start_file_load(file_path, is_processed)

    def _apply_timeseries(self, file_path, data, info, is_processed):
        self.current_file_path = file_path
        self._current_is_processed = bool(is_processed)
        self._set_view_mode("timeseries")
        self.processed_data = data if is_processed else None

        self.details_tab.update_info(info)

        rate_input = self.viz_controls_tab.sampling_rate_input
        sampling_rate = rate_input.value()
        if "Sampling Rate" in info:
            # The next plot uses the new file. Avoid redrawing the previous one.
            blocked = rate_input.blockSignals(True)
            sampling_rate = self.data_processor.sampling_rate
            rate_input.setValue(sampling_rate)
            rate_input.blockSignals(blocked)

        if isinstance(data, dict):
            signals = [name for name in data if name.lower() != "time"] or list(data)
            available = signals
            defaults = signals
            if isinstance(data, LdaRecording):
                available = [*signals, *data.positions]
                defaults = signals[:2]
            preferences = self.config_manager.config.get("channel_visibility", {})
            if not isinstance(preferences, dict):
                preferences = {}
            saved = [name for name in self._saved_visible_channels() if name in available]
            fallback = saved or defaults
            selected = [name for name in available
                        if (preferences.get(self._visibility_key(data, name))
                            if type(preferences.get(self._visibility_key(data, name))) is bool
                            else name in fallback)] or defaults
            self.viz_controls_tab.selected_channels = selected.copy()
            self.visualizer.visible_channels = selected
        else:
            self.viz_controls_tab.selected_channels = []
            self.visualizer.visible_channels = []

        title = os.path.basename(file_path) + (" (Processed)" if is_processed else "")
        self.visualizer.plot_data(
            data,
            title=title,
            sampling_rate=sampling_rate
        )
        self.update_channel_selector(data)

        if not is_processed:
            self.notes_tab.load_file_note(file_path)
        self.statusBar.showMessage(f"Loaded file: {os.path.basename(file_path)}")
        self._update_data_ui(data_replaced=True)
        return True
    
    def configure_subplot_heights(self):
        """配置子图高度"""
        if not hasattr(self, 'visualizer') or not self.visualizer.data:
            QMessageBox.information(self, "Information", "Please load data first")
            return
        
        # Get current heights
        current_heights = self.visualizer.get_subplot_heights()
        
        # Get channel names
        channels = []
        if isinstance(self.visualizer.data, dict):
            channels = [ch for ch in self.visualizer.data.keys() if ch.lower() != "time"]
        elif isinstance(self.visualizer.data, np.ndarray) and self.visualizer.data.ndim == 2:
            channels = [f"Channel {i+1}" for i in range(self.visualizer.data.shape[1])]
        
        if not channels:
            QMessageBox.information(self, "Information", "No channels to configure")
            return
        
        # Create dialog
        dialog = QDialog(self)
        dialog.setWindowTitle("Configure Subplot Heights")
        dialog.setStyleSheet(self.styleSheet())
        layout = QVBoxLayout(dialog)
        
        # Create form layout for height inputs
        form_layout = QFormLayout()
        form_layout.setContentsMargins(20, 20, 20, 20)  # 添加边距
        form_layout.setSpacing(12)  # 增加间距
        height_widgets = {}
        
        hint = QLabel("Relative height of each plot. You can also drag the gap\n"
                      "between two plots on the main view.")
        hint.setStyleSheet("color: #6b7480;")
        form_layout.addRow(hint)
        for channel in channels:
            # 拖动分隔条得到的是小数比例，因此用 QDoubleSpinBox
            spin = QDoubleSpinBox()
            spin.setRange(0.1, 10.0)
            spin.setDecimals(2)
            spin.setSingleStep(0.25)
            spin.setValue(float(current_heights.get(channel, 1)))
            form_layout.addRow(channel + ":", spin)
            height_widgets[channel] = spin
        
        layout.addLayout(form_layout)
        
        # Add buttons
        button_box = QHBoxLayout()
        button_box.setContentsMargins(20, 20, 20, 20)  # 添加边距
        apply_button = QPushButton("Apply")
        apply_button.setIcon(QIcon.fromTheme("dialog-ok"))
        apply_button.setMinimumWidth(120)
        cancel_button = QPushButton("Cancel")
        cancel_button.setIcon(QIcon.fromTheme("dialog-cancel"))
        cancel_button.setMinimumWidth(120)
        
        apply_button.clicked.connect(dialog.accept)
        cancel_button.clicked.connect(dialog.reject)
        
        button_box.addWidget(apply_button)
        button_box.addWidget(cancel_button)
        layout.addLayout(button_box)
        
        # Show dialog
        if dialog.exec():
            # Apply new heights
            for channel, widget in height_widgets.items():
                self.visualizer.set_subplot_height(channel, widget.value())
            
            # 只调整子图布局，不重新绘制（保留当前缩放范围）
            if not self.visualizer.apply_subplot_heights():
                self.visualizer.plot_data(
                    self.visualizer.original_data,
                    title=self.visualizer.current_title,
                    sampling_rate=self.visualizer.sampling_rate
                )
            
            # 更新状态栏
            self.statusBar.showMessage("Subplot heights updated")

        # 调整对话框大小
        dialog.resize(400, 300)  # 增加对话框尺寸，使内容更清晰
    
    def on_processed_file_selected(self, item):
        """处理后文件选中处理"""
        file_path = self.processed_files_widget.file_paths.get(item.text())
        if file_path:
            self._load_timeseries_file(file_path, is_processed=True)
    
    def process_data(self):
        """Capture UI inputs on the GUI thread, calculate in the worker."""
        return self._start_processing(preview=False)

    def preview_filter_comparison(self):
        """预览并对比滤波前后的差异（弹出 FilterComparisonDialog）"""
        return self._start_processing(preview=True)

    def _start_processing(self, preview):
        if self._busy():
            return False
        if not self.current_file_path or self.data_processor.current_data is None:
            QMessageBox.warning(self, "Error", "Please select and load a file first")
            return
            
        operation = self.processing_tab.current_operation
        if not operation:
            QMessageBox.warning(self, "Error", "Please select a processing operation")
            return
            
        params = self.processing_tab.get_parameters()
        if params is None:
            QMessageBox.warning(self, "Error", "Invalid parameters")
            return
            
        params["sampling_rate"] = self.viz_controls_tab.sampling_rate_input.value()
        
        current_time_axis = None
        if hasattr(self.visualizer, 'get_current_time_axis'):
            current_time_axis = self.visualizer.get_current_time_axis()
            
        raw_data = self.data_processor.current_data
        # Own algorithm instances; input arrays are shared for read-only use.
        processor = FileDataProcessor()
        processor.current_data = raw_data
        processor.sampling_rate = self.data_processor.sampling_rate
        processor._update_processors_sampling_rate()

        def work():
            return processor.process_data(operation, params, current_time_axis)

        def apply(result):
            success, processed_data, message = result
            if not success:
                raise RuntimeError(message)
            if preview:
                from gui.components.filter_comparison_dialog import FilterComparisonDialog
                dialog = FilterComparisonDialog(
                    original_data=raw_data, filtered_data=processed_data,
                    sampling_rate=params["sampling_rate"], time_axis=current_time_axis,
                    parent=self)
                self.statusBar.showMessage("Preview ready")
                if not dialog.exec():
                    return True
            self._apply_processed_result(operation, processed_data, message, show_info_dialog=False)
            return True

        kind = "preview" if preview else "process"
        return self._start_job(kind, work, apply, "Preparing preview…" if preview else "Processing…")

    def _apply_processed_result(self, operation, processed_data, message, show_info_dialog=True):
        """应用处理结果到主窗口和可视化器"""
        # 处理后新增的数据通道（例如 Conductance）默认显示出来
        previous = self.data_processor.current_data
        if isinstance(processed_data, dict) and isinstance(previous, dict):
            new_channels = [k for k in processed_data
                            if k not in previous and str(k).lower() != "time"]
            if new_channels and self.visualizer.visible_channels:
                for ch in new_channels:
                    if ch not in self.visualizer.visible_channels:
                        self.visualizer.visible_channels.append(ch)
                selected = self.viz_controls_tab.selected_channels
                self.viz_controls_tab.selected_channels = selected + [
                    ch for ch in new_channels if ch not in selected]
        
        self.processed_data = processed_data
        self.data_processor.current_data = processed_data
        
        # Get operation display name (English)
        operation_display = operation
        for eng, ch in self.processing_tab.operation_mappings.items():
            if ch == operation:
                operation_display = eng
                break
        
        # 可视化处理后数据
        self.visualizer.plot_data(
            processed_data, 
            title=f"{os.path.basename(self.current_file_path)} (After {operation_display})",
            sampling_rate=self.viz_controls_tab.sampling_rate_input.value()
        )
        
        self.update_channel_selector(processed_data)
        
        if operation == "Conductance":
            self.statusBar.showMessage(message)
        else:
            self.statusBar.showMessage(f"Processing complete: {operation_display}")
        
        # 自动建议保存文件名（仅当输入框为空时填入，不覆盖用户自定义内容）
        base_name = os.path.splitext(os.path.basename(self.current_file_path))[0]
        op_short = operation_display.lower().replace(" ", "_").replace("-", "_")
        suggested_name = f"{base_name}_{op_short}"
        self.processing_tab.set_default_filename(suggested_name)
        self._update_data_ui(data_replaced=True)
    
    def save_processed_data(self):
        """保存处理后数据"""
        if self._busy():
            return
        if self.processed_data is None:
            QMessageBox.warning(self, "Error", "No processed data to save")
            return

        # 默认保存目录
        default_dir = self.current_folder

        # Read the filename entered in the Process tab.
        filename = self.processing_tab.get_output_filename()

        if not filename:
            # Fill the suggested name and continue this same save operation.
            file_count = len([f for f in os.listdir(default_dir)
                              if f.startswith("proc_") and f.endswith(".h5")])
            suggested = f"proc_{file_count:04d}"
            self.processing_tab.set_default_filename(suggested)
            filename = suggested

        # 确保文件名没有扩展名冲突
        if filename.endswith(".h5"):
            filename = filename[:-3]

        # ── 只选保存目录（无输入框，无 macOS IME bug）────────────────────
        save_dir = QFileDialog.getExistingDirectory(
            self, "Select Save Directory", default_dir
        )

        if not save_dir:
            return  # 用户取消

        save_path = os.path.join(save_dir, filename + ".h5")

        # 如果文件已存在，询问是否覆盖
        if os.path.exists(save_path):
            reply = QMessageBox.question(
                self, "File Exists",
                f'"{filename}.h5" already exists in the selected folder.\nOverwrite it?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        # Update processor sampling rate with current UI value
        self.data_processor.sampling_rate = self.viz_controls_tab.sampling_rate_input.value()

        success, message = self.data_processor.save_processed_data(
            self.processed_data, save_path)

        if success:
            # 添加到处理后文件列表
            self.processed_files_widget.add_file(save_path)

            # 清空文件名输入框，方便下次重新命名
            self.processing_tab.filename_input.clear()

            # 更新状态栏
            self.statusBar.showMessage(f"File saved: {os.path.basename(save_path)}")
        else:
            QMessageBox.warning(self, "Error", message)

    
    def scan_processed_files(self):
        """扫描处理后文件夹"""
        # 清空当前列表
        self.processed_files_widget.files_list.clear()
        self.processed_files_widget.file_paths = {}
        
        # 扫描当前文件夹中的h5文件
        h5_files = [f for f in os.listdir(self.current_folder) if f.endswith(".h5")]
        
        for file_name in h5_files:
            file_path = os.path.join(self.current_folder, file_name)
            self.processed_files_widget.add_file(file_path)
            
    def open_psd_analyzer(self):
        """打开PSD分析器"""
        if self._busy():
            return
        if self._raise_analysis_window('psd'):
            return
        sampling_rate = self.viz_controls_tab.sampling_rate_input.value()
        
        if self.visualizer.data is not None:
            # 使用主界面当前的数据（已包含处理结果）
            name = os.path.basename(self.current_file_path) if self.current_file_path else "Current data"
            dialog = PSDAnalyzerDialog(self, title=f"PSD Analyzer - {name}")
            if not dialog.set_data(self._analysis_data(), sampling_rate, name):
                QMessageBox.warning(self, "Error", "The current data has no channel that can be analyzed")
                dialog.deleteLater()
                return
        else:
            # 还没有载入数据：打开空窗口，由用户在窗口内选择文件
            dialog = PSDAnalyzerDialog(self)
        
        self._show_analysis_window('psd', dialog)

    def on_auto_y_toggled(self, enabled):
        """开启/关闭自动 Y 轴范围，并记住该设置"""
        self.visualizer.set_auto_y(enabled)
        self.config_manager.update_config('auto_y', bool(enabled))
        self.statusBar.showMessage(
            "Auto Y: on" if enabled else "Auto Y: off (Y range stays where you set it)", 3000)

    def on_limit_channels_toggled(self, enabled):
        """开启/关闭默认只读前两个数据通道，并在安全条件下立即重载当前文件"""
        limit_two = bool(enabled)
        self.data_processor.max_data_channels = 2 if limit_two else None
        self.config_manager.update_config('limit_two_channels', limit_two)

        has_unsaved_processing = (self.processed_data is not None and not self._current_is_processed)
        if (
            self._view_mode == "timeseries"
            and self.current_file_path
            and os.path.isfile(self.current_file_path)
            and not has_unsaved_processing
        ):
            self._load_timeseries_file(self.current_file_path, is_processed=self._current_is_processed)
            return

        self.statusBar.showMessage(
            "Channel limit: first 2 data channels (applies on next file load)"
            if limit_two
            else "Channel limit: all channels (applies on next file load)",
            3000,
        )
    
    def toggle_sync_mode(self, state):
        """切换同步/手动模式"""
        if hasattr(self, 'visualizer'):
            # Qt.CheckState.Checked 对应值为 2
            is_sync = (state == 2)
            self.visualizer.set_sync_mode(is_sync)
            
            # 如果有数据，刷新显示
            if hasattr(self.visualizer, 'original_data') and self.visualizer.original_data is not None:
                # 获取当前标题
                current_title = self.visualizer.fig._suptitle.get_text() \
                    if hasattr(self.visualizer.fig, "_suptitle") and self.visualizer.fig._suptitle else "Data"
                
                # 重绘图表保持当前标题并应用当前通道选择
                self.visualizer.plot_data(
                    self.visualizer.original_data,
                    title=current_title,
                    sampling_rate=self.visualizer.sampling_rate,
                    channels_to_plot=self.visualizer.visible_channels
                )
    
    def update_channel_selector(self, data):
        """更新处理标签页的通道选择器"""
        # 清空当前选项
        self.processing_tab.channel_combo.clear()
        
        # 始终添加"All Channels"选项
        self.processing_tab.channel_combo.addItem("All Channels")
        
        channels = []
        
        # 获取通道名称
        if isinstance(data, LdaRecording):
            channels = [name for name in data if name != "Time"]
        elif isinstance(data, dict):
            # 如果数据是字典，则直接使用键作为通道名
            channels = list(data.keys())
        elif isinstance(data, np.ndarray) and data.ndim == 2:
            # 如果数据是二维数组，使用"Channel N"形式
            channels = [f"Channel {i+1}" for i in range(data.shape[1])]
        
        # 添加所有通道到下拉菜单
        for channel in channels:
            self.processing_tab.channel_combo.addItem(channel)
        
        # 通道变了：Conductance 的电流/电压下拉框需要按新数据重建
        self.processing_tab.set_channel_data(data)
        self.processing_tab.refresh_channel_dependent_params()
    
    @staticmethod
    def _visibility_key(data, name):
        if isinstance(data, LdaRecording):
            # The same LDA channel can be recorded in pA or nA.
            return "lda/" + name.rsplit(" (", 1)[0]
        return "trace/" + name

    def _remember_channel_selection(self):
        tab = self.viz_controls_tab
        selected = {item.text() for item in tab.channel_list.selectedItems()}
        data = self.visualizer.original_data
        if not selected or not isinstance(data, dict):
            return
        tab.selected_channels = [name for name in tab.available_channels if name in selected]
        saved_preferences = self.config_manager.config.get("channel_visibility", {})
        preferences = dict(saved_preferences) if isinstance(saved_preferences, dict) else {}
        for name in tab.available_channels:
            preferences[self._visibility_key(data, name)] = name in selected
        self.config_manager.update_config("channel_visibility", preferences)

    def apply_channel_selection(self, selected_channels):
        """应用通道选择更改"""
        if hasattr(self, 'visualizer'):
            self.visualizer.set_visible_channels(selected_channels)
            
            # 更新状态栏
            if selected_channels:
                channel_str = ", ".join(selected_channels) if len(selected_channels) <= 3 else \
                              f"{len(selected_channels)} channels"
                self.statusBar.showMessage(f"Displaying channels: {channel_str}", 3000)

    def _analysis_data(self):
        """传给各分析对话框的数据：去掉 "Time" 时间轴通道，只保留真正的数据通道"""
        data = self.visualizer.data
        original = self.visualizer.original_data
        if isinstance(original, LdaRecording):
            signals = {k: v for k, v in data.items() if k in original and k != "Time"}
            return original.with_signals(signals)
        if isinstance(data, dict):
            channels = {k: v for k, v in data.items() if str(k).lower() != "time"}
            if channels:
                return channels
        return data
    
    def open_curve_fitter(self):
        """打开曲线拟合工具"""
        if self._busy():
            return
        if self._raise_analysis_window('curve_fit'):
            return
        # 创建拟合对话框（不强制要求已加载数据——用户可通过文件浏览器选择文件）
        dialog = SimpleFitterDialog(self, initial_folder=self.current_folder)
        
        # 如果主窗口已有数据，自动传入
        if hasattr(self.visualizer, 'data') and self.visualizer.data is not None:
            dialog.set_data(self._analysis_data())
            dialog.set_source_name(os.path.basename(self.current_file_path) if self.current_file_path else 'Current data')
        
        # 显示对话框
        self._show_analysis_window('curve_fit', dialog)
        
    def open_spikes_detector(self):
        """打开峰值检测器"""
        if self._busy():
            return
        # 检查是否有加载的数据
        if not hasattr(self.visualizer, 'data') or self.visualizer.data is None:
            QMessageBox.warning(self, "Error", "Please load data first")
            return

        # Routing depends on the source file format, including processed views.
        path = getattr(self, 'current_file_path', None)
        if _uses_spikes_workbench(path):
            self._open_spikes_workbench(path)
            return
        self._open_classic_spikes_detector()

    def _open_spikes_workbench(self, path):
        """打开 NPA4 的新 Spikes Detector 窗口并载入当前文件"""
        from gui.components.spikes_detector import SpikesWorkbench

        if getattr(self, 'spikes_workbench', None) is None:
            self.spikes_workbench = SpikesWorkbench(self, config=self.config_manager)
            self.spikes_workbench.classic_requested.connect(self._open_classic_spikes_detector)
        self.spikes_workbench.show()
        self.spikes_workbench.raise_()
        self.spikes_workbench.activateWindow()
        self.spikes_workbench.open_file(path)

    def _open_classic_spikes_detector(self):
        """打开旧版四标签页的峰值检测器（用主窗口内存里的数据）"""
        # 导入峰值检测器组件
        from gui.components.spikes_detector import SpikesDetectorDialog
        
        # 如果对话框已存在，则显示并激活它，同时更新数据
        if hasattr(self, 'spikes_detector_dialog') and self.spikes_detector_dialog is not None:
            # 更新数据（以防用户加载了新文件）并传递文件路径
            self.spikes_detector_dialog.set_data(
                self._analysis_data(), 
                self.visualizer.sampling_rate,
                source_file_path=self.current_file_path
            )
            self.spikes_detector_dialog.show()
            self.spikes_detector_dialog.raise_()
            self.spikes_detector_dialog.activateWindow()
        else:
            # 创建新的峰值检测器对话框
            self.spikes_detector_dialog = SpikesDetectorDialog(self)
            
            # 设置数据、采样率和文件路径
            self.spikes_detector_dialog.set_data(
                self._analysis_data(), 
                self.visualizer.sampling_rate,
                source_file_path=self.current_file_path
            )
            
            # 显示为非模态对话框（允许与其他窗口交互）
            self.spikes_detector_dialog.show()
    
    def open_histogram(self):
        """打开直方图分析工具"""
        if self._busy():
            return
        # 检查是否有加载的数据
        if not hasattr(self.visualizer, 'data') or self.visualizer.data is None:
            QMessageBox.warning(self, "Error", "Please load data first")
            return
            
        # 如果对话框已存在，则显示并激活它，同时更新数据
        if hasattr(self, 'histogram_dialog') and self.histogram_dialog is not None:
            self.histogram_dialog.set_data(self._analysis_data(), self.visualizer.sampling_rate)
            self.histogram_dialog.show()
            self.histogram_dialog.raise_()
            self.histogram_dialog.activateWindow()
        else:
            self.histogram_dialog = HistogramDialog(self)
            self.histogram_dialog.set_data(self._analysis_data(), self.visualizer.sampling_rate)
            self.histogram_dialog.show()
            self.histogram_dialog.raise_()
            self.histogram_dialog.activateWindow()
    
    def show_help(self):
        from gui.help_content import show_navigation_help
        show_navigation_help(self)
