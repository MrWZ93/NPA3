"""File units, annotations and real snapshot consumers."""
import json
import logging

import h5py
import numpy as np
import pytest
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QComboBox

from core.data_context import DataContext
from core.figure_exporter import ChannelOverride, extract_visible_slices, resolve_channel
from tests.test_b3_context import _compute_spectrum, _visible_lines
from tests.test_b3_comparison_units import _compare, _signal
from tests.test_b4_navigation import window, open_tool
from utils.config_manager import ConfigManager


def load(window, path, channels=None, *, npa=False):
    if channels:
        with h5py.File(path, "w") as h:
            h.attrs["sampling_rate"] = 8192
            for name, (samples, unit) in channels.items():
                d = h.create_dataset(name, data=samples)
                if unit:
                    d.attrs["unit_string"] = unit
                    if npa:
                        d.attrs["unit_source"] = "file"
    ok, data, info = window.data_processor.load_file(str(path), max_data_channels=None)
    assert ok, info
    window._apply_timeseries(str(path), data, info, False)
    return window.analysis_context()


def test_memory_and_roundtrip(window, tmp_path):
    x = np.arange(256.)
    load(window, tmp_path / "a.h5", {"Current": (x, ""), "Voltage": (x, "V")}, npa=True)
    assert window.unit_banner.isVisible()
    counts = []

    def edit():
        dialog = QApplication.activeModalWidget()
        combos = dialog.findChildren(QComboBox)
        counts.append(len(combos))
        if combos:
            combos[0].setCurrentText("pA")
        dialog.accept()

    QTimer.singleShot(0, edit)
    window.unit_banner.click()
    assert counts == [1]
    assert ConfigManager().config["channel_units"] == {"Current": "pA"}
    ctx = load(window, tmp_path / "b.h5", {"Current": (x, "")})
    assert not window.unit_banner.isVisible()
    assert ctx.channels["Current"].unit == "pA"
    item = window.viz_controls_tab.channel_list.item(0)
    assert "pA" in item.text() and "Unit set by you" in item.toolTip()
    saved = tmp_path / "saved.h5"
    assert window.data_processor.save_processed_data(
        {**ctx.data, "Unknown": x}, str(saved), user_units={"Current": "pA"})[0]
    with h5py.File(saved) as h:
        assert dict(h["Current"].attrs) == {"unit_string": "pA", "unit_source": "user"}
        assert not h["Unknown"].attrs
        np.testing.assert_array_equal(h["Current"][:], x)
    window.set_channel_units({"Current": "nA"})
    ctx = load(window, saved)
    assert set(ctx.channels) == {"Current", "Unknown"}
    assert ctx.channels["Current"].unit == "pA" and ctx.channels["Current"].file_unit
    assert "Unit set by you" in window.viz_controls_tab.channel_list.item(0).toolTip()
    window.set_channel_units({"Unknown": "V"})
    assert not window.unit_banner.isVisible()
    assert load(window, tmp_path / "c.h5", {"Current": (x, "mA")}, npa=True).channels["Current"].unit == "mA"


def test_conflict_and_legacy(window, tmp_path, caplog):
    x = np.arange(256.)
    with caplog.at_level(logging.WARNING):
        ctx = load(window, tmp_path / "private.h5", {
            "Current (pA)": (x, "nA"), "V [mV]": (x, ""), "Old": (x, "")})
    assert ctx.sampling_rate == 8192
    assert ctx.channels["Current (pA)"].unit == ctx.channels["Old"].unit == ""
    assert ctx.channels["V [mV]"].unit == "mV"
    assert "Current (pA)" in window.data_processor.file_info["Unit conflicts"]
    warnings = [m for m in caplog.messages if "conflict" in m.lower()]
    assert len(warnings) == 1 and "private" not in warnings[0] and "Current" not in warnings[0]
    assert resolve_channel("Current (pA)", None, "").data_unit == ""


