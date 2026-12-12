"""Characterize the B3 histogram pipeline with two reproducible current levels."""
import numpy as np
import pytest
from PyQt6.QtCore import QEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from core.data_context import DataContext
from gui.components.histogram.histogram_dialog import HistogramDialog
from gui.components.histogram.state_label.exporter import StateLabelExporter


def two_levels():
    levels = np.repeat([1., 2., 1., 2.], 500)
    noise = np.random.default_rng(61).normal(0., .04, len(levels))
    return DataContext({"Current (nA)": levels + noise}, 1000, "two_levels.csv")


@pytest.fixture
def dialog():
    app = QApplication.instance() or QApplication([])
    d = HistogramDialog()
    d.set_data(two_levels())
    d.histogram_control.set_bins(64)
    d.on_region_times_edited(.25, 1.75)
    app.processEvents()
    yield d
    d.close()


@pytest.mark.parametrize("shutdown", ["close", "close_delete", "delete"])
def test_pending_cursor_sync_on_shutdown(shutdown, monkeypatch, caplog):
    app = QApplication.instance() or QApplication([])
    d = HistogramDialog()
    d.set_data(two_levels())
    d.show()
    app.processEvents()
    canvas = d.plot_canvas
    cursor = canvas.add_cursor(1.)
    assert canvas.update_cursor_position(cursor, 1.5)
    assert d.controller._cursor_update_timer.isActive()
    calls = []
    original = d.update_cursor_info_panel

    def record_sync():
        calls.append(True)
        original()

    monkeypatch.setattr(d, "update_cursor_info_panel", record_sync)
    caplog.clear()
    if shutdown != "delete":
        assert d.close()
    if shutdown != "close":
        d.deleteLater()
        app.sendPostedEvents(d, QEvent.Type.DeferredDelete)
    QTest.qWait(150)
    assert "RuntimeError" not in caplog.text
    assert not calls


def test_empty_cursor_retry_cancelled_on_close(monkeypatch):
    app = QApplication.instance() or QApplication([])
    d = HistogramDialog()
    d.update_cursor_info_panel()
    assert d.cursor_info_panel._delayed_refresh_attempted is True
    assert d.close()
    calls = []
    monkeypatch.setattr(d, "get_current_canvas", lambda: calls.append(True))
    QTest.qWait(150)
    assert not calls


def test_cursor_sync_while_open(dialog):
    from time import monotonic

    canvas = dialog.plot_canvas
    cursor = canvas.add_cursor(1.)
    assert canvas.update_cursor_position(cursor, 1.5)
    expected = "Cursor 1: Y = 1.5000"
    deadline = monotonic() + 2
    while monotonic() < deadline:
        item = dialog.cursor_info_panel.cursor_list.item(0)
        if item is not None and item.text() == expected:
            break
        QTest.qWait(10)
    assert dialog.cursor_info_panel.cursor_list.item(0).text() == expected


def test_bins_kde_and_log_redraw_preserve_counts(dialog):
    main, analysis = dialog.plot_canvas, dialog.subplot3_canvas
    assert (main.highlight_min, main.highlight_max) == (250, 1750)
    dialog.tab_widget.setCurrentIndex(1)
    control = dialog.histogram_control
    counts, edges = np.histogram(main.data[250:1750], bins=64)
    for option in [control.kde_check, control.log_x_check, control.log_y_check]:
        option.setChecked(True)
        np.testing.assert_array_equal(analysis.hist_counts, counts)
        assert np.all(np.isfinite(analysis.kde_line.get_ydata()))
        np.testing.assert_array_equal(analysis.hist_bin_edges, edges)
        assert [line.get_label() for line in analysis.ax.lines].count("KDE") == 1
    assert analysis.ax.get_xscale() == analysis.ax.get_yscale() == "log"
    assert main.ax3.get_xscale() == main.ax3.get_yscale() == "linear"
    control.kde_check.setChecked(False)
    assert all(line.get_label() != "KDE" for line in analysis.ax.lines)


