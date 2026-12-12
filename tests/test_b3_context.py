"""B3 integration tests for analysis snapshots."""
from unittest.mock import Mock

import numpy as np
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox

from core.data_context import DataContext
from core.processing_ops import ProcessingOp
from tests.test_b4_navigation import window, load, open_tool


def test_context_metadata_and_adapter(window):
    values = {"Current (nA)": np.arange(128.)}
    window._apply_timeseries("/tmp/test.csv", values, {}, False)
    derived = "Conductance (nS)"
    window._apply_processed_result([{"operation": ProcessingOp.CONDUCTANCE, "params": {}}], {**values, derived: np.ones(128)}, "ok")
    context = window.analysis_context()
    assert context.source_path == "/tmp/test.csv"
    assert context.channels[derived].derived
    assert context.channels[derived].unit == "nS"
    assert not context.channels["Current (nA)"].derived
    legacy = window.spikes_detector_dialog = Mock()
    window._open_classic_spikes_detector()
    args, kwargs = legacy.set_data.call_args
    assert set(args[0]) == set(context.data)
    assert args[1] == context.sampling_rate
    assert kwargs["source_file_path"] == context.source_path


@pytest.mark.parametrize("kind", ["psd", "curve_fit", "histogram"])
def test_context_snapshot(window, monkeypatch, kind):
    load(window)
    window.viz_controls_tab.sampling_rate_input.setValue(12456)
    dialog = open_tool(window, monkeypatch, kind)
    context = dialog.context
    assert context.source_name == "first.csv"
    assert context.sampling_rate == 12456
    if kind != "curve_fit":
        assert isinstance(dialog.rate_label, QLabel)
        assert "12456 Hz" in dialog.rate_label.text()
    if kind == "histogram":
        dialog.open_state_label_dialog()
        state = dialog.state_label_dialog
        assert state.context is context
        assert isinstance(state.rate_label, QLabel)
        assert "12456 Hz" in state.rate_label.text()
    load(window, "/tmp/new.csv", offset=20)
    assert dialog.context is context
    assert context.data["Current"][0] == -2


@pytest.mark.parametrize("kind", ["psd", "curve_fit", "histogram"])
def test_banner_dismiss_and_refresh(window, monkeypatch, kind):
    load(window)
    dialog = open_tool(window, monkeypatch, kind)
    old = dialog.context
    if kind == "histogram":
        control = dialog.histogram_control.bins_spin
        dialog.open_state_label_dialog()
        child = dialog.state_label_dialog
        child.expected_dwell_spin.setValue(3)
        child.plot_canvas.hmm_result = {"obsolete": True}
    elif kind == "psd":
        control = dialog._window_combo
        dialog._result = {"obsolete": True}
    else:
        control = dialog._kappa
        dialog._pin_iv_curve()
    if kind == "psd":
        control.setCurrentIndex(1)
        setting = control.currentText()
    else:
        control.stepUp()
        setting = control.value()
    geometry = dialog.geometry()
    window.viz_controls_tab.sampling_rate_input.setValue(23578)
    assert dialog.change_banner.isVisible() and dialog.context is old
    dialog.dismiss_button.click()
    assert not dialog.change_banner.isVisible()
    assert "Data changed" in dialog.windowTitle()
    load(window, "/tmp/next.csv", offset=5)
    assert dialog.change_banner.isVisible() and dialog.context is old
    if kind == "histogram":
        assert child.change_banner.isVisible()
        child.refresh_button.click()
        assert child.context is dialog.context
        assert child.plot_canvas.hmm_result is None
        assert child.expected_dwell_spin.value() == 3
        assert not child.change_banner.isVisible()
    else:
        dialog.refresh_button.click()
    assert dialog.context is not old
    assert dialog.context.sampling_rate == 23578
    assert dialog.context.data["Current"][0] == 3
    assert "next.csv" in dialog.windowTitle() and "Data changed" not in dialog.windowTitle()
    assert not dialog.change_banner.isVisible()
    assert dialog.geometry() == geometry
    assert (control.currentText() if kind == "psd" else control.value()) == setting
    if kind == "curve_fit":
        assert [c["name"] for c in dialog._pinned_curves] == ["first_1"]
        assert dialog._list.item(0).isSelected()
        assert dialog._last_fit_data["popt"][1] == pytest.approx(5)
    if kind == "psd":
        assert dialog._result is None


