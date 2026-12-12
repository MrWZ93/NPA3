"""B5.1 behavior regressions."""
from unittest.mock import Mock

import numpy as np
from core.data_context import DataContext
import pytest
from PyQt6.QtCore import QMimeData, QUrl
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget


@pytest.fixture
def window(monkeypatch):
    from gui.main_window import FileExplorerApp
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, 'warning', Mock())
    win = FileExplorerApp()
    yield win
    win._job = None
    win.close()
    app.processEvents()


def test_drop_folder_opens_and_scans(window, tmp_path):
    folder = tmp_path / 'dropped'
    folder.mkdir()
    (folder / 'processed.h5').touch()
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(folder))])
    event = Mock()
    event.mimeData.return_value = mime
    window.dragEnterEvent(event)
    event.acceptProposedAction.assert_called_once()
    window.dropEvent(event)
    assert window.current_folder == str(folder)
    assert window.folder_path.text() == str(folder)
    assert window.processed_files_widget.files_list.count() == 1
    assert str(folder) in window.config_manager.get_recent_folders()


def test_drop_nonexistent_path_keeps_current_folder(window, tmp_path):
    before = window.current_folder
    missing = tmp_path / 'missing'
    assert not missing.exists()
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(missing))])
    event = Mock()
    event.mimeData.return_value = mime
    window.dragEnterEvent(event)
    window.dropEvent(event)
    event.acceptProposedAction.assert_not_called()
    assert window.current_folder == before


def test_drop_folder_respects_busy(window, tmp_path):
    before = window.current_folder
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path))])
    event = Mock()
    event.mimeData.return_value = mime
    window._job = object()
    window.dropEvent(event)
    assert window.current_folder == before


def test_histogram_tab_change_dispatched_once(window, monkeypatch):
    from gui.components.histogram.histogram_dialog import HistogramDialog
    called = Mock()
    monkeypatch.setattr(HistogramDialog, 'on_tab_changed', called)
    dialog = HistogramDialog(window)
    called.reset_mock()
    dialog.tab_widget.setCurrentIndex(1)
    called.assert_called_once_with(1)
    dialog.close()


def test_refresh_without_active_main_window(window, monkeypatch, tmp_path):
    window.current_folder = str(tmp_path)
    (tmp_path / 'result.h5').touch()
    monkeypatch.setattr(QApplication, 'activeWindow', lambda: None)
    window.processed_files_widget.refresh_button.click()
    assert window.processed_files_widget.files_list.count() == 1
    assert window.statusBar.currentMessage() == 'File list refreshed'


def test_refresh_with_plain_widget_parent(window):
    from gui.processed_files_widget import ProcessedFilesWidget
    parent = QWidget(window)
    widget = ProcessedFilesWidget(parent)
    # Call the slot directly so an exception is reported by pytest, not Qt.
    widget.refresh_files()
    assert widget.files_list.count() == 0


def test_histogram_fits_survive_tab_round_trip(window):
    from gui.components.histogram.histogram_dialog import HistogramDialog
    dialog = HistogramDialog(window)
    try:
        dialog.show()
        dialog.set_data(DataContext({'Current (nA)': np.random.default_rng(21).normal(0, .1, 4000)}, 1000))
        QApplication.processEvents()
        QTest.qWait(100)
        fit = {'popt': np.array([100., 0., .1]),
               'x_range': (-.3, .3), 'color': 'blue'}
        dialog.shared_fit_data.save_fits([fit], [])
        dialog.tab_widget.setCurrentIndex(1)
        QApplication.processEvents()
        QTest.qWait(100)  # Run the 50 ms deferred restoration on the real event loop.
        restored = dialog.subplot3_canvas.fitting_manager.gaussian_fits
        assert restored
        assert restored[0]['line'] in dialog.subplot3_canvas.ax.lines
        assert restored[0]['line'].get_visible()
        dialog.tab_widget.setCurrentIndex(0)
        QApplication.processEvents()
        QTest.qWait(100)
        assert dialog.shared_fit_data.has_fits()
        assert dialog.plot_canvas._ax3_fit_lines
        assert all(line in dialog.plot_canvas.ax3.lines and line.get_visible()
                   for line in dialog.plot_canvas._ax3_fit_lines)
    finally:
        dialog.close()


def test_notes_save_reports_in_status_bar(window, monkeypatch):
    from gui.tabs import NotesTab
    notes = window.findChild(NotesTab)
    notes.current_file = '/synthetic/example.csv'
    notes.notes_edit.setPlainText('saved note')
    saved = Mock(return_value=True)
    monkeypatch.setattr(notes.notes_manager, 'save_note', saved)
    popup = Mock()
    monkeypatch.setattr(QMessageBox, 'information', popup)
    notes.save_note()
    saved.assert_called_once_with(notes.current_file, 'saved note')
    popup.assert_not_called()
    assert window.statusBar.currentMessage() == 'Notes saved successfully'


def test_legacy_theme_config_loads(tmp_path):
    import json
    from utils.config_manager import ConfigManager
    (tmp_path / 'config.json').write_text(json.dumps({'theme': 'default'}))
    manager = ConfigManager(config_dir=str(tmp_path))
    assert manager.config['theme'] == 'default'
    assert manager.last_save_succeeded