def test_keep_refresh(window, monkeypatch, tmp_path):
    x = np.sin(2*np.pi*64*np.arange(8192)/8192) + np.random.default_rng(4).normal(0, .1, 8192)
    load(window, tmp_path / "a.h5", {"Current": (x, "nA")})
    d = open_tool(window, monkeypatch, "psd")
    d._normalize_check.setChecked(False)
    d._y_combo.setCurrentIndex(d._y_combo.findData("linear"))
    _compute_spectrum(d)
    d._keep_btn.click()
    load(window, tmp_path / "b.h5", {"Current": (1000*x, "")})
    for unit, ratio in [("pA", 1), ("nA", 1e6)]:
        window.set_channel_units({"Current": unit})
        assert d.stale
        d.refresh_button.click()
        _compute_spectrum(d)
        kept, live = _visible_lines(d._psd_ax)
        assert max(live.get_ydata()) / max(kept.get_ydata()) == pytest.approx(ratio, rel=1e-10)
        assert unit + "²/Hz" in d._psd_ax.get_ylabel()
        d._on_band_selected(50, 70)
        assert unit in d._info_lbl.text() and unit in d._band_lbl.text()
        if unit == "pA":
            d._y_combo.setCurrentIndex(d._y_combo.findData("db"))
            a, b = _visible_lines(d._psd_ax)
            assert abs(max(a.get_ydata()) - max(b.get_ydata())) < 1e-9
            d._y_combo.setCurrentIndex(d._y_combo.findData("linear"))
    window.set_channel_units({"Current": "V"})
    d.refresh_button.click()
    _compute_spectrum(d)
    assert len(_visible_lines(d._psd_ax)) == 1 and "incompatible" in d._unit_hint.text()


def test_unspecified(window, monkeypatch):
    d = _compare(window, monkeypatch, _signal("One"), _signal("Two"))
    assert len(_visible_lines(d._psd_ax)) == 2
    assert d._unit_hint.isVisible() and "Units unspecified on both spectra" in d._unit_hint.text()
    assert "unspecified units" in d._kept_list.item(0).toolTip()
    d._normalize_check.setChecked(True)
    assert not d._unit_hint.isVisible()


def test_fit(window, monkeypatch, tmp_path):
    v = np.linspace(-.5, .5, 101)
    load(window, tmp_path / "a.h5", {"Voltage": (v, "V"), "Current": (2*v, "nA")})
    d = open_tool(window, monkeypatch, "curve_fit")
    d._pin_btn.click()
    load(window, tmp_path / "b.h5", {"Voltage": (v, "V"), "Current": (2000*v, "")})
    window.set_channel_units({"Current": "pA"})
    d.refresh_button.click()
    assert d._i_unit.currentText() == "pA" and not hasattr(d, "_v_gain")
    assert d._last_fit_data["popt"][0] == pytest.approx(2, rel=1e-10)
    _, live, saved = _visible_lines(d._iv_canvas.ax)
    np.testing.assert_allclose(live.get_ydata(), saved.get_ydata())
    d._i_unit.setCurrentText("nA")
    assert d._last_fit_data["popt"][0] == pytest.approx(2000, rel=1e-10)
    assert d._i_hint.isVisible() and d._i_hint.text() == "Your unit: pA"
    d._i_unit.setCurrentText("pA")
    assert not d._i_hint.isVisible()
    d.set_data(DataContext({"Voltage": v, "Current (pA)": v, "Other (nA)": v}, 1))
    d._i_combo.setCurrentText("Other (nA)")
    assert d._i_unit.currentText() == "nA"
    d._i_unit.setCurrentText("pA")
    assert d._i_hint.text() == "File unit: nA"


def test_process_and_export(window, tmp_path):
    v = np.linspace(.1, .5, 101)
    results = []
    tab = window.processing_tab
    for name in ("Current", "Current (pA)"):
        ctx = load(window, tmp_path / (name + ".h5"), {name: (2000*v, ""), "Voltage": (v, "V")})
        if name == "Current":
            window.set_channel_units({name: "pA"})
        tab.operation_buttons["Conductance"].click()
        source = tab.param_widgets["voltage_source"]
        source.setCurrentIndex(source.findData("channel"))
        result = window.data_processor.conductance_processor.process(ctx.data, tab.get_parameters())
        results.append(result["Conductance (nS)"])
        sl = next(s for s in extract_visible_slices(window.visualizer) if s.raw_name == name)
        ov = ChannelOverride(display_unit="nA")
        resolved = resolve_channel(name, ov, sl.data_unit)
        assert resolved == resolve_channel("Current (pA)", ov)
        assert resolved.factor == pytest.approx(.001)
    np.testing.assert_array_equal(*results)
    np.testing.assert_allclose(results[0], 2)


