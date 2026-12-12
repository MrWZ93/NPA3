"""Real canvas event dispatch: navigation and analysis selection must not compete."""
import numpy as np
import pytest
from matplotlib.backend_bases import MouseEvent
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def event(canvas, ax, name, x, y, button=1, key=None, **kwargs):
    px, py = ax.transData.transform((x, y))
    ev = MouseEvent(name, canvas, px, py, button=button, key=key, **kwargs)
    canvas.callbacks.process(name, ev)


def drag(canvas, ax, button=1, key=None):
    event(canvas, ax, 'button_press_event', 4, 4, button, key)
    event(canvas, ax, 'motion_notify_event', 6, 6, button, key)
    event(canvas, ax, 'button_release_event', 6, 6, button, key)


def test_native_trackpad_uses_pixel_distance_and_one_shared_frame(app):
    from core.data_visualizer import DataVisualizer
    canvas = DataVisualizer()
    try:
        t = np.arange(11, dtype=float)
        canvas.plot_data({"Time": t, "Current": t, "Voltage": t})
        ax, other = canvas.axes
        ax.set_xlim(0, 10)
        canvas.draw()
        frames = []
        canvas.mpl_connect("draw_event", lambda event: frames.append(ax.get_xlim()))
        x, y = ax.transData.transform((2.5, 5))
        ratio = canvas.device_pixel_ratio
        pos = QPointF(x / ratio, (canvas.figure.bbox.height - y) / ratio)
        for delta in (1, 2, 3, 4):
            canvas.wheelEvent(QWheelEvent(pos, pos, QPoint(0, delta), QPoint(0, delta * 12),
                                          Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                          Qt.ScrollPhase.ScrollUpdate, False))
        QTest.qWait(70)
        assert frames == [other.get_xlim()]
        left, right = frames[0]
        assert right - left == pytest.approx(9.8)
        assert (2.5 - left) / (right - left) == pytest.approx(.25, abs=.001)
    finally:
        canvas.close()


@pytest.fixture(params=['histogram', 'psd_trace', 'psd', 'fit_data', 'fit_iv'])
def plot(request, app):
    kind = request.param
    owner = None
    selected = []
    if kind == 'histogram':
        from gui.components.histogram.histogram_dialog import HistogramDialog
        owner = HistogramDialog()
        owner.set_data({'Current (nA)': np.linspace(1, 9, 1000)}, 100)
        canvas, ax = owner.plot_canvas, owner.plot_canvas.ax1
    elif kind.startswith('psd'):
        from gui.components.psd_analyzer.psd_analyzer_dialog import PSDAnalyzerDialog
        owner = PSDAnalyzerDialog()
        owner.set_data({'Current (nA)': np.linspace(1, 9, 1000)}, 100)
        canvas, ax = ((owner._trace_canvas, owner._trace_ax) if kind == 'psd_trace'
                      else (owner._psd_canvas, owner._psd_ax))
    else:
        from gui.components.fitter_dialog.simple_fitter import DataPlotCanvas, IVPlotCanvas
        if kind == 'fit_data':
            canvas = DataPlotCanvas(on_region_selected=lambda a, b: selected.append((a, b)))
            canvas.plot_data(np.arange(11), np.arange(11))
            ax = canvas.ax_v
        else:
            canvas = IVPlotCanvas()
            ax = canvas.ax
        owner = canvas
    ax.set_xscale('linear')
    ax.set_yscale('linear')
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)
    canvas.draw()
    yield canvas, ax, selected
    owner.close()


def test_wheel_and_drag_directions(plot):
    canvas, ax, _ = plot
    event(canvas, ax, 'scroll_event', 5, 5, 'up', step=1)
    assert ax.get_xlim() == pytest.approx((0.1, 9.9), abs=0.03)
    event(canvas, ax, 'scroll_event', 5, 5, 'down', step=-1)
    assert ax.get_xlim() == pytest.approx((0, 10), abs=0.03)
    ax.set_ylim(0, 10)
    event(canvas, ax, 'scroll_event', 5, 5, 'up', 'shift', step=1)
    assert ax.get_ylim() == pytest.approx((0.1, 9.9), abs=0.03)
    drag(canvas, ax)
    assert ax.get_xlim()[0] < 0
    assert ax.get_ylim()[0] < 0.1
    assert ax.get_xlim()[1] - ax.get_xlim()[0] == pytest.approx(10, abs=0.03)


def test_right_box_and_undo(plot):
    canvas, ax, selected = plot
    drag(canvas, ax, button=3)
    assert ax.get_xlim() == pytest.approx((4, 6), abs=0.05)
    assert ax.get_ylim() == pytest.approx((4, 6), abs=0.05)
    assert not selected
    event(canvas, ax, 'button_press_event', 5, 5, 3)
    event(canvas, ax, 'button_release_event', 5, 5, 3)
    assert ax.get_xlim() == pytest.approx((0, 10))
    assert ax.get_ylim() == pytest.approx((0, 10))


def test_double_click_restores_full_view(plot):
    canvas, ax, _ = plot
    event(canvas, ax, 'button_press_event', 5, 5, dblclick=True)
    full = ax.get_xlim()
    ax.set(xlim=(0, 10), ylim=(0, 10))
    canvas.draw()
    drag(canvas, ax, button=3)
    event(canvas, ax, 'button_press_event', 5, 5, dblclick=True)
    assert ax.get_xlim() == pytest.approx(full)


