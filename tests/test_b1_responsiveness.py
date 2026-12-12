"""B1 async UI contracts; synthetic data only, bounded Qt event-loop waits."""
import json
import threading
import time
from pathlib import Path

import numpy as np
from core.processing_ops import ProcessingOp
import pytest
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox


def wait_until(predicate, timeout=5000):
    deadline = time.monotonic() + timeout / 1000
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(10)
    assert predicate(), "Timed out waiting for async UI completion"


@pytest.fixture
def window(monkeypatch):
    from gui.main_window import FileExplorerApp
    app = QApplication.instance() or QApplication([])
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args[2]))
    win = FileExplorerApp()
    win._test_warnings = warnings
    yield win
    wait_until(lambda: not getattr(win, '_job', None))
    win.close()
    app.processEvents()


def test_successful_reload_clears_corrupt_backup_flag(isolated_user_data):
    from utils.config_manager import ConfigManager
    manager = ConfigManager()
    path = Path(manager.config_file)
    path.write_text('{broken')
    manager.load_config()
    path.write_text(json.dumps({'_histogram_settings_migrated': True, 'repaired': True}))
    manager.update_config('new', 1)
    assert not list(path.parent.glob('*.bak'))
    assert json.loads(path.read_text())['repaired'] is True


def test_load_runs_off_gui_and_ignores_reentry_after_cancelling_pending(window, monkeypatch):
    from core.data_processor import FileDataProcessor
    entered, release = threading.Event(), threading.Event()
    threads, completed, heartbeat = [], [], []
    gui_thread = threading.get_ident()

    def load(processor, path, *, compute_fingerprint):
        assert compute_fingerprint is False  # display must not wait for verification
        threads.append(threading.get_ident())
        entered.set()
        assert release.wait(3), 'loader was not released'
        processor.current_data = {'Current': np.arange(8.)}
        return True, processor.current_data, {}

    monkeypatch.setattr(FileDataProcessor, 'load_file', load)
    assert hasattr(window, 'load_finished'), 'async completion signal is required'
    window.load_finished.connect(lambda path, ok: completed.append((path, ok, threading.get_ident())))
    try:
        assert window._load_timeseries_file('/synthetic/first.csv')
        wait_until(entered.is_set)
        assert 'Loading' in window.statusBar.currentMessage()
        assert 'first.csv' in window.statusBar.currentMessage()
        QTimer.singleShot(0, lambda: heartbeat.append(True))
        wait_until(lambda: bool(heartbeat))
        widget = window.processed_files_widget
        widget.add_file('/synthetic/pending.h5')
        widget.files_list.itemClicked.emit(widget.files_list.item(0))
        assert not window._load_timeseries_file('/synthetic/ignored.csv')
        assert not widget._click_timer.isActive()
        assert 'Busy' in window.statusBar.currentMessage()
        assert window.current_file_path is None
    finally:
        release.set()
    wait_until(lambda: bool(completed))
    assert threads == [threads[0]] and threads[0] != gui_thread
    assert completed == [('/synthetic/first.csv', True, gui_thread)]
    assert window.current_file_path == '/synthetic/first.csv'
    np.testing.assert_array_equal(window.visualizer.original_data['Current'], np.arange(8.))
    assert window.cursor().shape() != Qt.CursorShape.BusyCursor


@pytest.mark.parametrize('raises', [False, True])
def test_processed_load_failure_is_visible_and_preserves_data(window, monkeypatch, raises):
    from core.data_processor import FileDataProcessor
    old = {'Current': np.array([1., 2.])}
    window.data_processor.current_data = old
    window.current_file_path = '/old.csv'

    def fail(processor, path, *, compute_fingerprint):
        assert compute_fingerprint is False  # display must not wait for verification
        if raises:
            raise OSError('read failed')
        return False, None, {'Error': 'read failed'}

    monkeypatch.setattr(FileDataProcessor, 'load_file', fail)
    assert hasattr(window, 'load_finished')
    completed = []
    window.load_finished.connect(lambda path, ok: completed.append(ok))
    window._load_timeseries_file('/bad.h5', is_processed=True)
    wait_until(lambda: bool(completed))
    assert completed == [False]
    assert 'read failed' in window._test_warnings[0]
    assert window.data_processor.current_data is old
    assert window.current_file_path == '/old.csv'


