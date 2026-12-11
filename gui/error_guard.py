"""Keep the program running when a Python error escapes from a Qt callback (phase-1 design doc 7.5).

PyQt6 ends the whole process when an exception leaves a slot or an overridden Qt method while
sys.excepthook is still Python's default. install_error_guard() replaces the hook: the error is
written to a log file, printed to the terminal as before, and shown once in a non-blocking dialog.
"""
import os
import sys
import threading
import time
import traceback

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QApplication, QMessageBox

LOG_NAME = "errors.log"
MAX_LOG_BYTES = 2_000_000
REPEAT_SECONDS = 30.0


def default_log_directory():
    return os.path.abspath(os.path.expanduser(os.environ.get("NPA_CONFIG_DIR") or os.path.join("~", ".npa")))


class ErrorGuard(QObject):
    reported = pyqtSignal(str, str)               # summary, full traceback; delivered on the GUI thread

    def __init__(self, log_dir=None, show_dialogs=True, parent=None):
        super().__init__(parent)
        self.log_path = os.path.join(log_dir or default_log_directory(), LOG_NAME)
        self.show_dialogs = show_dialogs
        self.count = 0                            # every error handled, shown or not
        self._seen = {}                           # (type name, file, line) -> time last shown
        self._lock = threading.Lock()
        self._dialog = None
        self._previous = (None, None)
        # 排队送达：提示框在出错的回调返回之后才出现，不会在重绘途中开对话框
        self.reported.connect(self._show, Qt.ConnectionType.QueuedConnection)

    # ------------------------------------------------------------ hooks
    def install(self):
        self._previous = (sys.excepthook, threading.excepthook)
        sys.excepthook = self.handle
        threading.excepthook = self._handle_thread
        return self

    def uninstall(self):
        if self._previous[0] is not None:
            sys.excepthook, threading.excepthook = self._previous
            self._previous = (None, None)

    def _handle_thread(self, args):
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread is not None else "?"
        self.handle(args.exc_type, args.exc_value, args.exc_traceback, where=f"thread {name}")

    def handle(self, exc_type, exc, tb, where=""):
        if issubclass(exc_type, (KeyboardInterrupt, SystemExit)) or QApplication.instance() is None:
            (self._previous[0] or sys.__excepthook__)(exc_type, exc, tb)      # 不拦截：Ctrl+C、退出、启动阶段
            return
        try:
            details = "".join(traceback.format_exception(exc_type, exc, tb))
            summary = f"{exc_type.__name__}: {exc}".strip()
            frames = traceback.extract_tb(tb)
            key = (exc_type.__name__, frames[-1].filename if frames else "", frames[-1].lineno if frames else 0)
            now = time.monotonic()
            with self._lock:
                self.count += 1
                last = self._seen.get(key)
                show = last is None or now - last > REPEAT_SECONDS
                if show:
                    self._seen[key] = now
            stream = sys.__stderr__ or sys.stderr
            if stream is not None:
                stream.write(details)
                stream.flush()
            self._write(details, where)
            if show:
                self.reported.emit(summary, details)
        except Exception:                                                     # 处理本身绝不能再抛
            pass

    # ------------------------------------------------------------ log
    def _write(self, details, where=""):
        try:
            os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
            with self._lock:
                if os.path.exists(self.log_path) and os.path.getsize(self.log_path) > MAX_LOG_BYTES:
                    os.replace(self.log_path, self.log_path + ".1")
                with open(self.log_path, "a", encoding="utf-8") as handle:
                    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
                    handle.write(f"\n===== {stamp}{'  (' + where + ')' if where else ''} =====\n{details}")
        except OSError:
            pass

    # ------------------------------------------------------------ dialog
    def _show(self, summary, details):
        if not self.show_dialogs or self._dialog is not None:
            return                                                            # 已有提示框开着：只记日志
        box = QMessageBox(QApplication.activeWindow())
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Unexpected error")
        box.setText("Something went wrong, but NPA is still running.")
        box.setInformativeText(
            f"{summary}\n\nWhat you were doing may not have finished. If anything looks wrong, "
            f"save your work and restart NPA.\n\nDetails were saved to:\n{self.log_path}")
        box.setDetailedText(details)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        box.finished.connect(self._dialog_closed)
        self._dialog = box
        box.open()                                                            # 不阻塞，不开嵌套事件循环

    def _dialog_closed(self, *args):
        self._dialog = None


def install_error_guard(log_dir=None, show_dialogs=True):
    """Install the guard and return it (keep a reference for the lifetime of the application)."""
    return ErrorGuard(log_dir, show_dialogs).install()
