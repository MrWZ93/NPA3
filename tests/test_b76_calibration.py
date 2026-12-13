"""Synthetic acquisition volts, physical snapshots and generation-local recipes."""
import csv
import json

import h5py
import numpy as np
import pytest
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from core.figure_exporter import extract_visible_slices
from core.processing_chain import replay_saved_h5, run_chain
from core.processing_ops import ProcessingOp
from core.provenance import read_provenance
from gui.channel_units import ChannelUnitsDialog
from tests.test_b3_context import _compute_spectrum, _visible_lines
from tests.test_b4_navigation import window, open_tool
from tests.test_b73_units import load


def current(gain):
    return {"Current": {"gain": gain, "unit": "nA"}}


def test_consumers(window, monkeypatch, tmp_path):
    v = np.linspace(-1., 1., 101)
    window._apply_timeseries("trace.csv", {"Voltage (V)": v, "Current": v * .2}, {}, False)
    window.set_channel_calibration({**current(10), "Voltage (V)": dict(gain=.1, unit="V")})
    assert window.visualizer.data["Current"][-1] == 2
    assert "× 10 nA/V" in window.details_tab.info_label.toPlainText()
    np.testing.assert_allclose(extract_visible_slices(window.visualizer)[1].y, 2*v)
    hist = open_tool(window, monkeypatch, "histogram")
    assert hist.data_manager.data["Current"][-1] == 2
    hist.plot_canvas.highlight_min, hist.plot_canvas.highlight_max = 0, len(v)
    path = tmp_path / "samples.csv"
    assert hist.integrated_exporter._export_raw_data(str(path))
    with path.open() as f:
        rows = list(csv.DictReader(line for line in f if not line.startswith("#")))
    assert float(rows[-1]["channel_Current"]) == 2
    fit = open_tool(window, monkeypatch, "curve_fit")
    assert not hasattr(fit, "_v_gain")
    assert fit._last_fit_data["popt"][0] == pytest.approx(20)


def test_psd_recalibration(window, monkeypatch, tmp_path):
    x = .2*np.sin(2*np.pi*64*np.arange(8192)/8192)
    load(window, tmp_path / "one.h5", {"Current": (x, "")})
    window.set_channel_calibration(current(1))
    d = open_tool(window, monkeypatch, "psd")
    d._normalize_check.setChecked(False)
    d._y_combo.setCurrentIndex(d._y_combo.findData("linear"))
    _compute_spectrum(d)
    d._keep_btn.click()
    load(window, tmp_path / "two.h5", {"Current": (x, "")})
    for gain, ratio in [(10, 100), (1, 1)]:
        window.set_channel_calibration(current(gain))
        d.refresh_button.click()
        _compute_spectrum(d)
        kept, live = _visible_lines(d._psd_ax)
        assert max(live.get_ydata()) / max(kept.get_ydata()) == pytest.approx(ratio)
        np.testing.assert_array_equal(window.visualizer.data["Current"], x*gain)


def test_editor_memory(window):
    window.config_manager.update_config("channel_units", {"Current": "pA"})
    data = dict.fromkeys(["Current", "Dev/ai0", "Vm (V)"], np.ones(64))
    window._apply_timeseries("one.tdms", data, {}, False)
    assert window.viz_controls_tab.calibration_button.text() == "Calibration…"
    assert window.units_action.text() == "Channel Calibration…"
    d = ChannelUnitsDialog(window.analysis_context().channels, window)
    assert d.gains["Current"].text() == "1"
    assert d.raw_units["Current"].text() == "V (assumed)"
    assert d.raw_units["Vm (V)"].text() == "V"
    d.gains["Vm (V)"].setText("0.1")
    d.gains["Current"].setText("10")
    d.choices["Current"].setCurrentText("nA")
    assert d.previews["Current"].text() == "1 V → 10 nA"
    d.gains["Dev/ai0"].setText("3")
    d.choices["Dev/ai0"].setCurrentText("mV")
    window.set_channel_calibration(d.calibrations())
    assert window.visualizer.data["Dev/ai0"][0] == 3
    window._apply_timeseries("two.tdms", data, {}, False)
    assert window.visualizer.data["Dev/ai0"][0] == 1
    assert window.visualizer.data["Vm (V)"][0] == .1
    assert window.visualizer.data["Current"][0] == 10


