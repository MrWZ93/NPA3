"""Startup-only release channel label; git failures must never break startup."""
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtWidgets import QApplication, QLabel


@pytest.mark.parametrize('result,suffix,accent', [
    ('stable\n', ' · Stable B4', False),
    ('arch-ux\n', ' · Test B4', True),
    ('HEAD\n', ' · B4', False),
    ('', ' · B4', False),
    (1, ' · B4', False),
    (FileNotFoundError('git'), ' · B4', False),
    (subprocess.TimeoutExpired('git', 1), ' · B4', False),
    (RuntimeError('unavailable'), ' · B4', False),
])
def test_startup_channel_text_color_and_single_detection(monkeypatch, result, suffix, accent):
    import gui.main_window as module
    from gui import APP_VERSION
    from gui.styles import COLORS
    app = QApplication.instance() or QApplication([])
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        if isinstance(result, Exception):
            raise result
        return SimpleNamespace(returncode=result if isinstance(result, int) else 0,
                               stdout=result if isinstance(result, str) else 'stable\n')

    monkeypatch.setattr(subprocess, 'run', run)
    window = module.FileExplorerApp()
    try:
        label = next(label for label in window.statusBar.findChildren(QLabel)
                     if APP_VERSION in label.text())
        assert label.text() == f'NPA v{APP_VERSION}{suffix}'
        assert (COLORS['warning'] in label.styleSheet()) is accent
        window.show()
        app.processEvents()
        window.statusBar.showMessage('test')
        app.processEvents()
        assert len(calls) == 1
        command, kwargs = calls[0]
        assert command == ['git', 'rev-parse', '--abbrev-ref', 'HEAD']
        assert Path(kwargs['cwd']) == Path(module.__file__).resolve().parents[1]
        assert 0 < kwargs['timeout'] <= 1
    finally:
        window.close()


def test_real_workspace_channel_shows_test_stage_without_branch_name():
    from gui.main_window import FileExplorerApp
    from gui import APP_VERSION
    app = QApplication.instance() or QApplication([])
    window = FileExplorerApp()
    try:
        assert any(label.text() == f'NPA v{APP_VERSION} · Test B4'
                   for label in window.statusBar.findChildren(QLabel))
    finally:
        window.close()


def test_app_stage_constant_exists_and_has_phase_format():
    import re
    import gui
    assert hasattr(gui, 'APP_STAGE')
    assert gui.APP_STAGE == 'B4'
    assert re.fullmatch(r'B[0-9]+', gui.APP_STAGE)