def test_close_while_loading_defers_safely(window, monkeypatch):
    from core.data_processor import FileDataProcessor
    entered, release = threading.Event(), threading.Event()

    def load(processor, path, *, compute_fingerprint):
        assert compute_fingerprint is False  # display must not wait for verification
        entered.set()
        assert release.wait(3)
        return False, None, {'Error': 'ignored after close'}

    monkeypatch.setattr(FileDataProcessor, 'load_file', load)
    assert hasattr(window, 'load_finished')
    window.show()
    try:
        window._load_timeseries_file('/slow.csv')
        wait_until(entered.is_set)
        assert window.close() is False
        assert window.isVisible()
    finally:
        release.set()
    wait_until(lambda: not window.isVisible())
    assert not window._test_warnings
    assert window._close_pending is False
    # A reused window must not discard a subsequent successful result.
    applied = []
    window.show()
    window._start_job('process', lambda: 42, lambda value: applied.append(value) or True, 'test')
    wait_until(lambda: window._job is None)
    assert applied == [42]
    assert window.isVisible()


@pytest.mark.parametrize('preview', [False, True])
def test_processing_runs_off_gui_rejects_overlap_and_applies_on_main(window, monkeypatch, preview):
    from core.data_processor import FileDataProcessor
    from gui.components.filter_comparison_dialog import FilterComparisonDialog
    entered, release = threading.Event(), threading.Event()
    threads, applied, completed = [], [], []
    gui_thread = threading.get_ident()
    window.current_file_path = '/synthetic/source.csv'
    window.data_processor.current_data = {'Current': np.arange(8.)}
    window.processing_tab.current_operation = ProcessingOp.LOW_PASS
    monkeypatch.setattr(window.processing_tab, 'get_parameters', lambda: {'cutoff': 100})
    monkeypatch.setattr(QMessageBox, 'information', lambda *a: pytest.fail('Success must be nonmodal'))
    monkeypatch.setattr(FilterComparisonDialog, 'exec', lambda self: 1)
    original_apply = window._apply_processed_result

    def apply(*args, **kwargs):
        applied.append(threading.get_ident())
        original_apply(*args, **kwargs)

    def process(processor, operation, params, axis):
        threads.append(threading.get_ident())
        entered.set()
        assert release.wait(3)
        return True, {'Current': np.ones(8)}, 'Processing successful'

    monkeypatch.setattr(window, '_apply_processed_result', apply)
    monkeypatch.setattr(FileDataProcessor, 'process_data', process)
    assert hasattr(window, 'processing_finished')
    window.processing_finished.connect(lambda kind, ok: completed.append((kind, ok)))
    try:
        (window.preview_filter_comparison if preview else window.process_data)()
        wait_until(entered.is_set)
        assert window.cursor().shape() == Qt.CursorShape.BusyCursor
        window.process_data()
        window.preview_filter_comparison()
        assert not window._load_timeseries_file('/ignored.csv')
        assert 'Busy' in window.statusBar.currentMessage()
        assert window.processed_data is None
    finally:
        release.set()
    wait_until(lambda: bool(completed))
    assert len(threads) == 1 and threads[0] != gui_thread
    assert applied == [gui_thread]
    assert completed == [('preview' if preview else 'process', True)]
    np.testing.assert_array_equal(window.processed_data['Current'], np.ones(8))
    assert 'Processing complete' in window.statusBar.currentMessage()


