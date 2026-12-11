"""全局异常处理（第 1 期设计文档 7.5）：界面回调里的异常不再让程序退出。

运行: QT_QPA_PLATFORM=offscreen pytest --import-mode=importlib tests/test_error_guard.py
"""
import os
import subprocess
import sys
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox

from gui import error_guard
from gui.error_guard import ErrorGuard, install_error_guard

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SLOT_RAISES = """
import sys
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QPushButton
app = QApplication([])
if sys.argv[1] == "guard":
    from gui.error_guard import install_error_guard
    guard = install_error_guard(log_dir=sys.argv[2], show_dialogs=False)
button = QPushButton("x")
button.clicked.connect(lambda: 1 / 0)
QTimer.singleShot(0, button.click)
QTimer.singleShot(200, lambda: (print("still running"), app.quit()))
sys.exit(app.exec())
"""


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def guard(app, tmp_path):
    g = ErrorGuard(log_dir=str(tmp_path), show_dialogs=False).install()
    shown = []
    g.reported.connect(lambda summary, details: shown.append(summary))
    g.shown = shown
    yield g
    g.uninstall()


def raise_and_handle(guard, make):
    try:
        make()
    except BaseException:
        guard.handle(*sys.exc_info())


def boom():
    raise ValueError("boom")


def other():
    raise KeyError("other")


def run_script(mode, log_dir):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT)
    return subprocess.run([sys.executable, "-c", SLOT_RAISES, mode, str(log_dir)], env=env, cwd=ROOT,
                          capture_output=True, text=True, timeout=120)


def test_without_the_guard_an_error_in_a_slot_ends_the_process(tmp_path):
    result = run_script("plain", tmp_path)
    assert result.returncode != 0 and "still running" not in result.stdout
    assert "ZeroDivisionError" in result.stderr


def test_with_the_guard_the_process_keeps_running(tmp_path):
    result = run_script("guard", tmp_path)
    assert result.returncode == 0 and "still running" in result.stdout
    assert "ZeroDivisionError" in result.stderr                              # 终端里照旧能看到
    log = (tmp_path / "errors.log").read_text(encoding="utf-8")
    assert "ZeroDivisionError" in log and "=====" in log


def test_error_is_logged_and_reported_once(guard, app):
    for _ in range(5):                                                       # 同一位置的同一种错误
        raise_and_handle(guard, boom)
    app.processEvents()
    assert guard.count == 5 and guard.shown == ["ValueError: boom"]
    log = open(guard.log_path, encoding="utf-8").read()
    assert log.count("ValueError: boom") == 5 and "Traceback (most recent call last)" in log
    raise_and_handle(guard, other)                                           # 另一种错误照常提示
    app.processEvents()
    assert guard.shown == ["ValueError: boom", "KeyError: 'other'"]


def test_same_error_is_reported_again_after_the_quiet_period(guard, app, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(error_guard.time, "monotonic", lambda: clock[0])
    raise_and_handle(guard, boom)
    clock[0] += error_guard.REPEAT_SECONDS + 1
    raise_and_handle(guard, boom)
    app.processEvents()
    assert guard.shown == ["ValueError: boom"] * 2


def test_installed_hook_catches_errors_raised_from_qt_callbacks(guard, app):
    from PyQt6.QtCore import QTimer

    assert sys.excepthook == guard.handle
    QTimer.singleShot(0, boom)
    for _ in range(20):
        app.processEvents()
    assert guard.shown == ["ValueError: boom"]                               # 而且测试进程还活着


def test_error_in_a_background_thread_is_reported_on_the_gui_thread(guard, app, monkeypatch):
    monkeypatch.setattr(threading, "excepthook", guard._handle_thread)       # pytest 在测试期间会换掉这个钩子
    seen = []
    guard.reported.connect(lambda *a: seen.append(threading.current_thread() is threading.main_thread()))
    thread = threading.Thread(target=boom, name="worker-7")
    thread.start()
    thread.join()
    app.processEvents()
    assert guard.shown == ["ValueError: boom"] and seen == [True]
    assert "(thread worker-7)" in open(guard.log_path, encoding="utf-8").read()


def test_keyboard_interrupt_and_exit_are_not_swallowed(guard, monkeypatch):
    passed = []
    monkeypatch.setattr(guard, "_previous", (lambda *a: passed.append(a[0]), guard._previous[1]))
    guard.handle(KeyboardInterrupt, KeyboardInterrupt(), None)
    guard.handle(SystemExit, SystemExit(0), None)
    assert passed == [KeyboardInterrupt, SystemExit] and guard.count == 0
    assert not os.path.exists(guard.log_path)


def test_log_is_rotated_when_it_grows_too_large(guard, monkeypatch):
    monkeypatch.setattr(error_guard, "MAX_LOG_BYTES", 200)
    for _ in range(4):
        raise_and_handle(guard, boom)
    assert os.path.exists(guard.log_path + ".1")
    assert os.path.getsize(guard.log_path) < 2_000


def test_unwritable_log_directory_does_not_raise(app, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    g = ErrorGuard(log_dir=str(blocker / "sub"), show_dialogs=False)         # 目录建不出来
    raise_and_handle(g, boom)
    assert g.count == 1


def test_dialog_is_non_blocking_and_only_one_is_open(app, tmp_path):
    g = ErrorGuard(log_dir=str(tmp_path), show_dialogs=True)
    raise_and_handle(g, boom)
    app.processEvents()                                                      # 没有卡在对话框里
    box = g._dialog
    assert isinstance(box, QMessageBox) and box.isVisible()
    assert "ValueError: boom" in box.informativeText() and g.log_path in box.informativeText()
    assert "Traceback" in box.detailedText()
    raise_and_handle(g, other)
    app.processEvents()
    assert g._dialog is box and g.count == 2                                 # 第二个错误只记日志
    box.accept()
    app.processEvents()
    assert g._dialog is None
    raise_and_handle(g, other)                                               # 30 秒内同一个错误：不再弹
    app.processEvents()
    assert g._dialog is None


def test_main_installs_the_guard():
    source = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
    assert "install_error_guard()" in source
    assert source.index("app = QApplication(sys.argv)") < source.index("install_error_guard()")


def test_install_returns_a_guard_that_can_be_removed(app, tmp_path):
    before = sys.excepthook
    g = install_error_guard(log_dir=str(tmp_path), show_dialogs=False)
    assert sys.excepthook == g.handle and threading.excepthook == g._handle_thread
    g.uninstall()
    assert sys.excepthook == before
