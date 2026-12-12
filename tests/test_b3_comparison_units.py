"""Cross-file overlays must share one axis scale without changing the stored traces."""
import json
from unittest.mock import Mock

import numpy as np
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QMessageBox

from core.data_context import DataContext
from gui.styles import UI
from tests.test_b3_context import _compute_spectrum, _visible_lines
from tests.test_b4_navigation import window, open_tool


def _signal(channel, amplitude=1.):
    fs = 8192
    samples = amplitude * np.sin(2 * np.pi * 64 * np.arange(fs) / fs)
    return DataContext({channel: samples}, fs, f"/tmp/{channel}.csv")


def _compare(window, monkeypatch, source, target):
    dialog = open_tool(window, monkeypatch, "psd")
    dialog._normalize_check.setChecked(False)
    assert dialog.set_data(source)
    _compute_spectrum(dialog)
    dialog._keep_btn.click()
    assert dialog.set_data(target)
    _compute_spectrum(dialog)
    return dialog


@pytest.mark.parametrize("mode", ["linear", "log", "db"])
def test_psd_converts_power_before_display(window, monkeypatch, mode):
    dialog = _compare(window, monkeypatch, _signal("I (nA)"), _signal("I [pA]", 1000))
    dialog._y_combo.setCurrentIndex(dialog._y_combo.findData(mode))
    kept, live = _visible_lines(dialog._psd_ax)
    assert "pA²/Hz" in dialog._psd_ax.get_ylabel()
    assert kept.get_xdata()[np.argmax(kept.get_ydata())] == 64
    previous, current = max(kept.get_ydata()), max(live.get_ydata())
    if mode == "db":
        assert current - previous == pytest.approx(0, abs=1e-9)
    else:
        assert current / previous == pytest.approx(1)
    # Rendering and repeat toggles never rewrite or compound the saved values.
    for normalized in (True, False):
        dialog._normalize_check.setChecked(normalized)
    assert max(_visible_lines(dialog._psd_ax)[0].get_ydata()) == pytest.approx(previous)
    assert dialog._kept[0]["unit"] == "nA"
    assert max(dialog._result["psd"]) / max(dialog._kept[0]["psd"]) == pytest.approx(1e6)


@pytest.mark.parametrize("a,b", [("I (nA)", "V (mV)"), ("ch1", "I (pA)"),
                                  ("I (nA)", "sensor (counts)"), ("x (foo)", "y (bar)")])
def test_incompatible_psd_hidden_until_normalized(window, monkeypatch, a, b):
    dialog = _compare(window, monkeypatch, _signal(a), _signal(b, 7))
    item = dialog._kept_list.item(0)
    assert [line.get_label() for line in _visible_lines(dialog._psd_ax)] == ["Current"]
    assert item.checkState() == Qt.CheckState.Checked
    assert item.foreground().color() == QColor(UI["muted"])
    assert "Normalize to peak" in item.toolTip()
    assert dialog._unit_hint.isVisible() and "Normalize to peak" in dialog._unit_hint.text()
    dialog._normalize_check.setChecked(True)
    assert item.checkState() == Qt.CheckState.Checked
    assert item.foreground().color() == QColor(dialog._kept[0]["color"])
    assert item.toolTip() == item.text()
    assert not dialog._unit_hint.isVisible()
    dialog._y_combo.setCurrentIndex(dialog._y_combo.findData("linear"))
    assert [max(line.get_ydata()) for line in _visible_lines(dialog._psd_ax)] == [1., 1.]
    dialog._normalize_check.setChecked(False)
    assert len(_visible_lines(dialog._psd_ax)) == 1
    item.setCheckState(Qt.CheckState.Unchecked)
    assert not dialog._unit_hint.isVisible()
    dialog._normalize_check.setChecked(True)
    assert len(_visible_lines(dialog._psd_ax)) == 1


@pytest.mark.parametrize("a,b", [("ch1", "ch2"), ("a (counts)", "b (counts)")])
def test_matching_unspecified_or_custom_units_overlay_as_is(window, monkeypatch, a, b):
    dialog = _compare(window, monkeypatch, _signal(a), _signal(b, 3))
    dialog._y_combo.setCurrentIndex(dialog._y_combo.findData("linear"))
    kept, current = _visible_lines(dialog._psd_ax)
    assert max(current.get_ydata()) / max(kept.get_ydata()) == pytest.approx(9)


def test_kept_only_axis_follows_first_checked_curve(window, monkeypatch):
    dialog = _compare(window, monkeypatch, _signal("I (nA)"), _signal("I (pA)", 1000))
    dialog._keep_btn.click()
    dialog.set_data(_signal("Voltage (V)"))
    dialog._compute_timer.stop()
    assert dialog._result is None
    assert "nA²/Hz" in dialog._psd_ax.get_ylabel()
    first, second = _visible_lines(dialog._psd_ax)
    assert max(first.get_ydata()) == pytest.approx(max(second.get_ydata()))
    dialog._kept_list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert "pA²/Hz" in dialog._psd_ax.get_ylabel()
    assert len(_visible_lines(dialog._psd_ax)) == 1


