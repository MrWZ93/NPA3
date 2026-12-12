"""Real canvas event dispatch: navigation and analysis selection must not compete."""
import numpy as np
from core.data_context import DataContext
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
        owner.set_data(DataContext({'Current (nA)': np.linspace(1, 9, 1000)}, 100))
        canvas, ax = owner.plot_canvas, owner.plot_canvas.ax1
    elif kind.startswith('psd'):
        from gui.components.psd_analyzer.psd_analyzer_dialog import PSDAnalyzerDialog
        owner = PSDAnalyzerDialog()
        owner.set_data(DataContext({'Current (nA)': np.linspace(1, 9, 1000)}, 100))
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
    dialog.set_data(DataContext({'Current (nA)': np.linspace(1, 9, 1000)}, 100))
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
    dialog.set_data(DataContext({'Current (nA)': np.linspace(1, 9, 1000)}, 100))
    dialog.tab_widget.setCurrentIndex(1)
    canvas = dialog.subplot3_canvas
    ax = canvas.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    canvas.draw()
    drag(canvas, ax, key=key)
    assert (canvas.fitting_manager.pending_rect_coords is not None) == selects
    if selects:
        assert ax.get_xlim() == pytest.approx((0, 10))
        assert ax.get_ylim() == pytest.approx((0, 10))
    canvas.fitting_manager.rect_select_timer.stop()
    dialog.close()


@pytest.mark.parametrize('which', ['trace', 'band'])
def test_psd_shift_selects_analysis_range_without_navigation(app, monkeypatch, which):
    from gui.components.psd_analyzer.psd_analyzer_dialog import PSDAnalyzerDialog
    dialog = PSDAnalyzerDialog()
    monkeypatch.setattr(dialog, '_schedule_compute', lambda: None)
    dialog.set_data(DataContext({'Current (nA)': np.arange(10000.)}, 1000))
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


@pytest.fixture
def offset_main(app):
    from gui.components.histogram.histogram_dialog import HistogramDialog
    dialog = HistogramDialog()
    dialog.resize(1200, 850)
    dialog.show()
    values = np.random.default_rng(11).normal(3150, 7, 100000)
    values[3000:6000] += 40
    values[20000:] = -100  # Outside the selected first second.
    dialog.set_data(DataContext({'Current (pA)': values}, 10000))
    app.processEvents()
    dialog.plot_canvas.draw()
    yield dialog, values[:10000]
    dialog.close()


@pytest.fixture
def offset_histogram(offset_main, app):
    dialog, _ = offset_main
    dialog.tab_widget.setCurrentIndex(1)
    app.processEvents()
    dialog.subplot3_canvas.draw()
    return offset_main


def test_histogram_linear_range_tracks_selected_amplitudes(offset_histogram):
    dialog, selected = offset_histogram
    canvas = dialog.subplot3_canvas
    side = dialog.plot_canvas.ax3
    expected, edges = np.histogram(selected, bins=dialog.histogram_control.get_bins())
    np.testing.assert_array_equal(canvas.hist_counts, expected)
    np.testing.assert_allclose(canvas.hist_bin_edges, edges)
    assert canvas.ax.get_xscale() == 'linear'
    left, right = canvas.ax.get_xlim()
    assert 3100 < left <= selected.min() < selected.max() <= right < 3230
    assert (left, right) == pytest.approx(side.get_ylim())
    assert side.get_xscale() == side.get_yscale() == 'linear'


@pytest.mark.parametrize('option', ['log_x', 'log_y'])
def test_histogram_log_switches_only_affect_analysis(offset_histogram, option):
    dialog, _ = offset_histogram
    side = dialog.plot_canvas.ax3
    limits = side.get_xlim(), side.get_ylim()
    box = getattr(dialog.histogram_control, option + '_check')
    box.setChecked(True)
    ax = dialog.subplot3_canvas.ax
    assert ax.get_xscale() == ('log' if option == 'log_x' else 'linear')
    assert ax.get_yscale() == ('log' if option == 'log_y' else 'linear')
    assert side.get_xscale() == side.get_yscale() == 'linear'
    np.testing.assert_allclose((side.get_xlim(), side.get_ylim()), limits)
    box.setChecked(False)
    assert dialog.subplot3_canvas.ax.get_xlim() == pytest.approx(limits[1])