def test_replay_and_undo_notify(window, monkeypatch):
    values = load(window)
    dialog = open_tool(window, monkeypatch, "histogram")
    window._apply_processed_result([dict(operation=ProcessingOp.LOW_PASS, params={})], values, "")
    assert dialog.change_banner.isVisible()
    dialog.refresh_button.click()
    window._apply_processed_result([], values, "")
    assert dialog.change_banner.isVisible()


def test_queued_psd_completion_cannot_replace_new_snapshot(window, monkeypatch):
    from gui.components.psd_analyzer.psd_worker import PSDWorker

    def run(worker):
        worker.finished_ok.emit((np.arange(4.), np.ones(4), 3, worker.job))

    monkeypatch.setattr(PSDWorker, "run", run)
    window._apply_timeseries("/tmp/source.csv", {"Current": np.arange(4096.)}, {}, False)
    dialog = open_tool(window, monkeypatch, "psd")
    dialog._compute_timer.stop()
    dialog._start_compute()
    assert dialog._worker.wait(2000)
    window._apply_timeseries("/tmp/replacement.csv", {"Current": np.arange(4096.)}, {}, False)
    dialog.refresh_button.click()
    dialog._compute_timer.stop()
    QApplication.processEvents()
    assert dialog._result is None
    dialog._start_compute()
    assert dialog._worker.wait(2000)
    QApplication.processEvents()
    assert dialog._result["source"] == "replacement.csv"


def test_single_current_data_owner(window, tmp_path):
    from core.figure_exporter import extract_visible_slices
    from core.image_loader import load_image
    from PyQt6.QtGui import QImage

    values = {"A": np.arange(128.), "B": np.arange(128.) + 2}
    window._apply_timeseries("/tmp/loaded.csv", values, {}, False)
    model = window.data_processor
    viz = window.visualizer
    assert model.current_data is viz.data is viz.original_data is values
    assert window.processed_data is None
    window.apply_channel_selection(["B"])
    assert viz.data is values
    assert [s.raw_name for s in extract_visible_slices(viz)] == ["B"]
    replay = {k: v + 3 for k, v in values.items()}
    window._apply_processed_result([dict(operation=ProcessingOp.LOW_PASS, params={})], replay, "")
    assert window.processed_data is model.current_data is viz.data is replay
    model.replace_data(values)
    assert window.processed_data is viz.data is values
    window._apply_processed_result([], values, "")
    assert window.processed_data is None and viz.data is values
    window._apply_timeseries("/tmp/processed.h5", replay, {}, True)
    assert window.processed_data is viz.data is model.current_data is replay
    path = str(tmp_path / "source.png")
    assert QImage(20, 20, QImage.Format.Format_RGB32).save(path)
    ok, image, info = load_image(path)
    assert ok
    window._apply_image(path, image, info)
    assert window.processed_data is model.current_data is viz.data is viz.original_data is None
    window._apply_timeseries("/tmp/again.csv", values, {}, False)
    window.close()
    assert window.processed_data is model.current_data is viz.data is None


def test_current_data_accessors_are_read_only(window):
    with pytest.raises(AttributeError):
        window.processed_data = {}
    with pytest.raises(AttributeError):
        window.visualizer.data = {}


@pytest.mark.parametrize("kind", ["psd", "histogram", "curve_fit"])
def test_all_channels_with_view_defaults(window, monkeypatch, kind):
    load(window)
    window.apply_channel_selection(["Voltage"])
    dialog = open_tool(window, monkeypatch, kind)
    assert set(dialog.context.data) == {"Voltage", "Current"}
    assert dialog.context.channels["Voltage"].visible
    assert not dialog.context.channels["Current"].visible
    if kind == "curve_fit":
        combos = [dialog._v_combo, dialog._i_combo]
    elif kind == "histogram":
        combos = [dialog.file_channel_control.channel_combo]
    else:
        combos = [dialog._channel_combo]
    for combo in combos:
        assert [combo.itemText(i) for i in range(combo.count())] == ["Voltage", "Current"]
        assert combo.currentText() == "Voltage"
        combo.setCurrentText("Current")
        assert combo.currentText() == "Current"
    if kind == "histogram":
        dialog.open_state_label_dialog()
        state = dialog.state_label_dialog
        assert "Current" in state.info_label.text() and "Histogram" in state.info_label.text()
        combos[0].setCurrentText("Voltage")
        assert "Voltage" in state.info_label.text()
    assert window.visualizer.visible_channels == ["Voltage"]
    legacy = window.spikes_detector_dialog = Mock()
    window._open_classic_spikes_detector()
    assert set(legacy.set_data.call_args.args[0]) == {"Voltage"}