def test_cursor_list_selection_visibility_and_delete(dialog):
    canvas, panel = dialog.plot_canvas, dialog.cursor_info_panel
    first = canvas.add_cursor(1., "#005599")
    second = canvas.add_cursor(2., "#550099")
    dialog.update_cursor_position(second, 1.75)
    dialog.select_cursor(second)
    assert canvas.get_cursor_info() == [
        dict(id=0, y_position=1., color="#005599", selected=False),
        dict(id=1, y_position=1.75, color="#550099", selected=True),
    ]
    assert [panel.cursor_list.item(i).text() for i in range(2)] == [
        "Cursor 1: Y = 1.0000", "Cursor 2: Y = 1.7500"]
    for visible in [False, True]:
        panel.toggle_visibility_btn.click()
        assert canvas.get_cursors_visible() == visible
        for cursor in canvas.cursor_manager.cursors:
            assert cursor["line_ax2"].get_visible() == cursor["line_ax3"].get_visible() == visible
    dialog.delete_cursor(first)
    assert panel.cursor_list.count() == 1
    assert panel.cursor_list.item(0).text() == "Cursor 1: Y = 1.7500"
    assert [c["y_position"] for c in canvas.get_cursor_info()] == [1.75]
    panel.clear_btn.click()
    assert canvas.get_cursor_info() == []
    assert panel.cursor_list.count() == 0


def fit_both(dialog):
    dialog.tab_widget.setCurrentIndex(1)
    manager = dialog.subplot3_canvas.fitting_manager
    for bounds in [(.8, 1.2), (1.8, 2.2)]:
        manager.fit_gaussian_to_selected_region(*bounds)
    dialog.refresh_baseline()
    return np.array([fit["popt"] for fit in dialog.shared_fit_data.get_fits()[0]])


def test_fit_import_hmm_overlay_and_export(dialog, monkeypatch, tmp_path):
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(str(args[-1])))
    fits = fit_both(dialog)
    # Allow numerical differences across SciPy versions and BLAS backends.
    np.testing.assert_allclose(fits, [[155.373198, .99740745, .03998452],
                                      [154.413863, 2.00381289, .03953324]], rtol=1e-5)
    dialog.open_state_label_dialog()
    state = dialog.state_label_dialog
    assert state.param_source_str == "Imported from 2 Gaussian Fits"
    state.run_hmm_analysis()
    plot = state.plot_canvas
    result = plot.hmm_result
    np.testing.assert_array_equal(result["path"], np.repeat([0, 1, 0, 1], [250, 500, 500, 250]))
    np.testing.assert_array_equal(result["transition_counts"], [[0, 2], [1, 0]])
    assert [s["occupancy_pct"] for s in result["stats"]] == [50., 50.]
    for visible in [True, False, True]:
        state.show_state_level_chk.setChecked(visible)
        labels = [line.get_label() for line in plot.ax1.lines]
        assert ("HMM State Level" in labels) == visible
        assert "Raw Signal" in labels
        np.testing.assert_array_equal([bar.get_width() for bar in plot.ax2.patches],
                                      dialog.subplot3_canvas.hist_counts)
    saved = StateLabelExporter.export_all(str(tmp_path), np.arange(250, 1750) / 1000,
                                          state._get_current_data(), result, plot.state_params, None)
    assert saved["success"]
    exported = np.loadtxt(tmp_path / "raw_and_fitted_data.csv", delimiter=",", skiprows=1)
    np.testing.assert_array_equal(exported[:, 2], result["path"])
    np.testing.assert_allclose(exported[:, 3], result["fitted_trace"], atol=5e-7)


def test_listener_and_export_failures_keep_fallbacks_and_private_data(dialog, caplog, tmp_path):
    calls = []

    def broken_listener():
        raise RuntimeError("private measurement")

    shared = dialog.shared_fit_data
    shared.listeners.extend([broken_listener, lambda: calls.append("called")])
    shared.clear_fits()
    assert calls == ["called"]
    missing = tmp_path / "missing" / "private.csv"
    assert not dialog.integrated_exporter._export_metadata(str(missing))
    assert "RuntimeError" in caplog.text and "FileNotFoundError" in caplog.text
    assert "private" not in caplog.text and str(tmp_path) not in caplog.text


@pytest.mark.parametrize("start, end", [(0., .9), (.1, 2.), (0., 2.), (.25, 2.5)])
def test_region_end_updates_highlight_and_clears_fits(dialog, caplog, start, end):
    assert len(fit_both(dialog)) == 2
    dialog.tab_widget.setCurrentIndex(0)
    main = dialog.plot_canvas
    dialog.on_region_times_edited(start, end)
    stop = min(2., end)
    bounds = (int(start * 1000), int(stop * 1000))
    assert (main.highlight_min, main.highlight_max) == bounds
    assert not dialog.shared_fit_data.has_fits()
    assert not main._ax3_fit_lines and not dialog.subplot3_canvas.fitting_manager.gaussian_fits
    assert dialog.fit_info_panel.table.rowCount() == 0
    assert main.highlight_region.axes is main.ax1
    span = main.highlight_region.get_extents().transformed(main.ax1.transData.inverted())
    np.testing.assert_allclose(span.intervalx, [start, stop], atol=1e-12)
    assert dialog.histogram_control.region_end_spin.value() == stop
    assert "Could not update the highlighted region" not in caplog.text
    dialog.tab_widget.setCurrentIndex(1)
    np.testing.assert_array_equal(dialog.subplot3_canvas.histogram_data, main.data[slice(*bounds)])