def test_histogram_state_refresh(window, monkeypatch, tmp_path):
    x = np.random.default_rng(3).normal(size=4096)
    load(window, tmp_path / "hist.h5", {"Current": (x, "")})
    d = open_tool(window, monkeypatch, "histogram")
    d.open_state_label_dialog()
    window.set_channel_units({"Current": "pA"})
    d.refresh_button.click()
    for axis in [d.plot_canvas.ax1, d.plot_canvas.ax2, d.state_label_dialog.plot_canvas.ax1]:
        assert axis.get_ylabel() == "Amplitude (pA)"
    assert "pA" in d.state_label_dialog.info_label.text()
    assert "pA" in d.fit_info_panel.unit_label.text()
    window.set_channel_units({"Current": ""})
    assert window.unit_banner.isVisible()
    d.refresh_button.click()
    assert d.plot_canvas.ax1.get_ylabel() == "Amplitude"


def test_ordinary_tdms_ignores_acquisition_units(tmp_path):
    from nptdms import ChannelObject, TdmsWriter
    from core.data_processor import FileDataProcessor

    path = tmp_path / "ordinary.tdms"
    with TdmsWriter(str(path)) as writer:
        writer.write_segment([ChannelObject("G", "Current", np.arange(10.),
                                           properties={"unit_string": "V", "physical_unit": "A"})])
    ok, data, info = FileDataProcessor().load_file(str(path))
    assert ok, info
    assert not DataContext(data, 1).channels["G/Current"].unit
    ctx = DataContext(data, 1, user_units={"G/Current": "pA"})
    assert ctx.channels["G/Current"].unit == "pA"


def test_saved_user_unit_is_locked(window, tmp_path):
    x = np.arange(128.)
    ctx = load(window, tmp_path / "source.h5", {"Current": (x, "")})
    window.set_channel_units({"Current": "pA"})
    target = tmp_path / "saved.h5"
    assert window.data_processor.save_processed_data(ctx.data, str(target),
                                                     user_units=window._user_units())[0]
    window.set_channel_units({"Current": ""})
    loaded = load(window, target)
    assert not window.unit_banner.isVisible()
    assert window.data_processor.save_processed_data(loaded.data, str(target))[0]
    assert loaded.channels["Current"].file_unit and loaded.channels["Current"].unit == "pA"
    assert loaded.channels["Current"].unit_source == "user"
    np.testing.assert_array_equal(loaded.data["Current"], x)
    with h5py.File(tmp_path / "source.h5") as h:
        assert not h["Current"].attrs


def test_conflict_is_local_and_saved_unit_is_explained(window, tmp_path):
    from gui.channel_units import ChannelUnitsDialog
    from PyQt6.QtWidgets import QLabel

    x = np.arange(128.)
    load(window, tmp_path / "first.h5", {"Current": (x, "")})
    window.set_channel_units({"Current": "pA"})
    ctx = load(window, tmp_path / "known.h5", {"Current (nA)": (x, "nA"), "Current": (x, "nA")}, npa=True)
    dialog = ChannelUnitsDialog(ctx.channels, window)
    assert not dialog.choices
    assert len([w for w in dialog.findChildren(QLabel)
                if "pA" in w.toolTip() and "not used" in w.toolTip() and "nA" in w.toolTip()]) == 2
    name = "Current (nA)"
    memory = {"Current": "µA", name: "µA"}
    window.config_manager.update_config("channel_units", memory)
    path = tmp_path / "conflict.h5"
    ctx = load(window, path, {name: (x, "pA")})
    assert not ctx.channels[name].unit and "conflict" in window.unit_banner.text().lower()
    assert all(u in window.unit_banner.toolTip() for u in ["nA", "pA"])

    def choose():
        dlg = QApplication.activeModalWidget()
        dlg.choices[name].setCurrentText("pA")
        dlg.accept()

    QTimer.singleShot(0, choose)
    window.units_action.trigger()
    assert window.analysis_context().channels[name].unit == "pA"
    assert not window.unit_banner.isVisible()
    assert ConfigManager().config["channel_units"] == memory
    assert not load(window, path).channels[name].unit