@pytest.mark.parametrize("gain,unit", [(0,"V"), (-1,"V"), (np.nan,"A"), (np.inf,"V"), (2,"bad")])
def test_invalid(window, gain, unit):
    window._apply_timeseries("x.csv", {"I": np.ones(64)}, {}, False)
    with pytest.raises(ValueError):
        window.set_channel_calibration({"I": dict(gain=gain, unit=unit)})
    assert window.visualizer.data["I"][0] == 1


def conductance(source, scale, gain):
    params = dict(current_channel="Current", voltage_source=source, voltage_channel="Voltage",
                  current_scale=1e-9, voltage_scale=scale, voltage_value=.1/scale, voltage_gain=gain)
    return [dict(operation="Conductance", params=params)]


@pytest.mark.parametrize("source,scale,gain", [
    ("constant", 1e-3, 10), ("channel", 1, 10), ("channel_mean", 1, 10),
    ("channel", 1e-3, 1), ("channel", 1e-6, 1)])
def test_presets(window, wait_for_background, source, scale, gain):
    data = {"Current": np.full(64, .2), "Voltage": np.full(64, .1/scale)}
    window._apply_timeseries("x.csv", data, {}, False)
    window.set_channel_calibration(current(10))
    window.config_manager.update_config("process_presets", {
        "old": dict(version=1, steps=conductance(source, scale, gain))})
    accepted = window.apply_processing_preset("old")
    if source != "constant" and gain != 1:
        assert not accepted and not window.processing_steps
        assert "This preset uses a legacy voltage gain" in QMessageBox.warning.call_args.args[-1]
        return
    assert accepted
    wait_for_background(window)
    QMessageBox.warning.assert_not_called()
    assert "voltage_gain" not in window.processing_steps[0]["params"]
    assert window.visualizer.data["Conductance (nS)"][0] == pytest.approx(20)
    window.set_channel_calibration(current(1))
    wait_for_background(window)
    assert window.visualizer.data["Conductance (nS)"][0] == pytest.approx(2)


def verified_load(window, path):
    ok, data, info = window.data_processor.load_file(str(path), max_data_channels=None, compute_fingerprint=True)
    assert ok, info
    window._apply_timeseries(str(path), data, info, False)
    return window.analysis_context()


def test_generations(window, tmp_path, monkeypatch, wait_for_background):
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    src = tmp_path / "input.h5"
    load(window, src, {"Current": (np.full(256, .2), ""), "Voltage": (np.ones(256), "V")}, npa=True)
    verified_load(window, src)
    assert "unit only, no gain recorded" in window.details_tab.info_label.toPlainText()
    window.set_channel_calibration(current(10))
    for i in range(2):
        assert window._replay([dict(operation=ProcessingOp.CONDUCTANCE, params=dict(
            current_channel="Current", voltage_source="constant", voltage_value=100))])
        wait_for_background(window)
        QMessageBox.warning.assert_not_called()
        window.processing_tab.filename_input.setText(f"result{i}")
        window.save_processed_data()
        dest = tmp_path / f"result{i}.h5"
        with h5py.File(dest) as h:
            assert h["Current"][0] == 2
            assert h["Current"].attrs["calibration_gain"] == 10
            assert h["Current"].attrs["raw_unit"] == "V"
            rec = read_provenance(h.attrs)["processing"]
            if i:
                assert not rec.get("calibration")
                rec = rec["parent"]["processing"]
            assert rec["calibration"]["Current"] == dict(gain=10, unit="nA", raw_unit="V")
            replay = replay_saved_h5(src, dest)
            for name, values in replay.items():
                assert values.tobytes() == h[name][:].tobytes()
        ctx = verified_load(window, dest)
        assert ctx.data["Current"][0] == 2
        assert "Current" not in ChannelUnitsDialog(ctx.channels, window).choices
        src = dest


