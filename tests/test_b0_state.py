"""B0 persistence and input regressions; all user data is isolated."""
import pytest
import json
from pathlib import Path

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QInputDialog


@pytest.fixture
def processed_window(monkeypatch):
    from gui.main_window import FileExplorerApp

    app = QApplication.instance() or QApplication([])
    loaded, renamed = [], []
    monkeypatch.setattr(FileExplorerApp, "on_processed_file_selected", lambda self, item: loaded.append(item.text()))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a: (renamed.append(a[-1]) or "", False))
    window = FileExplorerApp()
    window.processed_files_widget.add_file("/unused/example.h5")
    window.show()
    app.processEvents()
    yield app, window, loaded, renamed
    window.close()


def test_processed_double_click_only_renames(processed_window):
    app, window, loaded, renamed = processed_window
    listing = window.processed_files_widget.files_list
    view = listing.viewport()
    point = listing.visualItemRect(listing.item(0)).center()
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    QTest.mouseClick(view, left, none, point)
    QApplication.sendEvent(view, QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(point),
                           QPointF(view.mapToGlobal(point)), left, left, none))
    QTest.mouseRelease(view, left, none, point)
    QTest.qWait(QApplication.doubleClickInterval() + 100)
    assert renamed == ["example.h5"]
    assert loaded == []


def test_processed_single_click_loads_after_system_interval(processed_window):
    app, window, loaded, renamed = processed_window
    listing = window.processed_files_widget.files_list
    QTest.mouseClick(listing.viewport(), Qt.MouseButton.LeftButton,
                     pos=listing.visualItemRect(listing.item(0)).center())
    assert loaded == []
    QTest.qWait(QApplication.doubleClickInterval() + 100)
    assert loaded == ["example.h5"]
    assert renamed == []


def test_processed_return_loads_immediately_and_cancels_pending(processed_window):
    app, window, loaded, renamed = processed_window
    listing = window.processed_files_widget.files_list
    listing.setCurrentRow(0)
    listing.itemClicked.emit(listing.item(0))
    QTest.keyClick(listing, Qt.Key.Key_Return)
    assert loaded == ['example.h5']
    QTest.qWait(QApplication.doubleClickInterval() + 100)
    assert loaded == ['example.h5']
    assert renamed == []


def test_processed_clear_cancels_pending(processed_window):
    app, window, loaded, renamed = processed_window
    listing = window.processed_files_widget.files_list
    listing.itemClicked.emit(listing.item(0))
    listing.clear()
    QTest.qWait(QApplication.doubleClickInterval() + 100)
    assert loaded == []


def test_config_directory_environment_explicit_and_default(isolated_user_data, monkeypatch):
    from utils.config_manager import ConfigManager, config_directory
    from api.http_bridge import config_directory as bridge_directory

    for value, expected in (
        ('relative/config', isolated_user_data.work / 'relative/config'),
        ('~/other-config', isolated_user_data.home / 'other-config'),
        ('', isolated_user_data.home / '.npa'),
    ):
        monkeypatch.setenv('NPA_CONFIG_DIR', value)
        assert config_directory() == str(expected)
        assert config_directory() == bridge_directory()
        manager = ConfigManager()
        assert manager.config_dir == config_directory()
        assert Path(manager.config_file).is_file()
    monkeypatch.delenv('NPA_CONFIG_DIR')
    assert config_directory() == str(isolated_user_data.home / '.npa')
    explicit = isolated_user_data.work / 'explicit'
    assert ConfigManager(config_dir=explicit).config_dir == str(explicit)


def test_icons_follow_config_directory(isolated_user_data):
    from gui.styles import _ensure_arrow_icons
    app = QApplication.instance() or QApplication([])
    paths = _ensure_arrow_icons()
    assert all(Path(p).parent == isolated_user_data.config_dir / 'ui_icons' for p in paths)
    assert all(Path(p).is_file() for p in paths)
    assert not (isolated_user_data.home / '.npa').exists()