def test_fit_shift_selection_only(app):
    from gui.components.fitter_dialog.simple_fitter import DataPlotCanvas
    selected = []
    canvas = DataPlotCanvas(on_region_selected=lambda a, b: selected.append((a, b)))
    canvas.plot_data(np.arange(11), np.arange(11))
    canvas.ax_v.set(xlim=(0, 10), ylim=(0, 10))
    canvas.draw()
    drag(canvas, canvas.ax_v, key='shift')
    assert len(selected) == 1
    assert selected[0] == pytest.approx((4, 6), abs=0.05)
    assert canvas.ax_v.get_xlim() == pytest.approx((0, 10))
    canvas.close()


@pytest.mark.parametrize('gesture', ['near', 'far', 'shift_near', 'right_near', 'hidden'])
def test_histogram_cursor_priority(app, gesture):
    from PyQt6.QtCore import Qt
    from gui.components.histogram.histogram_dialog import HistogramDialog
    dialog = HistogramDialog()
    dialog.set_data({'Current (nA)': np.linspace(1, 9, 1000)}, 100)
    canvas = dialog.plot_canvas
    ax = canvas.ax2
    canvas.add_cursor(4)
    cm = canvas.cursor_manager
    ax.set(xlim=(0, 10), ylim=(0, 10))
    canvas.draw()
    if gesture == 'hidden':
        cm.cursors_visible = False
    key = 'shift' if gesture == 'shift_near' else None
    button = 3 if gesture == 'right_near' else 1
    y = 7 if gesture == 'far' else 4
    event(canvas, ax, 'motion_notify_event', 4, y, key=key)
    can_grab = gesture in ('near', 'right_near')
    assert canvas.cursor().shape() == (Qt.CursorShape.SizeVerCursor if can_grab else Qt.CursorShape.ArrowCursor)
    before = cm.cursors[0]['y_position']
    event(canvas, ax, 'button_press_event', 4, y, button, key)
    assert cm.dragging == (gesture == 'near')
    assert canvas._ax2_ctrl.selecting == (gesture == 'shift_near')
    assert canvas._ax2_ctrl.is_panning == (gesture in ('far', 'hidden'))
    event(canvas, ax, 'motion_notify_event', 6, y + 1, button, key)
    event(canvas, ax, 'button_release_event', 6, y + 1, button, key)
    if gesture == 'near':
        assert cm.cursors[0]['y_position'] == pytest.approx(y + 1, abs=.05)
        assert ax.get_xlim() == pytest.approx((0, 10))
    else:
        assert cm.cursors[0]['y_position'] == before
    if gesture == 'shift_near':
        assert canvas.highlight_min == pytest.approx(400, abs=3)
        assert canvas.highlight_max == pytest.approx(600, abs=3)
    if gesture in ('far', 'hidden'):
        assert ax.get_xlim()[0] < 0
    dialog.close()


@pytest.mark.parametrize('key,selects', [(None, False), ('shift', True)])
def test_histogram_fit_selection_requires_shift(app, key, selects):
    from gui.components.histogram.histogram_dialog import HistogramDialog
    dialog = HistogramDialog()
    dialog.set_data({'Current (nA)': np.linspace(1, 9, 1000)}, 100)
    dialog.tab_widget.setCurrentIndex(1)
    canvas = dialog.subplot3_canvas
    ax = canvas.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    canvas.draw()
    drag(canvas, ax, key=key)
    assert (canvas.fitting_manager.pending_rect_coords is not None) == selects
    canvas.fitting_manager.rect_select_timer.stop()
    dialog.close()


@pytest.mark.parametrize('which', ['trace', 'band'])
def test_psd_shift_selects_analysis_range_without_navigation(app, monkeypatch, which):
    from gui.components.psd_analyzer.psd_analyzer_dialog import PSDAnalyzerDialog
    dialog = PSDAnalyzerDialog()
    monkeypatch.setattr(dialog, '_schedule_compute', lambda: None)
    dialog.set_data({'Current (nA)': np.arange(10000.)}, 1000)
    if which == 'trace':
        canvas, ax = dialog._trace_canvas, dialog._trace_ax
    else:
        dialog._result = {'f': np.arange(11.)}
        monkeypatch.setattr(dialog, '_redraw_psd', lambda: None)
        canvas, ax = dialog._psd_canvas, dialog._psd_ax
    ax.set(xscale='linear', yscale='linear', xlim=(0, 10), ylim=(0, 10))
    canvas.draw()
    drag(canvas, ax, key='shift')
    selected = dialog._time_range if which == 'trace' else dialog._band
    assert selected == pytest.approx((4, 6), abs=.05)
    assert ax.get_xlim() == pytest.approx((0, 10))
    dialog.close()


def test_psd_log_pan_preserves_visible_ratio(app):
    from gui.components.psd_analyzer.psd_analyzer_dialog import PSDAnalyzerDialog
    dialog = PSDAnalyzerDialog()
    ax, canvas = dialog._psd_ax, dialog._psd_canvas
    ax.set(xscale='log', yscale='log', xlim=(1, 1000), ylim=(1, 1000))
    canvas.draw()
    event(canvas, ax, 'button_press_event', 10, 10)
    event(canvas, ax, 'motion_notify_event', 100, 100)
    event(canvas, ax, 'button_release_event', 100, 100)
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    assert 0 < x0 < 1 and 0 < y0 < 1
    assert x1 / x0 == pytest.approx(1000)
    assert y1 / y0 == pytest.approx(1000)
    dialog.close()