def test_refresh_reselects_from_view(window, monkeypatch):
    load(window)
    dialog = open_tool(window, monkeypatch, "histogram")
    window.apply_channel_selection(["Current"])
    window.viz_controls_tab.sampling_rate_input.setValue(11000)
    dialog.refresh_button.click()
    assert dialog.file_channel_control.channel_combo.currentText() == "Current"
    assert dialog.data_manager.selected_channel == "Current"
    np.testing.assert_array_equal(dialog.plot_canvas.data, dialog.context.data["Current"])


@pytest.mark.parametrize("shape", [(128,), (128, 3)])
def test_array_snapshot_preserves_legacy_shape_and_view(window, shape):
    values = np.arange(np.prod(shape), dtype=float).reshape(shape)
    window._apply_timeseries("/tmp/array.csv", values, {}, False)
    if values.ndim == 2:
        window.apply_channel_selection(["Channel 3", "Channel 1"])
    context = window.analysis_context()
    assert context.defaults(context.data) == (["Channel 1", "Channel 3"] if values.ndim == 2 else ["Channel 1"])
    legacy = window.spikes_detector_dialog = Mock()
    window._open_classic_spikes_detector()
    np.testing.assert_array_equal(legacy.set_data.call_args.args[0], window.visualizer.visible_data)


def _visible_lines(ax):
    # Navigation adds an initially hidden crosshair to each plot.
    return [line for line in ax.lines if line.get_visible()]


def _spectrum_context(name, frequency):
    fs = 8192
    signal = np.sin(2 * np.pi * frequency * np.arange(fs) / fs)
    return DataContext({"Current (nA)": signal}, fs, f"/tmp/{name}.csv")


def _compute_spectrum(dialog):
    dialog._compute_timer.stop()
    dialog._start_compute()
    assert dialog._worker.wait(3000)
    QApplication.processEvents()
    assert dialog._result is not None


def test_psd_refresh_preserves_comparisons_and_replaces_result(window, monkeypatch):
    first = _spectrum_context("first", 64)
    window._apply_timeseries(first.source_path, first.data, {}, False)
    dialog = open_tool(window, monkeypatch, "psd")
    dialog.set_data(first)
    dialog._on_time_span(0, .5)
    _compute_spectrum(dialog)
    dialog._on_band_selected(60, 70)
    dialog._keep_btn.click()
    dialog._keep_btn.click()
    items = dialog._kept_list
    items.item(1).setCheckState(Qt.CheckState.Unchecked)
    kept = dialog._kept.copy()
    name = kept[0]["name"]
    assert name.startswith("first.csv · Current (nA)")
    assert kept[1]["name"] == name + " (2)"
    saved_y = _visible_lines(dialog._psd_ax)[0].get_ydata().copy()

    assert dialog.set_data(_spectrum_context("next", 256))
    assert items.count() == len(dialog._kept) == 2
    assert [items.item(i).text() for i in range(2)] == [c["name"] for c in kept]
    assert items.item(0).checkState() == Qt.CheckState.Checked
    assert items.item(1).checkState() == Qt.CheckState.Unchecked
    assert dialog._result is dialog._time_range is dialog._band is None
    assert dialog._info_lbl.text() == "—" and "RMS" not in dialog._band_lbl.text()
    assert dialog._remove_btn.isEnabled()
    assert not dialog._keep_btn.isEnabled() and not dialog._export_btn.isEnabled()
    assert [line.get_label() for line in _visible_lines(dialog._psd_ax)] == [name]
    _compute_spectrum(dialog)
    result = dialog._result
    assert result["source"] == "next.csv" and result["whole"]
    assert result["f"][np.argmax(result["psd"])] == pytest.approx(256)
    assert dialog._keep_btn.isEnabled() and dialog._export_btn.isEnabled()
    assert [line.get_label() for line in _visible_lines(dialog._psd_ax)] == [name, "Current"]
    assert _visible_lines(dialog._psd_ax)[0].get_color() == kept[0]["color"]
    np.testing.assert_array_equal(_visible_lines(dialog._psd_ax)[0].get_ydata(), saved_y)
    items.item(1).setCheckState(Qt.CheckState.Checked)
    assert _visible_lines(dialog._psd_ax)[1].get_color() == kept[1]["color"]
    dialog._remove_btn.click()
    dialog._remove_btn.click()
    assert not dialog._remove_btn.isEnabled() and not dialog._kept
    dialog._keep_btn.click()
    assert dialog._kept[0]["name"].startswith("next.csv")
    dialog.close()
    assert not open_tool(window, monkeypatch, "psd")._kept