def test_histogram_analysis_zoom_and_double_click_restore(offset_histogram):
    dialog, _ = offset_histogram
    canvas = dialog.subplot3_canvas
    ax = canvas.ax
    full = ax.get_xlim(), ax.get_ylim()
    start, stop = np.interp([.25, .75], [0, 1], full[0])
    event(canvas, ax, 'button_press_event', start, 10, button=3)
    event(canvas, ax, 'motion_notify_event', stop, 120, button=3)
    event(canvas, ax, 'button_release_event', stop, 120, button=3)
    assert ax.get_xlim() == pytest.approx((start, stop), abs=.01)
    assert ax.get_ylim() == pytest.approx((10, 120), abs=.01)
    event(canvas, ax, 'button_press_event', (start + stop) / 2, 60, dblclick=True)
    np.testing.assert_allclose((ax.get_xlim(), ax.get_ylim()), full)
    assert canvas.fitting_manager.pending_rect_coords is None


def test_histogram_log_amplitude_ticks_do_not_overlap(offset_histogram):
    dialog, _ = offset_histogram
    dialog.histogram_control.log_x_check.setChecked(True)
    canvas = dialog.subplot3_canvas
    canvas.draw()
    axis = canvas.ax.xaxis
    lo, hi = canvas.ax.get_xlim()
    labels = [label for label in axis.get_ticklabels(which='both')
              if label.get_text() and lo <= label.get_position()[0] <= hi]
    boxes = sorted((label.get_window_extent() for label in labels), key=lambda b: b.x0)
    assert len(boxes) >= 2
    assert all(left.x1 < right.x0 for left, right in zip(boxes, boxes[1:]))


@pytest.mark.parametrize('tab_index', [0, 1])
def test_histogram_canvas_fills_tab(offset_main, app, tab_index):
    from PyQt6.QtWidgets import QLabel
    dialog, _ = offset_main
    dialog.tab_widget.setCurrentIndex(tab_index)
    tab = dialog.tab_widget.currentWidget()
    canvas = dialog.get_current_canvas()
    for width, height in [(2560, 1400), (980, 1200), (1800, 680)]:
        dialog.resize(width, height)
        app.processEvents()
        assert canvas.height() > tab.height() * .82
        canvas.draw()
        for ax in ([canvas.ax] if tab_index else [canvas.ax1, canvas.ax2]):
            assert ax.yaxis.label.get_window_extent().x0 >= 0
        hints = [label for label in tab.findChildren(QLabel) if label.wordWrap()]
        assert 0 <= min(label.y() for label in hints) - canvas.geometry().bottom() <= 5
        assert all(label.height() < 75 for label in hints)


def fit_side_peak(dialog, lo, hi, key='shift'):
    canvas = dialog.plot_canvas
    ax = canvas.ax3
    count = ax.get_xlim()[1] / 2
    event(canvas, ax, 'button_press_event', count, lo, key=key)
    event(canvas, ax, 'motion_notify_event', count, hi, key=key)
    event(canvas, ax, 'button_release_event', count, hi, key=key)


def assert_synced_peaks(dialog, means, visible=True):
    main = dialog.plot_canvas
    fits = dialog.shared_fit_data.get_fits()[0]
    manager = dialog.subplot3_canvas.fitting_manager
    assert dialog.fit_info_panel.table.rowCount() == len(means)
    assert len(fits) == len(main._ax3_fit_lines) == len(manager.gaussian_fits) == len(means)
    assert len(manager.fit_regions) == len(means)
    for axis in (main.ax1, main.ax2):
        guides = [line for line in axis.lines if (line.get_gid() or '').startswith('fit-mean-')]
        assert len(guides) == len(means)
        for guide, fit, mean in zip(guides, fits, means):
            assert guide.get_ydata() == pytest.approx([mean, mean], abs=1)
            assert guide.get_color() == fit['color']
            assert guide.get_visible() == visible
    tags = [text for text in main.ax3.texts if text.get_text().startswith('G')]
    assert [tag.get_text() for tag in tags] == [f'G{i+1}' for i in range(len(means))]
    for tag, side, fit in zip(tags, main._ax3_fit_lines, manager.gaussian_fits):
        assert tag.get_visible() == fit['text'].get_visible() == visible
        assert side in main.ax3.lines and fit['line'] in dialog.subplot3_canvas.ax.lines
        assert tag.get_color() == side.get_color() == fit['color']


