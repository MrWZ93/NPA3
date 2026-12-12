"""B2 review: ownership, paired history, controller lifetime, and export commit."""
import os

import numpy as np
from core.data_context import DataContext
import pytest
from matplotlib.backend_bases import MouseEvent
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QFileDialog

from utils.config_manager import ConfigManager


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def event(canvas, ax, name, x, y, button=1, key=None, **kwargs):
    px, py = ax.transData.transform((x, y))
    ev = MouseEvent(name, canvas, px, py, button=button, key=key, **kwargs)
    canvas.callbacks.process(name, ev)


def box(canvas, ax, lo, hi):
    event(canvas, ax, 'button_press_event', lo, lo, 3)
    event(canvas, ax, 'motion_notify_event', hi, hi, 3)
    event(canvas, ax, 'button_release_event', hi, hi, 3)


def undo(canvas, ax):
    x, y = np.mean(ax.get_xlim()), np.mean(ax.get_ylim())
    event(canvas, ax, 'button_press_event', x, y, 3)
    event(canvas, ax, 'button_release_event', x, y, 3)


@pytest.fixture
def histogram(app):
    from gui.components.histogram.histogram_dialog import HistogramDialog
    dialog = HistogramDialog()
    dialog.set_data(DataContext({'Current (nA)': np.linspace(1, 9, 1000)}, 100))
    dialog.plot_canvas.draw()
    yield dialog
    dialog.close()


@pytest.fixture
def psd(app, monkeypatch):
    from gui.components.psd_analyzer.psd_analyzer_dialog import PSDAnalyzerDialog
    dialog = PSDAnalyzerDialog()
    monkeypatch.setattr(dialog, '_schedule_compute', lambda: None)
    dialog.set_data(DataContext({'Current (nA)': np.linspace(1, 9, 1000)}, 100))
    dialog._result = dict(f=np.arange(101.), psd=np.linspace(1, 2, 101),
                          unit='nA', channel='Current (nA)', n_segments=1, time_range=(0, 10))
    dialog._redraw_psd()
    yield dialog
    dialog.close()


def test_histogram_zoom_keeps_cross_cursor(histogram):
    canvas, ax = histogram.plot_canvas, histogram.plot_canvas.ax2
    histogram.plot_toolbar.zoom()
    x, y = np.mean(ax.get_xlim()), np.mean(ax.get_ylim())
    event(canvas, ax, 'motion_notify_event', x, y)
    event(canvas, ax, 'motion_notify_event', x, y)
    assert canvas.cursor().shape() == Qt.CursorShape.CrossCursor


@pytest.mark.parametrize('window', ['histogram', 'psd'])
@pytest.mark.parametrize('mode', ['pan', 'zoom'])
def test_toolbar_owns_navigation_and_analysis(request, window, mode):
    dialog = request.getfixturevalue(window)
    if window == 'histogram':
        canvas, ax, toolbar = dialog.plot_canvas, dialog.plot_canvas.ax2, dialog.plot_toolbar
        controller = canvas._ax2_ctrl
    else:
        canvas, ax, toolbar = dialog._psd_canvas, dialog._psd_ax, dialog._toolbar
        controller = dialog._psd_span
    canvas.draw()
    getattr(toolbar, mode)()
    before = ax.get_xlim(), ax.get_ylim()
    x, y = np.mean(ax.get_xlim()), np.mean(ax.get_ylim())
    event(canvas, ax, 'scroll_event', x, y, 'up', step=1)
    assert (ax.get_xlim(), ax.get_ylim()) == before
    event(canvas, ax, 'button_press_event', x, y, key='shift')
    assert not controller.selecting and not controller.is_panning and not controller.is_rect_zooming
    if window == 'histogram':
        assert not canvas.cursor_manager.dragging
    event(canvas, ax, 'button_release_event', x, y, key='shift')
    getattr(toolbar, mode)()


@pytest.mark.parametrize('mode', ['pan', 'zoom'])
def test_histogram_fit_selector_yields_to_toolbar(histogram, mode):
    canvas = histogram.subplot3_canvas
    histogram.tab_widget.setCurrentIndex(1)
    ax = canvas.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    canvas.draw()
    getattr(histogram.subplot3_toolbar, mode)()
    event(canvas, ax, 'button_press_event', 2, 2, key='shift')
    event(canvas, ax, 'motion_notify_event', 8, 8, key='shift')
    event(canvas, ax, 'button_release_event', 8, 8, key='shift')
    assert canvas.fitting_manager.pending_rect_coords is None
    getattr(histogram.subplot3_toolbar, mode)()