def _fit_context(name, slope):
    voltage = np.linspace(-1, 1, 128)
    return DataContext({"Voltage": voltage, "Current": slope * voltage + .2},
                       1000, f"/tmp/{name}")


def test_curve_refresh_preserves_selected_fits_and_sources(window, monkeypatch, tmp_path):
    from gui.components.fitter_dialog import simple_fitter

    first = _fit_context("first.csv", 2)
    window._apply_timeseries(first.source_path, first.data, {}, False)
    dialog = open_tool(window, monkeypatch, "curve_fit")
    dialog._on_span(5, 40)
    dialog._pin_btn.click()
    dialog._pin_btn.click()
    dialog._list.item(1).setSelected(False)
    dialog.set_data(_fit_context("next.h5", 4))
    assert dialog._list.count() == len(dialog._pinned_curves) == 2
    assert [c["name"] for c in dialog._pinned_curves] == ["first_1", "first_2"]
    assert [item.text().split()[0] for item in dialog._list.selectedItems()] == ["first_1"]
    assert dialog._list.item(0).toolTip().startswith(first.source_path)
    assert dialog._selected_imin is dialog._selected_imax is None
    assert dialog._last_fit_data["popt"][0] == pytest.approx(4)
    assert dialog._pin_btn.isEnabled() and dialog._copy_btn.isEnabled()
    lines = _visible_lines(dialog._iv_canvas.ax)
    assert [line.get_label() for line in lines] == ["Data", "Fit", "first_1"]
    assert lines[2].get_linestyle() == "--"
    np.testing.assert_allclose(lines[2].get_ydata(), 2 * lines[2].get_xdata() + .2)
    assert dialog._remove_btn.isEnabled() and dialog._export_btn.isEnabled()
    monkeypatch.setattr(simple_fitter, "choose_export_directory", lambda *a: str(tmp_path))
    monkeypatch.setattr(QMessageBox, "information", Mock())
    dialog._export_btn.click()
    assert [p.name for p in tmp_path.glob("*.csv")] == ["first_1.csv"]
    exported = np.loadtxt(tmp_path / "first_1.csv", skiprows=1, delimiter=",")
    assert exported.shape == (36, 2)
    np.testing.assert_allclose(exported[:, 1], 2 * exported[:, 0] + .2)
    dialog._pin_btn.click()
    dialog.set_data(_fit_context("first.h5", 6))
    dialog._pin_btn.click()
    assert [c["name"] for c in dialog._pinned_curves] == [
        "first_1", "first_2", "next_1", "first_3"]
    dialog.close()
    assert not open_tool(window, monkeypatch, "curve_fit")._pinned_curves


def test_curve_comparison_controls_follow_selection_even_when_fit_fails(window, monkeypatch):
    load(window)
    dialog = open_tool(window, monkeypatch, "curve_fit")
    assert not dialog._remove_btn.isEnabled() and not dialog._export_btn.isEnabled()
    dialog._pin_btn.click()
    dialog._list.item(0).setSelected(False)
    assert not dialog._remove_btn.isEnabled() and not dialog._export_btn.isEnabled()
    dialog._list.item(0).setSelected(True)
    dialog.set_data(DataContext({"Voltage": np.ones(20), "Current": np.arange(20.)},
                                1000, "/tmp/constant.csv"))
    assert dialog._last_fit_data is None
    assert not dialog._pin_btn.isEnabled() and not dialog._copy_btn.isEnabled()
    assert dialog._remove_btn.isEnabled() and dialog._export_btn.isEnabled()
    assert [line.get_label() for line in _visible_lines(dialog._iv_canvas.ax)] == ["first_1"]
    dialog._remove_btn.click()
    assert not dialog._list.count() and not dialog._pinned_curves
    assert not dialog._remove_btn.isEnabled() and not dialog._export_btn.isEnabled()