def test_histogram_side_fit_and_analysis_share_table_and_deletion(offset_main, app):
    dialog, _ = offset_main
    fit_side_peak(dialog, 3134, 3166)
    assert_synced_peaks(dialog, [3150])
    panel = dialog.fit_info_panel
    panel.toggle_labels_btn.click()
    assert_synced_peaks(dialog, [3150], visible=False)
    panel.toggle_labels_btn.click()
    dialog.tab_widget.setCurrentIndex(1)
    app.processEvents()
    assert_synced_peaks(dialog, [3150])
    canvas = dialog.subplot3_canvas
    canvas.draw()
    event(canvas, canvas.ax, 'button_press_event', 3174, 5, key='shift')
    event(canvas, canvas.ax, 'motion_notify_event', 3206, 80, key='shift')
    event(canvas, canvas.ax, 'button_release_event', 3206, 80, key='shift')
    QTest.qWait(950)
    assert_synced_peaks(dialog, [3150, 3190])
    panel.table.selectRow(0)
    panel.delete_selected_btn.click()
    assert_synced_peaks(dialog, [3190])
    dialog.tab_widget.setCurrentIndex(0)
    panel.table.selectRow(0)
    panel.delete_selected_btn.click()
    assert_synced_peaks(dialog, [])


def test_histogram_side_fit_has_priority_over_cursor(offset_main):
    dialog, _ = offset_main
    main = dialog.plot_canvas
    ax = main.ax3
    fit_side_peak(dialog, 3134, 3166, key=None)
    assert_synced_peaks(dialog, [])
    event(main, ax, 'button_press_event', 5, 3166, button=3, key='shift')
    assert not main.get_cursor_info()
    event(main, ax, 'button_press_event', 5, 3166, button=3)
    cursors = main.get_cursor_info()
    assert len(cursors) == 1
    fit_side_peak(dialog, 3166, 3134)
    fit_side_peak(dialog, 3174, 3206)
    assert_synced_peaks(dialog, [3150, 3190])
    assert main.get_cursor_info() == cursors
    dialog.on_region_times_edited(0, .5)
    assert_synced_peaks(dialog, [])


def test_histogram_side_fit_edit_baseline_and_redraw(offset_main):
    dialog, _ = offset_main
    panel = dialog.fit_info_panel
    main = dialog.plot_canvas
    main.ax2.set_xlim(.1, .8)
    fit_side_peak(dialog, 3134, 3166)
    assert main.ax2.get_xlim() == pytest.approx((.1, .8))
    dialog.on_baseline_from_fit(1)
    assert dialog.baseline.value == pytest.approx(3150, abs=1)
    panel.fit_edited.emit(1, dict(amp=120, mu=3153, sigma=6))
    assert_synced_peaks(dialog, [3153])
    assert panel.rows[0]['mu'] == 3153
    assert dialog._current_fits()[0]['mu_se'] is None
    dialog.histogram_control.log_y_check.setChecked(True)
    assert_synced_peaks(dialog, [3153])
    dialog.histogram_control.log_y_check.setChecked(False)
    panel.table.selectRow(0)
    assert main._ax3_fit_lines[0].get_linewidth() == 3
    dialog.histogram_control.invert_data_check.setChecked(True)
    assert_synced_peaks(dialog, [])
    fit_side_peak(dialog, -3206, -3174)
    assert_synced_peaks(dialog, [-3190])