@pytest.mark.parametrize('preview', [False, True])
@pytest.mark.parametrize('raises', [False, True])
def test_processing_errors_are_visible_and_reset_busy(window, monkeypatch, preview, raises):
    from core.data_processor import FileDataProcessor
    window.current_file_path = '/synthetic/source.csv'
    old = {'Current': np.arange(8.)}
    window.data_processor.current_data = old
    window.processing_tab.current_operation = ProcessingOp.LOW_PASS
    monkeypatch.setattr(window.processing_tab, 'get_parameters', lambda: {})

    def fail(*args):
        if raises:
            raise ValueError('bad filter')
        return False, None, 'bad filter'

    monkeypatch.setattr(FileDataProcessor, 'process_data', fail)
    assert hasattr(window, 'processing_finished')
    completed = []
    window.processing_finished.connect(lambda kind, ok: completed.append(ok))
    (window.preview_filter_comparison if preview else window.process_data)()
    wait_until(lambda: bool(completed))
    assert completed == [False]
    assert 'bad filter' in window._test_warnings[0]
    assert window.data_processor.current_data is old
    assert window.processing_tab.process_button.isEnabled()
    assert window.cursor().shape() != Qt.CursorShape.BusyCursor


def test_save_empty_name_completes_once_without_success_dialog(window, monkeypatch, tmp_path):
    from PyQt6.QtWidgets import QFileDialog
    import h5py
    window.current_folder = str(tmp_path)
    window.current_file_path = str(tmp_path / 'source.csv')
    window.data_processor.file_path = window.current_file_path
    window.data_processor.file_type = '.csv'
    window._apply_timeseries(window.current_file_path, {'Current': np.arange(8.)}, {}, True)
    window.processing_tab.filename_input.clear()
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *a: str(tmp_path))
    monkeypatch.setattr(QMessageBox, 'information', lambda *a: pytest.fail('Save must complete without OK'))
    window.save_processed_data()
    with h5py.File(tmp_path / 'proc_0000.h5') as result:
        np.testing.assert_array_equal(result['Current'][:], np.arange(8.))
    assert 'File saved' in window.statusBar.currentMessage()


def test_left_arrows_select_and_return_loads_cancelling_right(window, tmp_path):
    directory = tmp_path / 'files'
    directory.mkdir()
    path = directory / 'keyboard.csv'
    path.write_text('Time,Current\n0,1\n1,2\n')
    window.load_folder_contents(str(directory))
    window.file_list.setCurrentRow(0)
    QTest.keyClick(window.file_list, Qt.Key.Key_Down)
    assert window.file_list.currentItem().text() == 'keyboard.csv'
    assert window.current_file_path is None
    right = window.processed_files_widget
    right.add_file('/pending.h5')
    right.files_list.itemClicked.emit(right.files_list.item(0))
    QTest.keyClick(window.file_list, Qt.Key.Key_Return)
    assert not right._click_timer.isActive()
    wait_until(lambda: window.current_file_path == str(path))
    np.testing.assert_array_equal(window.data_processor.current_data['Current'], [1., 2.])


def test_recent_folders_persist_order_cap_reopen_and_clear(window, tmp_path):
    from utils.config_manager import ConfigManager
    folders = []
    for i in range(12):
        folder = tmp_path / str(i)
        folder.mkdir()
        folders.append(str(folder))
        window.load_folder_contents(str(folder))
    assert ConfigManager().get_recent_folders() == list(reversed(folders[2:]))
    window.load_folder_contents(folders[5])
    expected = [folders[5]] + [p for p in reversed(folders[2:]) if p != folders[5]]
    assert ConfigManager().get_recent_folders() == expected
    # A fresh window must populate its menu from the persisted configuration.
    from gui.main_window import FileExplorerApp
    again = FileExplorerApp()
    try:
        actions = again.recent_folders_menu.actions()
        target = next(a for a in actions if a.text() == folders[5])
        target.trigger()
        assert again.current_folder == folders[5]
        assert again.folder_path.text() == folders[5]
        next(a for a in again.recent_folders_menu.actions() if a.text() == 'Clear Recent Folders').trigger()
        assert ConfigManager().get_recent_folders() == []
    finally:
        again.close()