def test_snapshot_exports_survive_relabel(window, monkeypatch, tmp_path):
    from PyQt6.QtWidgets import QMessageBox
    from gui.components.psd_analyzer import psd_analyzer_dialog as psd
    from gui.components.fitter_dialog import simple_fitter

    v = np.linspace(-.5, .5, 8192)
    load(window, tmp_path / "A.h5", {"Current": (2000*v, ""), "Voltage": (v, "V")})
    window.set_channel_units({"Current": "pA"})
    d = open_tool(window, monkeypatch, "psd")
    fit = open_tool(window, monkeypatch, "curve_fit")
    _compute_spectrum(d)
    d._keep_btn.click()
    fit._pin_btn.click()
    before = d._result["psd"].copy()
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    monkeypatch.setattr(simple_fitter, "choose_export_directory", lambda *a: str(tmp_path))
    path = tmp_path / "psd.npy"
    monkeypatch.setattr(psd, "choose_export_file", lambda *a: (str(path), ""))
    d.export_psd()
    meta = tmp_path / "psd_metadata.json"
    assert json.loads(meta.read_text())["structure"]["units"] == ["Hz", "pA²/Hz"]
    meta.unlink()
    path.unlink()
    window.set_channel_units({"Current": "nA"})
    d.refresh_button.click()
    fit.refresh_button.click()
    _compute_spectrum(d)
    assert d._result["unit"] == "nA" and d._kept[0]["unit"] == "pA"
    np.testing.assert_array_equal(d._kept[0]["psd"], before)
    assert fit._last_fit_data["popt"][0] == pytest.approx(2000)
    assert fit._pinned_curves[0]["data"]["i_unit"] == "pA"
    fit._export_btn.click()
    csv = tmp_path / "A_1.csv"
    assert "Current (pA)" in csv.read_text()
    np.testing.assert_allclose(np.loadtxt(csv, delimiter=",", skiprows=1)[:, 1], 2000*v)
    def select_export(menu, pos):
        action = menu.actions()[0]
        assert action.text() == "Export kept spectrum…"
        return action

    monkeypatch.setattr(psd.QMenu, "exec", select_export)
    d._kept_menu(d._kept_list.visualItemRect(d._kept_list.item(0)).center())
    assert json.loads(meta.read_text())["structure"]["units"] == ["Hz", "pA²/Hz"]
    np.testing.assert_array_equal(np.load(path)["psd"], before)


def test_anonymous_channel_roles_and_stale_style(window, monkeypatch, tmp_path):
    v = np.linspace(.1, .5, 101)
    load(window, tmp_path / "unknown.h5", {"ai0": (2000*v, ""), "ai1": (v, "")})
    window.set_channel_units({"ai0": "pA", "ai1": "V"})
    fit = open_tool(window, monkeypatch, "curve_fit")
    # The legacy first/second fallback is independent of the unit annotations.
    assert fit._i_combo.currentText() == "ai1" and fit._v_combo.currentText() == "ai0"
    fit._v_combo.setCurrentText("ai1")
    fit._i_combo.setCurrentText("ai0")
    assert fit._last_fit_data["popt"][0] == pytest.approx(2)
    window.set_channel_units({"ai0": "V", "ai1": "pA"})
    tab = window.processing_tab
    tab.operation_buttons["Conductance"].click()
    assert tab.param_widgets["current_channel"].currentData() == "ai0"
    assert tab.param_widgets["voltage_channel"].currentData() == "ai1"
    style = ChannelOverride(data_unit="nA", quantity="current", display_unit="pA", symbol="I")
    assert resolve_channel("ai0", style, "V").label == "V (V)"
    assert not resolve_channel("ai0 (pA)", style, "").data_unit
    assert resolve_channel("ai0", style, "µA").factor == pytest.approx(1e6)


def test_gui_save_after_replay(window, monkeypatch, tmp_path, wait_for_background):
    from PyQt6.QtWidgets import QFileDialog

    x = np.random.default_rng(1).normal(size=8192)
    load(window, tmp_path / "before.h5", {"Current": (x, ""), "Voltage": (x, "mV")})
    window.set_channel_units({"Current": "pA"})
    window.processing_tab.operation_buttons["Low-pass"].click()
    assert window.process_data()
    wait_for_background(window)
    expected = window.processed_data
    assert expected is not None
    assert window.analysis_context().channels["Voltage"].unit == "mV"
    window.processing_tab.filename_input.setText("after")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    window.processing_tab.save_button.click()
    with h5py.File(tmp_path / "after.h5") as h:
        for name, unit, origin in (("Current", "pA", "user"), ("Voltage", "mV", "file")):
            assert dict(h[name].attrs) == {"unit_string": unit, "unit_source": origin}
            np.testing.assert_array_equal(h[name][:], expected[name])