@pytest.mark.parametrize('content', ['{broken', '[]', 'null', '42'])
def test_invalid_config_document_uses_independent_defaults(isolated_user_data, content):
    from utils.config_manager import ConfigManager, DEFAULT_CONFIG
    (isolated_user_data.config_dir / 'config.json').write_text(content)
    manager = ConfigManager()
    assert manager.config['window_size'] == [1200, 800]
    manager.config['window_size'][0] = 1
    assert DEFAULT_CONFIG['window_size'] == [1200, 800]


def test_histogram_migrates_once_without_touching_legacy(isolated_user_data, monkeypatch):
    import builtins
    from utils.config_manager import ConfigManager
    legacy = isolated_user_data.legacy_settings_dir
    legacy.mkdir()
    for key in ('histogram_export', 'histogram_copy'):
        (legacy / f'{key}_settings.json').write_text(json.dumps({'old': key}))
    original = {p.name: p.read_bytes() for p in legacy.iterdir()}
    manager = ConfigManager()
    assert manager.config['histogram_export'] == {'old': 'histogram_export'}
    assert manager.config['histogram_copy'] == {'old': 'histogram_copy'}
    real_open = builtins.open

    def no_legacy_access(path, *args, **kwargs):
        assert not str(path).startswith(str(legacy))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, 'open', no_legacy_access)
    first, second = ConfigManager(), ConfigManager()
    first.update_config('histogram_copy', {'columns': ['mu']})
    assert first.last_save_succeeded
    assert second.load_config()['histogram_copy'] == {'columns': ['mu']}
    assert second.load_config()['histogram_export'] == {'old': 'histogram_export'}
    assert {p.name: p.read_bytes() for p in legacy.iterdir()} == original


def test_histogram_migration_preserves_new_values_and_ignores_bad_legacy(isolated_user_data):
    from utils.config_manager import ConfigManager
    legacy = isolated_user_data.legacy_settings_dir
    legacy.mkdir()
    (legacy / 'histogram_export_settings.json').write_text('{broken')
    (legacy / 'histogram_copy_settings.json').write_text('{"old": true}')
    (isolated_user_data.config_dir / 'config.json').write_text('{"histogram_copy": {"new": true}}')
    manager = ConfigManager(legacy_settings_dir=legacy)
    assert manager.config['histogram_copy'] == {'new': True}
    assert 'histogram_export' not in manager.config


def test_notes_migration_copies_and_relocates_index_once(isolated_user_data, monkeypatch):
    from utils.notes_manager import NotesManager
    source = isolated_user_data.work / 'notes'
    source.mkdir()
    (source / 'record.txt').write_text('original note')
    (source / 'notes_index.json').write_text(json.dumps({'data.abf': {'id': './notes/record.txt'}}))
    originals = {p.name: p.read_bytes() for p in source.iterdir()}
    manager = NotesManager()
    target = isolated_user_data.notes_dir
    assert (target / 'record.txt').read_text() == 'original note'
    assert manager.notes_index['data.abf']['id'] == str(target / 'record.txt')
    assert {p.name: p.read_bytes() for p in source.iterdir()} == originals
    (target / 'record.txt').unlink()
    NotesManager()
    assert not (target / 'record.txt').exists()
    elsewhere = isolated_user_data.work / 'elsewhere'
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert NotesManager().notes_dir == str(target)


def test_notes_nonempty_destination_is_never_overwritten(isolated_user_data):
    from utils.notes_manager import NotesManager
    source = isolated_user_data.work / 'notes'
    source.mkdir()
    (source / 'old.txt').write_text('old')
    target = isolated_user_data.notes_dir
    target.mkdir()
    (target / 'keep.txt').write_text('new')
    NotesManager()
    assert sorted(p.name for p in target.iterdir()) == ['keep.txt']
    explicit = isolated_user_data.work / 'explicit-notes'
    assert NotesManager(explicit).notes_dir == str(explicit)
    assert list(explicit.iterdir()) == []


