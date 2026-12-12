"""Startup-only release channel label; git failures must never break startup."""
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtWidgets import QApplication, QLabel


@pytest.mark.parametrize('result,suffix,accent', [
    ('main\n', '', False),
    ('stable\n', ' · Stable {stage}', False),
    ('arch-ux\n', ' · Test {stage}', True),
    ('HEAD\n', '', False),
    ('', '', False),
    (1, '', False),
    (FileNotFoundError('git'), '', False),
    (subprocess.TimeoutExpired('git', 1), '', False),
    (RuntimeError('unavailable'), '', False),
])
def test_startup_channel_text_color_and_single_detection(monkeypatch, tmp_path, result, suffix, accent):
    import gui.main_window as module
    from gui import APP_STAGE, APP_VERSION
    from gui.styles import COLORS
    app = QApplication.instance() or QApplication([])
    (tmp_path / '.git').touch()  # Worktrees use a file instead of a directory.
    monkeypatch.setattr(module, '__file__', str(tmp_path / 'gui/main_window.py'))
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
        assert label.text() == f'NPA v{APP_VERSION}' + suffix.format(stage=APP_STAGE)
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


def test_unpacked_release_ignores_enclosing_repository(tmp_path, monkeypatch):
    import gui.main_window as module
    # Simulate a successful git lookup inherited from a containing repository.
    (tmp_path / 'package/gui').mkdir(parents=True)
    monkeypatch.setattr(module, '__file__', str(tmp_path / 'package/gui/main_window.py'))
    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: SimpleNamespace(
        returncode=0, stdout='outer\n'))
    assert module._detect_release_branch() is None


def test_real_workspace_channel_omits_branch_name():
    from gui.main_window import FileExplorerApp
    from gui import APP_STAGE, APP_VERSION
    app = QApplication.instance() or QApplication([])
    window = FileExplorerApp()
    try:
        root = Path(__file__).resolve().parents[1]
        branch = ''
        if (root / '.git').exists():
            branch = subprocess.check_output(['git', 'branch', '--show-current'], cwd=root, text=True).strip()
        expected = f'NPA v{APP_VERSION}'
        if branch and branch != 'main':
            channel = 'Stable' if branch == 'stable' else 'Test'
            expected += f' · {channel} {APP_STAGE}'
        assert any(label.text() == expected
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
