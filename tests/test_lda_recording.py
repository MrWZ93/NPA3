"""Regression tests for LDA electrical calibration and the independent XE clock."""
import json
import os

import numpy as np
from core.data_context import DataContext
import pytest
from nptdms import ChannelObject, RootObject, TdmsWriter

from core.data_processor import FileDataProcessor
from core.lda_recording import LdaRecording, SCHEMA

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
V, I = "Membrane Voltage (mV)", "Membrane Current (pA)"
MOTOR, PIEZO = "Motor Z (µm)", "Piezo Z (µm)"


def write_recording(path, *, calibrated=False, gaps=(), axes=("Z", "Piezo Z")):
    def wave(group, name, values, cid, role, unit, scale, offset=0):
        return ChannelObject(group, name, values, properties={
            "channel_id": cid, "role": role, "physical_unit": unit, "scale": scale,
            "offset": offset, "wf_increment": 0.01,
        })
    samples = np.arange(10, dtype=float)
    history = [[None, {"v": [100, 1], "i": [1000, -3]}], [105, {"i": [2000, -1]}]]
    objects = [
        RootObject({"schema": SCHEMA, "sample_rate": 100.0, "start_sample": 100,
                    "calibration_json": json.dumps(history), "gaps_json": json.dumps(gaps)}),
        wave("Command", "Voltage Command", samples, "ao", "Command", "mV", 50),
        wave("Raw", "Aux", samples, "x", "Auxiliary", "V", 1),
        wave("Raw", "Membrane Current", samples, "i", "Current", "pA", 1000, -3),
        wave("Raw", "Membrane Voltage", samples, "v", "Voltage", "mV", 100, 1),
    ]
    if calibrated:
        objects.append(wave("Calibrated", "Membrane Current", samples * 37,
                            "i", "Current", "pA", 1000))
    if axes:
        objects.append(ChannelObject("XE Stage", "Elapsed", [0.007, 0.036, 0.074]))
        objects.append(ChannelObject("XE Stage", "Status", ["decoded"] * 3))
        for name in axes:
            objects.append(ChannelObject("XE Stage", name, [5.0, np.nan, 5.5]))
    with TdmsWriter(path) as writer:
        writer.write_segment(objects)
    return str(path)


def load(processor, path, **kwargs):
    ok, data, info = processor.load_file(str(path), **kwargs)
    assert ok, info
    return data


def test_piecewise_calibration_after_gap_and_optional_stage(tmp_path):
    path = write_recording(tmp_path / "gap.tdms", gaps=[[102, 2]], axes=("Z",))
    proc = FileDataProcessor()
    data = load(proc, path)
    assert proc.sampling_rate == 100
    assert list(data) == [V, I, "Time"]
    assert list(data.positions) == [MOTOR]
    np.testing.assert_allclose(data["Time"][:4], [0, .01, .04, .05])
    np.testing.assert_allclose(data[I][:4], [-3, 997, 1997, 5999])
    np.testing.assert_allclose(data[V], np.arange(10) * 100 + 1)
    np.testing.assert_allclose(data.currents_in_na()["Membrane Current (nA)"], data[I] / 1000)
    all_data = load(proc, path, max_data_channels=None)
    np.testing.assert_equal(all_data["Voltage Command (mV)"], np.arange(10) * 50)
    assert set(all_data.positions) == {MOTOR}
    other = load(proc, write_recording(tmp_path / "stored.tdms", calibrated=True, axes=()))
    np.testing.assert_equal(other[I], np.arange(10) * 37)
    assert not other.positions


def test_hidden_stage_survives_processing_and_h5(tmp_path):
    proc = FileDataProcessor()
    data = load(proc, write_recording(tmp_path / "input.tdms"))
    ok, crop, msg = proc.process_data("裁切", {"start_time": .02, "end_time": .08})
    assert ok, msg
    np.testing.assert_equal(crop["Time"], data["Time"][2:9])
    np.testing.assert_equal(crop.elapsed, [.036, .074])
    np.testing.assert_equal(crop.positions[PIEZO], [np.nan, 5.5])
    dst = tmp_path / "crop.h5"
    assert proc.save_processed_data(crop, str(dst))[0]
    reader = FileDataProcessor()
    recovered = load(reader, dst)
    assert reader.sampling_rate == 100
    assert list(recovered) == list(crop)
    for name in recovered:
        np.testing.assert_equal(recovered[name], crop[name])
    np.testing.assert_equal(recovered.elapsed, crop.elapsed)
    np.testing.assert_equal(recovered.positions[MOTOR], crop.positions[MOTOR])
    ok, empty_stage, msg = reader.process_data("裁切", {"start_time": .04, "end_time": .05})
    assert ok, msg
    np.testing.assert_equal(empty_stage["Time"], [.04, .05])
    assert len(empty_stage.elapsed) == len(empty_stage.positions[PIEZO]) == 0

    ok, shifted, msg = proc.process_data("裁切", {
        "start_time": .02, "end_time": .04, "trim_mode": "negative",
        "negative_strategy": "delete_shift"})
    assert ok, msg
    np.testing.assert_allclose(shifted["Time"], np.arange(7) / 100)
    np.testing.assert_equal(shifted[I], np.r_[data[I][:2], data[I][5:]])
    np.testing.assert_allclose(shifted.elapsed, [.007, .044])


