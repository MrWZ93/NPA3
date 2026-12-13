"""The status bar and About use the same startup snapshot."""
from types import SimpleNamespace

import pytest
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox


@pytest.mark.parametrize('release,commit,modified', [
    (True, 'abcdef1', False),
    (False, 'abcdef1', False),
    (False, 'abcdef1', True),
    (False, None, False),
])
def test_startup_channel_text_color_and_single_detection(monkeypatch, release, commit, modified):
    import gui.main_window as module
    from gui import APP_STAGE, APP_VERSION
    from gui.styles import COLORS

    app = QApplication.instance() or QApplication([])
    display = APP_VERSION if release else f'{APP_VERSION}-dev'
    ref = f'v{APP_VERSION}' if release else commit or 'unverified'
    status = f'NPA v{display}' if release else f'NPA v{display} · {ref}'
    if modified:
        status += ' · modified'
    calls = []
    about = []

    def detect():
        calls.append(True)
        return SimpleNamespace(is_release=release, display=display, commit=commit,
                               release=APP_VERSION, status_text=status)

    monkeypatch.setattr(module, 'current_version', detect, raising=False)
    monkeypatch.setattr(QMessageBox, 'about', lambda parent, title, text: about.append(text))
    window = module.FileExplorerApp()
    try:
        label = next(label for label in window.statusBar.findChildren(QLabel)
                     if APP_VERSION in label.text())
        assert label.text() == status
        assert (COLORS['warning'] in label.styleSheet()) is (not release)
        window.show()
        app.processEvents()
        window.statusBar.showMessage('test')
        app.processEvents()
        window.show_about()
        assert f'Version {display} · {ref} · {APP_STAGE}' in about[0]
        assert len(calls) == 1
    finally:
        window.close()


def test_real_workspace_channel_omits_branch_name():
    from gui.main_window import FileExplorerApp
    from core.version_info import current_version
    app = QApplication.instance() or QApplication([])
    window = FileExplorerApp()
    try:
        assert any(label.text() == current_version().status_text
                   for label in window.statusBar.findChildren(QLabel))
    finally:
        window.close()


def test_app_stage_constant_exists_and_has_phase_format():
    import re
    import gui
    assert hasattr(gui, 'APP_STAGE')
    from core import APP_STAGE
    assert gui.APP_STAGE == APP_STAGE
    assert re.fullmatch(r'B[0-9]+(?:\.[0-9]+)?', gui.APP_STAGE)