def test_drop_file_uses_async_load_and_cancels_pending(window, tmp_path):
    from PyQt6.QtCore import QMimeData, QPoint, QPointF, QUrl
    from PyQt6.QtGui import QDragEnterEvent, QDropEvent
    path = tmp_path / 'drop.csv'
    path.write_text('Time,Current\n0,3\n1,4\n')
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    assert window.acceptDrops()
    drag = QDragEnterEvent(QPoint(10, 10), Qt.DropAction.CopyAction, mime,
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.dragEnterEvent(drag)
    assert drag.isAccepted()
    right = window.processed_files_widget
    right.add_file('/pending.h5')
    right.files_list.itemClicked.emit(right.files_list.item(0))
    drop = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                     Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.dropEvent(drop)
    assert not right._click_timer.isActive()
    wait_until(lambda: window.current_file_path == str(path))
    np.testing.assert_array_equal(window.data_processor.current_data['Current'], [3., 4.])


@pytest.mark.parametrize('entry', ['left', 'keyboard', 'drop', 'right'])
def test_busy_entry_points_cancel_pending_without_loading(window, monkeypatch, tmp_path, entry):
    from core.data_processor import FileDataProcessor
    from PyQt6.QtCore import QMimeData, QPointF, QUrl
    from PyQt6.QtGui import QDropEvent
    from PyQt6.QtWidgets import QListWidgetItem
    entered, release = threading.Event(), threading.Event()
    calls = []

    def load(processor, path, *, compute_fingerprint):
        assert compute_fingerprint is False  # display must not wait for verification
        calls.append(path)
        entered.set()
        assert release.wait(10)
        processor.current_data = {'Current': np.arange(8.)}
        return True, processor.current_data, {}

    monkeypatch.setattr(FileDataProcessor, 'load_file', load)
    path = tmp_path / 'ignored.csv'
    path.write_text('Time,Current\n0,1\n1,2\n')
    item = QListWidgetItem('ignored.csv')
    item.setData(Qt.ItemDataRole.UserRole, str(path))
    window.file_list.addItem(item)
    window.file_list.setCurrentItem(item)
    try:
        window._load_timeseries_file('/first.csv')
        wait_until(entered.is_set)
        right = window.processed_files_widget
        right.add_file('/pending.h5')
        right.files_list.setCurrentRow(0)
        right.files_list.itemClicked.emit(right.files_list.item(0))
        if entry == 'left':
            window.on_file_selected(item)
        elif entry == 'keyboard':
            QTest.keyClick(window.file_list, Qt.Key.Key_Return)
        elif entry == 'right':
            QTest.keyClick(right.files_list, Qt.Key.Key_Return)
        else:
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(path))])
            window.dropEvent(QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                             Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        assert not right._click_timer.isActive()
        assert right._pending_item is None
        assert 'Busy' in window.statusBar.currentMessage()
    finally:
        release.set()
    wait_until(lambda: window._job is None)
    assert calls == ['/first.csv']
    assert window.current_file_path == '/first.csv'


def test_real_processing_matches_existing_algorithm(window, monkeypatch, tmp_path):
    from core.data_processor import FileDataProcessor
    path = tmp_path / 'signal.csv'
    t = np.arange(1000) / 1000
    values = np.sin(2 * np.pi * 10 * t) + np.sin(2 * np.pi * 200 * t)
    np.savetxt(path, np.column_stack((t, values)), delimiter=',', header='Time,Current', comments='')
    reference = FileDataProcessor()
    assert reference.load_file(str(path))[0]
    params = {'sampling_rate': 1000, 'cutoff_hz': 50, 'order': 4}
    ok, expected, _ = reference.process_data('低通滤波', params.copy())
    assert ok
    window._load_timeseries_file(str(path))
    wait_until(lambda: window._job is None)
    window.viz_controls_tab.sampling_rate_input.setValue(1000)
    window.processing_tab.current_operation = ProcessingOp.LOW_PASS
    monkeypatch.setattr(window.processing_tab, 'get_parameters', lambda: params.copy())
    window.process_data()
    wait_until(lambda: window._job is None)
    for key in expected:
        np.testing.assert_array_equal(window.processed_data[key], expected[key])


def test_load_without_rate_metadata_retains_processor_rate(window, tmp_path):
    import h5py
    path = tmp_path / 'legacy.h5'
    with h5py.File(path, 'w') as handle:
        handle.create_dataset('Current', data=np.arange(8.))
    window.data_processor.sampling_rate = 12345
    window._load_timeseries_file(str(path))
    wait_until(lambda: window._job is None)
    assert window.data_processor.sampling_rate == 12345


@pytest.mark.parametrize('bad', [None, 123, 'bad', [123]])
def test_corrupt_recent_folders_recovers_on_startup(monkeypatch, bad):
    from utils.config_manager import ConfigManager
    from gui.main_window import FileExplorerApp
    app = QApplication.instance() or QApplication([])
    errors = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: errors.append(args[2]))
    ConfigManager().update_config('recent_folders', bad)
    win = FileExplorerApp()
    try:
        assert not errors
        assert ConfigManager().get_recent_folders() == [win.current_folder]
        assert win.recent_folders_menu.actions()[0].text() == win.current_folder
    finally:
        win.close()