def test_notes_configuration_injection(isolated_user_data):
    from utils.notes_manager import NotesManager
    config = isolated_user_data.work / 'injected'
    manager = NotesManager(config_dir=config)
    assert manager.notes_dir == str(config / 'notes')
    assert manager.save_note(str(isolated_user_data.work / 'synthetic.abf'), 'test note')
    assert manager.load_note(str(isolated_user_data.work / 'synthetic.abf')) == 'test note'


def test_note_files_are_untracked_and_ignored():
    import subprocess
    root = Path(__file__).resolve().parents[1]
    assert subprocess.check_output(['git', 'ls-files', 'notes', 'notes_index.json'], cwd=root) == b''
    assert subprocess.run(['git', 'check-ignore', 'notes/notes_index.json'], cwd=root,
                          capture_output=True).returncode == 0


def test_root_version_uses_gui_source():
    import runpy
    from gui import APP_VERSION
    root = Path(__file__).resolve().parents[1]
    from core import APP_VERSION as core_version
    assert runpy.run_path(str(root / '__init__.py'))['__version__'] == APP_VERSION == core_version


def test_window_restores_saved_state(isolated_user_data, monkeypatch):
    from utils.config_manager import ConfigManager
    from gui.main_window import FileExplorerApp
    monkeypatch.setattr(FileExplorerApp, 'screen', lambda self: None)
    app = QApplication.instance() or QApplication([])
    settings = {'window_size': [1400, 900], 'splitter_sizes': [260, 820, 320],
                'right_splitter_sizes': [240, 600], 'sampling_rate': 12345.0,
                'visible_channels': ['Current']}
    ConfigManager().save_config(settings)
    window = FileExplorerApp()
    assert [window.width(), window.height()] == settings['window_size']
    assert window.viz_controls_tab.sampling_rate_input.value() == 12345
    assert window.visualizer.sampling_rate == 12345
    assert window.visualizer.visible_channels == ['Current']
    window.show()
    app.processEvents()
    window.splitter.setSizes([250, 750, 350])
    window.right_splitter.setSizes([250, 550])
    sizes, right = window.splitter.sizes(), window.right_splitter.sizes()
    window.close()
    again = FileExplorerApp()
    again.show()
    app.processEvents()
    assert again.splitter.sizes() == sizes
    assert again.right_splitter.sizes() == right
    again.close()


@pytest.mark.parametrize('bad', [None, 'bad', [], {}, True, -1, float('nan'), float('inf'), 10**100,
                                [0, 0], [-1, 200], [True, 100], [1200, 'bad'],
                                [1200.0, 800.0], [0, 800], [''], [1200]])
def test_window_invalid_state_falls_back(isolated_user_data, bad, monkeypatch):
    from utils.config_manager import ConfigManager
    from gui.main_window import FileExplorerApp
    monkeypatch.setattr(FileExplorerApp, 'screen', lambda self: None)
    from utils.config_manager import DEFAULT_CONFIG
    app = QApplication.instance() or QApplication([])
    keys = ('window_size', 'splitter_sizes', 'right_splitter_sizes', 'sampling_rate', 'visible_channels')
    ConfigManager().save_config({key: bad for key in keys})
    window = FileExplorerApp()
    assert [window.width(), window.height()] == [1200, 800]
    assert window.viz_controls_tab.sampling_rate_input.value() == 50000
    assert window.visualizer.visible_channels == []
    assert window._saved_sizes('splitter_sizes', 3) == DEFAULT_CONFIG['splitter_sizes']
    expected_right = bad if bad == [0, 800] else DEFAULT_CONFIG['right_splitter_sizes']
    assert window._saved_sizes('right_splitter_sizes', 2) == expected_right
    window.close()


