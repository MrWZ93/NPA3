"""Shared controller: exact legacy arithmetic and safe log-only adaptation."""
from types import SimpleNamespace as NS

import numpy as np
import pytest
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

from core.plot_interaction_controller import PlotInteractionController


@pytest.fixture
def controller():
    app = QApplication.instance() or QApplication([])
    fig = Figure()
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_subplot()
    ax.plot([1, 1000], [1, 1000])
    ax.set(xlim=(1, 1000), ylim=(1, 1000))
    view = NS(fig=fig, axes=[ax], sync_mode=False, is_auto_y=lambda ax: False,
              current_time_axis=np.array([1, 1000]), original_data=None)
    ctrl = PlotInteractionController(view)
    canvas.draw()
    yield ctrl, ax
    ctrl.draw_timer.stop()


def mouse(ax, **kwargs):
    defaults = dict(inaxes=ax, x=100., y=100., xdata=10., ydata=10.,
                    button=1, key=None, step=1., dblclick=False)
    defaults.update(kwargs)
    return NS(**defaults)


def test_wheel_burst_draws_one_frame_at_pointer(controller, monkeypatch):
    ctrl, ax = controller
    frames = []
    monkeypatch.setattr(ctrl.fig.canvas, 'draw_idle', lambda: frames.append(ax.get_xlim()))
    ax.set_xlim(0, 10)
    for _ in range(8):
        ctrl.on_scroll(mouse(ax, xdata=2.5, step=.5))
    QTest.qWait(70)
    assert len(frames) == 1
    left, right = frames[0]
    assert right - left == pytest.approx(10 * .98 ** 4)
    assert (2.5 - left) / (right - left) == pytest.approx(.25)


def test_pan_burst_does_not_redraw_after_release(controller, monkeypatch):
    ctrl, ax = controller
    frames = []
    monkeypatch.setattr(ctrl.fig.canvas, 'draw_idle', lambda: frames.append(ax.get_xlim()))
    ctrl.on_button_press(mouse(ax))
    for dx in range(1, 9):
        ctrl.on_motion_notify(mouse(ax, x=100. + dx))
    ctrl.on_button_release(mouse(ax))
    QTest.qWait(70)
    assert frames == [ax.get_xlim()]
    assert ax.get_xlim()[0] == pytest.approx(1 - 8 * 999 / ax.get_window_extent().width)


@pytest.mark.parametrize('gesture', ['pan', 'wheel'])
def test_shared_x_notifies_each_axis_once(controller, gesture):
    ctrl, ax = controller
    other = ctrl.fig.add_subplot(212, sharex=ax)
    ctrl.visualizer.axes.append(other)
    ctrl.visualizer.sync_mode = True
    updates = []
    ax.callbacks.connect('xlim_changed', lambda a: updates.append(a.get_xlim()))
    if gesture == 'pan':
        ctrl.on_button_press(mouse(ax))
        ctrl.on_motion_notify(mouse(ax, x=120.))
        ctrl.on_button_release(mouse(ax))
    else:
        ctrl.on_scroll(mouse(ax))
    assert updates == [other.get_xlim()]


@pytest.mark.parametrize('scale', ['linear', 'symlog'])
@pytest.mark.parametrize('key', [None, 'shift'])
@pytest.mark.parametrize('step', [-3., -0.5, 0.5, 3.])
def test_non_log_zoom_exact_legacy_formula(controller, scale, key, step):
    ctrl, ax = controller
    ax.set(xscale=scale, yscale=scale)
    ax.set(xlim=(-12.25, 93.75), ylim=(-7.5, 43.25))
    limits = ax.get_ylim() if key else ax.get_xlim()
    center = 2.75 if key else 13.125
    factor = .98 ** min(abs(step), 2) if step > 0 else (1. / .98) ** min(abs(step), 2)
    expected = (center - (center - limits[0]) * factor,
                center + (limits[1] - center) * factor)
    ctrl.on_scroll(mouse(ax, xdata=13.125, ydata=2.75, step=step, key=key))
    assert (ax.get_ylim() if key else ax.get_xlim()) == expected


@pytest.mark.parametrize('scale', ['linear', 'symlog'])
@pytest.mark.parametrize('sync', [False, True])
def test_non_log_pan_exact_legacy_formula(controller, scale, sync):
    ctrl, ax = controller
    ctrl.visualizer.sync_mode = sync
    ax.set(xscale=scale, yscale=scale)
    ax.set(xlim=(-12.25, 93.75), ylim=(-7.5, 43.25))
    xlim, ylim = ax.get_xlim(), ax.get_ylim()
    bbox = ax.get_window_extent()
    expected_x = tuple(v - 27.25 * ((xlim[1] - xlim[0]) / bbox.width) for v in xlim)
    expected_y = tuple(v - 13.5 * ((ylim[1] - ylim[0]) / bbox.height) for v in ylim)
    ctrl.on_button_press(mouse(ax))
    ctrl.on_motion_notify(mouse(ax, x=127.25, y=113.5))
    ctrl.on_button_release(mouse(ax))
    assert ax.get_xlim() == expected_x
    assert ax.get_ylim() == expected_y