def test_psd_export_uses_current_native_unit(window, monkeypatch, tmp_path):
    from gui.components.psd_analyzer import psd_analyzer_dialog as psd

    dialog = _compare(window, monkeypatch, _signal("I (nA)"), _signal("I (pA)", 1000))
    dialog._normalize_check.setChecked(True)
    dialog._y_combo.setCurrentIndex(dialog._y_combo.findData("db"))
    monkeypatch.setattr(QMessageBox, "information", Mock())
    for ext in ("csv", "json", "npy"):
        path = tmp_path / f"spectrum.{ext}"
        monkeypatch.setattr(psd, "choose_export_file", lambda *args: (str(path), ""))
        dialog.export_psd()
    csv = (tmp_path / "spectrum.csv").read_text(encoding="utf-8-sig")
    assert "PSD (pA²/Hz)" in csv and "I (nA)" not in csv
    result = json.loads((tmp_path / "spectrum.json").read_text())
    assert result["metadata"]["parameters"]["unit"] == "pA"
    assert max(result["psd"]) == max(dialog._result["psd"])
    metadata = json.loads((tmp_path / "spectrum_metadata.json").read_text())
    assert metadata["structure"]["units"] == ["Hz", "pA²/Hz"]
    np.testing.assert_array_equal(np.load(tmp_path / "spectrum.npy")["psd"], dialog._result["psd"])


def test_iv_overlay_uses_current_then_first_selected_scales(window, monkeypatch, tmp_path):
    from gui.components.fitter_dialog import simple_fitter

    v = np.linspace(-.5, .5, 101)
    i = 2 * v + .1
    dialog = open_tool(window, monkeypatch, "curve_fit")
    dialog._v_unit.setCurrentText("mV")
    dialog._i_unit.setCurrentText("pA")
    dialog.set_data(DataContext({"Voltage": v * 1e3, "Current": i * 1e3}, 1000, "/tmp/a.csv"))
    dialog._pin_btn.click()
    item = dialog._list.item(0)
    saved_label = item.text()
    dialog._v_unit.setCurrentText("V")
    dialog._i_unit.setCurrentText("nA")
    dialog.set_data(DataContext({"Voltage": v, "Current": i}, 1000, "/tmp/b.csv"))
    ax = dialog._iv_canvas.ax
    _, live, pinned = _visible_lines(ax)
    assert pinned.get_linestyle() == "--"
    assert ax.get_xlabel() == "Voltage (V)" and ax.get_ylabel() == "Current (nA)"
    np.testing.assert_allclose(pinned.get_xdata(), live.get_xdata())
    np.testing.assert_allclose(pinned.get_ydata(), live.get_ydata())
    assert item.text() == saved_label and "2 nS" in saved_label
    dialog._pin_btn.click()
    dialog.set_data(DataContext({"Voltage": np.ones(10), "Current": np.arange(10.)}, 1000))
    assert dialog._last_fit_data is None
    first, second = _visible_lines(ax)
    assert ax.get_xlabel() == "Voltage (mV)" and ax.get_ylabel() == "Current (pA)"
    np.testing.assert_allclose(first.get_xdata(), [-500, 500])
    np.testing.assert_allclose(second.get_xdata(), first.get_xdata())
    np.testing.assert_allclose(second.get_ydata(), first.get_ydata())
    monkeypatch.setattr(simple_fitter, "choose_export_directory", lambda *args: str(tmp_path))
    monkeypatch.setattr(QMessageBox, "information", Mock())
    dialog._export_btn.click()
    for name, header, scale in [("a_1", "Voltage (mV),Current (pA)", 1000),
                                ("b_1", "Voltage (V),Current (nA)", 1)]:
        path = tmp_path / f"{name}.csv"
        assert path.read_text().splitlines()[0] == header
        np.testing.assert_allclose(np.loadtxt(path, skiprows=1, delimiter=","),
                                   np.column_stack((v, i)) * scale, atol=1e-12)


@pytest.mark.parametrize("source,target,power_factor", [
    ("fA", "pA", 1e-6), ("mA", "A", 1e-6), ("uA", "μA", 1.),
    ("µA", "nA", 1e6), ("μV", "mV", 1e-6), ("V", "uV", 1e12),
    ("pS", "nS", 1e-6), ("μS", "mS", 1e-6), ("GOhm", "MΩ", 1e6),
])
def test_psd_power_factor(source, target, power_factor):
    from gui.components.psd_analyzer.psd_analyzer_dialog import _psd_factor
    assert _psd_factor(source, target) == pytest.approx(power_factor, rel=1e-12, abs=0)


def test_mixed_kept_only_rechecks_compatibility_on_selection(window, monkeypatch):
    dialog = _compare(window, monkeypatch, _signal("ch1"), _signal("I (μA)"))
    dialog._keep_btn.click()
    dialog.set_data(_signal("Voltage (V)"))
    dialog._compute_timer.stop()
    first, second = (dialog._kept_list.item(i) for i in range(2))
    assert [line.get_label() for line in _visible_lines(dialog._psd_ax)] == [first.text()]
    assert second.foreground().color() == QColor(UI["muted"])
    first.setCheckState(Qt.CheckState.Unchecked)
    assert [line.get_label() for line in _visible_lines(dialog._psd_ax)] == [second.text()]
    assert second.foreground().color() == QColor(dialog._kept[1]["color"])
    assert not dialog._unit_hint.isVisible()
    second.setCheckState(Qt.CheckState.Unchecked)
    assert not _visible_lines(dialog._psd_ax)
    assert not dialog._unit_hint.isVisible()