def test_legacy_history(window, tmp_path):
    src, dest = tmp_path/"raw.h5", tmp_path/"legacy.h5"
    load(window, src, {"Current": (np.full(64, 2.), ""), "Voltage": (np.ones(64), "")})
    ctx = verified_load(window, src)
    steps = conductance("channel", 1, 10)
    data = run_chain(ctx.data, steps, 8192)[0]
    assert window.data_processor.save_processed_data(data, dest, steps=[])[0]
    with h5py.File(dest, "a") as h:
        rec = json.loads(h.attrs["processing_json"])
        rec["steps"] = steps
        h.attrs["processing_json"] = json.dumps(rec)
        assert read_provenance(h.attrs)["processing"]["steps"] == steps
    assert replay_saved_h5(src, dest)["Conductance (nS)"][0] == pytest.approx(20)
    load(window, dest)
    assert "voltage_gain" in window.details_tab.info_label.toPlainText()


def test_existing_conductance_tracks_unit_change(window, wait_for_background):
    data = {"Current": np.full(100, .2), "Voltage": np.full(100, 1.)}
    window._apply_timeseries("test.csv", data, {}, False)
    window.set_channel_calibration({**current(10), "Voltage": dict(gain=.1, unit="V")})
    tab = window.processing_tab
    tab.operation_buttons["Conductance"].click()
    source = tab.param_widgets["voltage_source"]
    source.setCurrentIndex(source.findData("channel"))
    assert window.process_data()
    wait_for_background(window)
    assert window.visualizer.data["Conductance (nS)"][0] == pytest.approx(20)
    window.set_channel_calibration({"Current": dict(gain=10000, unit="pA"),
                                    "Voltage": dict(gain=100, unit="mV")})
    wait_for_background(window)
    params = window.processing_steps[0]["params"]
    assert params["current_scale"] == 1e-12 and params["voltage_scale"] == 1e-3
    assert window.visualizer.data["Conductance (nS)"][0] == pytest.approx(20)


def test_tdms_acquisition_unit(window, tmp_path):
    from nptdms import ChannelObject, TdmsWriter

    path = tmp_path / "raw.tdms"
    with TdmsWriter(path) as writer:
        writer.write_segment([ChannelObject("Dev", "I", np.full(100, .2),
                                            properties={"unit_string": "V"})])
    ctx = verified_load(window, path)
    dialog = ChannelUnitsDialog(ctx.channels, window)
    assert dialog.raw_units["Dev/I"].text() == "V"
    assert not ctx.channels["Dev/I"].unit


def test_standalone_save_with_calibration(window, tmp_path, monkeypatch):
    path = tmp_path / "source.h5"
    name = "I (V)"
    load(window, path, {name: (np.full(100, .2), "")})
    verified_load(window, path)
    window.set_channel_calibration({name: dict(gain=10, unit="nA")})
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    window.processing_tab.filename_input.setText("calibrated")
    window.processing_tab.save_button.click()
    target = tmp_path / "calibrated.h5"
    assert replay_saved_h5(path, target)[name][0] == 2.
    ctx = verified_load(window, target)
    assert ctx.channels[name].unit == "nA" and ctx.data[name][0] == 2
    window.set_channel_calibration({name: dict(gain=2, unit="mA")})
    assert window.visualizer.data[name][0] == 2


@pytest.mark.parametrize("source,gain", [("constant", 10), ("channel", 1)])
def test_new_history_omits_unused_legacy_gain(window, tmp_path, source, gain):
    path = tmp_path / "before.h5"
    ctx = load(window, path, {"Current": (np.ones(64), ""), "Voltage": (np.ones(64), "")})
    steps = conductance(source, 1, gain)
    data = run_chain(ctx.data, steps, 8192)[0]
    target = tmp_path / "after.h5"
    assert window.data_processor.save_processed_data(data, target, steps=steps)[0]
    with h5py.File(target) as h:
        params = json.loads(h.attrs["processing_json"])["steps"][0]["params"]
        assert "voltage_gain" not in params
        assert params["voltage_scale"] == 1