def test_stage_selection_export_and_legacy_switch(tmp_path, monkeypatch, isolated_user_data, wait_for_background):
    from matplotlib import pyplot as plt
    from PyQt6.QtWidgets import QApplication
    from core.figure_exporter import extract_visible_slices, render_publication_figure, FigureExportConfig
    from gui.main_window import FileExplorerApp
    from gui.components.fitter_dialog.simple_fitter import SimpleFitterDialog
    from utils.config_manager import ConfigManager

    app = QApplication.instance() or QApplication([])
    # Configuration and notes use the shared isolated_user_data fixture.

    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: QMessageBox.StandardButton.Ok)
    ConfigManager().update_config("voltage_gain", 10)
    path = write_recording(tmp_path / "new.tdms")
    window = FileExplorerApp()
    tab, viz = window.viz_controls_tab, window.visualizer
    assert window._load_timeseries_file(path)
    wait_for_background(window)
    assert tab.available_channels == [V, I, MOTOR, PIEZO]
    assert viz.visible_channels == [V, I]
    assert len(viz.axes) == 2
    viz.axes[0].set_xlim(.02, .08)
    for j in range(tab.channel_list.count()):
        item = tab.channel_list.item(j)
        item.setSelected(item.text() in (I, PIEZO))
    tab.apply_channel_button.click()
    assert viz.visible_channels == [I, PIEZO]
    np.testing.assert_allclose(viz.axes[1].get_xlim(), [.02, .08])
    slices = extract_visible_slices(viz)
    assert [s.raw_name for s in slices] == [I, PIEZO]
    np.testing.assert_equal(slices[1].x, [.036, .074])
    fig = render_publication_figure(slices, FigureExportConfig(time_unit="s", zero_time=False))
    assert fig.axes[1].lines[0].get_marker() == "."
    np.testing.assert_equal(fig.axes[1].lines[0].get_xdata(), [.036, .074])
    plt.close(fig)
    context = window.analysis_context()
    assert set(context.visible_data) == {I}
    assert set(context.data) == {V, I}

    fitter = SimpleFitterDialog(initial_folder=str(tmp_path))
    fitter.set_data(DataContext(viz.original_data, viz.sampling_rate))
    assert (fitter._v_unit.currentText(), fitter._i_unit.currentText()) == ("mV", "pA")
    assert fitter._voltage_data[0] == pytest.approx(.001)
    assert fitter._current_data[0] == pytest.approx(-.003)
    pt = window.processing_tab
    pt.operation_buttons["Conductance"].click()
    widgets = pt.param_widgets
    widgets["voltage_source"].setCurrentIndex(widgets["voltage_source"].findData("channel"))
    params = pt.get_parameters()
    assert (params["current_scale"], params["voltage_scale"]) == (1e-12, 1e-3)

    legacy = tmp_path / "legacy.tdms"
    with TdmsWriter(legacy) as writer:
        writer.write_segment([ChannelObject("Untitled", name, np.arange(10.0),
                                            properties={"wf_increment": .001})
                              for name in ("Voltage", "Current")])
    assert window._load_timeseries_file(str(legacy))
    wait_for_background(window)
    assert viz.visible_channels == ["Untitled/Voltage", "Untitled/Current"]
    assert not isinstance(viz.original_data, LdaRecording)
    fitter.set_data(DataContext(viz.original_data, viz.sampling_rate))
    assert not hasattr(fitter, "_v_gain")
    assert "voltage_gain" not in pt.param_widgets
    no_xe = write_recording(tmp_path / "without_stage.tdms", axes=())
    assert window._load_timeseries_file(no_xe)
    wait_for_background(window)
    assert viz.visible_channels == tab.selected_channels == [I]
    next_path = write_recording(tmp_path / "next.tdms")
    assert window._load_timeseries_file(next_path)
    wait_for_background(window)
    assert viz.visible_channels == tab.selected_channels == [I, PIEZO]

    # Remember the applied selection across files.
    for j in range(tab.channel_list.count()):
        item = tab.channel_list.item(j)
        item.setSelected(item.text() in (V, I, MOTOR))
    tab.apply_channel_button.click()
    assert window._load_timeseries_file(no_xe)
    wait_for_background(window)
    assert tab.selected_channels == [V, I]
    assert window._load_timeseries_file(path)
    wait_for_background(window)
    assert viz.visible_channels == tab.selected_channels == [V, I, MOTOR]
    output = str(tmp_path / "processed.h5")
    assert window.data_processor.save_processed_data(viz.original_data, output)[0]
    assert window._load_timeseries_file(output, is_processed=True)
    wait_for_background(window)
    assert viz.visible_channels == tab.selected_channels == [V, I, MOTOR]
    tab.limit_channels_check.setChecked(False)
    wait_for_background(window)
    assert viz.visible_channels == tab.selected_channels == [V, I, MOTOR]
    assert window._load_timeseries_file(no_xe)
    wait_for_background(window)
    fitter.close()
    window.close()
    restored = FileExplorerApp()
    assert restored._load_timeseries_file(path)
    wait_for_background(restored)
    assert restored.visualizer.visible_channels == [V, I, MOTOR]
    tab = restored.viz_controls_tab
    for j in range(tab.channel_list.count()):
        item = tab.channel_list.item(j)
        item.setSelected(item.text() == MOTOR)
    tab.apply_channel_button.click()
    assert restored._load_timeseries_file(no_xe)
    wait_for_background(restored)
    assert restored.visualizer.visible_channels == [V, I]
    assert restored._load_timeseries_file(path)
    wait_for_background(restored)
    assert restored.visualizer.visible_channels == tab.selected_channels == [MOTOR]
    restored.close()
    app.processEvents()