@pytest.mark.parametrize('bad', [None, 123, 'bad', [123], ['', 123, '/valid', None]])
def test_recent_folder_reader_and_writer_clean_invalid_entries(bad, tmp_path):
    from utils.config_manager import ConfigManager
    manager = ConfigManager()
    manager.update_config('recent_folders', bad)
    expected = ['/valid'] if isinstance(bad, list) and '/valid' in bad else []
    assert manager.get_recent_folders() == expected
    manager.add_recent_folder(str(tmp_path))
    assert ConfigManager().get_recent_folders() == [str(tmp_path), *expected]


@pytest.mark.parametrize('entry', ['browse', 'left_directory', 'recent', 'open_psd_analyzer',
                                  'open_curve_fitter', 'open_histogram', 'open_spikes_detector'])
def test_busy_rejects_directory_and_analysis_entries(window, monkeypatch, tmp_path, entry):
    from types import SimpleNamespace
    from PyQt6.QtWidgets import QFileDialog, QListWidgetItem
    import gui.main_window as main_window
    entered, release = threading.Event(), threading.Event()
    opened = []

    def dialog(*args, **kwargs):
        opened.append(True)
        return SimpleNamespace(exec=lambda: 0)

    monkeypatch.setattr(main_window, 'PSDAnalyzerDialog', dialog)
    monkeypatch.setattr(main_window, 'SimpleFitterDialog', dialog)
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *args: opened.append(True) or str(tmp_path))
    original_folder = window.current_folder
    original_listing = [window.file_list.item(i).text() for i in range(window.file_list.count())]

    def work():
        entered.set()
        assert release.wait(10)

    window._start_job('process', work, lambda result: True, 'test')
    try:
        wait_until(entered.is_set)
        if entry == 'browse':
            window.browse_folder()
        elif entry == 'recent':
            window._open_recent_folder(str(tmp_path))
        elif entry == 'left_directory':
            item = QListWidgetItem('folder')
            item.setData(Qt.ItemDataRole.UserRole, str(tmp_path))
            window.on_file_selected(item)
        else:
            getattr(window, entry)()
        assert not opened
        assert not window._test_warnings
        assert window.current_folder == original_folder
        assert [window.file_list.item(i).text() for i in range(window.file_list.count())] == original_listing
        assert 'Busy' in window.statusBar.currentMessage()
    finally:
        release.set()
        wait_until(lambda: window._job is None)