@pytest.mark.parametrize("entry", ["end", "position", "size", "span"])
def test_region_end_includes_last_sample_from_controls(dialog, entry):
    main, controls = dialog.plot_canvas, dialog.histogram_control
    if entry == "end":
        controls.region_end_spin.setValue(2.)
    elif entry == "position":
        main.move_highlight(100)
    elif entry == "size":
        main.update_highlight_size(100)
    else:
        main.on_select_span(.25, 2.)
        main.span_update_timer.stop()
        main._delayed_span_update()
    assert main.highlight_max == len(main.data)
    assert main.highlight_region.axes is main.ax1
    assert controls.region_end_spin.value() == 2.


def test_cursor_delete_add_keeps_ids_colors_and_selection_together(dialog):
    from PyQt6.QtCore import Qt

    canvas, panel = dialog.plot_canvas, dialog.cursor_info_panel
    for i, pos in enumerate([1., 1.25, 1.5]):
        assert canvas.add_cursor(pos) == i
    dialog.update_cursor_info_panel()
    panel.cursor_list.setCurrentRow(1)
    dialog.update_cursor_position(1, 1.375)
    dialog.delete_cursor(0)
    canvas.add_cursor(1.75)
    dialog.update_cursor_info_panel()
    assert [c["id"] for c in canvas.cursor_manager.cursors] == [0, 1, 2]
    assert [c["color"] for c in canvas.cursor_manager.cursors] == ["red", "blue", "green"]
    assert canvas.cursor_manager.selected_cursor is canvas.cursor_manager.cursors[0]
    assert panel.selected_cursor_id == 0
    assert panel.position_spinbox.value() == 1.375
    for i, cursor in enumerate(canvas.cursor_manager.cursors):
        item = panel.cursor_list.item(i)
        assert item.data(Qt.ItemDataRole.UserRole) == i
        assert item.text() == f"Cursor {i + 1}: Y = {cursor['y_position']:.4f}"
        assert item.isSelected() == cursor["selected"] == (i == 0)
        assert cursor["line_ax2"].get_color() == cursor["line_ax3"].get_color() == cursor["color"]
    panel.position_spinbox.setValue(1.125)
    assert [c["y_position"] for c in canvas.cursor_manager.cursors] == [1.125, 1.5, 1.75]
    dialog.delete_cursor(0)
    assert canvas.cursor_manager.selected_cursor is None
    assert panel.selected_cursor_id is None and not panel.cursor_list.selectedItems()
    assert not panel.position_spinbox.isEnabled() and not panel.delete_selected_btn.isEnabled()


def test_cursor_batch_delete_uses_original_ids_and_keeps_custom_color(dialog):
    canvas = dialog.plot_canvas
    for i in range(5):
        canvas.add_cursor(i, "#123abc" if i == 2 else None)
    dialog.tab_widget.setCurrentIndex(1)
    dialog.delete_cursors([0, 1, 3])
    dialog.tab_widget.setCurrentIndex(0)
    canvas.add_cursor(5.)
    assert [c["y_position"] for c in canvas.cursor_manager.cursors] == [2., 4., 5.]
    assert [c["id"] for c in canvas.cursor_manager.cursors] == [0, 1, 2]
    assert [c["color"] for c in canvas.cursor_manager.cursors] == ["#123abc", "blue", "green"]
    assert canvas.cursor_manager.cursor_counter == 3
    dialog.delete_cursors([2, 0, 1])
    assert not canvas.cursor_manager.cursors
    assert canvas.add_cursor(1.) == 0


@pytest.mark.parametrize("readd", [False, True])
def test_cursor_delete_last_refreshes_without_another_action(dialog, readd):
    from PyQt6.QtTest import QTest

    canvas, panel = dialog.plot_canvas, dialog.cursor_info_panel
    canvas.add_cursor(1.)
    dialog.update_cursor_info_panel()
    if readd:
        panel.cursor_list.setCurrentRow(0)
    dialog.delete_cursor(0)
    assert canvas.get_cursor_info() == []
    if readd:
        assert canvas.add_cursor(2.) == 0
        dialog.update_cursor_info_panel()
    QTest.qWait(150)
    assert panel.cursor_list.count() == int(readd)
    assert panel.selected_cursor_id is None and not panel.cursor_list.selectedItems()
    assert not panel.delete_selected_btn.isEnabled() and not panel.position_spinbox.isEnabled()
    assert panel.stats_label.text() == f"Total Cursors: {int(readd)}  ·  Selected: 0"
    if readd:
        assert panel.cursor_list.item(0).text() == "Cursor 1: Y = 2.0000"


