#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
主应用入口文件
"""

import argparse
import logging
import os
from core import result_events
import sys
import signal
from PyQt6.QtWidgets import QApplication, QSplashScreen, QMessageBox
from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPixmap
from gui.main_window import FileExplorerApp
from gui.styles import app_style, light_palette, StyleHelper
from gui.error_guard import install_error_guard

logger = logging.getLogger(__name__)


def launch_options(argv):
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--start-dir", default=os.getenv("NPA_START_DIR"))
    parser.add_argument("--title", default=os.getenv("NPA_WINDOW_TITLE", ""))
    parser.add_argument("--event-dir", default=os.getenv("NPA_EVENT_DIR"))
    return parser.parse_known_args(argv)


class IntegrationWarnings(QObject):
    # Service calls may originate outside the GUI thread.
    warning = pyqtSignal(str)

    def __init__(self, window):
        super().__init__(window)
        self.warning.connect(self.show_warning)

    def show_warning(self, text):
        box = QMessageBox(QMessageBox.Icon.Warning, "NPA", text, parent=self.parent())
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.setWindowModality(Qt.WindowModality.NonModal)
        box.show()


def create_window(options):
    folder = options.start_dir
    if folder and not (os.path.isabs(folder) and os.path.isdir(folder)
                       and os.access(folder, os.R_OK | os.X_OK)):
        folder = None
    window = FileExplorerApp(start_dir=folder, title=options.title)
    warnings = IntegrationWarnings(window)
    if options.start_dir and not folder:
        warnings.warning.emit("Cannot open the start directory. Using the default folder.")
    result_events.start(options.event_dir, folder, options.title, warnings.warning.emit)
    return window


def check_dependencies():
    """检查依赖项是否已安装"""
    required_packages = ['numpy', 'pandas', 'matplotlib', 'scipy', 'h5py', 'PyQt6']
    missing_packages = []
    
    for package in required_packages:
        try:
            __import__(package)
        except ImportError:
            missing_packages.append(package)
    
    if missing_packages:
        return False, missing_packages
    return True, []

def create_splash_screen():
    """创建闪屏窗口"""
    # 如果不存在自定义闪屏图像，则创建一个简单的纯色图像
    splash_img = QPixmap(400, 300)
    splash_img.fill(Qt.GlobalColor.white)
    splash = QSplashScreen(splash_img)
    
    # 添加闪屏文本
    splash.showMessage(
        "Loading NPA Data Visualizer...", 
        Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignCenter, 
        Qt.GlobalColor.darkBlue
    )
    return splash

if __name__ == "__main__":
    # 处理信号，确保硬关销点也有效
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    
    # 创建应用程序
    options, remaining = launch_options(sys.argv[1:])
    sys.argv[1:] = remaining
    app = QApplication(sys.argv)
    app.setStyle("Fusion")  # 使用Fusion样式，它在所有平台上看起来都很现代
    # 固定浅色调色板：不随 macOS 深色模式变化（否则未被样式表覆盖的部分会变成黑底）
    app.setPalette(light_palette())
    app.setApplicationName("NPA Data Visualizer")
    # 界面回调里未处理的异常：写日志并提示，程序不退出（PyQt6 默认会直接结束整个进程）
    error_guard = install_error_guard()
    
    # 应用全局样式表
    app.setStyleSheet(app_style())
    # 所有窗口的 matplotlib 图使用同一套图表样式（即使还没载入任何文件）
    StyleHelper.apply_plot_style()
    
    # 显示闪屏
    splash = create_splash_screen()
    splash.show()
    
    # 为GUI处理事件提供时间
    app.processEvents()
    
    # 检查依赖项
    deps_ok, missing_deps = check_dependencies()
    if not deps_ok:
        # 如果缺少依赖项，显示警告并继续（而不是直接退出）
        missing_str = ", ".join(missing_deps)
        QMessageBox.warning(
            None, 
            "Missing Dependencies", 
            f"The following required packages are missing: {missing_str}\n\n"
            "The application may not function correctly.\n"
            "Please install these packages using pip:"
            f"\n\npip install {' '.join(missing_deps)}"
        )
    
    # 显示主窗口
    window = create_window(options)
    app.aboutToQuit.connect(result_events.stop)
    
    # 等待一小段时间后关闭闪屏
    QTimer.singleShot(1500, splash.close)
    
    # 延迟显示主窗口，使闪屏效果更明显
    QTimer.singleShot(1500, window.show)
    
    # 设置应用程序的aboutToQuit信号处理，确保线程在退出前被清理
    def cleanup():
        # 强制清理任何可能还在运行的线程
        import threading
        # Give remaining Python threads a short opportunity to finish.
        try:
            for thread in threading.enumerate():
                if thread is not threading.main_thread():
                    if hasattr(thread, 'join') and thread.is_alive():
                        # 尝试在短时间内等待线程结束
                        thread.join(0.1)
        except Exception as e:
            logger.error("Thread cleanup failed (%s)", type(e).__name__)
    
    app.aboutToQuit.connect(cleanup)
    
    try:
        sys.exit(app.exec())
    except SystemExit:
        # 再次强制清理
        cleanup()