@pytest.mark.parametrize("gain", [1, 10])
def test_limit_reload_preserves_calibration(window, tmp_path, wait_for_background, gain):
    path = tmp_path / "signals.h5"
    with h5py.File(path, "w") as h:
        for name in ("Current", "X", "ai0"):
            h[name] = np.full(32, .2)
    window.config_manager.update_config("channel_units", {"Current": "nA"})
    assert window._load_timeseries_file(str(path))
    wait_for_background(window)
    if gain != 1:
        window.set_channel_calibration(current(gain))
    assert window.processing_tab.save_button.isEnabled() == (gain != 1)
    assert window.save_processed_action.isEnabled() == (gain != 1)
    for turn, limit in enumerate((False, True, False)):
        window.viz_controls_tab.limit_channels_check.setChecked(limit)
        wait_for_background(window)
        data = window.visualizer.data
        assert len(data) == (2 if limit else 3)
        assert data["Current"][0] == .2 * gain
        if turn == 0:
            window.set_channel_calibration({"ai0": dict(gain=5, unit="nA")})
    assert window.visualizer.data["ai0"][0] == 1
    assert "ai0" not in window._user_units()


@pytest.mark.parametrize("unit", ["V", "mV", "nA"])
def test_external_h5_unit_is_editable(window, tmp_path, unit):
    ctx = load(window, tmp_path / "external.h5", {"Current": (np.full(32, .2), unit)})
    dialog = ChannelUnitsDialog(ctx.channels, window)
    assert dialog.raw_units["Current"].text() == unit
    window.set_channel_calibration(current(10))
    assert window.visualizer.data["Current"][0] == 2


def test_copy_figure_legacy_scale_ignored(window, caplog, monkeypatch):
    from core.figure_exporter import FigureExportConfig, render_publication_figure
    from gui.components.copy_figure_dialog import ChannelUnitEditor

    monkeypatch.setattr("core.figure_exporter._legacy_scale_warned", False)
    name = "private/subfolder/Current"
    window._apply_timeseries("trace.csv", {name: np.full(128, .2)}, {}, False)
    window.set_channel_calibration({name: dict(gain=10, unit="nA")})
    cfg = FigureExportConfig.from_dict({"channel_overrides": {name: {"scale_factor": .1}}})
    slices = extract_visible_slices(window.visualizer)
    ax = render_publication_figure(slices, cfg).axes[0]
    np.testing.assert_array_equal(ax.lines[0].get_ydata(), window.visualizer.data[name])
    FigureExportConfig.from_dict({"channel_overrides": {name: {"scale_factor": .1},
                                                        "Other": {"scale_factor": -1}}})
    assert caplog.text.count("scale_factor") == 1 and "private" not in caplog.text
    assert "scale_factor" not in cfg.channel_overrides[name].to_dict()
    assert not hasattr(ChannelUnitEditor(name, lambda: None, window), "gain_edit")


@pytest.mark.parametrize("gain", [None, 1, 10])
def test_legacy_gain_notice(monkeypatch, isolated_user_data, gain):
    from PyQt6.QtWidgets import QApplication
    from gui.main_window import FileExplorerApp
    from utils.config_manager import ConfigManager

    app = QApplication.instance() or QApplication([])
    if gain is not None:
        ConfigManager().update_config("voltage_gain", gain)
    notices = []

    def confirm(parent, title, message, *args):
        notices.append(message)
        assert "voltage_gain" in ConfigManager().config
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(QMessageBox, "warning", confirm)
    for _ in range(2):
        win = FileExplorerApp()
        win.close()
        app.processEvents()
        disk = json.loads((isolated_user_data.config_dir / "config.json").read_text())
        assert disk.get("voltage_gain") == gain
    assert len(notices) == (1 if gain == 10 else 0)
    if notices:
        assert all(s in notices[0] for s in ("Voltage gain = 10", "Conductance", "Curve Fit",
                                            "View → Channel Calibration…"))
        assert "0.1" in notices[0]
        ConfigManager().update_config("voltage_gain", 20)
        win = FileExplorerApp()
        win.close()
        assert len(notices) == 2 and "0.05" in notices[1]
        assert ConfigManager().config["voltage_gain"] == 20


@pytest.mark.parametrize("gain", [1e-13, 1e13, 1e308])
def test_gain_bounds(window, gain):
    window._apply_timeseries("trace.csv", {"Current": np.full(32, .2)}, {}, False)
    with pytest.raises(ValueError):
        window.set_channel_calibration(current(gain))
    assert not window._user_units()