@pytest.mark.parametrize('accept', [False, True])
def test_state_browse_is_provisional_until_export(app, tmp_path, monkeypatch, accept):
    from gui.components.histogram.state_label.state_label_dialog import StateLabelExportDialog
    a, b = tmp_path / 'A', tmp_path / 'B'
    a.mkdir(); b.mkdir()
    ConfigManager().update_config('export_last_directory', str(a))
    dialog = StateLabelExportDialog()
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *args: str(b))
    dialog._browse_dir()
    assert ConfigManager().config['export_last_directory'] == str(a)
    # A path getter on an unaccepted/rejected dialog must also remain read-only.
    dialog.get_export_path()
    assert ConfigManager().config['export_last_directory'] == str(a)
    if accept:
        dialog.accept()
        path = dialog.get_export_path()
        assert os.path.dirname(path) == str(b)
        assert ConfigManager().config['export_last_directory'] == str(b)
    else:
        dialog.reject()
        dialog.get_export_path()
        assert ConfigManager().config['export_last_directory'] == str(a)
    dialog.close()


@pytest.mark.parametrize('valid_current', [True, False])
def test_state_browse_prefers_current_valid_path(app, tmp_path, monkeypatch, valid_current):
    from gui.components.histogram.state_label.state_label_dialog import StateLabelExportDialog
    saved, typed = tmp_path / 'saved', tmp_path / 'typed'
    saved.mkdir()
    if valid_current:
        typed.mkdir()
    ConfigManager().update_config('export_last_directory', str(saved))
    dialog = StateLabelExportDialog()
    dialog.dir_line.setText(str(typed))
    arguments = []
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *args: arguments.append(args) or '')
    dialog._browse_dir()
    assert arguments[0][2] == str(typed if valid_current else saved)
    dialog.close()


@pytest.fixture
def fitter(app):
    from gui.components.fitter_dialog.simple_fitter import DataPlotCanvas
    canvas = DataPlotCanvas(on_region_selected=lambda *args: None)
    canvas.plot_data(np.arange(11.), np.arange(11.))
    yield canvas
    canvas.close()


def paired(canvas):
    return [(ax.get_xlim(), ax.get_ylim()) for ax in (canvas.ax_v, canvas.ax_i)]


def assert_pair(actual, expected):
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-10)


def test_fitter_cross_axis_undo_restores_paired_views(fitter):
    canvas = fitter
    full = paired(canvas)
    box(canvas, canvas.ax_v, 2, 8)
    first = paired(canvas)
    box(canvas, canvas.ax_v, 3, 6)
    undo(canvas, canvas.ax_i)
    assert_pair(paired(canvas), first)
    undo(canvas, canvas.ax_i)
    assert_pair(paired(canvas), full)


def test_fitter_double_click_and_undo_are_paired(fitter):
    canvas = fitter
    full = paired(canvas)
    box(canvas, canvas.ax_v, 2, 8)
    first = paired(canvas)
    box(canvas, canvas.ax_i, 3, 6)
    second = paired(canvas)
    event(canvas, canvas.ax_i, 'button_press_event', 4, 4, dblclick=True)
    assert_pair(paired(canvas), full)
    undo(canvas, canvas.ax_v)
    assert_pair(paired(canvas), second)
    undo(canvas, canvas.ax_i)
    assert_pair(paired(canvas), first)


def test_fitter_cross_axis_motion_does_not_erase_other_render(fitter, monkeypatch):
    canvas = fitter
    toolbar = NavigationToolbar2QT(canvas, canvas)
    calls, messages = [], []
    monkeypatch.setattr(toolbar, 'set_message', messages.append)
    original_restore = canvas.restore_region
    def restore(*args):
        calls.append('restore')
        original_restore(*args)
    monkeypatch.setattr(canvas, 'restore_region', restore)
    for ax in (canvas.ax_v, canvas.ax_i):
        original_draw = ax.draw_artist
        def draw(artist, original_draw=original_draw):
            calls.append('artist')
            original_draw(artist)
        monkeypatch.setattr(ax, 'draw_artist', draw)
    canvas.draw()
    event(canvas, canvas.ax_i, 'motion_notify_event', 5, 5)
    calls.clear(); messages.clear()
    event(canvas, canvas.ax_v, 'motion_notify_event', 5, 5)
    assert calls[-1] == 'artist'
    assert messages[-1] != ''
    toolbar.close()


