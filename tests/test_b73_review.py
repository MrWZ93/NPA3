"""Review regressions. Unit annotation must not change the selected signal."""
import csv

import h5py
import numpy as np
import pytest
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox

from core.data_context import unit_from_channel_name
from core.figure_exporter import FigureExportConfig, extract_visible_slices, render_publication_figure
from gui.components.copy_figure_dialog import ChannelUnitEditor
from gui.components.fitter_dialog import simple_fitter
from tests.test_b3_comparison_units import _compare, _signal
from tests.test_b3_context import _compute_spectrum, _visible_lines
from tests.test_b4_navigation import open_tool, window
from tests.test_b73_units import load
from utils.config_manager import ConfigManager


def _activate(combo, text):
    index = combo.findText(text)
    assert index >= 0
    combo.setCurrentIndex(index)
    combo.activated.emit(index)


def _recording(window, path):
    v = np.linspace(.1, .5, 101)
    return load(window, path, {"Current": (2*v, ""), "Leak (pA)": (v, ""),
                               "Voltage": (v, ""), "Bias (mV)": (3*v, "")})


def test_fit_keeps_saved_channels(window, tmp_path, monkeypatch):
    _recording(window, tmp_path / "first.h5")
    fit = open_tool(window, monkeypatch, "curve_fit")
    for combo, alt, chosen in [(fit._i_combo, "Leak (pA)", "Current"),
                               (fit._v_combo, "Bias (mV)", "Voltage")]:
        combo.setCurrentText(alt)
        combo.setCurrentText(chosen)
    settings = fit._config.config[fit._SETTINGS_KEY]
    assert (settings["i_channel"], settings["v_channel"]) == ("Current", "Voltage")
    _recording(window, tmp_path / "second.h5")
    fit.refresh_button.click()
    assert (fit._i_combo.currentText(), fit._v_combo.currentText()) == ("Current", "Voltage")
    window.set_channel_units({"Current": "nA", "Voltage": "V"})
    fit.refresh_button.click()
    assert fit._last_fit_data["popt"][0] == pytest.approx(2)


def test_conductance_keeps_saved_channels(window, tmp_path, wait_for_background):
    _recording(window, tmp_path / "first.h5")
    tab = window.processing_tab
    tab.operation_buttons["Conductance"].click()
    for key, name in [("current_channel", "Current"), ("voltage_channel", "Voltage")]:
        combo = tab.param_widgets[key]
        combo.setCurrentIndex(combo.findData(name))
    _activate(tab.param_widgets["current_scale"], "pA")
    assert window.process_data()
    wait_for_background(window)
    _recording(window, tmp_path / "second.h5")
    w = tab.param_widgets
    assert (w["current_channel"].currentData(), w["voltage_channel"].currentData()) == ("Current", "Voltage")
    assert w["current_scale"].currentText() == "pA"


@pytest.mark.parametrize("role,manual,known", [("current", "μA", "nA"), ("voltage", "mV", "V")])
def test_unknown_switch_keeps_manual_unit(window, role, manual, known):
    x = np.arange(128.)
    window._apply_timeseries("unknown.csv", {"I1": x, "I2": x, "Known": x}, {}, False)
    window.set_channel_units({"Known": known})
    tab = window.processing_tab
    tab.operation_buttons["Conductance"].click()
    source = tab.param_widgets["voltage_source"]
    source.setCurrentIndex(source.findData("channel"))
    combo = tab.param_widgets[role + "_channel"]
    scale = tab.param_widgets[role + "_scale"]
    combo.setCurrentIndex(combo.findData("I1"))
    _activate(scale, manual)
    combo.setCurrentIndex(combo.findData("I2"))
    assert scale.currentText() == manual
    combo.setCurrentIndex(combo.findData("Known"))
    assert scale.currentText() == known


@pytest.mark.parametrize("tag", ["raw", "na", "ch1", "filt"])
def test_non_unit_suffix_can_be_annotated(window, tmp_path, tag):
    name = f"Current ({tag})"
    x = np.arange(128.)
    ctx = load(window, tmp_path / "unknown.h5", {name: (x, "")})
    assert not ctx.channels[name].unit and not window.unit_banner.isVisible()
    assert ctx.channels[name].custom_label == tag
    window.set_channel_units({name: "pA"})
    assert window.analysis_context().channels[name].label(name) == f"{name} (pA)"
    ctx = load(window, tmp_path / "known.h5", {name: (x, "nA")}, npa=True)
    assert ctx.channels[name].unit == "nA" and not ctx.channels[name].conflict
    assert "Unit conflicts" not in window.data_processor.file_info
    for alias in ("µA", "μA", "uA"):
        assert unit_from_channel_name(f"Current [{alias}]") == alias


