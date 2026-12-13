"""B4 navigation and real nonmodal window lifecycle contracts."""
from pathlib import Path
from unittest.mock import Mock

import numpy as np
from core.processing_ops import ProcessingOp
from core.data_context import DataContext
import pytest
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PyQt6.QtGui import QImage, QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QTextBrowser


@pytest.fixture
def window(monkeypatch):
    from gui.main_window import FileExplorerApp
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, 'warning', Mock())
    win = FileExplorerApp()
    win.show()
    yield win
    win._job = None
    for dialog in win.findChildren(QDialog):
        dialog.close()
    # Discard any unconfirmed test-only edits during fixture cleanup.
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    win.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def data(offset=0):
    voltage = np.linspace(-1, 1, 128)
    return {'Voltage': voltage, 'Current': voltage * 2 + offset}


def load(window, path='/synthetic/first.csv', processed=False, offset=0):
    values = data(offset)
    window._apply_timeseries(path, values, {}, processed)
    return values


def open_tool(window, monkeypatch, kind):
    from gui.main_window import HistogramDialog, PSDAnalyzerDialog, SimpleFitterDialog
    cls, method = {
        'psd': (PSDAnalyzerDialog, window.open_psd_analyzer),
        'curve_fit': (SimpleFitterDialog, window.open_curve_fitter),
        'histogram': (HistogramDialog, window.open_histogram),
    }[kind]
    monkeypatch.setattr(cls, 'exec', Mock(side_effect=AssertionError('exec blocks the main window')))
    method()
    return window._analysis_windows[kind]


def snapshot(dialog, kind):
    if kind == 'histogram':
        return dialog.data_manager.data
    return dialog._data if kind == 'psd' else dialog._raw_data


@pytest.mark.parametrize('kind', ['psd', 'curve_fit', 'histogram'])
def test_nonmodal_single_instance_source_and_foreground(window, monkeypatch, kind):
    load(window)
    dialog = open_tool(window, monkeypatch, kind)
    assert dialog.isVisible() and not dialog.isModal()
    assert dialog.parent() is window
    assert 'first.csv' in dialog.windowTitle()
    assert dialog.testAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    raised, activated = Mock(), Mock()
    monkeypatch.setattr(dialog, 'raise_', raised)
    monkeypatch.setattr(dialog, 'activateWindow', activated)
    assert open_tool(window, monkeypatch, kind) is dialog
    raised.assert_called_once()
    activated.assert_called_once()
    heartbeat = []
    QTimer.singleShot(0, lambda: heartbeat.append(True))
    QApplication.processEvents()
    assert heartbeat == [True]
    assert QApplication.activeModalWidget() is None
    window.tabs.setCurrentIndex(1)
    assert window.tabs.currentIndex() == 1


@pytest.mark.parametrize('kind', ['psd', 'curve_fit', 'histogram'])
@pytest.mark.parametrize('replacement', ['reload', 'processed_file', 'apply', 'image'])
def test_replacement_marks_stale_without_refresh(window, monkeypatch, tmp_path, kind, replacement):
    load(window)
    dialog = open_tool(window, monkeypatch, kind)
    old = snapshot(dialog, kind)['Current'].copy()
    if replacement == 'image':
        from core.image_loader import load_image
        path = tmp_path / 'image.png'
        image = QImage(10, 10, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.white)
        image.save(str(path))
        ok, image_data, info = load_image(str(path))
        assert ok
        window._apply_image(str(path), image_data, info)
    elif replacement == 'apply':
        window._apply_processed_result([dict(operation=ProcessingOp.LOW_PASS, params={})], data(10), '')
    else:
        load(window, '/synthetic/first.csv' if replacement == 'reload' else '/other.h5',
             processed=replacement == 'processed_file', offset=10)
    assert dialog.windowTitle().endswith('[Data changed - reopen to refresh]')
    assert 'first.csv' in dialog.windowTitle()
    np.testing.assert_array_equal(snapshot(dialog, kind)['Current'], old)
    if replacement != 'image':
        assert open_tool(window, monkeypatch, kind) is dialog
        assert dialog.windowTitle().count('Data changed') == 1