def test_fitter_second_axis_shift_selection_keeps_paired_views(app):
    from gui.components.fitter_dialog.simple_fitter import DataPlotCanvas
    selected = []
    canvas = DataPlotCanvas(on_region_selected=lambda a, b: selected.append((a, b)))
    canvas.plot_data(np.arange(11.), np.arange(11.) * 10)
    before = paired(canvas)
    event(canvas, canvas.ax_i, 'button_press_event', 2, 20, key='shift')
    event(canvas, canvas.ax_i, 'motion_notify_event', 8, 80, key='shift')
    event(canvas, canvas.ax_i, 'button_release_event', 8, 80, key='shift')
    assert len(selected) == 1
    assert selected[0] == pytest.approx((2, 8), abs=.05)
    assert_pair(paired(canvas), before)
    canvas.close()


@pytest.mark.parametrize('which', ['trace', 'psd'])
def test_psd_empty_rebinds_navigation(psd, monkeypatch, which):
    dialog = psd
    canvas, ax, previous = ((dialog._trace_canvas, dialog._trace_ax, dialog._trace_span)
                            if which == 'trace' else (dialog._psd_canvas, dialog._psd_ax, dialog._psd_span))
    ax.set(xlim=(20, 80), ylim=(1, 2))
    previous.push_view_history()
    if which == 'trace':
        monkeypatch.setattr(dialog, '_channel', lambda: None)
        dialog._plot_trace()
    else:
        dialog._result = None
        dialog._redraw_psd()
    canvas.draw()
    before = ax.get_xlim(), ax.get_ylim()
    current = dialog._trace_span if which == 'trace' else dialog._psd_span
    assert current is not previous and not previous.cids
    assert all(line in ax.get_children() for line in current.crosshair_lines.values())
    event(canvas, ax, 'motion_notify_event', .5, .5)
    undo(canvas, ax)
    assert (ax.get_xlim(), ax.get_ylim()) == before


def callback_counts(canvas):
    return {name: len(callbacks) for name, callbacks in canvas.callbacks.callbacks.items()}


def test_psd_repeated_redraw_callback_counts_are_constant(psd):
    before = callback_counts(psd._trace_canvas), callback_counts(psd._psd_canvas)
    for _ in range(5):
        psd._plot_trace()
        psd._redraw_psd()
        assert (callback_counts(psd._trace_canvas), callback_counts(psd._psd_canvas)) == before


def test_export_directory_legacy_read_then_only_new_key_written(tmp_path, monkeypatch):
    from gui.export_tools import export_directory, choose_export_file
    old, new = tmp_path / 'old', tmp_path / 'new'
    old.mkdir(); new.mkdir()
    legacy = dict(last_export_directory=str(old), keep='unchanged')
    ConfigManager().update_config('histogram_export', legacy)
    assert export_directory() == str(old)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(new / 'data.csv'), 'CSV'))
    choose_export_file(None, 'Export', 'data.csv', 'CSV')
    config = ConfigManager().config
    assert config['histogram_export'] == legacy
    assert config['export_last_directory'] == str(new)
    assert export_directory() == str(new)


def test_export_directory_invalid_saved_fallback_home(tmp_path):
    from gui.export_tools import export_directory
    saved, fallback = tmp_path / 'saved', tmp_path / 'fallback'
    saved.mkdir(); fallback.mkdir()
    ConfigManager().update_config('export_last_directory', str(saved))
    assert export_directory(str(fallback)) == str(saved)
    saved.rmdir()
    assert export_directory(str(fallback)) == str(fallback)
    fallback.rmdir()
    assert export_directory(str(fallback)) == os.path.expanduser('~')


def test_export_directory_null_legacy_config(tmp_path):
    from gui.export_tools import export_directory
    ConfigManager().update_config('histogram_export', None)
    assert export_directory(str(tmp_path)) == str(tmp_path)