def test_preview_cancel_preserves_processed_and_canvas_data(window, monkeypatch):
    from core.data_processor import FileDataProcessor
    from gui.components.filter_comparison_dialog import FilterComparisonDialog
    original = {'Current': np.arange(8.)}
    window.current_file_path = '/original.csv'
    window.data_processor.current_data = original
    window._current_is_processed = True
    window.visualizer.plot_data(original, title='original', sampling_rate=1000)
    canvas_data = window.visualizer.data
    canvas_original = window.visualizer.original_data
    before = [line.get_ydata().copy() for ax in window.visualizer.axes for line in ax.lines]
    window.processing_tab.current_operation = ProcessingOp.LOW_PASS
    monkeypatch.setattr(window.processing_tab, 'get_parameters', lambda: {'cutoff_hz': 50})
    monkeypatch.setattr(FileDataProcessor, 'process_data', lambda *args: (True, {'Current': np.ones(8)}, 'done'))
    monkeypatch.setattr(FilterComparisonDialog, 'exec', lambda self: 0)
    window.preview_filter_comparison()
    wait_until(lambda: window._job is None)
    assert window.processed_data is original
    assert window.data_processor.current_data is original
    assert window.visualizer.data is canvas_data
    assert window.visualizer.original_data is canvas_original
    after = [line.get_ydata() for ax in window.visualizer.axes for line in ax.lines]
    assert len(before) == len(after) > 0
    for expected, actual in zip(before, after):
        np.testing.assert_array_equal(actual, expected)


def test_missing_config_after_corruption_recreates_without_backup():
    from utils.config_manager import ConfigManager
    manager = ConfigManager()
    path = Path(manager.config_file)
    path.write_text('{broken')
    manager.load_config()
    path.unlink()
    manager.load_config()
    assert manager.last_save_succeeded
    assert json.loads(path.read_text())['recent_folders'] == []
    assert not list(path.parent.glob('*.bak'))


def test_empty_worker_exception_has_visible_fallback(window):
    def fail():
        raise ValueError()

    window._start_job('process', fail, lambda result: True, 'test')
    wait_until(lambda: window._job is None)
    assert window._test_warnings == ['ValueError']


def _drop_files(window, paths):
    from PyQt6.QtCore import QMimeData, QPointF, QUrl
    from PyQt6.QtGui import QDropEvent
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    event = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                      Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.dropEvent(event)
    assert event.isAccepted()
    wait_until(lambda: window._job is None)


def test_multi_drop_skips_unsupported_and_loads_first_supported(window, tmp_path):
    unsupported = tmp_path / 'unsupported.txt'
    first, second = tmp_path / 'first.csv', tmp_path / 'second.csv'
    unsupported.write_text('unsupported')
    first.write_text('Time,Current\n0,3\n1,4\n')
    second.write_text('Time,Current\n0,5\n1,6\n')
    _drop_files(window, [unsupported, first, second])
    assert window.current_file_path == str(first)
    np.testing.assert_array_equal(window.data_processor.current_data['Current'], [3., 4.])


def test_drop_image_loads_image_view(window, tmp_path):
    from PIL import Image
    path = tmp_path / 'image.png'
    Image.fromarray(np.arange(64, dtype=np.uint8).reshape(8, 8)).save(path)
    _drop_files(window, [path])
    assert window.current_file_path == str(path)
    assert window._view_mode == 'image'
    assert window.center_stack.currentIndex() == 1
    assert not window._test_warnings


def test_missing_recent_folder_warns_without_changing_folder(window, tmp_path):
    missing = str(tmp_path / 'deleted')
    window.config_manager.add_recent_folder(missing)
    window._refresh_recent_folders()
    old = window.current_folder
    next(a for a in window.recent_folders_menu.actions() if a.text() == missing).trigger()
    assert window.current_folder == old
    assert len(window._test_warnings) == 1
    assert missing in window._test_warnings[0]