@pytest.mark.parametrize('key', [None, 'shift'])
def test_log_zoom_anchor_undo_and_reset(controller, key):
    ctrl, ax = controller
    ax.set(xscale='log', yscale='log', xlim=(1, 1000), ylim=(1, 1000))
    ctrl.on_scroll(mouse(ax, button='up', key=key))
    expected = np.exp(np.log(10) + (np.log([1, 1000]) - np.log(10)) * .98)
    assert (ax.get_ylim() if key else ax.get_xlim()) == pytest.approx(expected)
    ctrl.on_button_press(mouse(ax, button=3))
    ctrl.on_button_release(mouse(ax, button=3))
    assert ax.get_xlim() == (1, 1000)
    assert ax.get_ylim() == (1, 1000)
    ctrl.on_scroll(mouse(ax, button='up', key=key))
    ctrl.on_button_press(mouse(ax, dblclick=True))
    assert ax.get_xlim() == (1, 1000)
    assert all(v > 0 for v in ax.get_ylim())
    assert not ctrl.manual_y_axes


@pytest.mark.parametrize('bad', [0., -1., np.nan, np.inf])
@pytest.mark.parametrize('action', ['scroll', 'press', 'motion', 'box_release'])
@pytest.mark.parametrize('coordinate', ['xdata', 'ydata'])
def test_log_invalid_mouse_does_not_change_limits(controller, bad, action, coordinate):
    ctrl, ax = controller
    ax.set(xscale='log', yscale='log', xlim=(1, 1000), ylim=(1, 1000))
    if action == 'motion':
        ctrl.on_button_press(mouse(ax))
        ctrl.on_motion_notify(mouse(ax, **{coordinate: bad}, x=125.))
    elif action == 'box_release':
        ctrl.on_button_press(mouse(ax, button=3))
        ctrl.on_motion_notify(mouse(ax, button=3, x=125., y=125., xdata=100., ydata=100.))
        end = dict(xdata=100., ydata=100.)
        end[coordinate] = bad
        ctrl.on_button_release(mouse(ax, button=3, **end))
    elif action == 'press':
        ctrl.on_button_press(mouse(ax, **{coordinate: bad}, dblclick=True))
    else:
        ctrl.on_scroll(mouse(ax, **{coordinate: bad}))
    assert ax.get_xlim() == (1, 1000)
    assert ax.get_ylim() == (1, 1000)


def test_log_invalid_limits_and_history_are_not_applied(controller, monkeypatch):
    ctrl, ax = controller
    ax.set(xscale='log', yscale='log', xlim=(1, 1000), ylim=(1, 1000))
    ctrl.history_stack = [[(ax, (-1, 10), (1, 1000))]]
    ctrl.manual_y_history = [frozenset()]
    assert ctrl.pop_view_history() is False
    assert ax.get_xlim() == (1, 1000)
    ctrl.visualizer.current_time_axis = np.array([0, 1000])
    ctrl.reset_full_view()
    assert ax.get_xlim() == (1, 1000)
    assert ax.get_ylim() == (1, 1000)
    monkeypatch.setattr(ax, 'get_xlim', lambda: (-1, 1000))
    def reject(*args, **kwargs):
        pytest.fail('Invalid input must not call set_xlim')
    monkeypatch.setattr(ax, 'set_xlim', reject)
    ctrl.on_scroll(mouse(ax))
    ctrl.on_button_press(mouse(ax))
    ctrl.on_motion_notify(mouse(ax, x=125.))


def test_log_overflow_keeps_window(controller):
    ctrl, ax = controller
    ax.set(xscale='log', yscale='log', xlim=(1e-300, 1e300), ylim=(1, 1000))
    ctrl.on_scroll(mouse(ax, step=-2, xdata=1.))
    assert ax.get_xlim() == (1e-300, 1e300)


def test_log_box_pan_undo_and_reset_chain(controller):
    ctrl, ax = controller
    ax.set(xscale='log', yscale='log', xlim=(1, 1000), ylim=(1, 1000))
    ctrl.on_button_press(mouse(ax, button=3))
    ctrl.on_motion_notify(mouse(ax, button=3, x=150., y=150., xdata=100., ydata=100.))
    ctrl.on_button_release(mouse(ax, button=3, xdata=100., ydata=100.))
    assert ax.get_xlim() == (10, 100)
    assert ax.get_ylim() == (10, 100)
    ctrl.on_button_press(mouse(ax))
    ctrl.on_motion_notify(mouse(ax, x=125., y=125.))
    ctrl.on_button_release(mouse(ax))
    assert 0 < ax.get_xlim()[0] < 10
    assert ax.get_xlim()[1] / ax.get_xlim()[0] == pytest.approx(10)
    assert ax.get_ylim()[1] / ax.get_ylim()[0] == pytest.approx(10)
    ctrl.on_button_press(mouse(ax, button=3))
    ctrl.on_button_release(mouse(ax, button=3))
    assert ax.get_xlim() == (10, 100)
    assert ax.get_ylim() == (10, 100)
    ctrl.on_button_press(mouse(ax, dblclick=True))
    assert ax.get_xlim() == (1, 1000)
    assert min(ax.get_ylim()) > 0


def test_unknown_scale_uses_exact_legacy_arithmetic():
    limits, center, factor = (-12.25, 93.75), 13.125, .96
    expected = (center - (center - limits[0]) * factor, center + (limits[1] - center) * factor)
    assert PlotInteractionController._zoom_limits(limits, center, factor, 'unknown') == expected
    per_pixel = (limits[1] - limits[0]) / 123.5
    assert PlotInteractionController._pan_limits(limits, 27.25, 123.5, 'unknown') == (
        limits[0] - 27.25 * per_pixel, limits[1] - 27.25 * per_pixel)