@pytest.mark.parametrize('kind', ['psd', 'curve_fit', 'histogram'])
def test_close_reopen_and_parent_close_delete_windows(window, monkeypatch, kind):
    load(window)
    first = open_tool(window, monkeypatch, kind)
    first.close()
    # Reopen before DeferredDelete must not reuse a closing object.
    load(window, '/synthetic/second.csv', offset=4)
    second = open_tool(window, monkeypatch, kind)
    assert second is not first
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(first)
    assert window._analysis_windows[kind] is second
    assert 'second.csv' in second.windowTitle() and 'Data changed' not in second.windowTitle()
    window.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(second)
    assert not window._analysis_windows
    assert window.spikes_button.text() == window.spikes_action.text() == 'Spikes Detector'
    assert window.center_stack.currentWidget() is window.empty_state


@pytest.mark.parametrize('kind', ['psd', 'curve_fit', 'histogram'])
def test_only_main_load_then_reopen_replaces_snapshot(window, monkeypatch, kind):
    from PyQt6.QtWidgets import QPushButton
    load(window)
    dialog = open_tool(window, monkeypatch, kind)
    assert not any(b.text().startswith(('Open File', 'Load File')) for b in dialog.findChildren(QPushButton))
    assert not hasattr(dialog, '_browser')
    if kind == 'histogram':
        assert not hasattr(dialog.file_channel_control, 'sampling_rate_spin')
    load(window, '/other.csv', offset=3)
    assert 'Data changed' in dialog.windowTitle()
    dialog.close()
    fresh = open_tool(window, monkeypatch, kind)
    assert fresh.windowTitle().endswith('other.csv')
    np.testing.assert_array_equal(snapshot(fresh, kind)['Current'], data(3)['Current'])
    assert window.current_file_path == '/other.csv'


@pytest.mark.parametrize('kind', ['psd', 'curve_fit'])
def test_empty_source_and_busy_guard(window, monkeypatch, kind):
    dialog = open_tool(window, monkeypatch, kind)
    assert dialog.windowTitle().endswith('No file loaded')
    raised = Mock()
    monkeypatch.setattr(dialog, 'raise_', raised)
    window._job = object()
    assert open_tool(window, monkeypatch, kind) is dialog
    raised.assert_not_called()
    assert 'Busy' in window.statusBar.currentMessage()


def test_failed_load_does_not_mark_tools_stale(window, monkeypatch, wait_for_background):
    from core.data_processor import FileDataProcessor
    load(window)
    dialog = open_tool(window, monkeypatch, 'psd')
    monkeypatch.setattr(FileDataProcessor, 'load_file', lambda *args, compute_fingerprint: (False, None, {'Error': 'bad'}))
    window._load_timeseries_file('/bad.csv')
    wait_for_background(window)
    assert 'Data changed' not in dialog.windowTitle()
    assert 'first.csv' in dialog.windowTitle()


def actions(window):
    return {action.text(): action for menu in window.menuBar().actions()
            for action in menu.menu().actions()}


def test_menu_structure_shortcuts_and_idempotence(window):
    assert [a.text() for a in window.menuBar().actions()] == ['File', 'Tools', 'View', 'Help']
    window.setup_menu_bar()
    assert [a.text() for a in window.menuBar().actions()] == ['File', 'Tools', 'View', 'Help']
    entries = actions(window)
    for label, key in [('Open Folder…', QKeySequence.StandardKey.Open),
                       ('Save Results', QKeySequence.StandardKey.Save),
                       ('Quit', QKeySequence.StandardKey.Quit),
                       ('Help', QKeySequence.StandardKey.HelpContents)]:
        assert entries[label].shortcut() == QKeySequence(key)
    assert entries['Recent Folders'].menu() is window.recent_folders_menu
    for name in ['PSD Analyzer', 'Curve Fit', 'Histogram', 'Spikes Detector',
                 'Copy Figure', 'Figure Style', 'Toggle Left Sidebar', 'Toggle Right Sidebar', 'About']:
        assert name in entries
    assert not entries['Save Results'].isEnabled()
    load(window, processed=True)
    assert entries['Save Results'].isEnabled()
    load(window)
    assert not entries['Save Results'].isEnabled()
    window._apply_processed_result([dict(operation=ProcessingOp.LOW_PASS, params={})], data(1), '')
    assert entries['Save Results'].isEnabled()