def test_nonfinite_product_not_published(window, monkeypatch):
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication

    samples = np.full(32, 1e298)
    window._apply_timeseries("trace.csv", {"Current": samples}, {}, False)

    def change():
        dlg = QApplication.activeModalWidget()
        dlg.choices["Current"].setCurrentText("nA")
        dlg.gains["Current"].setText("1e12")
        dlg.accept()

    QTimer.singleShot(0, change)
    window.edit_channel_units()
    assert "finite" in QMessageBox.warning.call_args.args[-1]
    assert not window._user_units()
    np.testing.assert_array_equal(window.visualizer.data["Current"], samples)


def test_whole_preset_rejected(window):
    window._apply_timeseries("trace.csv", {"Current": np.ones(64), "Voltage": np.ones(64)}, {}, False)
    steps = conductance("constant", 1, 1) + conductance("channel_mean", 1, 10)
    window.config_manager.update_config("process_presets", {"mixed": dict(version=1, steps=steps)})
    assert window.apply_processing_preset("mixed") is False
    assert not window.processing_steps and window._job is None
    assert "Conductance (nS)" not in window.visualizer.data


@pytest.mark.parametrize("source,role", [("channel", "Voltage"), ("channel_mean", "Voltage"),
                                         ("constant", "Current"), ("channel", "Current")])
def test_cross_quantity_live_edit(window, wait_for_background, source, role):
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication

    window._apply_timeseries("trace.csv", {"Current": np.full(64, .2), "Voltage": np.ones(64)}, {}, False)
    window.set_channel_calibration({**current(10), "Voltage": dict(gain=.1, unit="V")})
    tab = window.processing_tab
    tab.operation_buttons["Conductance"].click()
    combo = tab.param_widgets["voltage_source"]
    combo.setCurrentIndex(combo.findData(source))
    assert window.process_data()
    wait_for_background(window)
    previous = window.visualizer.data
    assert previous["Conductance (nS)"][0] == pytest.approx(20)
    prefs = window._user_units().copy()

    def change():
        d = QApplication.activeModalWidget()
        d.choices[role].setCurrentText("pA" if role == "Voltage" else "V")
        d.gains[role].setText("100")
        d.accept()

    QTimer.singleShot(0, change)
    window.viz_controls_tab.calibration_button.click()
    wait_for_background(window)
    assert window.visualizer.data is previous and window._user_units() == prefs
    assert "select" in QMessageBox.warning.call_args.args[-1].lower()


@pytest.mark.parametrize("route", ["preset", "process"])
def test_cross_quantity_new_step(window, route, wait_for_background):
    window._apply_timeseries("trace.csv", {"Current": np.full(64, .2), "Voltage": np.ones(64)}, {}, False)
    window.set_channel_calibration({**current(10), "Voltage": dict(gain=100, unit="pA")})
    if route == "preset":
        window.config_manager.update_config("process_presets", {
            "same": dict(version=1, steps=conductance("channel", 1, 1))})
        accepted = window.apply_processing_preset("same")
    else:
        tab = window.processing_tab
        tab.operation_buttons["Conductance"].click()
        combo = tab.param_widgets["voltage_source"]
        combo.setCurrentIndex(combo.findData("channel"))
        accepted = window.process_data()
    wait_for_background(window)
    assert not accepted and not window.processing_steps
    assert "select" in QMessageBox.warning.call_args.args[-1].lower()


def test_unit_edit_reuses_scaled_source(window, monkeypatch, wait_for_background):
    window._apply_timeseries("trace.csv", {"Current": np.full(64, .2), "Voltage": np.ones(64)}, {}, False)
    window.set_channel_calibration({**current(10), "Voltage": dict(gain=100, unit="mV")})
    tab = window.processing_tab
    tab.operation_buttons["Conductance"].click()
    combo = tab.param_widgets["voltage_source"]
    combo.setCurrentIndex(combo.findData("channel"))
    assert window.process_data()
    wait_for_background(window)
    from gui import main_window
    from unittest.mock import Mock
    scaled = Mock(wraps=main_window.apply_calibration)
    monkeypatch.setattr(main_window, "apply_calibration", scaled)
    window.set_channel_calibration({"Voltage": dict(gain=100, unit="µV")})
    wait_for_background(window)
    assert window.visualizer.data["Conductance (nS)"][0] == pytest.approx(20000)
    scaled.assert_not_called()