@pytest.mark.parametrize("unit", ["fA", "arb"])
def test_unlisted_unit_survives_accept(window, tmp_path, unit):
    window.config_manager.update_config("channel_units", {"Current": unit})
    load(window, tmp_path / "memory.h5", {"Current": (np.arange(128.), "")})
    seen = []

    def edit():
        dlg = QApplication.activeModalWidget()
        field = dlg.choices["Current"]
        seen.append(field.currentText())
        if len(seen) == 2:
            field.setCurrentIndex(0)
        dlg.accept()

    for expected in ({"Current": unit}, {}):
        QTimer.singleShot(0, edit)
        window.units_action.trigger()
        assert seen[-1] == unit
        assert ConfigManager().config["channel_units"] == expected


def test_grouped_time_remains_available(window, monkeypatch):
    x = np.arange(4096.)
    values = {"Time": x, "G/Time": x, "G/Current": 2*x}
    window._apply_timeseries("trace.tdms", values, {}, False)
    assert list(window.analysis_context().channels) == ["G/Time", "G/Current"]
    for kind in ("curve_fit", "histogram", "psd"):
        dialog = open_tool(window, monkeypatch, kind)
        assert "G/Time" in dialog.context.channels


def test_figure_units_are_editable_per_figure(window, tmp_path):
    load(window, tmp_path / "style.h5", {"Current": (np.arange(128.), "")})
    window.set_channel_units({"Current": "pA"})
    sl, = extract_visible_slices(window.visualizer)
    ed = ChannelUnitEditor(sl.raw_name, lambda: None, window, data_unit=sl.data_unit)
    ed.load(None)
    assert ed.data_unit_combo.currentText() == "pA"
    assert ed.quantity_combo.isEnabled() and ed.data_unit_combo.isEnabled() and ed.data_unit_combo.isEditable()
    ed.quantity_combo.setCurrentIndex(ed.quantity_combo.findData("voltage"))
    ed.data_unit_combo.setCurrentText("mV")
    ed.display_unit_combo.setCurrentText("V")
    cfg = FigureExportConfig(channel_overrides={sl.raw_name: ed.get_override()})
    ax = render_publication_figure([sl], cfg).axes[0]
    assert ax.get_ylabel() == "V (V)"
    np.testing.assert_allclose(ax.lines[0].get_ydata(), sl.y / 1000)
    assert window.analysis_context().channels["Current"].unit == "pA"


@pytest.mark.parametrize("choice", ["", "pA", "nA"])
def test_conflict_survives_save_until_resolved(window, tmp_path, choice):
    name = "Current (nA)"
    samples = np.arange(128.)
    window.config_manager.update_config("channel_units", {name: "µA"})
    load(window, tmp_path / "source.h5", {name: (samples, "pA")})
    if choice:
        window.set_channel_units({name: choice})
    for i in range(2):
        target = tmp_path / f"save{i}.h5"
        assert window.data_processor.save_processed_data(
            window.visualizer.data, str(target), user_units=window._user_units(),
            local_units=window._local_units)[0]
        with h5py.File(target) as f:
            assert dict(f[name].attrs) == {"unit_string": choice or "pA", "unit_source": "user" if choice else "file"}
            np.testing.assert_array_equal(f[name][:], samples)
        ctx = load(window, target)
        info = ctx.channels[name]
        assert info.unit == choice and bool(info.conflict) == (not choice)
        assert ("Unit conflicts" in window.data_processor.file_info) == (not choice)
        assert window.unit_banner.isVisible() == (not choice)
        if choice:
            assert info.file_unit and info.unit_source == "user"
            assert info.label(name) == f"Current ({choice})"
        assert ConfigManager().config["channel_units"] == {name: "µA"}


def _iv_channels():
    # Symmetric sweep without zero, so pointwise I/V is finite at every sample.
    v = np.r_[np.arange(-50, 0), np.arange(1, 51)] / 128
    # Both unlabeled signals are stored in µA. Leak is a separate 9 nS trace in pA.
    return {"Current": (0.002*v, ""), "I2": (0.004*v, ""),
            "Leak (pA)": (9000*v, ""), "Voltage": (v, "V")}