def test_saved_channel_fallback_and_explicit_preference_priority(isolated_user_data, write_lda, wait_for_background):
    from utils.config_manager import ConfigManager
    from gui.main_window import FileExplorerApp
    app = QApplication.instance() or QApplication([])
    v, i = 'Membrane Voltage (mV)', 'Membrane Current (pA)'
    ConfigManager().save_config({'visible_channels': [v], 'channel_visibility': {
        'lda/Membrane Voltage': False, 'lda/Membrane Current': True}})
    path = write_lda(isolated_user_data.work / 'recording.tdms')['path']
    window = FileExplorerApp()
    assert window._load_timeseries_file(path)
    wait_for_background(window)
    assert window.visualizer.visible_channels == [i]
    window.close()
    ConfigManager().save_config({'visible_channels': [v]})
    window = FileExplorerApp()
    assert window._load_timeseries_file(path)
    wait_for_background(window)
    assert window.visualizer.visible_channels == [v]
    window.close()
    migrated = json.loads(Path(window.config_manager.config_file).read_text())
    assert 'visible_channels' not in migrated
    assert migrated['channel_visibility']
    again = FileExplorerApp()
    assert again._load_timeseries_file(path)
    wait_for_background(again)
    assert again.visualizer.visible_channels == [v]
    again.close()


def test_notes_failed_copy_can_retry(isolated_user_data, monkeypatch):
    import shutil
    from utils.notes_manager import NotesManager
    source = isolated_user_data.work / 'notes'
    source.mkdir()
    (source / 'one.txt').write_text('keep')
    original_copy = shutil.copytree

    def fail_copy(src, dst, *args, **kwargs):
        Path(dst).mkdir()
        (Path(dst) / 'partial.txt').write_text('partial')
        raise OSError('simulated interrupted migration')

    monkeypatch.setattr(shutil, 'copytree', fail_copy)
    NotesManager()
    assert list(isolated_user_data.notes_dir.iterdir()) == []
    monkeypatch.setattr(shutil, 'copytree', original_copy)
    NotesManager()
    assert (isolated_user_data.notes_dir / 'one.txt').read_text() == 'keep'
    assert not (isolated_user_data.notes_dir / 'partial.txt').exists()


def test_notes_bad_legacy_index_preserves_note_files(isolated_user_data):
    from utils.notes_manager import NotesManager
    source = isolated_user_data.work / 'notes'
    source.mkdir()
    (source / 'one.txt').write_text('keep')
    (source / 'notes_index.json').write_text('{broken')
    manager = NotesManager()
    assert manager.notes_index == {}
    assert (isolated_user_data.notes_dir / 'one.txt').read_text() == 'keep'
    assert (isolated_user_data.notes_dir / 'notes_index.json').read_text() == '{broken'


def test_left_load_cancels_pending_right_load(isolated_user_data, monkeypatch, wait_for_background):
    from gui.main_window import FileExplorerApp
    from PyQt6.QtWidgets import QListWidgetItem
    app = QApplication.instance() or QApplication([])
    window = FileExplorerApp()
    loaded = []
    monkeypatch.setattr(window, '_load_timeseries_file', lambda path, **kw: loaded.append(path))
    right_path = str(isolated_user_data.work / 'right.h5')
    left_path = str(isolated_user_data.work / 'left.csv')
    Path(left_path).write_text('Time,Current\n0,1\n')
    window.processed_files_widget.add_file(right_path)
    listing = window.processed_files_widget.files_list
    listing.setCurrentRow(0)
    listing.itemClicked.emit(listing.item(0))
    left = QListWidgetItem('left.csv')
    left.setData(Qt.ItemDataRole.UserRole, left_path)
    window.on_file_selected(left)
    wait_for_background(window)
    QTest.qWait(QApplication.doubleClickInterval() + 100)
    assert loaded == [left_path]
    window.close()


def test_unshown_window_close_cancels_pending_right_load(monkeypatch):
    from gui.main_window import FileExplorerApp
    app = QApplication.instance() or QApplication([])
    loaded = []
    monkeypatch.setattr(FileExplorerApp, 'on_processed_file_selected', lambda *a: loaded.append(True))
    window = FileExplorerApp()
    window.processed_files_widget.add_file('/unused/a.h5')
    listing = window.processed_files_widget.files_list
    listing.itemClicked.emit(listing.item(0))
    window.close()
    QTest.qWait(QApplication.doubleClickInterval() + 100)
    assert loaded == []