def test_local_reload_round_trip(window, tmp_path, wait_for_background):
    names = ("A", "B", "I (nA)", "ai0")
    for file in ("first.h5", "second.h5"):
        with h5py.File(tmp_path / file, "w") as h:
            # Distinct acquisitions must differ in bytes, since copies share a record.
            h.attrs["acquisition"] = int(file == "second.h5")
            for name in names:
                h[name] = np.full(32, .2)
            h["I (nA)"].attrs["unit_string"] = "pA"
    window.on_limit_channels_toggled(False)
    assert window._load_timeseries_file(str(tmp_path / "first.h5"))
    wait_for_background(window)
    window.set_channel_calibration({k: dict(gain=10, unit="nA") for k in names[2:]})
    for limit in (True, False):
        window.on_limit_channels_toggled(limit)
        wait_for_background(window)
        assert len(window.visualizer.data) == (2 if limit else 4)
    assert all(window.visualizer.data[k][0] == 2 for k in names[2:])
    assert window._load_timeseries_file(str(tmp_path / "second.h5"))
    wait_for_background(window)
    assert all(window.visualizer.data[k][0] == .2 for k in names[2:])
    assert not window._local_units


def test_identity_saved_as_unit_only(window, tmp_path, monkeypatch, wait_for_background):
    path = tmp_path / "source.h5"
    load(window, path, {"Current": (np.full(100, 2.), "")})
    verified_load(window, path)
    window.set_channel_calibration(current(1))
    assert window._replay([dict(operation=ProcessingOp.CONDUCTANCE, params=dict(
        current_channel="Current", voltage_source="constant", voltage_value=100))])
    wait_for_background(window)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    window.processing_tab.filename_input.setText("identity")
    window.save_processed_data()
    result = tmp_path / "identity.h5"
    with h5py.File(result) as h:
        assert dict(h["Current"].attrs) == {"unit_string": "nA", "unit_source": "user"}
        assert not json.loads(h.attrs["processing_json"]).get("calibration")
        assert replay_saved_h5(path, result)["Current"].tobytes() == h["Current"][:].tobytes()
    ctx = verified_load(window, result)
    assert ctx.channels["Current"].gain is None
    assert "unit only, no gain recorded" in window.details_tab.info_label.toPlainText()


@pytest.mark.parametrize("gain", [1e-12, 1e12])
def test_gain_endpoints(window, gain):
    window._apply_timeseries("trace.csv", {"Current": np.ones(32)}, {}, False)
    window.set_channel_calibration(current(gain))
    assert window.visualizer.data["Current"][0] == gain


def test_unconfirmed_gain_prompt_reappears(monkeypatch):
    from PyQt6.QtWidgets import QApplication
    from gui.main_window import FileExplorerApp
    from utils.config_manager import ConfigManager
    from unittest.mock import Mock

    app = QApplication.instance() or QApplication([])
    ConfigManager().update_config("voltage_gain", 10)
    warning = Mock(side_effect=[QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Ok])
    monkeypatch.setattr(QMessageBox, "warning", warning)
    for _ in range(3):
        win = FileExplorerApp()
        win.close()
        app.processEvents()
    assert warning.call_count == 2
    assert ConfigManager().config["voltage_gain"] == 10


def test_external_h5_custom_raw_label(window, tmp_path):
    ctx = load(window, tmp_path / "counts.h5", {"Current": (np.full(32, 2.), "counts")})
    assert ChannelUnitsDialog(ctx.channels, window).raw_units["Current"].text() == "counts"
    window.set_channel_calibration(current(10))
    assert window.visualizer.data["Current"][0] == 20
    assert window._calibration["Current"]["raw_unit"] == "counts"


