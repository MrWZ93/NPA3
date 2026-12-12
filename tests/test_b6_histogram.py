"""Characterize the B3 histogram pipeline with two reproducible current levels."""
import numpy as np
import pytest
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
        for cursor in canvas.cursors:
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
