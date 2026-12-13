#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
主窗口UI组件
"""

import logging
import os
import json
import secrets
import sys
import subprocess
from copy import deepcopy
import numpy as np

from PyQt6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
                            QTabWidget, QLabel, QLineEdit, QPushButton, QFileDialog, 
                            QListWidget, QListWidgetItem, QSplitter, QMessageBox,
                            QApplication, QStatusBar, QInputDialog, QTextEdit, QPlainTextEdit, QAbstractSpinBox,
                            QMenu, QSizePolicy, QFrame, QFileIconProvider, QStyle,
                            QScrollArea, QStackedWidget, QProgressDialog)
from PyQt6.QtGui import QFont, QIcon, QAction, QPainter, QPixmap, QColor, QPen
# 导入样式
from gui.styles import (app_style, main_window_style, STATUS_BAR_STYLE,
                        PREVIEW_VERSION_STYLE, UI, GAP, empty_state)
from gui import APP_VERSION, APP_STAGE
from PyQt6.QtCore import Qt, QDir, QSize, QFileInfo, QTimer, QPointF, pyqtSignal, QEvent, QThreadPool
from gui.channel_units import ChannelUnitsDialog
from gui.background_job import BackgroundJob

from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar

from core import result_events
from core.processing_ops import ProcessingOp
from core.calibration import (apply_calibration, calibration, rebind_conductance,
                              uses_legacy_voltage_gain, validate_conductance)
from core.data_context import DataContext
from core.file_channels import file_id, record_names, validate_names
from gui.record_sync import ChannelRecords, PendingFields
from core.data_processor import FileDataProcessor
from core.processing_chain import run_chain
from core.provenance import LOADED_TOO_LARGE
from core.source_verification import SourceVerification, loaded_data_too_large
from core.loaders.common import _is_time_channel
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

# 配置日志
logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


def _detect_release_branch():
    """Best-effort startup probe, independent of the launch working directory."""
    try:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        # Don't inherit a containing repository's branch in unpacked releases.
        if not os.path.exists(os.path.join(root, '.git')):
            return None
        result = subprocess.run(
            ['git', 'rev-parse', '--abbrev-ref', 'HEAD'],
            cwd=root,
            capture_output=True, text=True, timeout=1,
        )
        if result.returncode != 0:
            return None
        branch = result.stdout.strip()
        return branch if branch and branch != 'HEAD' else None
    except Exception:
        return None


def _reload_stamp(path):
    """Invalidate session-only edits if the file changed across a View reload.

    Never used to look up or persist records. Those require a verified digest.
    """
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _uses_spikes_workbench(path):
    """One routing predicate for the existing entry and its visible label."""
    try:
        from core.analysis import lda_file
        return bool(path) and lda_file.is_lda_tdms(path)
    except Exception:
        return False


class _StatusBar(QStatusBar):
    """Return to the file summary unless a running task requests no timeout."""
    def __init__(self, parent):
        super().__init__(parent)
        self.record_notice = ""
        self._other_files = {}
        self._save_message = ""
        self.messageChanged.connect(self._restore_notice)

    @property
    def _notices(self):
        return " · ".join(filter(None, (self.record_notice, *self._other_files.values())))

    def report_other_file(self, key, message):
        self._other_files[key] = message
        self._refresh_notices()

    def clear_record_notices(self):
        self._other_files.clear()
        self.set_record_notice("")
        self.clearMessage()

    def _restore_notice(self, message):
        if not message:
            self._save_message = ""
            if self._notices:
                super().showMessage(self._notices, 0)

    def set_record_notice(self, notice):
        if self.record_notice != notice:
            self.record_notice = notice
            self._refresh_notices()

    def _refresh_notices(self):
        if self._save_message:
            self.show_saved(self._save_message)
        else:
            super().showMessage(self._notices, 0)

    def show_saved(self, message, record_status=""):
        # Late verification can finish during a modal save or just after it.
        # Keep the success confirmation when replacing the pending status.
        self._save_message = message
        parts = (message, record_status, self._notices)
        super().showMessage(" · ".join(part for part in parts if part), 3000)

    def show_record_status(self, status):
        if self._save_message:
            self.show_saved(self._save_message, status)
        elif status:
            self.showMessage(status)

    def showMessage(self, message, timeout=3000):
        self._save_message = ""
        if self._notices and self._notices not in message:
            message += " · " + self._notices
        super().showMessage(message, timeout)


class FileExplorerApp(QMainWindow):
    """主应用窗口"""
    load_finished = pyqtSignal(str, bool)
    processing_finished = pyqtSignal(str, bool)

    def closeEvent(self, event):
        """Window closing event - save configuration and clean up threads"""
        if self.processed_files_widget is not None:
            self.processed_files_widget.cancel_pending_load()
        if self._job is not None:
            self._close_pending = True
            self.statusBar.showMessage("Waiting for background task to finish before closing…", 0)
            event.ignore()
            return
        if self._window_configured and not self._exit_approved:
            if self._draft or (not self.channel_records.busy and self.channel_records.pending_files):
                if not self._ask_record_exit():
                    self._closing_records = False
                    event.ignore()
                    return
        self._discard_verification()
        if self._window_configured and self.channel_records.busy:
            event.ignore()
            if not self._closing_records:
                self._closing_records = True
                self.statusBar.showMessage("Waiting for channel records…", 0)
                if not self._exit_approved:
                    self._record_close_timer.start(5000)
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
        # Before assembly the file list can outlive the Python window attributes.
        if not self._ui_ready and hasattr(self, 'file_list'):
            self.file_list.removeEventFilter(self)
        # Interrupted construction must not overwrite settings with unrestored defaults.
        if self._window_configured:
            self.config_manager.update_config('window_size', [self.width(), self.height()])
        if self._panels_assembled:
            self.config_manager.update_config('splitter_sizes', self.splitter.sizes())
        
        # Save right splitter sizes (for Processed Files vs Tabs ratio)
        if self._right_sizes is not None:
            self._right_sizes[self.processed_files_widget.files_list.count() == 0] = self.right_splitter.sizes()
            self.config_manager.update_config('right_splitter_sizes', self._right_sizes[False])
            self.config_manager.update_config('empty_right_splitter_sizes', self._right_sizes[True])
        
        # Save sampling rate
        if self._view_settings_restored:
            self.config_manager.update_config('sampling_rate', self.viz_controls_tab.sampling_rate_input.value())
        
        # Force release any resources that might be used by pandas or other libraries
        try:
            import gc
            gc.collect()  # 强制进行垃圾回收
            
            # 清理资源
            if self.data_processor is not None:
                self.data_processor.replace_data(None)
            self._source_data = self._calibrated_source = None
            if self.visualizer is not None:
                self.visualizer.current_time_axis = None

            if self.image_viewer is not None:
                self.image_viewer.clear()
            self.current_file_path = None
            if self._ui_ready:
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
                except RuntimeError:
                    # Shutdown only waits briefly; a thread that cannot be joined can be skipped.
                    pass
        except Exception as e:
            logger.error("Window cleanup failed (%s)", type(e).__name__)
        
        event.accept()
        
    def _ask_record_exit(self):
        records = self.channel_records
        if records.busy and not self._draft:
            heading = "Records are still being written. Quit anyway?"
        else:
            heading = "Unconfirmed channel edits will be lost. Quit anyway?"
        lines = [heading]
        if self._draft:
            source = os.path.basename(self.current_file_path)
            lines.append(f"File check for {source} has not finished. Channel edits will be lost "
                         f"unless you wait: {self._draft.describe()}")
        lines.extend(records.pending_descriptions())
        if records.busy:
            lines.append("NPA will try to save locally. Rejected or unwritten edits will be lost.")
        buttons = QMessageBox.StandardButton
        self._asking_record_exit = True
        try:
            answer = QMessageBox.question(self, "Channel records", "\n".join(lines),
                                          buttons.Yes | buttons.No, buttons.No)
        finally:
            self._asking_record_exit = False
        if answer == buttons.Yes:
            self._exit_approved = True
            self._discard_verification()
            self._draft = PendingFields()
            records.finish_locally()
        return self._exit_approved

    def _confirm_record_exit(self):
        if self.channel_records.busy:
            self._ask_record_exit()
        if not self.channel_records.busy:
            self.close()
        elif not self._exit_approved:
            self._record_close_timer.start(5000)

    def __init__(self, *, start_dir=None, title=""):
        super(FileExplorerApp, self).__init__()
        self._start_dir = start_dir
        self._title_suffix = f" · {title}" if title else ""
        self._window_configured = False
        self._panels_assembled = False
        self._view_settings_restored = False
        self._ui_ready = False
        self.processed_files_widget = None
        self.data_processor = None
        self.visualizer = None
        self._right_sizes = None
        self.right_splitter = None
        self.image_viewer = None
        self.recent_folders_menu = None
        self._view_mode = None
        self._job = None
        self._closing_records = self._asking_record_exit = self._exit_approved = False
        self._draft = PendingFields()
        self._record_close_timer = QTimer(self)
        self._record_close_timer.setSingleShot(True)
        self._record_close_timer.timeout.connect(self._confirm_record_exit)
        self._review_due = False
        self._close_pending = False
        self._verification = None
        self._verification_dialog = None
        self._verification_timer = QTimer(self)
        self._verification_timer.timeout.connect(self._finish_verification)
        self._analysis_windows = {}
        self.setAcceptDrops(True)

        self._configure_window()
        self._window_configured = True
        self._build_main_layout()
        self._build_file_browser()
        self._build_tabs()
        self._build_visualization()
        self._build_right_panel()
        self._assemble_panels()
        self._panels_assembled = True

        # 设置文件读取通道上限
        limit_two = bool(self.config_manager.config.get('limit_two_channels', True))
        self.data_processor.max_data_channels = 2 if limit_two else None

        # 扫描处理文件夹
        self.scan_processed_files()

        # 连接事件处理函数
        self.connect_signals()
        self._build_status_bar()
        self._restore_view_settings()
        self._view_settings_restored = True
        self.setup_menu_bar()
        QApplication.instance().focusChanged.connect(self._sync_undo_action)
        self._sync_undo_action()
        self._update_data_ui()
        self._ui_ready = True
        self._warn_legacy_voltage_gain()

    def _warn_legacy_voltage_gain(self):
        # The older application still reads this key from the shared config.
        config = self.config_manager.config
        try:
            gain = float(config.get("voltage_gain", 1))
        except (TypeError, ValueError, OverflowError):
            return
        key = "acknowledged_legacy_voltage_gain"
        if not np.isfinite(gain) or gain <= 0 or gain == 1 or config.get(key) == gain:
            return
        reply = QMessageBox.warning(
            self, "Channel Calibration",
            f"Legacy Voltage gain = {gain:g} no longer applies in this version.\n"
            "Conductance and Curve Fit now use voltage without dividing it by that value.\n"
            f"For the same units, the old divisor {gain:g} corresponds to a multiplier of {1/gain:g}. "
            "Set it for the voltage channel in View → Channel Calibration…")
        if reply == QMessageBox.StandardButton.Ok:
            self.config_manager.update_config(key, gain)

    def _configure_window(self):
        # 创建配置管理器
        self.config_manager = ConfigManager()
        self.channel_records = ChannelRecords(self, self.config_manager.config.get("records_sync_folder"))
        self.channel_records.submitted.connect(self._record_submitted)
        self.channel_records.finished.connect(self._records_synced)
        self._saving = self._editing_channels = False
        self._last_record_warning = ""
        self._display_names = {}
        self._record_id = self._reload_key = None
        self._session_revision = 0
        self._record_ready = False
        
        # 设置应用图标
        self.setWindowIcon(QIcon.fromTheme("accessories-text-editor", QIcon.fromTheme("text-x-generic")))
        
        # 设置窗口标题和大小
        self.setWindowTitle("NPA")
        self.resize(*self._restored_window_size())
        
        # 应用全局样式（对话框沿用）；主界面自己的样式加在中央区域上
        self.setStyleSheet(app_style())

    def _build_main_layout(self):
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

    def _build_file_browser(self):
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
        self.current_folder = self._start_dir or self.get_initial_folder()
        self.folder_path.setText(self.current_folder)
        # 加载当前文件夹内容
        self.load_folder_contents(self.current_folder)
        
        self.left_layout.addLayout(files_header)
        self.left_layout.addWidget(self.folder_path)
        self.left_layout.addWidget(self.file_list, 1)  # 文件列表占据全部剩余空间

    def _build_tabs(self):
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
        self.viz_controls_tab.calibration_button.clicked.connect(self.edit_channel_units)
        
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

    def _build_visualization(self):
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
        self.data_processor = FileDataProcessor()
        self.visualizer = DataVisualizer(
            self.plot_card, data_source=lambda: self.data_processor.current_data)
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
        self.empty_state = empty_state(
            "Open a folder, then select a file to view its data.",
            title="No file loaded", action=("Open Folder", self.browse_folder),
        )
        self.center_stack.addWidget(self.empty_state)
        self.center_stack.setCurrentWidget(self.empty_state)
        self.unit_banner = QPushButton()
        self.unit_banner.clicked.connect(self.edit_channel_units)
        plot_card_layout.addWidget(self.unit_banner)
        plot_card_layout.addWidget(self.center_stack, 1)
        
        # Retain the hidden title for existing integrations.
        self.visualization_title = QLabel("Data Visualization")
        self.visualization_title.setVisible(False)

        # The inactive image controls must not set the minimum window width.
        self.header_stack = QStackedWidget()
        self.header_stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.header_stack.addWidget(self.toolbar)
        self.header_stack.addWidget(self.image_viewer.toolbar)
        self.toolbar_layout.addWidget(self.header_stack, 1)
        self.center_layout.addWidget(self.plot_card, 1)  # 可视化区域占据全部剩余空间
        self._view_mode = "timeseries"
        self._current_is_processed = False
        self._source_data = self._calibrated_source = None
        self._local_units = {}
        self._calibration = {}
        self.processing_steps = []

    def _build_right_panel(self):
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
        
        # Remember the user's preferred height separately for empty and populated lists.
        self._right_sizes = {
            True: self._saved_sizes('empty_right_splitter_sizes', 2),
            False: self._saved_sizes('right_splitter_sizes', 2),
        }
        self.right_splitter.setSizes(self._right_sizes[True])
        self.processed_files_widget.empty_changed.connect(self._resize_processed_files)
        self.right_splitter.setStretchFactor(0, 0)
        self.right_splitter.setStretchFactor(1, 1)
        
        # 将分割器添加到右侧布局
        self.right_layout.addWidget(self.right_splitter)

    def _assemble_panels(self):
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

    def _build_status_bar(self):
        # 创建状态栏
        self.statusBar = _StatusBar(self)
        self.setStatusBar(self.statusBar)
        
        self.statusBar.setStyleSheet(STATUS_BAR_STYLE)
        self.statusBar.setSizeGripEnabled(False)
        
        # 状态栏右侧固定显示版本
        branch = _detect_release_branch()
        version_text = f"NPA v{APP_VERSION}"
        preview = branch and branch not in ('main', 'stable')
        if branch == 'stable':
            version_text += f" · Stable {APP_STAGE}"
        elif preview:
            version_text += f" · Test {APP_STAGE}"
        version_label = QLabel(version_text)
        if preview:
            version_label.setStyleSheet(PREVIEW_VERSION_STYLE)
        self.statusBar.addPermanentWidget(version_label)
        
        self.file_summary = QLabel()
        self.file_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.file_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.statusBar.addWidget(self.file_summary, 1)

    def _restore_view_settings(self):
        # 当前选中的文件路径
        self.current_file_path = None

        rate_input = self.viz_controls_tab.sampling_rate_input
        rate = self.config_manager.config.get('sampling_rate')
        if (type(rate) in (int, float)
                and rate_input.minimum() <= rate <= rate_input.maximum()):
            rate_input.setValue(rate)
        self.visualizer.set_sampling_rate(rate_input.value())
        channels = self._saved_visible_channels()
        self.visualizer.visible_channels = channels.copy()
        self.viz_controls_tab.selected_channels = channels.copy()

    def setup_menu_bar(self):
        return setup_menu_bar(self)

    def show_about(self):
        return show_about(self)

    def _update_file_summary(self):
        name = os.path.basename(self.current_file_path) if self.current_file_path else None
        text = name or "No file loaded"
        if name and self._view_mode == "timeseries":
            rate = self.viz_controls_tab.sampling_rate_input.value()
            text += f"  ·  {rate:.8g} Hz"
        self.file_summary.setText(text)
        self.file_summary.setToolTip(text)

    def _update_data_ui(self, data_replaced=False):
        """Keep file-dependent titles, tool entries and empty state in sync."""
        self._update_file_summary()
        path = self.current_file_path
        name = os.path.basename(path) if path else None
        self.setWindowTitle((f"NPA - {name}" if name else "NPA") + self._title_suffix)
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
        channels = self.visualizer.channel_infos if not is_image and self.visualizer.data is not None else {}
        self.units_action.setEnabled(bool(channels))
        self.viz_controls_tab.calibration_button.setEnabled(bool(channels))
        conflicts = [f"{name} · H5 says {info.conflict}" for name, info in channels.items()
                     if info.conflict and not info.unit]
        missing = [name for name, info in channels.items()
                   if not info.unit and not info.custom_label and not info.conflict]
        prompt = "Some channels have no units. Calibrate…"
        if conflicts:
            prompt = "Channel units conflict. Calibrate…"
        elif missing and any(info.custom_label for info in channels.values()):
            names = ", ".join(missing)
            if len(names) <= 48:
                prompt = f"No units for {names}. Calibrate…"
        self.unit_banner.setText(prompt)
        self.unit_banner.setToolTip("\n".join(conflicts + missing))
        self.unit_banner.setVisible(bool(conflicts or missing))
        can_save = self.processed_data is not None and not is_image
        self.save_processed_action.setEnabled(can_save)
        self.processing_tab.save_button.setEnabled(can_save)
        self.figure_style_action.setToolTip(
            "Style settings apply to curve figures" if is_image
            else "Configure figure style, units and export PNG/SVG/PDF"
        )
        if data_replaced:
            self._notify_analysis_windows()

    def _notify_analysis_windows(self):
        for dialog in self._analysis_windows.values():
            dialog.mark_data_stale(self.visualizer.data is not None)

    def _refresh_analysis(self, dialog):
        if self._busy() or self.visualizer.data is None:
            return
        if dialog.set_data(self.analysis_context()) is False:
            QMessageBox.warning(self, "Error", "The current data has no channel that can be analyzed")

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
        dialog.install_change_banner(lambda: self._refresh_analysis(dialog))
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
        if self.recent_folders_menu is None:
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
        preferences = self.config_manager.config.get("channel_visibility")
        channels = preferences.get("legacy") if isinstance(preferences, dict) else None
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

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._view_mode is not None:
            self._fit_toolbar()

    def _fit_toolbar(self):
        # At narrow widths give the sliders priority over disabled analysis buttons.
        show_analysis = self._view_mode != "image" or self.width() >= 1200
        for button in self._timeseries_toolbar_buttons:
            button.setVisible(show_analysis)
        self.analysis_separator.setVisible(show_analysis)

    def _set_view_mode(self, mode):
        """在时序绘图模式与图像预览模式之间切换中央画布和可用控制项"""
        is_image = (mode == "image")
        self._view_mode = "image" if is_image else "timeseries"
        idx = 1 if is_image else 0
        self.header_stack.setCurrentIndex(idx)
        self._fit_toolbar()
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
        
        self.toolbar_layout.insertWidget(0, self.left_toggle_btn)
        self.toolbar_layout.addWidget(self.right_toggle_btn)
        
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
        self.toolbar_layout = toolbar_layout
        toolbar_layout.setContentsMargins(GAP, 5, GAP, 5)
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
            return sep
        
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
        # 分析工具
        add_ts_button("PSD", self.open_psd_analyzer, "PSD Analyzer")
        add_ts_button("Curve Fit", self.open_curve_fitter)
        self.spikes_button = add_ts_button("Spikes Detector", self.open_spikes_detector)
        add_ts_button("Histogram", self.open_histogram)
        self.analysis_separator = add_separator()
        self.copy_figure_btn = add_button(
            "Copy Figure",
            self.copy_current_view,
            "Copy current view to clipboard as high-resolution PPT/paper figure (Ctrl+Shift+C)",
        )
        add_separator()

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
            trace = os.path.isfile(file_path) and os.path.splitext(file_path)[1].lower() in DATA_EXTENSIONS
            preset = show_file_context_menu(self.file_list, pos, file_path, status_bar=self.statusBar,
                                            presets=self._presets() if trace else ())
            if preset:
                self._start_file_load(file_path, preset=preset)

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
        tab = self.processing_tab
        tab.set_visualizer(self.visualizer)
        tab.undo_button.clicked.connect(self.undo_processing_step)
        tab.clear_button.clicked.connect(self.clear_processing_steps)
        tab.step_row.remove_step.connect(self.remove_processing_step)
        tab.save_preset_button.clicked.connect(self.save_processing_preset)
        tab.preset_row.apply_preset.connect(self.apply_processing_preset)
        tab.preset_row.delete_preset.connect(self.delete_processing_preset)
        tab.preset_row.populate(presets=self._presets())
        
        # 右栏区分延迟单击加载与双击重命名；回车立即加载。
        self.processed_files_widget.file_selected.connect(self.on_processed_file_selected)
        
        # 可视化控制面板连接
        self.viz_controls_tab.sampling_rate_input.valueChanged.connect(self.on_sampling_rate_changed)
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

        self.viz_controls_tab.channel_selection_changed.connect(self.apply_channel_selection)
        self.viz_controls_tab.view_window_requested.connect(self.visualizer.controller.set_view_window)
        
        # 连接可视化器的通道更新信号到控制面板
        self.visualizer.channels_updated.connect(self._display_channels)
    
    def on_sampling_rate_changed(self, value):
        """处理采样率变更"""
        self.visualizer.set_sampling_rate(value)
        self._update_file_summary()
        self._notify_analysis_windows()
    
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
        self.statusBar.showMessage("Busy: a background task is running; new request ignored", 0)
        return True

    def _start_job(self, kind, work, apply, message, path=None, preset=None):
        if self._busy():
            return False
        job = BackgroundJob(work, self)
        self._job = job
        self._job_context = (kind, apply, path, preset)
        self._sync_undo_action()
        self._busy_controls = [
            (control, control.isEnabled()) for control in (
                self.processing_tab, self.viz_controls_tab.sampling_rate_input,
                self.viz_controls_tab.limit_channels_check)]
        for control, _ in self._busy_controls:
            control.setEnabled(False)
        self.setCursor(Qt.CursorShape.BusyCursor)
        self.statusBar.showMessage(message, 0)
        job.finished.connect(self._finish_job, Qt.ConnectionType.QueuedConnection)
        job.start()
        return True

    def _finish_job(self):
        job = self._job
        kind, apply, path, preset = self._job_context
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
            self._sync_undo_action()
            if kind == "load":
                if success and preset and not self._close_pending:
                    self.apply_processing_preset(preset)
                self.load_finished.emit(path, success)
            else:
                self.processing_finished.emit(kind, success)
            self._resolve_channel_record()
            if self._close_pending:
                self._close_pending = False
                self.close()

    def _start_verification(self, processor, source):
        if processor.file_path is None:
            return
        if loaded_data_too_large(source):
            processor._fingerprint = ("", LOADED_TOO_LARGE)
            self._record_status = LOADED_TOO_LARGE
            self._show_calibration()
            return
        self._record_status = "checking…"
        if self._draft:
            self._record_status += " · Record will be saved after file check. Keep this file open."
        self._show_calibration()
        check = SourceVerification(processor, source)
        processor._fingerprint = ("", "pending")
        self._verification = check
        # A parented timer observes a plain worker result. A discarded worker
        # never calls back into a deleted window, even when still inside I/O.
        QThreadPool.globalInstance().start(check.run)
        self._verification_timer.start(25)

    def _finish_verification(self):
        if self._asking_record_exit and self._draft:
            return
        check = self._verification
        if check is None or not check.finished.is_set():
            return
        self._verification_timer.stop()
        self._verification = None
        if check.owner is self.data_processor and check.source is self._source_data:
            check.owner._fingerprint = check.result
            if check.owner.source_sha256 and check.byte_count is not None:
                self._record_id = file_id(check.byte_count, check.owner.source_sha256)
                self._record_ready = True
                self._resolve_channel_record()
            else:
                self._record_status = "Not verified · " + check.result[1]
                if self._draft:
                    self._record_status += " · File edits could not be saved."
                self._show_calibration()
        if self._verification_dialog is not None:
            self._verification_dialog.accept()

    def _discard_verification(self):
        check = self._verification
        if check is None:
            return
        self._verification_timer.stop()
        self._verification = None
        check.cancelled.set()
        check.owner._fingerprint = ("", "discarded")
        if self._verification_dialog is not None:
            self._verification_dialog.reject()

    def _wait_for_verification(self):
        self._finish_verification()
        if self._verification is None:
            return True
        dialog = QProgressDialog("Verifying source file…", "Save without waiting", 0, 0, self)
        dialog.setWindowTitle("Save Results")
        dialog.setMinimumDuration(0)
        self._verification_dialog = dialog
        try:
            return bool(dialog.exec())
        finally:
            self._verification_dialog = None
            dialog.deleteLater()

    def _start_file_load(self, file_path, is_processed=False, image=False, preset=None, local_units=None):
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
            if image:
                return load_image(file_path)
            stamp = _reload_stamp(file_path)
            result = processor.load_file(file_path, compute_fingerprint=False)
            return result, stamp if stamp == _reload_stamp(file_path) else None

        def apply(result):
            if not image:
                result, stamp = result
            success, data, info = result
            if not success:
                raise RuntimeError(f"Cannot load file: {info.get('Error', 'Unknown error')}")
            carry = local_units if not image and stamp and stamp == getattr(self, "_load_stamp", None) else None
            lost = ""
            if self._draft and carry is None:
                lost = (f"Not remembered for {os.path.basename(self.current_file_path)}: "
                        f"{self._draft.describe()}. File check did not finish before switching files.")
                info["Previous file"] = lost
            if image:
                self._apply_image(file_path, data, info)
            else:
                if local_units is not None and carry is None and self._draft:
                    info["Pending edits"] = ("File changed or could not be checked. "
                                             "Previous file edits were not carried over.")
                self._apply_timeseries(file_path, data, info, is_processed,
                                       processor=processor, local_units=carry)
                self._load_stamp = stamp
            if lost:
                self.statusBar.report_other_file(None, lost)
            # Failed opens leave the previous recording and its check active.
            self._discard_verification()
            if not image:
                self._start_verification(processor, data)
            return True

        return self._start_job("load", work, apply,
                               f"Loading {os.path.basename(file_path)}…", file_path, preset)

    def _apply_image(self, file_path, image_data, info):
        self.current_file_path = file_path
        self.data_processor.replace_data(None)
        self._reset_processing(None)
        self.processing_tab.set_channel_data(None)
        self.visualizer.current_time_axis = None
        self._set_view_mode("image")
        self.image_viewer.set_image(image_data, title=os.path.basename(file_path))
        self.details_tab.update_info(info)
        self.notes_tab.load_file_note(file_path)
        self.statusBar.showMessage(
            f"Loaded image: {os.path.basename(file_path)} ({image_data.width}×{image_data.height})")
        self._update_data_ui(data_replaced=True)
        result_events.emit("data.loaded", "Load file", result_events.Source.capture(file_path),
                           file_type=os.path.splitext(file_path)[1][1:].lower(), channels=[], sampling_rate=None)

    def _load_timeseries_file(self, file_path, is_processed=False, *, local_units=None):
        """True means accepted; load_finished reports completion on the GUI thread."""
        return self._start_file_load(file_path, is_processed, local_units=local_units)

    def _apply_timeseries(self, file_path, data, info, is_processed, *, processor=None, local_units=None):
        # Check remembered multipliers before replacing a previously valid view.
        # Only a View reload with an unchanged reload stamp supplies local_units.
        pending = self._draft if local_units is not None else PendingFields()
        reload_key = (self._record_id or self._reload_key) if local_units is not None else None
        manual_names = self._manual_names if local_units is not None else {}
        edits = None
        view = None
        if reload_key or pending:
            edits = self._edited_names, self._edited_units, self._session_revision
            if reload_key and self._session_revision:
                # Carry the other half of a partially edited row too, but
                # restore disk-derived values only after identity verification.
                view = self._reload_view or (self._display_names, self._local_units)
        local_units = local_units or {}
        channels = DataContext(data, 1, user_units=self._user_units(), local_units=local_units).channels
        records = self._records(channels)
        skipped = []
        calibrated = apply_calibration(data, records, skipped=skipped)
        for name in skipped:
            del records[name]
            local_units[name] = None
        if processor is not None:
            self.data_processor = processor
        self.current_file_path = file_path
        self._current_is_processed = bool(is_processed)
        self._reset_processing(data)
        self._draft = pending
        self._reload_key = reload_key
        self._reload_view = view
        if edits:
            self._edited_names, self._edited_units, self._session_revision = edits
        self._manual_names = manual_names
        self._display_names.update(manual_names)
        self._overflow_masks = set(skipped)
        self._file_details = info
        self._local_units = local_units
        # Only explicit, session-local B7.6 edits survive a channel-limit
        # reload. A stored preference must wait for a fresh identity check.
        self._manual_local = {k for k, v in local_units.items() if v is not None}
        self._calibration = records
        data = self._calibrated_source = calibrated
        self.data_processor.replace_data(data)
        self._set_view_mode("timeseries")

        self._show_calibration()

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
        elif isinstance(data, np.ndarray) and data.ndim == 2:
            available = defaults = [f"Channel {i+1}" for i in range(data.shape[1])]
        else:
            available = defaults = []

        preferences = self.config_manager.config.get("channel_visibility", {})
        if not isinstance(preferences, dict):
            preferences = {}
        saved = [name for name in self._saved_visible_channels() if name in available]
        fallback = saved or defaults
        selected = []
        for name in available:
            value = preferences.get(self._visibility_key(data, name))
            if not isinstance(data, LdaRecording) and type(value) is not bool:
                value = preferences.get("trace/" + name)
            if (value if type(value) is bool else name in fallback):
                selected.append(name)
        selected = selected or defaults
        self.viz_controls_tab.selected_channels = selected.copy()
        self.visualizer.visible_channels = selected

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
        if result_events.enabled():
            self.data_processor.previous_event = result_events.emit(
                "data.loaded", "Load file", self.data_processor.event_source,
                file_type=os.path.splitext(file_path)[1][1:].lower(), sampling_rate=float(sampling_rate),
                channels=lambda: result_events.channels(self.analysis_context()))
        if skipped:
            QMessageBox.warning(
                self, "Channel Calibration",
                "The saved calibration would produce non-finite values for "
                + ", ".join(skipped) + ". These channels retain their raw values and units.")
        return True

    def on_processed_file_selected(self, item):
        """处理后文件选中处理"""
        file_path = self.processed_files_widget.file_paths.get(item.text())
        if file_path:
            self._load_timeseries_file(file_path, is_processed=True)
    
    @property
    def processed_data(self):
        if self.processing_steps or self._current_is_processed or self._calibration:
            return self.data_processor.current_data
        return None

    def _reset_processing(self, source):
        self._source_data = self._calibrated_source = source
        self._record_id = None
        self._record_ready = self._record_settled = False
        self._session_revision = 0
        self._record_status = ""
        self._saved_record = {}
        self._draft = PendingFields()
        self._display_names = dict(getattr(source, "display_names", {}))
        self._reserved_channels = self._reserved_original_names()
        self._record_rows = {}
        self._manual_names = {}
        self._edited_names = set()
        self._edited_units = set()
        self._snapshot_conflict = self._name_error = ""
        self._reload_key = self._reload_view = None
        self.statusBar.clear_record_notices()
        self._review_due = False
        self._local_units = {}
        self._calibration = {}
        self.processing_steps = []
        self.processing_tab.set_steps([])
        self.processing_tab.filename_input.clear()
        self._sync_undo_action()

    def _sync_undo_action(self):
        # Editors own Undo even when their local undo buffer is empty.
        focus = QApplication.focusWidget()
        editing = isinstance(focus, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))
        self.undo_processing_action.setEnabled(bool(self.processing_steps) and not editing
                                               and self._job is None)

    def undo_processing_step(self):
        return self.remove_processing_step(len(self.processing_steps) - 1)

    def remove_processing_step(self, index):
        if not 0 <= index < len(self.processing_steps):
            return False
        steps = self.processing_steps.copy()
        steps.pop(index)
        return self._replay(steps, reverting=True)

    def clear_processing_steps(self):
        return self._replay([], reverting=True) if self.processing_steps else False

    def _presets(self):
        presets = self.config_manager.config.get("process_presets", {})
        return presets if isinstance(presets, dict) else {}

    def _store_presets(self, presets):
        self.config_manager.update_config("process_presets", presets)
        if not self.config_manager.last_save_succeeded:
            QMessageBox.warning(self, "Error", "Could not save processing presets.")
        self.processing_tab.preset_row.populate(presets=self._presets())

    def save_processing_preset(self):
        if self._busy() or not self.processing_steps:
            return
        name, ok = QInputDialog.getText(self, "Save as Preset", "Preset name")
        name = name.strip()
        if not ok or not name:
            return
        presets = self._presets().copy()
        if name in presets and QMessageBox.question(
                self, "Replace Preset", f'Replace preset "{name}"?') != QMessageBox.StandardButton.Yes:
            return
        # Sampling rate belongs to the recording. Rebind it on the target file.
        steps = deepcopy(self.processing_steps)
        for step in steps:
            step["operation"] = step["operation"].v1_key
            step["params"].pop("sampling_rate", None)
            step["params"].pop("fill_seed", None)
        presets[name] = {"version": 1, "steps": steps}
        self._store_presets(presets)

    def delete_processing_preset(self, name):
        if self._busy():
            return
        presets = self._presets().copy()
        presets.pop(name, None)
        self._store_presets(presets)

    def apply_processing_preset(self, name):
        if self._busy():
            return False
        preset = self._presets().get(name)
        if not isinstance(preset, dict) or preset.get("version") != 1:
            QMessageBox.warning(self, "Error", f'Unsupported preset "{name}".')
            return False
        steps = deepcopy(preset.get("steps"))
        try:
            if not isinstance(steps, list) or not steps:
                raise ValueError
            for step in steps:
                operation = ProcessingOp(step["operation"])
                if (operation not in self.processing_tab.operation_mappings.values()
                        or not isinstance(step["params"], dict)):
                    raise ValueError
                params = step["params"]
                if operation == ProcessingOp.CONDUCTANCE:
                    if uses_legacy_voltage_gain(params):
                        QMessageBox.warning(self, "Channel Calibration",
                                            "This preset uses a legacy voltage gain; set channel calibration instead")
                        return False
                    params.pop("voltage_gain", None)
                step["operation"] = operation
                step["params"]["sampling_rate"] = self.viz_controls_tab.sampling_rate_input.value()
        except (KeyError, TypeError, ValueError):
            QMessageBox.warning(self, "Error", f'Invalid preset "{name}".')
            return False
        return self._replay(steps)

    def process_data(self):
        return self._start_processing(preview=False)

    def preview_filter_comparison(self):
        return self._start_processing(preview=True)

    def _start_processing(self, preview):
        if self._busy():
            return False
        if not self.current_file_path or self.data_processor.current_data is None:
            QMessageBox.warning(self, "Error", "Please select and load a file first")
            return False
        operation = self.processing_tab.current_operation
        params = self.processing_tab.get_parameters()
        if not operation or params is None:
            QMessageBox.warning(self, "Error", "Invalid parameters")
            return False
        params["sampling_rate"] = self.viz_controls_tab.sampling_rate_input.value()
        # Use the dispatcher's cheap validation before replaying an expensive prefix.
        valid, error = self.data_processor.trim_processor.validate_parameters(operation, params)
        if not valid:
            QMessageBox.warning(self, "Error", error)
            return False
        step = {"operation": operation, "params": params}
        return self._replay([*self.processing_steps, step], preview)

    def _replay(self, steps, preview=False, *, reverting=False):
        if self._busy():
            return False
        current = self.data_processor.current_data
        if not self.current_file_path or current is None:
            QMessageBox.warning(self, "Error", "Please select and load a file first")
            return False

        try:
            validate_conductance(steps, self._source_channels(self._user_units(), self._local_units))
        except ValueError as exc:
            QMessageBox.warning(self, "Conductance", str(exc))
            return False

        # Bind random draws once, including when applying a preset. Prefix
        # replays, undo and H5 replay must all use the same noise samples.
        for step in steps:
            params = step["params"]
            if (step["operation"] == ProcessingOp.TRIM and params.get("trim_mode") == "negative"
                    and params.get("negative_strategy", "smart_fill") == "smart_fill"
                    and "fill_seed" not in params):
                params["fill_seed"] = secrets.randbits(32)
        source = self._calibrated_source if self._calibrated_source is not None else current
        rate = self.viz_controls_tab.sampling_rate_input.value()
        axis = self.visualizer.get_current_time_axis() if preview else None

        def work():
            return run_chain(source, steps, rate)

        def apply(result):
            data, message = result
            if preview:
                from gui.components.filter_comparison_dialog import FilterComparisonDialog
                dialog = FilterComparisonDialog(
                    original_data=current, filtered_data=data,
                    sampling_rate=rate, time_axis=axis, parent=self,
                    channels=self.analysis_context().channels)
                self.statusBar.showMessage("Preview ready")
                try:
                    accepted = dialog.exec()
                finally:
                    dialog.deleteLater()
                if not accepted:
                    return True
            if self._source_data is None:
                self._source_data = self._calibrated_source = source
            self._session_revision += 1
            self._apply_processed_result(steps, data, message)
            if result_events.enabled():
                processor = self.data_processor
                if reverting or not steps:
                    event_id = result_events.emit("data.reverted", "Undo processing step",
                                                  processor.event_source,
                                                  chain=lambda: result_events.chain(steps))
                else:
                    last = steps[-1]
                    label = next(name for name, op in self.processing_tab.operation_mappings.items()
                                 if op == steps[-1]["operation"])
                    event_id = result_events.emit("data.processed", label, processor.event_source,
                                                  operation=last["operation"].value, parameters=last["params"],
                                                  chain=lambda: result_events.chain(steps))
                processor.previous_event = event_id
            return True

        kind = "preview" if preview else "process"
        return self._start_job(kind, work, apply, "Preparing preview…" if preview else "Processing…")

    def _apply_processed_result(self, steps, processed_data, message):
        """Publish a successful replay, including removal of derived channels."""
        previous = self.data_processor.current_data
        if isinstance(processed_data, dict) and isinstance(previous, dict):
            removed = previous.keys() - processed_data.keys()
            added = [k for k in processed_data if k not in previous and k.lower() != "time"]
            visible = [k for k in self.visualizer.visible_channels if k not in removed]
            self.visualizer.visible_channels = visible + [k for k in added if k not in visible]
            selected = [k for k in self.viz_controls_tab.selected_channels if k not in removed]
            self.viz_controls_tab.selected_channels = selected + [k for k in added if k not in selected]

        self.processing_steps = steps
        self.processing_tab.set_steps(steps)
        self.data_processor.replace_data(processed_data)
        title = os.path.basename(self.current_file_path)
        if steps:
            operation = steps[-1]["operation"]
            display = next(name for name, key in self.processing_tab.operation_mappings.items()
                           if key == operation)
            suffix = display.lower().replace(" ", "_").replace("-", "_")
            self.processing_tab.set_default_filename(f"{os.path.splitext(title)[0]}_{suffix}")
            title += f" (After {display})"
            if operation != ProcessingOp.CONDUCTANCE:
                message = f"Processing complete: {display}"
        else:
            if self._current_is_processed:
                title += " (Processed)"
            self.processing_tab.filename_input.clear()

        self.visualizer.plot_data(
            processed_data, title=title, preserve_view=True,
            sampling_rate=self.viz_controls_tab.sampling_rate_input.value())
        self.update_channel_selector(processed_data, keep_selection=True)
        self.statusBar.showMessage(message)
        self._update_data_ui(data_replaced=True)

    def save_processed_data(self):
        # A modal save (including the verification wait) pumps Qt events. Keep
        # arrays, units and names from the same generation throughout.
        self._saving = True
        try:
            message = self._save_processed_data()
        finally:
            self._saving = False
            self._resolve_channel_record()
        if message:
            status = ""
            pending = self._unconfirmed()
            if pending:
                if not self.statusBar.record_notice:
                    status = "Channel record pending: " + pending.describe()
            elif self._saved_record:
                status = self._record_status
            self.statusBar.show_saved(message, status)

    def _save_processed_data(self):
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

        # The H5 loader recorded skipped channels before applying the View limit.
        skipped = self.data_processor.unloaded_channels
        warn_loss = False
        target = result_events.output(save_path)
        if target["overwrote"]:
            prompt = f'"{filename}.h5" already exists in the selected folder.\nOverwrite it?'
            source = self.current_file_path
            warn_loss = bool(skipped and source and os.path.exists(source) and os.path.samefile(source, save_path))
            if warn_loss:
                names = ", ".join(skipped[:5])
                if len(skipped) > 5:
                    names += f" … ({len(skipped)} total)"
                prompt += (f"\n\nUnloaded channels will be removed from this file:\n{names}"
                           "\nSave to a new file to keep them.")
            buttons = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            if warn_loss:
                reply = QMessageBox.question(self, "File Exists", prompt, buttons, QMessageBox.StandardButton.No)
            else:
                reply = QMessageBox.question(self, "File Exists", prompt, buttons)
            if reply != QMessageBox.StandardButton.Yes:
                return

        processor = self.data_processor
        source_data = self._source_data
        waited = self._wait_for_verification()
        if processor is not self.data_processor or source_data is not self._source_data or self._job is not None:
            return

        # Update processor sampling rate with current UI value
        self.data_processor.sampling_rate = self.viz_controls_tab.sampling_rate_input.value()

        source = processor.event_source
        attrs = result_events.h5_attributes(source)
        success, message = self.data_processor.save_processed_data(
            self.processed_data, save_path, user_units=self._user_units(),
            local_units=self._local_units, steps=self.processing_steps, cancelled_wait=not waited,
            calibration=self._calibration, display_names=self._display_names, event_attrs=attrs)

        if success:
            if result_events.enabled():
                result_events.emit("result.h5_saved", "Save results", source, event_id=attrs["npa_event_id"],
                                   chain=lambda: result_events.chain(self.processing_steps), outputs=[target],
                                   sampling_rate=float(processor.sampling_rate),
                                   channels=lambda: result_events.channels(self.analysis_context()))
            if warn_loss:
                self.data_processor.unloaded_channels = ()
            # 添加到处理后文件列表
            self.processed_files_widget.add_file(save_path)

            # 清空文件名输入框，方便下次重新命名
            self.processing_tab.filename_input.clear()

            # 更新状态栏
            if waited and processor.source_sha256:
                return f"File saved: {os.path.basename(save_path)}"
            else:
                if not waited:
                    reason = "wait cancelled"
                elif processor._fingerprint[1] == LOADED_TOO_LARGE:
                    reason = "data too large"
                else:
                    reason = "verification failed"
                return f"File saved without a source fingerprint ({reason}). Replay cannot be verified."
        else:
            QMessageBox.warning(self, "Error", message)

    
    def _resize_processed_files(self, empty):
        if self.right_splitter.isVisible():
            self._right_sizes[not empty] = self.right_splitter.sizes()
        self.right_splitter.setSizes(self._right_sizes[empty])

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
        dialog = PSDAnalyzerDialog(self)
        if self.visualizer.data is not None and not dialog.set_data(self.analysis_context()):
            QMessageBox.warning(self, "Error", "The current data has no channel that can be analyzed")
            dialog.deleteLater()
            return
        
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

        if (
            self._view_mode == "timeseries"
            and self.current_file_path
            and os.path.isfile(self.current_file_path)
            and not self.processing_steps
        ):
            self._load_timeseries_file(self.current_file_path, is_processed=self._current_is_processed,
                                       local_units={k: self._local_units[k] for k in self._manual_local})
            return

        self.statusBar.showMessage(
            "Channel limit: first 2 data channels (applies on next file load)"
            if limit_two
            else "Channel limit: all channels (applies on next file load)",
            3000,
        )
    
    def toggle_sync_mode(self, state):
        """切换同步/手动模式"""
        # Qt.CheckState.Checked 对应值为 2
        is_sync = (state == 2)
        self.visualizer.set_sync_mode(is_sync)

        # 如果有数据，刷新显示
        if self.visualizer.original_data is not None:
            # 重绘图表保持当前标题并应用当前通道选择
            self.visualizer.plot_data(
                self.visualizer.original_data,
                title=self.visualizer.current_title,
                sampling_rate=self.visualizer.sampling_rate,
                channels_to_plot=self.visualizer.visible_channels
            )
    
    def update_channel_selector(self, data, keep_selection=False):
        """更新处理标签页的通道选择器"""
        combo = self.processing_tab.channel_combo
        previous = (combo.currentData() or combo.currentText()) if keep_selection else None
        combo.clear()
        
        # 始终添加"All Channels"选项
        combo.addItem("All Channels")
        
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
        for name in channels:
            combo.addItem(self._display_names.get(name) or name, name)
        if previous in channels:
            combo.setCurrentIndex(combo.findData(previous))
        
        # 通道变了：Conductance 的电流/电压下拉框需要按新数据重建
        self.processing_tab.set_channel_data(data, self.visualizer.channel_infos)
        self.processing_tab.refresh_channel_dependent_params()
    
    def _visibility_key(self, data, name):
        if isinstance(data, LdaRecording):
            # The same LDA channel can be recorded in pA or nA.
            return "lda/" + name.rsplit(" (", 1)[0]
        suffix = os.path.splitext(self.current_file_path or "")[1].lower().lstrip(".")
        return (suffix or "trace") + "/" + name

    def _remember_channel_selection(self, selected):
        data = self.visualizer.original_data
        if not selected or data is None:
            return
        saved_preferences = self.config_manager.config.get("channel_visibility", {})
        preferences = dict(saved_preferences) if isinstance(saved_preferences, dict) else {}
        for name in self.viz_controls_tab.available_channels:
            preferences[self._visibility_key(data, name)] = name in selected
        self.config_manager.update_config("channel_visibility", preferences)

    def apply_channel_selection(self, selected_channels):
        """应用通道选择更改"""
        self.visualizer.set_visible_channels(selected_channels)
        self._remember_channel_selection(selected_channels)

        # 更新状态栏
        if selected_channels:
            channel_str = ", ".join(selected_channels) if len(selected_channels) <= 3 else \
                          f"{len(selected_channels)} channels"
            self.statusBar.showMessage(f"Displaying channels: {channel_str}", 3000)

    def _user_units(self):
        units = self.config_manager.config.get("channel_units")
        return units if isinstance(units, dict) else {}

    def _display_channels(self, names):
        channels = self.analysis_context().channels
        self.visualizer.channel_infos = channels
        if isinstance(self.visualizer.data, np.ndarray) and self.visualizer.data.ndim == 1:
            channels = {"Data": channels["Channel 1"]}
        self.viz_controls_tab.update_available_channels(names, channels)

    def _source_channels(self, units, local):
        source = self._source_data if self._source_data is not None else self.data_processor.current_data
        return DataContext(source, self.data_processor.sampling_rate, user_units=units, local_units=local,
                           display_names=self._display_names).channels

    @staticmethod
    def _records(channels):
        return {name: calibration(info.gain, info.unit, info.raw_unit)
                for name, info in channels.items()
                if not info.lock_reason and info.gain not in (None, 1)}

    def _show_calibration(self):
        details = dict(self._file_details)
        if self._record_status:
            details["Channel record"] = self._record_status
        if self.statusBar.record_notice:
            details["File edits"] = self.statusBar.record_notice
        if self._last_record_warning:
            details["Records"] = self._last_record_warning
        for name, info in self._source_channels(self._user_units(), self._local_units).items():
            original = f" · Original: {name}" if info.display_name else ""
            details[f"Calibration · {info.display_name or name}"] = info.calibration_text + original
        history = getattr(self._source_data, "provenance", None)
        if history:
            details["Processing history"] = json.dumps(history["processing"], ensure_ascii=False)
        self.details_tab.update_info(details)

    def choose_records_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Records Sync Folder")
        if folder:
            self.set_records_folder(folder)

    def set_records_folder(self, folder):
        self.config_manager.update_config("records_sync_folder", folder)
        if not self.config_manager.last_save_succeeded:
            self.statusBar.showMessage("Could not save records sync folder.")
            return
        self.channel_records.set_folder(folder)
        self.statusBar.showMessage("Records sync folder set." if folder else "Records sync folder cleared.")

    def _record_submitted(self, key):
        # This edit is already on screen. Keep the opening Apply target, but
        # compare future replica updates with the new effective preferences.
        if key == self._record_id:
            self._record_rows = self.channel_records.get(key)
            self._show_record_result(self.channel_records.state(key), review=False)

    def _records_synced(self, key):
        state = self.channel_records.state(key)
        settled = not self.channel_records.queued(key)
        if key is None or (key == self._record_id and settled):
            warning = self.channel_records.warning if not state else ""
            if warning and warning != self._last_record_warning:
                self.statusBar.show_record_status(warning)
            elif not warning and self._last_record_warning == self.statusBar.currentMessage():
                self.statusBar.clearMessage()
            self._last_record_warning = warning
            if key is not None:
                self._record_settled = True
                if state and state.error:
                    # A rejection never rolls back the visible overlay, even
                    # if this session loaded it from another session's edit.
                    self._session_revision += 1
                self._show_record_result(state)
                if self._editing_channels:
                    self._channel_dialog.retry_finished(not state)
        elif settled and state and state.error and key != self._reload_key:
            self.statusBar.report_other_file(key, f"{state.filename} — {state.notice()}")
        if self._closing_records:
            if not self.channel_records.busy:
                self._record_close_timer.stop()
                if not self._asking_record_exit:
                    QTimer.singleShot(0, self.close)
            return
        if self._source_data is not None:
            self._show_calibration()
            # Every completed operation can merge rows for the current file.
            self._resolve_channel_record()

    def _show_record_result(self, state, *, review=True):
        self._name_error = state.conflict if state else ""
        names = state.pending.values()[0] if state else {}
        self._review_due = bool(review and self._name_error and
                                (not names or any(name in self._source_data for name in names)))
        self.statusBar.set_record_notice(state.notice() if state else "")
        if state:
            self._record_status = "" if state.error else "saving…"

    def _reserved_original_names(self):
        source = self._source_data
        names = set(self.data_processor.unloaded_channels)
        names.update(getattr(source, "positions", {}))
        if isinstance(source, dict):
            names.update(k for k in source if k.lower() == "time")
        return names

    def _unconfirmed(self):
        state = self.channel_records.state(self._record_id)
        return state.pending if state else self._draft

    def _rejected_fields(self):
        state = self.channel_records.state(self._record_id)
        return state.pending.describe() if state and state.error else ""

    def _validate_record_names(self, names, *, applying=False):
        labels = dict(getattr(self._source_data, "display_names", {}))
        edits, _, removed = self._unconfirmed().values()
        if applying and self._rejected_fields():
            edits, removed = {}, set()
        labels.update({k: v for k, v in record_names(self._record_rows).items() if k not in removed})
        labels.update(edits)
        labels.update(names)
        originals = set(self._source_data) if isinstance(self._source_data, dict) else set()
        validate_names(labels, self._reserved_channels | originals | set(self._record_rows))

    def _read_snapshot(self, rows, state):
        # A dialog refresh can precede the actual correction. Remember which
        # rows still need to be cleared when the dialog finally closes.
        previous = self._record_rows.keys() | self._saved_record.keys()
        self._record_rows = rows
        self._saved_record = {k: v for k, v in rows.items() if k in self._source_data}
        # An absent row also has an effect: drop its former file overrides.
        # Apply after rejection must replace every pending field, including
        # edits to channels with no previous record or currently hidden.
        removed = {k for k in previous - rows.keys() if k in self._source_data}
        if state and state.error:
            removed.update(name for name, _ in state.pending.fields)
        for name in removed:
            self._saved_record.setdefault(name, rows.get(name, dict(display_name=None, gain=None, unit=None)))
        self._snapshot_conflict = ""
        try:
            labels = {**getattr(self._source_data, "display_names", {}), **record_names(rows)}
            validate_names(labels, self._reserved_channels | set(self._source_data))
        except ValueError as exc:
            self._snapshot_conflict = str(exc)
        self._name_error = (state and state.conflict) or self._snapshot_conflict

    def _offer_snapshot(self):
        # A name-only edit does not mean its saved gain is already in use.
        live = self._source_channels(self._user_units(), self._local_units)
        pending = []
        fallback = self._source_channels(self._user_units(), dict.fromkeys(self._overflow_masks))
        embedded = getattr(self._source_data, "display_names", {})
        for name in self._record_rows.keys() | self._saved_record.keys():
            if name not in live:
                continue
            row = self._record_rows.get(name, {})
            info = live[name]
            alias = row.get("display_name")
            if alias is None:
                alias = embedded.get(name, "")
            target = (row["gain"], row["unit"]) if row.get("gain") is not None else (
                fallback[name].gain, fallback[name].unit)
            if alias != info.display_name or (not info.lock_reason and target != (info.gain, info.unit)):
                pending.append(name)
        self._record_status = "A saved channel record exists for this file. Apply it in Channel Calibration."
        if pending:
            self._record_status += (" Saved record not applied for: " + ", ".join(sorted(pending))
                                    + " (applies automatically next time this file is opened).")
        self.statusBar.show_record_status(self._record_status)

    def _resolve_channel_record(self):
        if self._job or self._saving or not self._record_id:
            return
        records = self.channel_records
        state = records.state(self._record_id)
        if not self._record_ready and records.queued(self._record_id) and state and state.error:
            return  # A replacement is queued. Do not surface an obsolete refusal.
        rows = records.get(self._record_id)
        changed = rows != self._record_rows
        settled = self._record_settled
        rejected = bool(state and state.error)
        refresh = self._record_ready or changed or (settled and (rejected or self._snapshot_conflict))
        if refresh:
            self._read_snapshot(rows, state)
            if self._editing_channels:
                self._record_ready = True
                # The open form already presents this result. Do not open it
                # again when the user cancels a rejected retry.
                self._record_settled = self._review_due = False
                self._channel_dialog.refresh_record()
                return
        if refresh or settled:
            reloading = self._record_id == self._reload_key
            self._reload_key = None
            self._record_ready = self._record_settled = False
            self._record_status = ""
            if reloading and self._reload_view and not self._draft:
                self.set_channel_calibration({}, action="resume")
            self._reload_view = None
            if state:
                self._show_record_result(state, review=settled or reloading)
            if self._draft:
                draft, self._draft = self._draft, PendingFields()
                self._remember_channels(*draft.values())
            elif self._snapshot_conflict:
                self._record_status = self._snapshot_conflict + " Review names in Channel Calibration."
            elif refresh and self._saved_record and not self._session_revision and not self.processing_steps:
                if not self._apply_saved_channels():
                    self._offer_snapshot()
            elif not rejected:
                if settled and not self._session_revision and not changed:
                    self._saved_record = {}
                if self._saved_record:
                    self._offer_snapshot()
                elif not state:
                    self._record_status = "remembered for this file" if rows else ""
                    self.statusBar.show_record_status("")
            self._show_calibration()
        if self._review_due and not self._closing_records:
            self._review_due = False
            if self._editing_channels:
                self._channel_dialog.refresh_record()
            else:
                self._edit_channels(review=True)

    def _snapshot_names(self):
        embedded = getattr(self._source_data, "display_names", {})
        return {k: row["display_name"] if row["display_name"] is not None else embedded.get(k, "")
                for k, row in self._saved_record.items()}

    def _overwritten_edits(self, channels):
        # A missing snapshot gain falls back to the current global preference.
        # Count only changed edits, not fields that were never applied.
        targets = self._snapshot_names()
        fallback = self._source_channels(self._user_units(), dict.fromkeys(self._overflow_masks))
        warnings = []
        edited = self._edited_names | self._edited_units
        for name in sorted(edited & targets.keys() & channels.keys()):
            saved = self._saved_record[name]
            live = channels[name]
            fields = []
            if name in self._edited_names and targets[name] != live.display_name:
                fields.append("name")
            if name in self._edited_units and not live.lock_reason:
                for field in ("gain", "unit"):
                    target = saved[field] if saved["gain"] is not None else getattr(fallback[name], field)
                    if target != getattr(live, field):
                        fields.append(field)
            if fields:
                warnings.append(f"{name} ({', '.join(fields)})")
        return warnings

    def _apply_saved_channels(self, *, explicit=False):
        # A manual Apply restores only channels present in the opening
        # snapshot. Channels added since then keep their current settings.
        names = record_names(self._saved_record)
        changes = {k: row for k, row in self._saved_record.items() if row["gain"] is not None}
        if explicit:
            self._record_ready = False
            names = self._snapshot_names()
            for k in self._saved_record:
                changes.setdefault(k, None)
        return self.set_channel_calibration(changes, names=names, action="restore" if explicit else "apply")

    def _remember_channels(self, names, changes, forget, *, restore=False):
        self._edited_names.update(names)
        self._edited_units.update(changes)
        if self._verification or self._record_ready:
            self._draft.edit(names, changes, forget, restore)
            self._record_status = "checking… · Record will be saved after file check. Keep this file open."
            if self._record_ready:
                self._resolve_channel_record()
        elif self._record_id:
            if forget:
                self._saved_record = {}
                self._snapshot_conflict = ""
            self._record_status = "saving…"
            self.channel_records.update(
                self._record_id, names, changes, filename=os.path.basename(self.current_file_path),
                forget=forget, restore=restore, originals=self._reserved_channels | set(self._source_data),
                embedded=getattr(self._source_data, "display_names", {}))
        elif self._record_status and "File edits could not be saved." not in self._record_status:
            self._record_status += " · File edits could not be saved."

    def edit_channel_units(self):
        self._edit_channels()

    def _edit_channels(self, review=False):
        if self._busy() or self.visualizer.data is None or self._editing_channels:
            return
        channels = self._source_channels(self._user_units(), self._local_units)
        dialog = self._channel_dialog = ChannelUnitsDialog(channels, self)
        state = self.channel_records.state(self._record_id)
        if state and state.error:
            names, units, _ = state.pending.values()
            dialog.show_pending(names, units)
        self._editing_channels = True

        def finish(result):
            self._editing_channels = False
            dialog.deleteLater()
            if result:
                if dialog.action == "apply":
                    self._apply_saved_channels(explicit=True)
                elif dialog.action == "forget":
                    self.set_channel_calibration({}, action="forget")
                else:
                    self.set_channel_calibration(dialog.calibrations(), names=dialog.name_changes())
            self._resolve_channel_record()

        if review:
            dialog.finished.connect(finish)
            dialog.open()
        else:
            finish(dialog.exec())

    def set_channel_units(self, changes):
        self.set_channel_calibration({k: dict(gain=1, unit=v) if v else None for k, v in changes.items()})

    def set_channel_calibration(self, changes, *, names=None, action="edit"):
        if self._busy() or self._source_data is None:
            return
        units = self._user_units().copy()
        local = self._local_units.copy()
        before = self._source_channels(units, local)
        names = {k: v for k, v in (names or {}).items() if not _is_time_channel(k)}
        aliases = self._display_names.copy()
        changes = {k: v for k, v in changes.items() if k in before and not before[k].lock_reason}
        forget = ()
        if action == "forget":
            forget = tuple(set(before) | set(self.data_processor.unloaded_channels))
        if action in ("forget", "apply"):
            aliases = dict(getattr(self._source_data, "display_names", {}))
            local = dict.fromkeys(self._overflow_masks)
        if action == "resume":
            previous_names, previous_units = self._reload_view
            aliases.update(previous_names)
            local.update(previous_units)
        if action == "restore":
            for name in self._saved_record:
                local.pop(name, None)
                if name in self._overflow_masks:
                    local[name] = None
        aliases.update(names)
        for name, info in before.items():
            if info.lock_reason or name not in changes:
                continue
            if not info.file_only and action == "edit":
                local.pop(name, None)  # A new valid edit replaces a file-local fallback.
            target = local if info.file_only or action in ("apply", "restore") else units
            change = changes[name]
            if change and change.get("unit"):
                record = calibration(change.get("gain"), change["unit"])
                target[name] = (record["unit"] if record["gain"] == 1 else
                                dict(gain=record["gain"], unit=record["unit"]))
            elif action != "restore":
                target.pop(name, None)
        if action == "edit" and not names and not changes:
            if self._unconfirmed():
                self._remember_channels({}, {}, ())
                self._show_calibration()
            return
        after = self._source_channels(units, local)
        records = self._records(after)
        try:
            steps = rebind_conductance(self.processing_steps, before, after)
        except ValueError as exc:
            QMessageBox.warning(self, "Conductance", str(exc))
            return False
        source = self._source_data
        rate = self.viz_controls_tab.sampling_rate_input.value()

        def gains(mapping):
            return {k: v["gain"] for k, v in mapping.items()}

        def publish(result=None):
            if action not in ("apply", "resume"):
                self._session_revision += 1
            self._local_units = local
            if action == "edit":
                self._manual_names.update(names)
                self._overflow_masks.difference_update(changes)
                self._manual_local.update(changes)
                self._manual_local.intersection_update(local)
            else:
                for k in set(names) | set(forget):
                    self._manual_names.pop(k, None)
                self._manual_local.difference_update(set(changes) | set(forget))
            self._display_names = aliases
            self._calibration = records
            # Compare the pending snapshot against the just-published units.
            config_failed = False
            if units != self._user_units():
                self.config_manager.update_config("channel_units", units)
                config_failed = not self.config_manager.last_save_succeeded
            if action == "forget":
                self._reserved_channels = self._reserved_original_names()
            if action == "apply":
                if not self._unconfirmed():
                    self._saved_record = {}
                    self._record_status = "remembered for this file" if self._record_rows else ""
            elif action == "restore":
                restored = self._saved_record
                self._saved_record = {}
                self._remember_channels({k: row["display_name"] for k, row in restored.items()},
                                        {k: row if row["gain"] is not None else None
                                         for k, row in restored.items()}, (), restore=True)
            elif action != "resume":
                embedded = getattr(source, "display_names", {})
                persisted = {k: v or ("" if k in embedded else None) for k, v in names.items()}
                self._remember_channels(persisted, changes, forget)
            if config_failed:
                QMessageBox.warning(self, "Channel Calibration", "Could not save calibration for the next session.")
            self._show_calibration()
            if result is not None:
                self._calibrated_source, processed, message = result
                self._apply_processed_result(steps, processed, message)
            else:
                self._display_channels(self.viz_controls_tab.available_channels)
                self.visualizer.refresh_unit_labels()
                self.update_channel_selector(self.visualizer.data, keep_selection=True)
                self._update_data_ui(data_replaced=True)
            return True

        same_gains = gains(records) == gains(self._calibration)
        if steps == self.processing_steps and same_gains:
            return publish()
        previous = self._calibrated_source

        def work():
            calibrated = previous if same_gains else apply_calibration(source, records)
            return calibrated, *run_chain(calibrated, steps, rate)

        if steps:
            return self._start_job("process", work, publish, "Recalibrating…")
        try:
            calibrated = apply_calibration(source, records)
        except ValueError as exc:
            QMessageBox.warning(self, "Channel Calibration", str(exc))
            return False
        return publish((calibrated, calibrated, "Calibration updated"))

    def analysis_context(self):
        return DataContext(self.visualizer.data, self.viz_controls_tab.sampling_rate_input.value(),
                           self.current_file_path, visible=self.visualizer.visible_channels,
                           event_source=self.data_processor.event_source,
                           source=self._source_data, user_units=self._user_units(),
                           local_units=self._local_units, display_names=self._display_names)

    def open_curve_fitter(self):
        """打开曲线拟合工具"""
        if self._busy():
            return
        if self._raise_analysis_window('curve_fit'):
            return
        dialog = SimpleFitterDialog(self, initial_folder=self.current_folder)
        
        # 如果主窗口已有数据，自动传入
        if self.visualizer.data is not None:
            dialog.set_data(self.analysis_context())
        
        # 显示对话框
        self._show_analysis_window('curve_fit', dialog)
        
    def open_spikes_detector(self):
        """打开峰值检测器"""
        if self._busy():
            return
        # 检查是否有加载的数据
        if self.visualizer.data is None:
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
        
        if getattr(self, "spikes_detector_dialog", None) is None:
            self.spikes_detector_dialog = SpikesDetectorDialog(self)
        dialog = self.spikes_detector_dialog
        self._push_classic_snapshot(dialog, self.analysis_context())
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    @staticmethod
    def _push_classic_snapshot(dialog, context):
        data = context.visible_data
        if context.array_shape:
            if len(context.array_shape) == 1:
                data = data["Channel 1"]
            else:
                data = np.column_stack(list(data.values()))
        dialog.set_data(data, context.sampling_rate, source_file_path=context.source_path)

    def open_histogram(self):
        """打开直方图分析工具"""
        if self._busy():
            return
        if self._raise_analysis_window('histogram'):
            return
        if self.visualizer.data is None:
            QMessageBox.warning(self, "Histogram", "Load time-series data in the main window first.")
            return
        dialog = HistogramDialog(self)
        dialog.set_data(self.analysis_context())
        self._show_analysis_window('histogram', dialog)

    def show_help(self):
        from gui.help_content import show_navigation_help
        show_navigation_help(self)
