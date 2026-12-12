"""Native Qt modifiers, visible-pixel hit tests, and cursor blit ownership."""
from types import SimpleNamespace as NS

import numpy as np
from core.data_context import DataContext
import pytest
from matplotlib.backend_bases import MouseEvent
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def dialog(app):
    from gui.components.histogram.histogram_dialog import HistogramDialog
    d = HistogramDialog()
    d.set_data(DataContext({'Current (nA)': np.linspace(1, 9, 1000)}, 100))
    d.plot_canvas.add_cursor(4)
    d.plot_canvas.ax2.set(xlim=(0, 10), ylim=(0, 10))
    d.plot_canvas.draw()
    yield d
    d.close()


def native(canvas, ax, name, x, y, shift=False):
    px, py = ax.transData.transform((x, y))
    ratio = canvas.device_pixel_ratio
    point = QPointF(px / ratio, (canvas.figure.bbox.height - py) / ratio)
    typ, button, buttons = {
        'press': (QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton),
        'move': (QEvent.Type.MouseMove, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
        'release': (QEvent.Type.MouseButtonRelease, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton),
    }[name]
    event = QMouseEvent(typ, point, point, button, buttons,
                        Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier)
    getattr(canvas, {'press': 'mousePressEvent', 'move': 'mouseMoveEvent', 'release': 'mouseReleaseEvent'}[name])(event)


def mpl(canvas, ax, name, x, y, **kwargs):
    px, py = ax.transData.transform((x, y))
    ev = MouseEvent(name, canvas, px, py, **kwargs)
    canvas.callbacks.process(name, ev)


@pytest.mark.parametrize('native_shift,cached_key,selects', [(True, None, True), (False, 'shift', False)])
def test_native_shift_wins_over_missing_or_stale_cached_key(dialog, native_shift, cached_key, selects):
    c, ax = dialog.plot_canvas, dialog.plot_canvas.ax2
    c._key = cached_key
    native(c, ax, 'press', 3, 4, shift=native_shift)
    assert c._ax2_ctrl.selecting == selects
    assert c.cursor_manager.dragging == (not selects)
    assert not c._ax2_ctrl.is_panning
    native(c, ax, 'move', 6, 5, shift=native_shift)
    native(c, ax, 'release', 6, 5, shift=native_shift)
    if selects:
        assert c.cursor_manager.cursors[0]['y_position'] == 4
        assert c.highlight_min == pytest.approx(300, abs=3)
        assert c.highlight_max == pytest.approx(600, abs=3)
    else:
        assert c.cursor_manager.cursors[0]['y_position'] == pytest.approx(5, abs=.05)


@pytest.mark.parametrize('route', ['native', 'synthetic'])
def test_shift_fit_selection_without_keyboard_focus(dialog, route):
    dialog.tab_widget.setCurrentIndex(1)
    c, ax = dialog.subplot3_canvas, dialog.subplot3_canvas.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    c.draw()
    c._key = None
    if route == 'native':
        native(c, ax, 'press', 2, 2, True)
        native(c, ax, 'move', 8, 7, True)
        native(c, ax, 'release', 8, 7, True)
    else:
        for name, x, y in [('button_press_event', 2, 2), ('motion_notify_event', 8, 7), ('button_release_event', 8, 7)]:
            mpl(c, ax, name, x, y, button=1, key='shift')
    assert c.fitting_manager.pending_rect_coords == pytest.approx((2, 8), abs=.05)
    c.fitting_manager.rect_select_timer.stop()


@pytest.mark.parametrize('ratio', [1., 2.])
@pytest.mark.parametrize('limits', [(0, 10), (3.9, 4.1)])
def test_hit_distance_is_logical_pixels_across_zoom_and_dpi(dialog, monkeypatch, ratio, limits):
    c, ax = dialog.plot_canvas, dialog.plot_canvas.ax2
    monkeypatch.setattr(c, '_device_pixel_ratio', ratio)
    c.figure.set_dpi(100 * ratio)
    ax.set_ylim(*limits)
    c.draw()
    x, y = ax.transData.transform((5, 4))
    for distance, expected in [(5, True), (12, False)]:
        ev = MouseEvent('button_press_event', c, x, y + distance * ratio, button=1)
        assert (c.cursor_manager._find_cursor_near_click(ev) is not None) == expected


@pytest.mark.parametrize('case', ['inside_edge', 'outside_edge', 'hidden_artist', 'removed_artist'])
def test_only_visible_cursor_artists_can_capture_pointer(dialog, case):
    c, ax = dialog.plot_canvas, dialog.plot_canvas.ax2
    line = c.cursor_manager.cursors[0]['line_ax2']
    if case == 'outside_edge':
        ax.set_ylim(4.00001, 4.2)
    elif case == 'inside_edge':
        ax.set_ylim(4, 4.2)
    elif case == 'hidden_artist':
        line.set_visible(False)
    else:
        line.remove()
    c.draw()
    x, y = ax.transData.transform((5, 4))
    ev = MouseEvent('button_press_event', c, x, max(y, ax.bbox.y0) + 2, button=1)
    assert (c.cursor_manager._find_cursor_near_click(ev) is not None) == (case == 'inside_edge')


def test_cursor_motion_is_not_erased_by_navigation_blit(dialog, monkeypatch):
    c, ax = dialog.plot_canvas, dialog.plot_canvas.ax2
    c._key = None
    native(c, ax, 'press', 3, 4)
    assert c.cursor_manager.dragging and c.cursor_manager._is_blitting
    operations = []
    original_restore = c.restore_region
    def restore(*args):
        operations.append('restore')
        return original_restore(*args)
    monkeypatch.setattr(c, 'restore_region', restore)
    for target in (c.ax2, c.ax3):
        original_draw = target.draw_artist
        def draw(artist, original_draw=original_draw):
            if artist in (c.cursor_manager.cursors[0]['line_ax2'], c.cursor_manager.cursors[0]['line_ax3']):
                operations.append('cursor')
            else:
                operations.append('other')
            return original_draw(artist)
        monkeypatch.setattr(target, 'draw_artist', draw)
    def no_full_draw(*args, **kwargs):
        pytest.fail('Cursor motion must retain blitting, not fall back to full draw')
    monkeypatch.setattr(c, 'draw', no_full_draw)
    native(c, ax, 'move', 5, 6)
    assert c.cursor_manager.cursors[0]['y_position'] == pytest.approx(6, abs=.05)
    assert operations[-1] == 'cursor', operations
    # Leave and queued navigation redraw must also respect the current owner.
    operations.clear()
    for ctrl in (c._ax1_ctrl, c._ax2_ctrl):
        ctrl.on_leave(NS())
        ctrl._deferred_draw()
    assert not operations


def test_empty_cursor_view_keeps_pan_zoom_and_selection(dialog):
    c, ax = dialog.plot_canvas, dialog.plot_canvas.ax2
    ax.set_ylim(6, 8)  # cursor at 4 is outside the view
    c.draw()
    c._key = None
    native(c, ax, 'press', 3, 7)
    assert not c.cursor_manager.dragging and c._ax2_ctrl.is_panning
    native(c, ax, 'move', 4, 7)
    native(c, ax, 'release', 4, 7)
    assert ax.get_xlim()[0] < 0
    before = np.diff(ax.get_xlim())[0]
    mpl(c, ax, 'scroll_event', 5, 7, button='up', step=1)
    assert np.diff(ax.get_xlim())[0] < before
    native(c, ax, 'press', 3, 7, True)
    assert c._ax2_ctrl.selecting and not c.cursor_manager.dragging
    native(c, ax, 'move', 6, 7, True)
    native(c, ax, 'release', 6, 7, True)
    assert c.highlight_min == pytest.approx(300, abs=3)
    assert c.highlight_max == pytest.approx(600, abs=3)


@pytest.mark.parametrize('native_shift,key,expected', [
    (True, None, True), (False, 'shift', False),
    (None, 'shift', True), (None, 'ctrl+shift', True), (None, None, False)])
def test_shared_modifier_sources(native_shift, key, expected):
    from utils.plot_input import shift_pressed
    native_event = None if native_shift is None else NS(modifiers=lambda:
        Qt.KeyboardModifier.ShiftModifier if native_shift else Qt.KeyboardModifier.NoModifier)
    assert shift_pressed(NS(guiEvent=native_event, key=key)) is expected


@pytest.mark.parametrize('shift,key', [(True, None), (False, 'shift')])
def test_native_wheel_uses_current_modifier_not_cached_key(dialog, shift, key):
    c, ax = dialog.plot_canvas, dialog.plot_canvas.ax2
    before = ax.get_xlim(), ax.get_ylim()
    native_event = NS(modifiers=lambda: Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier)
    mpl(c, ax, 'scroll_event', 5, 5, button='up', step=1, key=key, guiEvent=native_event)
    if shift:
        assert ax.get_xlim() == before[0]
        assert np.diff(ax.get_ylim())[0] < np.diff(before[1])[0]
    else:
        assert ax.get_ylim() == before[1]
        assert np.diff(ax.get_xlim())[0] < np.diff(before[0])[0]


@pytest.mark.parametrize('reverse', [False, True])
def test_cursor_press_ownership_is_independent_of_callback_order(dialog, reverse):
    c, ax = dialog.plot_canvas, dialog.plot_canvas.ax2
    x, y = ax.transData.transform((3, 4))
    ev = MouseEvent('button_press_event', c, x, y, button=1)
    handlers = [c.cursor_manager.on_cursor_mouse_press, c._ax2_ctrl.on_button_press]
    for callback in reversed(handlers) if reverse else handlers:
        callback(ev)
    assert c.cursor_manager.dragging
    assert not c._ax2_ctrl.is_panning and not c._ax2_ctrl.selecting