@pytest.mark.parametrize("switch", [False, True], ids=["saved", "roundtrip"])
def test_fit_results_and_csv(window, tmp_path, monkeypatch, switch):
    channels = _iv_channels()
    load(window, tmp_path / "input.h5", channels)
    fit = open_tool(window, monkeypatch, "curve_fit")
    fit._i_combo.setCurrentText("Leak (pA)")
    fit._i_combo.setCurrentText("Current")
    _activate(fit._i_unit, "μA")
    if not switch:
        load(window, tmp_path / "next.h5", channels)
        fit.refresh_button.click()
    monkeypatch.setattr(simple_fitter, "choose_export_directory", lambda *a: str(tmp_path))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    for name, g in ([("I2", 4), ("Current", 2)] if switch else [("Current", 2)]):
        if switch:
            fit._i_combo.setCurrentText(name)
        fit._pin_btn.click()
        fit._export_btn.click()
        path = tmp_path / (fit._pinned_curves[-1]["name"] + ".csv")
        data = fit._last_fit_data
        raw, voltage = channels[name][0], channels["Voltage"][0]
        rows = np.loadtxt(path, delimiter=",", skiprows=1)
        print("FIT", name, "G", data["popt"][0], "scale", data["i_scale"],
              path.read_text().splitlines()[0], "first row", rows[0])
        assert data["popt"][0] == pytest.approx(g, rel=1e-9)
        assert (data["i_scale"], data["v_scale"]) == (1e3, 1)
        np.testing.assert_allclose(data["i_fit"], raw * 1e3)
        np.testing.assert_array_equal(data["v_fit"], voltage)
        assert path.read_text().splitlines()[0] == "Voltage (V),Current (μA)"
        np.testing.assert_allclose(rows, np.column_stack((voltage, raw)), rtol=1e-12, atol=0)


@pytest.mark.parametrize("route,selected,expected", [
    ((), "Current", 2), (("I2",), "I2", 4), (("I2", "Current"), "Current", 2),
], ids=["saved", "other", "roundtrip"])
def test_conductance_results_and_csv(window, tmp_path, monkeypatch, wait_for_background,
                                     route, selected, expected):
    channels = _iv_channels()
    load(window, tmp_path / "input.h5", channels)
    tab = window.processing_tab
    tab.operation_buttons["Conductance"].click()
    w = tab.param_widgets
    current = w["current_channel"]
    current.setCurrentIndex(current.findData("Current"))
    source = w["voltage_source"]
    source.setCurrentIndex(source.findData("channel"))
    _activate(w["current_scale"], "μA")
    if route:
        for name in route:
            current.setCurrentIndex(current.findData(name))
    else:
        tab.get_parameters()
        load(window, tmp_path / "next.h5", channels)
    params = tab.get_parameters()
    assert window.process_data()
    wait_for_background(window)
    result = window.processed_data
    g = result["Conductance (nS)"]
    # Process saves H5. Exercise the app's CSV exporter on the processed snapshot.
    hist = open_tool(window, monkeypatch, "histogram")
    hist.plot_canvas.highlight_min, hist.plot_canvas.highlight_max = 0, len(g)
    path = tmp_path / "processed.csv"
    assert hist.integrated_exporter._export_raw_data(str(path))
    with path.open() as f:
        rows = list(csv.DictReader(line for line in f if not line.startswith("#")))
    print("PROCESS", "channel", params["current_channel"], "scale", params["current_scale"],
          "G", g[0], "CSV first row", rows[0])
    np.testing.assert_allclose(g, expected, rtol=1e-12)
    assert params["current_scale"] == 1e-6 and params["voltage_scale"] == 1
    assert params["current_channel"] == selected and params["voltage_channel"] == "Voltage"
    for name in ("Current", "Voltage", "Leak (pA)", "I2"):
        np.testing.assert_array_equal(result[name], channels[name][0])
        np.testing.assert_array_equal([float(r["channel_" + name]) for r in rows], channels[name][0])
    np.testing.assert_array_equal([float(r["channel_Conductance (nS)"]) for r in rows], g)


