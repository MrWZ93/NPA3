"""B7 independent reference checks, with fixed synthetic samples only."""
import math
from types import SimpleNamespace

import numpy as np
import pytest
from matplotlib.figure import Figure
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox
from scipy.special import ndtr

from core.data_context import DataContext
from core.processing_chain import run_chain
from gui.components.fitter_dialog.simple_fitter import SimpleFitterDialog, calculate_pore_diameter
from gui.components.histogram.fitting_manager import FittingManager
from gui.components.histogram.state_label.hmm_engine import HMMStateAnalyzer
from gui.components.psd_analyzer.psd_core import compute_psd


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("kind", ["low", "high", "notch"])
def test_impulse_response(kind):
    # Forward/reverse filtering squares the one-pass magnitude. For Butterworth
    # use the bilinear prewarp. Centering the notch at fs/4 makes the two
    # half-power edges symmetric, separated by f0/Q. No design calls as oracle.
    fs = 12000
    impulse = np.zeros(fs)
    impulse[fs // 2] = 1
    if kind == "notch":
        operation = "AC_Notch_Filter"
        params = dict(power_frequency=3000, quality_factor=30, remove_harmonics=False)
        bins = [1000, 2950, 3000, 3050, 5000]
        w = np.pi * np.array(bins) / fs
        # At fs/4 the transfer function is cos(2w)/(cos(2w)+j beta sin(2w)).
        expected = 1 / (1 + (np.tan(np.pi * 100 / fs) * np.tan(2 * w)) ** 2)
    else:
        operation = {"low": "低通滤波", "high": "高通滤波"}[kind]
        params = dict(cutoff_hz=1500, order=4)
        bins = [500, 1500, 3500]
        ratio = np.tan(np.pi * np.array(bins) / fs) / np.tan(np.pi * 1500 / fs)
        expected = 1 / (1 + ratio ** (8 if kind == "low" else -8))
    result, _ = run_chain({"X": impulse}, [dict(operation=operation, params=params)], fs)
    gain = np.abs(np.fft.rfft(result["X"]))[bins]
    # 6000 samples on either side, even the notch tail decays by exp(-157).
    # Allow double precision roundoff scaled by transform length, including null.
    np.testing.assert_allclose(gain, expected, rtol=0, atol=fs * np.finfo(float).eps)


def test_default_welch_sine():
    # Integer periods in each Hann segment: zero mean, A²/2 integrated power.
    # Exact peak bin, 50% overlap. Budget eps*N for sine argument rounding.
    n, fs, segment = 262144, 8192, 8192
    x = 2.5 * np.sin(2 * np.pi * 512 * np.arange(n) / fs)
    f, p, count = compute_psd(x, fs, segment)
    assert count == 63
    assert f[p.argmax()] == 512
    power = p.sum() * (f[1] - f[0])
    assert power == pytest.approx(x.var(), rel=n * np.finfo(float).eps)
    assert power == pytest.approx(2.5**2 / 2, rel=n * np.finfo(float).eps)
    # Periodic Hann distributes power in 1:4:1 proportions for a bin tone.
    assert p.max() * (f[1] - f[0]) == pytest.approx(2.5**2 / 3, rel=n * np.finfo(float).eps)


def test_default_welch_white_floor():
    # One-sided white density away from DC/Nyquist. Each independent Gaussian
    # periodogram bin has CV=1. Use every third bin (disjoint Hann triples),
    # and count only non-overlapping segments for a conservative 4-SE limit.
    n, fs, segment, sigma = 262144, 8192, 8192, 0.4
    x = np.random.default_rng(71).normal(0, sigma, n)
    _, p, _ = compute_psd(x, fs, segment)
    bins = p[2:-1:3]
    assert bins.mean() == pytest.approx(2 * sigma**2 / fs, rel=4 / np.sqrt(len(bins) * (n // segment)))


def test_histogram_gaussian(app):
    n, mu, sigma = 100000, -1.2, 0.3
    samples = np.random.default_rng(29).normal(mu, sigma, n)
    edges = np.linspace(mu - 6 * sigma, mu + 6 * sigma, 601)
    centers = (edges[1:] + edges[:-1]) / 2
    canvas = SimpleNamespace(histogram_data=samples, hist_bin_centers=centers,
                             hist_counts=np.histogram(samples, edges)[0],
                             ax=Figure().subplots(), draw=lambda: None)
    manager = FittingManager(canvas)
    manager.fit_gaussian_to_selected_region(edges[0], edges[-1])
    (fit,) = manager.gaussian_fits
    # Independent delta-method SE for unweighted LS on multinomial counts.
    # J = derivatives of expected midpoint counts wrt amplitude, mu and sigma.
    # B = linear response to count noise, Cov(counts)=N(diag(p)-p p^T).
    z = (centers - mu) / sigma
    shape = np.exp(-z**2 / 2)
    height = n * np.diff(edges)[0] / (sigma * np.sqrt(2 * np.pi))
    jac = np.column_stack([shape, height * shape * z / sigma, height * shape * z**2 / sigma])
    b = np.linalg.solve(np.einsum("ni,nj->ij", jac, jac), jac.T)
    prob = np.diff(ndtr((edges - mu) / sigma))
    se = np.sqrt(n * ((b**2 * prob).sum(axis=1) - (b * prob).sum(axis=1)**2))
    # Include first-order midpoint bias from finite bin width, plus 4 SE.
    bias = (b * (n * prob - height * shape)).sum(axis=1)
    errors = np.abs(fit["popt"] - [height, mu, sigma])
    assert np.all(errors <= 4 * se + np.abs(bias)), (errors, se, bias)


@pytest.mark.parametrize("snr", [
    6, 4, 3,
    pytest.param(2, marks=pytest.mark.xfail(
        strict=True, raises=AssertionError,
        reason="B7 finding: extra transitions at Δ/σ=2 (σ = Gaussian noise SD), 10 kHz, "
               "two alternating levels, six 200-sample segments, seed 17. "
               "One synthetic realization, not a universal threshold.")),
])
def test_hmm_staircase(snr):
    # Δ/σ = level separation / Gaussian noise SD. 10 kHz, two alternating
    # levels, six 200-sample segments, seed 17. This single synthetic trace
    # gives an empirical failure case, not a universal SNR threshold.
    truth = np.repeat([1., 2., 1., 2., 1., 2.], 200)
    x = truth + np.random.default_rng(17).normal(size=len(truth)) / snr
    params = HMMStateAnalyzer.auto_guess_parameters(x)
    decoded = HMMStateAnalyzer.decode_states(x, params, sampling_rate=10000, expected_dwell_ms=20)
    jumps = np.flatnonzero(np.diff(decoded["path"])) + 1
    # Require all five edges with no extras, within one sample (0.1 ms).
    # Compare decoded plateau medians to truth within 4 oracle mean SEs
    # (600 samples/state), a target for recovery, not a CI after segmentation.
    levels = np.median(decoded["fitted_trace"].reshape(6, 200), axis=1)
    error = np.abs(levels - truth[::200])
    assert jumps.size == 5, (jumps.tolist(), error)
    assert np.max(np.abs(jumps - np.arange(200, 1200, 200))) <= 1
    assert error.max() <= 4 / (snr * np.sqrt(600))


@pytest.mark.parametrize("v_unit,v_factor", [("V", 1), ("mV", 1000)])
@pytest.mark.parametrize("i_unit,i_factor", [("nA", 1), ("pA", 1000), ("μA", 0.001)])
def test_iv_units(app, v_unit, v_factor, i_unit, i_factor):
    # Synthetic V and nA, so slope in nS. Symmetric voltages give independent
    # OLS slope and intercept SEs sigma/sqrt(sum(V²)) and sigma/sqrt(N).
    v = np.linspace(-0.2, 0.2, 1001)
    sigma = 0.02
    i = 7.5 * v - 0.13 + np.random.default_rng(41).normal(0, sigma, v.size)
    dialog = SimpleFitterDialog()
    try:
        dialog._v_gain.setValue(1)
        dialog._inv_i.setChecked(False)
        dialog._inv_v.setChecked(False)
        dialog._v_unit.setCurrentText(v_unit)
        dialog._i_unit.setCurrentText(i_unit)
        dialog.set_data(DataContext({"Voltage": v * v_factor, "Current": i * i_factor}, 1000))
        fit = dialog._last_fit_data
        assert (fit["v_unit"], fit["i_unit"]) == (v_unit, i_unit)
        # Two scale operations plus rounding of decimal factors.
        np.testing.assert_allclose(fit["v_fit"], v, rtol=4 * np.finfo(float).eps, atol=0)
        np.testing.assert_allclose(fit["i_fit"], i, rtol=4 * np.finfo(float).eps, atol=0)
        g, offset = fit["popt"]
        assert abs(g - 7.5) <= 4 * sigma / np.linalg.norm(v)
        assert abs(offset + 0.13) <= 4 * sigma / np.sqrt(v.size)
    finally:
        dialog.close()


@pytest.mark.parametrize("unit,factor", [("pA", 1000), ("μA", 0.001)])
def test_iv_report_equivalent_unit(app, unit, factor):
    # 1 nS = 1 nA/V exactly. The printed nS number may omit the equivalent
    # unit, but cannot also be expressed as the same number of pA/V or μA/V.
    dialog = SimpleFitterDialog()
    try:
        v = np.linspace(-0.1, 0.1, 51)
        dialog._v_gain.setValue(1)
        dialog._v_unit.setCurrentText("V")
        dialog._i_unit.setCurrentText(unit)
        dialog.set_data(DataContext({"Voltage": v, "Current": (2 * v + 0.1) * factor}, 1000))
        line = next(s for s in dialog._last_result_text.splitlines() if s.strip().startswith("G "))
        assert not ("nS" in line and f"({unit}/V)" in line), line
    finally:
        dialog.close()


@pytest.mark.parametrize("vu,vf", [("V", 1), ("mV", 1000)])
@pytest.mark.parametrize("iu,cf", [("nA", 1), ("pA", 1000), ("μA", 0.001)])
def test_iv_display_copy_and_export(app, tmp_path, monkeypatch, vu, vf, iu, cf):
    from gui.components.fitter_dialog import simple_fitter

    # Exact line in V and nA. Check rendered precision independently of
    # fitted parameters, and check every exported value in its header unit.
    v = np.linspace(-0.1, 0.1, 51)
    i = 2 * v + 0.1
    copied = []
    monkeypatch.setattr(simple_fitter, "copy_text_to_clipboard", copied.append)
    monkeypatch.setattr(simple_fitter, "choose_export_directory", lambda *args: str(tmp_path))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    dialog = SimpleFitterDialog()
    try:
        dialog._v_gain.setValue(1)
        dialog._v_unit.setCurrentText(vu)
        dialog._i_unit.setCurrentText(iu)
        dialog.set_data(DataContext({"Voltage": v * vf, "Current": i * cf}, 1000, "test.csv"))
        assert dialog._value_labels["g"].text() == "2"
        assert any(label.text() == "nS" for label in dialog.findChildren(QLabel))
        assert f"offset {0.1 * cf:.4g} {iu}" in dialog._quality_lbl.text()
        dialog._copy_btn.click()
        (report,) = copied
        slope, intercept = [s.split(":", 1)[1].split() for s in report.splitlines()
                            if s.strip().startswith(("G ", "b "))]
        assert slope[0] == "2" and slope[3:] == ["nS"]
        assert intercept[0] == f"{0.1 * cf:.5g}" and intercept[3:] == [iu]
        dialog._pin_btn.click()
        item = dialog._list.item(0)
        assert "2 nS" in item.text() and report in item.toolTip()
        dialog._export_btn.click()
        path = tmp_path / "test_1.csv"
        assert path.read_text().splitlines()[0] == f"Voltage ({vu}),Current ({iu})"
        exported = np.loadtxt(path, skiprows=1, delimiter=",")
        # Display-unit round trip is just two multiplies/divides.
        np.testing.assert_allclose(exported, np.column_stack((v * vf, i * cf)),
                                   rtol=4 * np.finfo(float).eps, atol=0)
    finally:
        dialog.close()


@pytest.mark.parametrize("r,kappa,degrees", [(1, 1, 45), (2, 1, 45), (1, 4, 45), (1, 1, 30)])
def test_pore_documented_units(r, kappa, degrees):
    # The default model, Perry (2016), Eq. (3),
    # includes one-sided access resistance. SI resistance in ohms,
    # conductivity S/m, exact special-angle tangents. Allow rounding of the
    # conversions, tangent and divisions (16 double-precision epsilons).
    tangent = {45: 1, 30: 1 / math.sqrt(3)}[degrees]
    meters = 2 * (1 / (math.pi * tangent) + 1 / 4) / (kappa * r * 1e9)
    assert calculate_pore_diameter(r, kappa, degrees) == pytest.approx(
        meters * 1e9, rel=16 * np.finfo(float).eps, abs=0)


def test_pore_known_answer():
    from gui.components.fitter_dialog.simple_fitter import calculate_empirical_pore_diameter

    assert calculate_empirical_pore_diameter(1, 10.5, 5) == pytest.approx(
        1.3860185324, rel=1e-9, abs=0)
    assert calculate_pore_diameter(1, 10.5, 5) == pytest.approx(
        0.7406283138, rel=1e-9, abs=0)


@pytest.mark.parametrize("radius_nm,kappa,degrees", [(2, 10.5, 5), (50, 2, 12), (8, 15, 35)])
def test_pore_round_trip(radius_nm, kappa, degrees):
    radius_m = radius_nm * 1e-9
    cone = 1 / (kappa * math.pi * radius_m * math.tan(math.radians(degrees)))
    access = 1 / (4 * kappa * radius_m)
    assert calculate_pore_diameter((cone + access) / 1e9, kappa, degrees) == pytest.approx(
        2 * radius_nm, rel=16 * np.finfo(float).eps, abs=0)


@pytest.mark.parametrize("g", [1, -2, 0, np.nan, np.inf, -np.inf])
@pytest.mark.parametrize("model", ["Perry 2016 (truncated cone + access)", "Empirical (small pores)"])
def test_pore_fit_report(app, monkeypatch, g, model):
    from gui.components.fitter_dialog import simple_fitter

    dialog = SimpleFitterDialog()
    try:
        v = np.linspace(-0.1, 0.1, 51)
        dialog._v_gain.setValue(1)
        dialog._v_unit.setCurrentText("V")
        dialog._i_unit.setCurrentText("nA")
        dialog._kappa.setValue(10.5)
        dialog._theta.setValue(5)
        dialog._pore_model.setCurrentText(model)
        if g == 0 or not np.isfinite(g):
            # Force exact zero or an invalid optimizer result, independent of rounding.
            monkeypatch.setattr(simple_fitter.optimize, "curve_fit",
                                lambda *args: (np.array([g, 0]), np.eye(2)))
        i = g * v + 0.1 if np.isfinite(g) else v
        dialog.set_data(DataContext({"Voltage": v, "Current": i}, 1000))
        values = {k: label.text() for k, label in dialog._value_labels.items()}
        report = dialog._last_result_text
        if g == 0:
            assert dialog._quality_lbl.text() == "Fitted conductance is zero; resistance is undefined."
            assert values["d"] == "—" and not report
            return
        if not np.isfinite(g):
            assert values["g"] == values["r"] == values["d"] == "n/a"
            assert dialog._quality_lbl.text() == "Fitted conductance is non-finite."
            assert not dialog._copy_btn.isEnabled()
            assert not report
            return
        assert dialog._copy_btn.isEnabled()
        assert model in report
        if g == 1 and model == "Empirical (small pores)":
            assert values["d"] == "1.39"
            assert "Diameter (estimate): 1.39 nm" in report
            assert "Radius (estimate): 0.69 nm" in report
            assert "empirical coefficient for small pores" in report
            assert "Perry" not in report
            return
        if g == 1:
            assert values["d"] == "0.74"
            assert "Diameter (estimate): 0.74 nm" in report
            assert "Radius (estimate): 0.37 nm" in report
            assert "Perry 2016" in report and "may be inaccurate" in report
            assert "low ionic strength" in report
            return
        assert values["d"] == "n/a"
        assert "Diameter (estimate): n/a" in report and "Radius (estimate): n/a" in report
        assert values["g"] == "-2" and values["r"] == "-0.5"
        assert "negative conductance" in report and "-0.5 GΩ" in report
        assert any(line.strip().startswith("G ") and ": -2 " in line for line in report.splitlines())
    finally:
        dialog.close()


def test_pore_angle_label(app):
    dialog = SimpleFitterDialog()
    try:
        theta = dialog._theta
        label = theta.parentWidget().layout().labelForField(theta)
        assert label.text() == "Inner half-cone angle θ"
        assert "outer angle" in theta.toolTip() and "Perry 2016" in theta.toolTip()
    finally:
        dialog.close()


def test_pore_model_switch_and_persistence(app, monkeypatch):
    from gui.components.fitter_dialog import simple_fitter

    perry = "Perry 2016 (truncated cone + access)"
    empirical = "Empirical (small pores)"
    dialog = SimpleFitterDialog()
    try:
        assert dialog._pore_model.currentText() == perry
        dialog._v_gain.setValue(1)
        dialog._v_unit.setCurrentText("V")
        dialog._i_unit.setCurrentText("nA")
        v = np.linspace(-0.1, 0.1, 51)
        dialog.set_data(DataContext({"Voltage": v, "Current": v + 0.1}, 1000))
        assert dialog._value_labels["d"].text() == "0.74"
        assert perry in dialog._last_result_text
        assert "1/4" in dialog._pore_formula.text()
        assert "Perry" in dialog._pore_formula.toolTip()
        dialog._pin_iv_curve()

        monkeypatch.setattr(simple_fitter.optimize, "curve_fit",
                            lambda *a, **kw: pytest.fail("model changes must reuse the fit"))
        dialog._pore_model.setCurrentText(empirical)
        assert dialog._value_labels["d"].text() == "1.39"
        assert empirical in dialog._last_result_text
        assert "D = 4/(κRπ tanθ)" in dialog._last_result_text
        assert "D = 4/(κRπ tanθ)" in dialog._pore_formula.text()
        assert "empirical coefficient for small pores" in dialog._pore_formula.toolTip()
        assert "Perry" not in dialog._theta.toolTip()
        assert perry in dialog._list.item(0).toolTip()
        assert "Diameter (estimate): 0.74 nm" in dialog._list.item(0).toolTip()
        dialog._pin_iv_curve()
        assert empirical in dialog._list.item(1).toolTip()
    finally:
        dialog.close()

    reopened = SimpleFitterDialog()
    try:
        assert reopened._pore_model.currentText() == empirical
        assert "D = 4/(κRπ tanθ)" in reopened._pore_formula.text()
        reopened._pore_model.setCurrentText(perry)
        assert "Perry" in reopened._pore_formula.toolTip()
    finally:
        reopened.close()