@pytest.mark.parametrize('label', ['Open Folder…', 'Save Results', 'PSD Analyzer', 'Curve Fit', 'Histogram'])
def test_menu_busy_guard(window, monkeypatch, label):
    load(window, processed=True)
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', Mock(side_effect=AssertionError('busy dialog')))
    window._job = object()
    actions(window)[label].trigger()
    assert 'Busy' in window.statusBar.currentMessage()
    assert not window.findChildren(QDialog)


def test_spikes_three_states_synchronized(window, monkeypatch):
    from core.analysis import lda_file
    monkeypatch.setattr(lda_file, 'is_lda_tdms', lambda path: path.endswith('lda.tdms'))
    for path, expected in [(None, 'Spikes Detector'), ('/legacy.csv', 'Spikes Detector (Legacy)'),
                           ('/lda.tdms', 'Spikes Workbench'), (None, 'Spikes Detector')]:
        if path:
            load(window, path)
        else:
            window.current_file_path = None
            window.data_processor.replace_data(None)
            window._update_data_ui()
        assert window.spikes_button.text() == expected
        assert window.spikes_action.text() == expected
        assert window.spikes_button.toolTip() == window.spikes_action.toolTip()
        assert 'LDA TDMS opens Spikes Workbench' in window.spikes_button.toolTip()
        assert 'other files open the legacy detector' in window.spikes_button.toolTip()


def test_empty_state_and_process_copy(window):
    assert window.center_stack.currentWidget() is window.empty_state
    from PyQt6.QtWidgets import QPushButton
    button, = window.empty_state.findChildren(QPushButton)
    assert button.text() == 'Open Folder'
    from unittest.mock import patch
    with patch.object(QFileDialog, 'getExistingDirectory', return_value='') as choose:
        button.click()
        choose.assert_called_once()
    assert 'Process' in window.tabs.tabToolTip(1)
    assert 'Data Processing' not in window.tabs.tabToolTip(1)
    load(window)
    assert window.center_stack.currentWidget() is window.visualizer
    window.current_file_path = None
    window.data_processor.replace_data(None)
    window._update_data_ui()
    assert window.center_stack.currentWidget() is window.empty_state


def test_help_has_gestures_shortcuts_tools_and_current_copy(window, monkeypatch):
    captured = []
    monkeypatch.setattr(QDialog, 'exec', lambda dlg: captured.extend(dlg.findChildren(QTextBrowser)))
    window.show_help()
    assert captured, 'Long Help must use a scrollable browser'
    html = captured[0].toHtml()
    plain = captured[0].toPlainText()
    assert html.count('<table') >= 2
    for text in ['Mouse gestures', 'Keyboard shortcuts', 'Shift+wheel', 'Shift+left drag',
                 'Pan/Zoom', 'Highlighted Region', 'I-V', 'Spikes Workbench',
                 'Spikes Detector (Legacy)', 'Tools', 'Process', 'State Label']:
        assert text in plain
    assert 'Processing tab' not in plain
    assert 'Data Processing tab' not in plain