def test_overwrite_open_processed_h5(window, tmp_path, monkeypatch, wait_for_background):
    from PyQt6.QtWidgets import QFileDialog

    path = tmp_path / "proc_0001.h5"
    raw = np.random.default_rng(73).normal(size=8192)
    load(window, tmp_path / "input.h5", {"ai0": (raw, "")})
    assert window.data_processor.save_processed_data(window.visualizer.data, str(path))[0]
    assert window._load_timeseries_file(str(path), is_processed=True)
    wait_for_background(window)
    assert window._current_is_processed and window.current_file_path == str(path)
    assert isinstance(window.visualizer.data["ai0"], np.ndarray)
    window.set_channel_units({"ai0": "pA"})
    tab = window.processing_tab
    tab.operation_buttons["Low-pass"].click()
    assert window.process_data()
    wait_for_background(window)
    filtered = window.processed_data["ai0"].copy()
    assert not np.array_equal(raw, filtered)
    tab.filename_input.setText(path.name)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    prompts = []
    answers = iter([QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes])

    def confirm(parent, title, message, buttons, default=None):
        prompts.append(message)
        return next(answers)

    monkeypatch.setattr(QMessageBox, "question", confirm)
    tab.save_button.click()
    with h5py.File(path) as h:
        np.testing.assert_array_equal(h["ai0"][:], raw)
    tab.save_button.click()
    assert len(prompts) == 2 and all("Overwrite" in p for p in prompts)
    with h5py.File(path) as h:
        np.testing.assert_array_equal(h["ai0"][:], filtered)
        assert dict(h["ai0"].attrs) == {"unit_string": "pA", "unit_source": "user"}
    ctx = load(window, path)
    np.testing.assert_array_equal(ctx.data["ai0"], filtered)
    assert ctx.channels["ai0"].file_unit and not window.unit_banner.isVisible()


def test_generic_units_only_apply_to_open_file(window, tmp_path):
    generic = ["Channel 1", "Channel 27", "Data", "data", "ai0", "AI91",
               "Dev1/ai0", "dEV43/Ai2", "Untitled", "uNTITled 5", "DevX/ai0",
               "G/Untitled/Untitled", "Group/Dev1/ai0", "PXI1Slot2/ai0", "CH1", "Unnamed: 1"]
    specific = ["Current", "ai0 signal", "G/Current", "Data 2", "Untitled X",
                "Data Current", "Channel A", "CH1 signal", "Unnamed: A"]
    channels = {k: (np.arange(128.), "") for k in generic + specific}
    load(window, tmp_path / "one.h5", channels)
    tips = {}

    def annotate():
        dlg = QApplication.activeModalWidget()
        for name, combo in dlg.choices.items():
            tips[name] = combo.toolTip()
            combo.setCurrentText("pA")
        dlg.accept()

    QTimer.singleShot(0, annotate)
    window.unit_banner.click()
    assert all(c.unit == "pA" for c in window.analysis_context().channels.values())
    assert not window.unit_banner.isVisible()
    ctx = load(window, tmp_path / "two.h5", channels)
    assert window.unit_banner.isVisible()
    assert all(not ctx.channels[k].unit for k in generic)
    assert all(ctx.channels[k].unit == "pA" for k in specific)
    assert ConfigManager().config["channel_units"] == dict.fromkeys(specific, "pA")
    assert all("this file only" in tips[k] for k in generic)


def test_generic_ignores_old_preference_and_saves_vector(window, tmp_path):
    window.config_manager.update_config("channel_units", {"Channel 1": "nA"})
    x = np.arange(128.)
    window.data_processor.file_path = "vector.csv"
    window.data_processor.file_type = ".csv"
    window._apply_timeseries("vector.csv", x, {}, False)
    assert window.unit_banner.isVisible()
    window.set_channel_units({"Channel 1": "pA"})
    assert window.analysis_context().channels["Channel 1"].unit == "pA"
    path = tmp_path / "vector.h5"
    assert window.data_processor.save_processed_data(
        x, str(path), user_units=window._user_units(), local_units=window._local_units)[0]
    with h5py.File(path) as h:
        assert h["data"].attrs["unit_string"] == "pA"
    window._apply_timeseries("other.csv", x, {}, False)
    assert window.unit_banner.isVisible()