def test_copy_figure_keeps_shared_scales(window, isolated_user_data, monkeypatch):
    from gui.components.copy_figure_dialog import CopyFigureDialog

    path = isolated_user_data.config_dir / "config.json"
    window._apply_timeseries("trace.csv", {"Current": np.full(128, .2)}, {}, False)
    window.config_manager.update_config("figure_export", {"channel_overrides": {
        "Current": {"scale_factor": .1}, "Hidden": {"scale_factor": -1}}})

    def daily_scale(name):
        override = json.loads(path.read_text())["figure_export"]["channel_overrides"][name]
        return float(override.get("scale_factor", 1.0))

    def save(dialog):
        # Another window wrote a setting while this dialog was open.
        disk = json.loads(path.read_text())
        disk["figure_export"]["channel_overrides"]["Other"] = {"scale_factor": "0.25"}
        path.write_text(json.dumps(disk))
        dialog.time_symbol_edit.setText("elapsed")
        dialog.save_settings()

    assert daily_scale("Current") == .1
    monkeypatch.setattr(CopyFigureDialog, "exec", save)
    window.open_copy_figure_dialog()
    config = json.loads(path.read_text())["figure_export"]
    assert config["time_symbol"] == "elapsed"
    assert daily_scale("Current") == .1
    overrides = config["channel_overrides"]
    assert overrides["Current"]["scale_factor"] == .1
    assert overrides["Hidden"]["scale_factor"] == -1
    assert overrides["Other"]["scale_factor"] == "0.25"
    assert "scale_factor" not in window._get_figure_export_config().channel_overrides["Current"].to_dict()


def test_overflow_skips_only_failed_memory(window, tmp_path, monkeypatch):
    source = tmp_path / "raw.h5"
    a = np.full(128, 2.0 ** 990)  # Exact mean, but overflows float64 when scaled.
    b = np.full(128, .2)
    memory = {"A": dict(gain=1e12, unit="mV"), "B": dict(gain=10, unit="nA")}
    window.config_manager.update_config("channel_units", memory)
    with h5py.File(source, "w") as h:
        for name, samples in (("A", a), ("B", b)):
            h.create_dataset(name, data=samples).attrs["unit_string"] = "V"

    def check_view(ctx, reason):
        for name, expected, unit, gain in (("A", a, "V", None), ("B", b * 10, "nA", 10)):
            np.testing.assert_array_equal(window.visualizer.data[name], expected)
            assert (ctx.channels[name].unit, ctx.channels[name].gain) == (unit, gain)
            assert window.visualizer.channel_infos[name].unit == unit
        text = window.details_tab.info_label.toPlainText()
        assert reason in text and "× 10 nA/V" in text and "mV/V" not in text
        tab = window.processing_tab
        tab.operation_buttons["Conductance"].click()
        widgets = tab.param_widgets
        for key, choice in (("current_channel", "B"), ("voltage_channel", "A"),
                            ("voltage_source", "channel")):
            widgets[key].setCurrentIndex(widgets[key].findData(choice))
        assert widgets["voltage_scale"].currentData() == 1
        assert widgets["current_scale"].currentData() == 1e-9

    check_view(verified_load(window, source), "Not calibrated · V")
    QMessageBox.warning.assert_called_once()
    message = QMessageBox.warning.call_args.args[-1]
    assert "A" in message and "finite" in message
    # Editing B must neither retry A nor remove A's saved calibration.
    window.set_channel_calibration({"B": dict(gain=5, unit="nA")})
    assert window.visualizer.data["B"][0] == 1
    window.set_channel_calibration({"B": memory["B"]})
    assert window._user_units() == memory
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    window.processing_tab.filename_input.setText("partial")
    window.save_processed_data()
    result = tmp_path / "partial.h5"
    with h5py.File(result) as h:
        assert dict(h["A"].attrs) == {"unit_string": "V", "unit_source": "file"}
        assert dict(h["B"].attrs) == {"unit_string": "nA", "unit_source": "user",
                                       "calibration_gain": 10, "raw_unit": "V"}
        assert json.loads(h.attrs["processing_json"])["calibration"] == {
            "B": dict(gain=10, unit="nA", raw_unit="V")}
        replay = replay_saved_h5(source, result)
        for name, expected in (("A", a), ("B", b * 10)):
            assert replay[name].dtype == h[name].dtype == expected.dtype
            assert replay[name].tobytes() == h[name][:].tobytes() == expected.tobytes()
    check_view(verified_load(window, result), "unit only, no gain recorded · V")
    ctx = load(window, tmp_path / "other.h5", {"A": (b, "V")})
    assert (ctx.channels["A"].unit, ctx.channels["A"].gain) == ("mV", 1e12)
    np.testing.assert_array_equal(ctx.data["A"], b * 1e12)
    QMessageBox.warning.assert_called_once()