@pytest.mark.parametrize('entry', ['left', 'right'])
def test_file_list_loads_update_spikes_title_and_empty_state(window, lda, tmp_path, entry, wait_for_background):
    from PyQt6.QtWidgets import QListWidgetItem
    csv = tmp_path / 'legacy.csv'
    np.savetxt(csv, np.column_stack((np.arange(128), np.linspace(0, 1, 128))),
               delimiter=',', header='Time,Current', comments='')
    for path, label in [(lda['path'], 'Spikes Workbench'), (str(csv), 'Spikes Detector (Legacy)')]:
        if entry == 'left':
            item = QListWidgetItem(Path(path).name)
            item.setData(Qt.ItemDataRole.UserRole, path)
            window.file_list.addItem(item)
            window.on_file_selected(item)
        else:
            window.processed_files_widget.add_file(path)
            item = next(window.processed_files_widget.files_list.item(i)
                        for i in range(window.processed_files_widget.files_list.count())
                        if window.processed_files_widget.files_list.item(i).text() == Path(path).name)
            window.on_processed_file_selected(item)
        wait_for_background(window)
        assert window.current_file_path == path
        assert window.spikes_button.text() == window.spikes_action.text() == label
        assert Path(path).name in window.windowTitle()
        assert window.center_stack.currentWidget() is window.visualizer


@pytest.mark.parametrize('kind', ['psd', 'curve_fit'])
def test_escape_releases_reference(window, monkeypatch, kind):
    dialog = open_tool(window, monkeypatch, kind)
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(dialog)
    assert not window._analysis_windows


@pytest.mark.parametrize('close_parent', [False, True])
def test_psd_close_waits_for_worker_without_blocking(window, monkeypatch, close_parent):
    import threading
    import time
    from gui.components.psd_analyzer.psd_worker import PSDWorker
    entered, release = threading.Event(), threading.Event()

    def run(worker):
        entered.set()
        release.wait(5)

    monkeypatch.setattr(PSDWorker, 'run', run)
    load(window)
    dialog = open_tool(window, monkeypatch, 'psd')
    dialog.set_data(DataContext({'Current': np.linspace(0, 1, 4096)}, 1000, 'first.csv'))
    dialog._compute_timer.stop()
    dialog._start_compute()
    assert entered.wait(2)
    worker = dialog._worker
    try:
        start = time.monotonic()
        assert not (window.close() if close_parent else dialog.close())
        assert time.monotonic() - start < 0.5
        assert worker._cancel
        assert not sip.isdeleted(dialog)
        assert window._analysis_windows['psd'] is dialog
        dialog._schedule_compute()
        assert not dialog._compute_timer.isActive()
        dialog._start_compute()
        assert dialog._worker is worker
        heartbeat = []
        QTimer.singleShot(0, lambda: heartbeat.append(True))
        QApplication.processEvents()
        assert heartbeat == [True]
    finally:
        release.set()
        worker.wait(2000)
    for _ in range(20):
        QTest.qWait(10)
        if sip.isdeleted(dialog):
            break
    assert sip.isdeleted(dialog)
    assert not window._analysis_windows
    assert window.isVisible() is (not close_parent)


def test_spikes_routing_stays_file_based(window, monkeypatch):
    from core.analysis import lda_file
    monkeypatch.setattr(lda_file, 'is_lda_tdms', lambda path: path.endswith('lda.tdms'))
    workbench, legacy = Mock(), Mock()
    monkeypatch.setattr(window, '_open_spikes_workbench', workbench)
    monkeypatch.setattr(window, '_open_classic_spikes_detector', legacy)
    load(window, '/lda.tdms', processed=True)
    window.spikes_action.trigger()
    workbench.assert_called_once_with('/lda.tdms')
    legacy.assert_not_called()
    load(window, '/legacy.csv')
    window.spikes_button.click()
    legacy.assert_called_once()
    window._job = object()
    window.spikes_action.trigger()
    legacy.assert_called_once()


def test_menu_roles_and_sidebar_actions(window):
    from PyQt6.QtGui import QAction
    entries = actions(window)
    assert entries['About'].menuRole() == QAction.MenuRole.AboutRole
    assert entries['Quit'].menuRole() == QAction.MenuRole.QuitRole
    for menu_name in ['File', 'Help']:
        menu = next(a.menu() for a in window.menuBar().actions() if a.text() == menu_name)
        assert any(not a.isSeparator() and a.menuRole() == QAction.MenuRole.NoRole for a in menu.actions())
    before = window.splitter.sizes()[0] > 0
    entries['Toggle Left Sidebar'].trigger()
    assert (window.splitter.sizes()[0] > 0) != before
    entries['Toggle Left Sidebar'].trigger()
    assert (window.splitter.sizes()[0] > 0) == before