@pytest.mark.parametrize("tag", ["raw", "na", "long custom label", "fA"])
def test_custom_label_is_only_for_comparison(window, monkeypatch, tmp_path, tag):
    name = f"Current ({tag})"
    samples = _signal(name, 1000).data[name]
    ctx = load(window, tmp_path / "raw.h5", {name: (samples, "")})
    # B3 recognizes fA as physical current. It converts to pA instead of hiding.
    if tag == "fA":
        d = _compare(window, monkeypatch, _signal("Reference (pA)"), ctx)
        _check_power_ratio(d, 1.)
        assert ctx.channels[name].file_unit and not window.unit_banner.isVisible()
        return
    d = _compare(window, monkeypatch, _signal("Reference (nA)"), ctx)
    assert d._result["unit"] == tag
    assert len(_visible_lines(d._psd_ax)) == 1
    assert not window.unit_banner.isVisible() and not ctx.channels[name].file_unit
    window.set_channel_units({name: "pA"})
    assert ConfigManager().config["channel_units"][name] == "pA"
    d.refresh_button.click()
    _compute_spectrum(d)
    d._y_combo.setCurrentIndex(d._y_combo.findData("linear"))
    kept, live = _visible_lines(d._psd_ax)
    assert max(live.get_ydata()) / max(kept.get_ydata()) == pytest.approx(1, rel=1e-10)
    window.set_channel_units({name: ""})
    info = load(window, tmp_path / "attr.h5", {name: (samples, "pA")}).channels[name]
    assert info.unit == "pA" and info.file_unit and not info.conflict
    assert "Unit conflicts" not in window.data_processor.file_info


def test_equal_custom_labels_are_specified(window, monkeypatch):
    d = _compare(window, monkeypatch, _signal("x (counts)"), _signal("y (counts)"))
    assert len(_visible_lines(d._psd_ax)) == 2
    assert "counts²/Hz" in d._psd_ax.get_ylabel() and not d._unit_hint.isVisible()


def test_process_voltage_microvolts(window, tmp_path):
    v = np.linspace(.1, .5, 101)
    ctx = load(window, tmp_path / "micro.h5", {"Voltage": (1e6*v, ""), "Current": (2*v, "nA")})
    window.set_channel_units({"Voltage": "µV"})
    tab = window.processing_tab
    tab.operation_buttons["Conductance"].click()
    source = tab.param_widgets["voltage_source"]
    source.setCurrentIndex(source.findData("channel"))
    params = tab.get_parameters()
    assert params["voltage_scale"] == 1e-6
    result = window.data_processor.conductance_processor.process(ctx.data, params)
    np.testing.assert_allclose(result["Conductance (nS)"], 2)


@pytest.mark.parametrize("tool", ["process", "fit"])
@pytest.mark.parametrize("role", ["current", "voltage"])
@pytest.mark.parametrize("manual", [True, False], ids=["manual", "default"])
def test_unit_roundtrip(window, tmp_path, monkeypatch, tool, role, manual):
    v = _iv_channels()["Voltage"][0]
    current = role == "current"
    value = ("μA" if manual else "nA") if current else "V"
    expected_scale = {"μA": 1e-6, "nA": 1e-9, "V": 1.}[value]
    unknown, other, known, known_unit = (("I1", "I2", "Leak (pA)", "pA") if current
                                         else ("Vcmd", "V2", "Bias (mV)", "mV"))
    data = {"I1": (2e-9*v / expected_scale if current else 2*v, "" if current else "nA"),
            "Vcmd": (v, "V" if current else ""), other: (v, ""),
            known: ((9000 if current else 1000)*v, "")}
    ctx = load(window, tmp_path / "units.h5", data)
    if tool == "process":
        tab = window.processing_tab
        tab.operation_buttons["Conductance"].click()
        w = tab.param_widgets
        source = w["voltage_source"]
        source.setCurrentIndex(source.findData("channel"))
        for key, name in (("current_channel", "I1"), ("voltage_channel", "Vcmd")):
            w[key].setCurrentIndex(w[key].findData(name))
        channel, unit = w[role + "_channel"], w[role + "_scale"]
        locate = channel.findData
    else:
        fit = open_tool(window, monkeypatch, "curve_fit")
        _activate(fit._v_combo, "Vcmd")
        _activate(fit._i_combo, "I1")
        channel, unit = (fit._i_combo, fit._i_unit) if current else (fit._v_combo, fit._v_unit)
        locate = channel.findText
    if manual:
        _activate(unit, value)
    channel.setCurrentIndex(locate(known))
    assert unit.currentText() == known_unit
    channel.setCurrentIndex(locate(unknown))
    if tool == "process":
        params = tab.get_parameters()
        result = window.data_processor.conductance_processor.process(ctx.data, params)
        g = result["Conductance (nS)"]
        scale = params[role + "_scale"]
    else:
        g = fit._last_fit_data["popt"][0]
        scale = fit._last_fit_data["i_scale"] * 1e-9 if current else fit._last_fit_data["v_scale"]
    print("N1", tool, role, manual, unit.currentText(), scale, "G", np.median(g))
    np.testing.assert_allclose(g, 2, rtol=1e-9, atol=0)
    assert unit.currentText() == value and scale == pytest.approx(expected_scale, rel=1e-12, abs=0)
    if manual:
        # Two unknowns must retain separate manual choices, even after a known one.
        alternate = "nA" if current else "mV"
        channel.setCurrentIndex(locate(other))
        _activate(unit, alternate)
        channel.setCurrentIndex(locate(known))
        channel.setCurrentIndex(locate(unknown))
        assert unit.currentText() == value
        channel.setCurrentIndex(locate(other))
        assert unit.currentText() == alternate