def test_return_loads_current_item_without_selection(monkeypatch):
    from gui.main_window import FileExplorerApp
    app = QApplication.instance() or QApplication([])
    window = FileExplorerApp()
    loaded = []
    monkeypatch.setattr(window, '_load_timeseries_file', lambda path, **kw: loaded.append(path))
    window.processed_files_widget.add_file('/unused/a.h5')
    listing = window.processed_files_widget.files_list
    listing.setCurrentRow(0)
    listing.clearSelection()
    assert listing.currentItem() is not None and not listing.selectedItems()
    QTest.keyClick(listing, Qt.Key.Key_Return)
    assert loaded == ['/unused/a.h5']
    window.close()


def test_corrupt_config_is_backed_up_before_migration(isolated_user_data):
    from utils.config_manager import ConfigManager
    path = isolated_user_data.config_dir / 'config.json'
    broken = b'{"recoverable": 123, BROKEN'
    path.write_bytes(broken)
    manager = ConfigManager()
    backups = list(path.parent.glob('config.json.corrupt-*.bak'))
    assert len(backups) == 1
    assert backups[0].read_bytes() == broken
    assert json.loads(path.read_text())['_histogram_settings_migrated'] is True


@pytest.mark.parametrize('screen_size,expected', [((1000, 700), [1000, 700]),
                                                ((1600, 1000), [1400, 900]),
                                                (None, [1400, 900])])
def test_window_size_is_clipped_to_available_screen(monkeypatch, screen_size, expected):
    from types import SimpleNamespace
    from PyQt6.QtCore import QRect
    from gui.main_window import FileExplorerApp
    from utils.config_manager import ConfigManager
    app = QApplication.instance() or QApplication([])
    screen = None if screen_size is None else SimpleNamespace(
        availableGeometry=lambda: QRect(0, 0, *screen_size))
    monkeypatch.setattr(FileExplorerApp, 'screen', lambda self: screen)
    ConfigManager().save_config({'window_size': [1400, 900]})
    window = FileExplorerApp()
    assert [window.width(), window.height()] == expected
    window.close()


def test_ui_filter_has_no_direct_fixture_call():
    import ast
    source = Path(__file__).with_name('test_ui_and_filter.py').read_text()
    module = ast.parse(source)
    assert not any(isinstance(node, ast.If) and '__main__' in ast.unparse(node.test)
                   for node in module.body)


def test_corrupt_config_backup_failure_does_not_overwrite(isolated_user_data, monkeypatch):
    import shutil
    from utils.config_manager import ConfigManager
    path = isolated_user_data.config_dir / 'config.json'
    path.write_bytes(b'{broken')
    def fail_copy(*args, **kwargs):
        raise OSError('backup unavailable')
    monkeypatch.setattr(shutil, 'copy2', fail_copy)
    manager = ConfigManager()
    assert not manager.last_save_succeeded
    assert path.read_bytes() == b'{broken'


def test_direct_timeseries_load_cancels_pending_right_load(monkeypatch, wait_for_background):
    from gui.main_window import FileExplorerApp
    from core.data_processor import FileDataProcessor
    from PyQt6.QtWidgets import QMessageBox
    app = QApplication.instance() or QApplication([])
    window = FileExplorerApp()
    widget = window.processed_files_widget
    widget.add_file('/unused/a.h5')
    widget.files_list.itemClicked.emit(widget.files_list.item(0))
    monkeypatch.setattr(FileDataProcessor, 'load_file', lambda self, path, *, compute_fingerprint: (False, None, {}))
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: None)
    window._load_timeseries_file('/unused/b.h5', is_processed=True)
    wait_for_background(window)
    assert not widget._click_timer.isActive()
    assert widget._pending_item is None
    window.close()