def test_cursor_artists_and_blit_on_both_axes(dialog, monkeypatch):
    canvas = dialog.plot_canvas
    manager = canvas.cursor_manager
    canvas.add_cursor(1., "#2277aa")
    axes = (canvas.ax2, canvas.ax3)

    def check(y, selected, visible=True):
        cursor, = manager.cursors
        assert cursor["y_position"] == y and cursor["selected"] is selected
        for axis, key in zip(axes, ("line_ax2", "line_ax3")):
            line = cursor[key]
            assert line.axes is axis
            assert [a for a in axis.lines if a.get_zorder() == 20 and a.get_linestyle() == "--"] == [line]
            assert line.get_color() == "#2277aa" and line.get_visible() == visible
            assert (line.get_linewidth(), line.get_alpha()) == ((1.5, .9) if selected else (.8, .6))
            np.testing.assert_array_equal(line.get_ydata(), [y, y])

    check(1., False)
    canvas.select_cursor(0)
    check(1., True)
    manager.set_cursors_visible(False)
    manager.update_cursor_position(0, 1.25)
    check(1.25, True, False)
    manager.set_cursors_visible(True)
    manager.refresh_cursors_after_plot_update()
    check(1.25, True)

    copied, restored, blitted = [], [], []
    copy = canvas.copy_from_bbox

    def record_copy(bbox):
        copied.append((bbox, [manager.selected_cursor[k].get_visible() for k in ("line_ax2", "line_ax3")]))
        return copy(bbox)

    monkeypatch.setattr(canvas, "copy_from_bbox", record_copy)
    manager._setup_blitting()
    assert manager._is_blitting and list(manager._drag_backgrounds) == ["ax2", "ax3"]
    assert copied[-2:] == [(axis.bbox, [False, False]) for axis in axes]
    check(1.25, True)
    monkeypatch.setattr(canvas, "restore_region", restored.append)
    monkeypatch.setattr(canvas, "blit", blitted.append)
    manager._update_cursor_with_blitting(1.5)
    assert restored == list(manager._drag_backgrounds.values())
    assert blitted == [axis.bbox for axis in axes]
    check(1.5, True)
    manager._cleanup_blitting()
    assert not manager._drag_backgrounds and not manager._is_blitting
    manager._update_cursor_with_blitting(1.75)
    check(1.75, True)
    manager.update_cursor_position(0, 2., fast_update=True)
    canvas.select_cursor(None)
    check(2., False)
    canvas.clear_all_cursors()
    assert all(not any(a.get_zorder() == 20 for a in axis.lines) for axis in axes)


def test_cursor_failure_logs_code_location_without_private_values(dialog, monkeypatch, caplog, tmp_path):
    manager = dialog.plot_canvas.cursor_manager
    private_file = tmp_path / "measurement.csv"

    def fail_draw():
        try:
            private_file.read_bytes()
        except FileNotFoundError as exc:
            raise ValueError(str(private_file)) from exc

    monkeypatch.setattr(dialog.plot_canvas, "draw", fail_draw)
    assert manager.add_cursor(1.) is None
    assert not manager.guard.is_updating("add_cursor")
    record = next(r for r in caplog.records if r.name.endswith(".cursor_manager") and r.exc_info)
    assert record.getMessage() == "Could not add a cursor"
    assert "ValueError" in caplog.text and "in fail_draw" in caplog.text
    assert str(private_file) not in caplog.text


def test_plot_reconnect_preserves_listeners_and_separates_fit_ranges(dialog):
    main, analysis = dialog.plot_canvas, dialog.subplot3_canvas
    selected, regions = [], []
    main.cursor_selected.connect(selected.append)
    analysis.cursor_selected.connect(selected.append)
    main.region_selected.connect(lambda lo, hi: regions.append((lo, hi)))

    dialog._connect_plot_signals()
    dialog._connect_plot_signals()
    for canvas in (main, analysis):
        assert canvas.receivers(canvas.cursor_selected) == 2
        canvas.cursor_selected.emit(-1)
    assert selected == [-1, -1]
    assert main.receivers(main.region_selected) == 2
    main.region_selected.emit(.25, 1.75)
    assert regions == [(.25, 1.75)]

    fit_both(dialog)
    analysis.fitting_manager.region_selected.emit(.8, 1.2)
    assert len(dialog.shared_fit_data.get_fits()[0]) == 2
    assert regions == [(.25, 1.75)]