def test_stage_contract():
    from gui import APP_STAGE
    from core import APP_STAGE as core_stage
    assert APP_STAGE == core_stage


@pytest.mark.parametrize('name', ['core/oscilloscope_loader.py', 'utils/file_system_model.py',
                                'gui/integrate_theme_switcher.py', 'core/temp_test_csv.py', 'debug_csv_load.py'])
def test_dead_file_removed(name):
    root = Path(__file__).resolve().parents[1]
    assert not (root / name).exists()


def test_main_startup_has_no_dead_extension():
    import ast
    root = Path(__file__).resolve().parents[1]
    tree = ast.parse((root / 'main.py').read_text())
    assert not any(isinstance(node, ast.Name) and node.id in ('extend_main_window', 'in_venv')
                   for node in ast.walk(tree))
    assert 'window.setup_menu_bar()' not in (root / 'main.py').read_text()


def test_all_menu_entries_dispatch_existing_callbacks(monkeypatch):
    from gui.main_window import FileExplorerApp
    mapping = {'Open Folder…': 'browse_folder', 'Save Results': 'save_processed_data',
               'Set Default Path': 'set_default_path', 'PSD Analyzer': 'open_psd_analyzer',
               'Curve Fit': 'open_curve_fitter', 'Histogram': 'open_histogram',
               'Spikes Detector': 'open_spikes_detector', 'Copy Figure': 'copy_current_view',
               'Figure Style': 'open_copy_figure_dialog', 'Help': 'show_help', 'About': 'show_about'}
    called = []
    for label, method in mapping.items():
        def callback(self, checked=False, name=method):
            called.append(name)
        monkeypatch.setattr(FileExplorerApp, method, callback)
    app = QApplication.instance() or QApplication([])
    win = FileExplorerApp()
    try:
        for label, method in mapping.items():
            entry = actions(win)[label]
            entry.setEnabled(True)
            entry.trigger()
            assert called[-1] == method
        assert called == list(mapping.values())
    finally:
        win.close()