def _check_power_ratio(dialog, ratio):
    dialog._y_combo.setCurrentIndex(dialog._y_combo.findData("linear"))
    lines = _visible_lines(dialog._psd_ax)
    measured = max(lines[1].get_ydata()) / max(lines[0].get_ydata()) if len(lines) == 2 else None
    print("N2", dialog._kept[0]["channel"], dialog._result["channel"], "visible", len(lines),
          "power ratio", measured)
    assert len(lines) == 2 and not dialog._unit_hint.isVisible()
    assert measured == pytest.approx(ratio, rel=1e-10, abs=0)


@pytest.mark.parametrize("first,second,ratio", [
    ("I (fA)", "I (pA)", 1e12), ("I (pA)", "I (fA)", 1.), ("I [fA]", "I (pA)", 1e12)])
def test_femtoamp_psd(window, monkeypatch, first, second, ratio):
    _check_power_ratio(_compare(window, monkeypatch, _signal(first), _signal(second, 1000)), ratio)


@pytest.mark.parametrize("source", ["suffix", "h5", "memory"])
def test_femtoamp_sources(window, tmp_path, monkeypatch, source):
    from core.figure_exporter import ChannelOverride, resolve_channel

    name = "Current (fA)" if source == "suffix" else "Current"
    if source == "memory":
        from gui.channel_units import ChannelUnitsDialog
        initial = load(window, tmp_path / "initial.h5", {name: (np.arange(128.), "")})
        dlg = ChannelUnitsDialog(initial.channels, window)
        _activate(dlg.choices[name], "fA")
        window.set_channel_units(dlg.values())
        assert ConfigManager().config["channel_units"][name] == "fA"
        dlg.deleteLater()
    x = _signal(name, 1000).data[name]
    ctx = load(window, tmp_path / "fA.h5", {name: (x, "fA" if source == "h5" else "")})
    _check_power_ratio(_compare(window, monkeypatch, _signal("I (pA)"), ctx), 1.)
    info = ctx.channels[name]
    assert info.unit == "fA" and not info.custom_label and info.file_unit == (source != "memory")
    result = resolve_channel(name, ChannelOverride(display_unit="pA"), info.unit)
    assert result.quantity == "current" and result.factor == pytest.approx(1e-3)
    # Use the same symmetric, nonzero sweep as the review probes.
    v = _iv_channels()["Voltage"][0]
    ctx = load(window, tmp_path / "iv.h5", {name: (2e6*v, "fA" if source == "h5" else ""),
                                           "Voltage": (v, "V")})
    tab = window.processing_tab
    tab.operation_buttons["Conductance"].click()
    select = tab.param_widgets["voltage_source"]
    select.setCurrentIndex(select.findData("channel"))
    params = tab.get_parameters()
    assert params["current_scale"] == 1e-15
    result = window.data_processor.conductance_processor.process(ctx.data, params)
    np.testing.assert_allclose(result["Conductance (nS)"], 2, rtol=1e-10)
    fit = open_tool(window, monkeypatch, "curve_fit")
    assert fit._i_unit.currentText() == "fA"
    np.testing.assert_array_equal(fit._last_fit_data["i_fit"], 2*v)
    assert fit._last_fit_data["popt"][0] == pytest.approx(2., rel=1e-9)


def test_femtoamp_keeps_figure_menu(window):
    ed = ChannelUnitEditor("Current (pA)", lambda: None, window)
    ed.load(None)
    for combo in (ed.data_unit_combo, ed.display_unit_combo):
        assert [combo.itemText(i) for i in range(combo.count())] == ["pA", "nA", "µA", "mA", "A"]