def test_image_disables_timeseries_menu_and_toolbar(window, tmp_path):
    from core.image_loader import load_image
    path = tmp_path / 'cell.png'
    image = QImage(10, 10, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    image.save(str(path))
    ok, image_data, info = load_image(str(path))
    assert ok
    window._apply_image(str(path), image_data, info)
    assert window.center_stack.currentWidget() is window.image_viewer
    assert not window.spikes_button.isEnabled() and not window.spikes_action.isEnabled()
    assert window.spikes_button.toolTip() == window.spikes_action.toolTip()
    assert window.spikes_button.toolTip() == 'Available for time-series data files'
    assert all(not action.isEnabled() for action in window._timeseries_menu_actions)
    assert not window.save_processed_action.isEnabled()
    load(window)
    assert all(action.isEnabled() for action in window._timeseries_menu_actions)
    assert 'LDA TDMS opens Spikes Workbench' in window.spikes_button.toolTip()
    assert window.spikes_button.toolTip() == window.spikes_action.toolTip()


def test_help_ignores_top_level_actions_without_menus(window, monkeypatch):
    from PyQt6.QtGui import QAction
    window.menuBar().addAction(QAction('Standalone', window))
    captured = []
    monkeypatch.setattr(QDialog, 'exec', lambda dlg: captured.extend(dlg.findChildren(QTextBrowser)))
    window.show_help()
    assert 'Keyboard shortcuts' in captured[0].toPlainText()


def test_copy_results_timer_is_safe_after_delete(window, monkeypatch):
    import sys
    errors = []
    monkeypatch.setattr(sys, 'excepthook', lambda kind, value, tb: errors.append(value))
    dialog = open_tool(window, monkeypatch, 'curve_fit')
    dialog._last_result_text = 'Fit result'
    dialog._copy_btn.setEnabled(True)
    dialog._copy_btn.click()
    assert dialog._copy_btn.text() == 'Copied'
    dialog.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(dialog)
    QTest.qWait(1300)
    assert errors == []


def test_copy_results_timer_restores_live_button(window, monkeypatch):
    dialog = open_tool(window, monkeypatch, 'curve_fit')
    dialog._last_result_text = 'Fit result'
    dialog._copy_btn.setEnabled(True)
    dialog._copy_btn.click()
    assert dialog._copy_btn.text() == 'Copied'
    QTest.qWait(1300)
    assert dialog._copy_btn.text() == 'Copy Results'


def test_cursor_delayed_refresh_does_not_run_after_delete(monkeypatch):
    from gui.components.histogram.cursor_info_panel import CursorInfoPanel
    app = QApplication.instance() or QApplication([])
    calls = []

    class Panel(CursorInfoPanel):
        def _delayed_refresh(self):
            calls.append(sip.isdeleted(self))
            super()._delayed_refresh()

    panel = Panel()
    panel.refresh_cursor_list([])
    panel.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(panel)
    QTest.qWait(150)
    assert calls == []


def test_cursor_delayed_refresh_still_runs_while_alive():
    from gui.components.histogram.cursor_info_panel import CursorInfoPanel
    app = QApplication.instance() or QApplication([])
    calls = []

    class Panel(CursorInfoPanel):
        def _delayed_refresh(self):
            calls.append(True)
            super()._delayed_refresh()

    panel = Panel()
    try:
        panel.refresh_cursor_list([])
        QTest.qWait(150)
        assert calls == [True]
    finally:
        panel.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize('kind', ['psd', 'curve_fit'])
def test_failed_main_load_preserves_source_and_stale(window, monkeypatch, kind, wait_for_background):
    from core.data_processor import FileDataProcessor
    load(window)
    dialog = open_tool(window, monkeypatch, kind)
    load(window, '/second.csv')
    title = dialog.windowTitle()
    monkeypatch.setattr(FileDataProcessor, 'load_file', lambda *args, compute_fingerprint: (False, None, {'Error': 'bad'}))
    monkeypatch.setattr(QMessageBox, 'critical', Mock())
    assert window._load_timeseries_file('/bad.csv')
    wait_for_background(window)
    assert window.current_file_path == '/second.csv'
    assert dialog.windowTitle() == title


def test_toolbar_and_navigation_share_one_row(window):
    from PyQt6.QtWidgets import QPushButton, QWidget
    bar = window.findChild(QWidget, "appToolbar")
    buttons = bar.findChildren(QPushButton, options=Qt.FindChildOption.FindDirectChildrenOnly)
    assert [b.text() for b in buttons if b.property("variant") == "tool"] == [
        'Open Folder', 'PSD', 'Curve Fit', 'Spikes Detector', 'Histogram', 'Copy Figure']
    for tool in (window.toolbar, window.left_toggle_btn, window.right_toggle_btn):
        assert bar.isAncestorOf(tool) and tool.isVisible()


def test_view_has_no_height_dialog(window):
    from PyQt6.QtWidgets import QPushButton
    assert not any(b.text().startswith("Configure") for b in window.viz_controls_tab.findChildren(QPushButton))


def test_channels_only_applied_and_saved_on_apply(window):
    import json
    load(window)
    tab = window.viz_controls_tab
    path = Path(window.config_manager.config_file)
    before = path.read_bytes(), path.stat().st_mtime_ns
    tab.channel_list.item(0).setSelected(False)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert window.visualizer.visible_channels == tab.selected_channels == ['Voltage', 'Current']
    load(window, '/synthetic/other.csv')
    assert window.visualizer.visible_channels == tab.selected_channels == ['Voltage', 'Current']
    tab.channel_list.item(0).setSelected(False)
    tab.apply_channel_button.click()
    assert window.visualizer.visible_channels == tab.selected_channels == ['Current']
    assert len(window.visualizer.axes) == 1
    saved = json.loads(path.read_text())
    assert 'visible_channels' not in saved
    assert saved['channel_visibility']['csv/Voltage'] is False
    load(window, '/synthetic/other.abf')
    assert window.visualizer.visible_channels == ['Voltage', 'Current']
    load(window)
    assert window.visualizer.visible_channels == ['Current']


def test_status_summary_returns_after_message(window):
    from PyQt6.QtWidgets import QLabel
    def summary():
        QApplication.processEvents()
        return ' '.join(label.text() for label in window.statusBar.findChildren(QLabel) if label.isVisible())
    assert 'No file loaded' in summary()
    load(window)
    assert 'Loaded file' in window.statusBar.currentMessage()
    window.statusBar.clearMessage()
    assert 'first.csv' in summary() and '50000 Hz' in summary()
    window.viz_controls_tab.sampling_rate_input.setValue(12500)
    window.statusBar.showMessage('Temporary', 10)
    assert 'first.csv' not in summary()
    QTest.qWait(50)
    assert 'first.csv' in summary() and '12500 Hz' in summary()


def test_filename_only_in_window_title(window):
    load(window)
    assert 'first.csv' in window.windowTitle()
    assert all('first.csv' not in t.get_text() for t in window.visualizer.fig.texts)
    assert all(not ax.get_title() for ax in window.visualizer.axes)
    from core.figure_exporter import FigureExportConfig, extract_visible_slices, render_publication_figure
    cfg = FigureExportConfig(show_title=True, custom_title="Export title")
    exported = render_publication_figure(extract_visible_slices(window.visualizer), cfg)
    assert "Export title" in [t.get_text() for t in exported.texts]


def test_processed_files_restore_height(window):
    from PyQt6.QtWidgets import QLabel
    widget = window.processed_files_widget
    QApplication.processEvents()
    empty = widget.height()
    assert any('appear here' in l.text() and l.isVisible() for l in widget.findChildren(QLabel))
    widget.add_file('/synthetic/output.h5')
    QApplication.processEvents()
    assert widget.height() > empty
    window.right_splitter.setSizes([215, 450])
    full = widget.height()
    widget.files_list.clear()
    QApplication.processEvents()
    assert widget.height() == empty
    widget.add_file('/synthetic/output.h5')
    QApplication.processEvents()
    assert widget.height() == full


def test_narrow_window_keeps_navigation_accessible(window):
    load(window)
    for mode in ('timeseries', 'image', 'timeseries'):
        window._set_view_mode(mode)
        window.resize(1000, 750)
        QApplication.processEvents()
        assert window.width() == 1000
        assert window.header_stack.width() >= window.header_stack.currentWidget().minimumSizeHint().width()


def test_histogram_single_fit_plot_on_switch(window, monkeypatch):
    from gui.main_window import HistogramDialog
    d = HistogramDialog(window)
    d.set_data(DataContext(data(), 4200))
    plot = Mock(wraps=d.subplot3_canvas.plot_subplot3_histogram)
    monkeypatch.setattr(d.subplot3_canvas, 'plot_subplot3_histogram', plot)
    d.tab_widget.setCurrentIndex(1)
    plot.assert_called_once()


def test_histogram_and_state_preferences(window, monkeypatch, tmp_path):
    from gui.main_window import HistogramDialog
    monkeypatch.setenv('NPA_CONFIG_DIR', str(tmp_path))
    first = HistogramDialog(window)
    first.set_data(DataContext({'Current': data(4)['Current']}, 12345))
    c = first.histogram_control
    c.set_bins(75)
    for box in (c.log_x_check, c.log_y_check, c.kde_check):
        box.setChecked(True)
    first.open_state_label_dialog()
    state = first.state_label_dialog
    assert state.context.sampling_rate == 12345
    settings = dict(expected_dwell=3, jump_decay=3, min_dwell=.5, max_sigma_frac=.8, num_states=4)
    for name, value in settings.items():
        getattr(state, name + '_spin').setValue(value)
    state.reject()
    first.reject()
    second = HistogramDialog(window)
    second.set_data(DataContext({'Current': data(4)['Current']}, 9876))
    second.open_state_label_dialog()
    fresh = second.state_label_dialog
    assert fresh.context.sampling_rate == 9876
    assert {k: getattr(fresh, k + '_spin').value() for k in settings} == settings
    assert fresh.params_table.rowCount() == 4
    c = second.histogram_control
    assert c.get_bins() == 75
    canvas = second.plot_canvas
    assert (canvas.bins, canvas.show_kde) == (75, True)
    assert canvas.ax3.get_xscale() == canvas.ax3.get_yscale() == 'linear'
    second.tab_widget.setCurrentIndex(1)
    analysis = second.subplot3_canvas.ax
    assert analysis.get_xscale() == analysis.get_yscale() == 'log'
    assert all(b.isChecked() for b in (c.log_x_check, c.log_y_check, c.kde_check))


def test_histogram_directory_shared_with_state(window, monkeypatch, tmp_path):
    from gui.main_window import HistogramDialog
    from gui.export_tools import export_directory
    monkeypatch.setenv('NPA_CONFIG_DIR', str(tmp_path))
    d = HistogramDialog(window)
    d.set_data(DataContext(data(), 10000))
    folder = tmp_path / 'analysis.v2'
    folder.mkdir()
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: ('', ''))
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *a: str(folder))
    d.integrated_exporter.export_comprehensive_data()
    assert export_directory() == str(folder)
    assert list(folder.rglob('*metadata.txt'))
    d.open_state_label_dialog()
    assert d.state_label_dialog._get_default_export_info()[0] == str(folder)


def test_legacy_spikes_title(window):
    from gui.components.spikes_detector.spikes_detector_dialog import SpikesDetectorDialog
    assert SpikesDetectorDialog(window).windowTitle() == 'Spikes Detector (Legacy)'


def test_psd_canvas_covers_last_pixel(window):
    from gui.main_window import PSDAnalyzerDialog
    d = PSDAnalyzerDialog(window)
    d.show()
    QApplication.processEvents()
    for canvas in (d._trace_canvas, d._psd_canvas):
        canvas.resize(937, 180)
        canvas.draw()
        width = canvas.buffer_rgba().shape[1]
        assert width == round(canvas.width() * canvas.device_pixel_ratio), canvas.figure.bbox.bounds


def test_snapshot_rate_and_channel_flow(window, monkeypatch):
    load(window)
    window.viz_controls_tab.sampling_rate_input.setValue(23500)
    hist = open_tool(window, monkeypatch, 'histogram')
    psd = open_tool(window, monkeypatch, 'psd')
    hist.file_channel_control.set_selected_channel('Current')
    np.testing.assert_array_equal(hist.plot_canvas.data, data()['Current'])
    assert hist.plot_canvas.sampling_rate == psd.context.sampling_rate == 23500
    hist.open_state_label_dialog()
    from PyQt6.QtWidgets import QLabel
    for tool in (hist.state_label_dialog, psd):
        assert isinstance(tool.rate_label, QLabel)
        assert '23500 Hz' in tool.rate_label.text()
    window.viz_controls_tab.sampling_rate_input.setValue(32000)
    assert hist.state_label_dialog.context.sampling_rate == 23500
    assert hist.plot_canvas.sampling_rate == 23500


def test_rename_uses_owner_without_active_window(window, monkeypatch, tmp_path):
    from PyQt6.QtWidgets import QInputDialog
    path = tmp_path / "old.h5"
    path.touch()
    panel = window.processed_files_widget
    panel.add_file(str(path))
    item = panel.files_list.item(0)
    monkeypatch.setattr(QApplication, 'activeWindow', lambda: None)
    monkeypatch.setattr(QInputDialog, 'getText', lambda *args: ('new', True))
    monkeypatch.setattr(QMessageBox, 'information', Mock())
    panel.rename_file(item)
    assert item.data(Qt.ItemDataRole.UserRole) == str(tmp_path / 'new.h5')
    assert 'Double-click to rename' in item.toolTip()
    assert 'old.h5 → new.h5' in window.statusBar.currentMessage()
