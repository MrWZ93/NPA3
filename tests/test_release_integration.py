"""Two generations through the GUI save path, with an independent numerical oracle."""
import hashlib
import json

import h5py
import numpy as np
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from core import APP_STAGE
from core.version_info import current_version
from core.processing_chain import replay_saved_h5
from core.processing_ops import ProcessingOp
from tests.test_b4_navigation import window
from tests.test_b76_calibration import verified_load


def test_calibrate_fill_shift_conductance_and_resave(window, tmp_path, monkeypatch, wait_for_background):
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    source = tmp_path / "raw.h5"
    x = np.arange(128.)
    t = 2 + x / 1024  # An absolute clock catches accidental regeneration from zero.
    raw = {"Z_I": .2 + np.sin(x) / 20, "time": t, "A_V": 1 + x / 256, "Ref": x ** 2}
    with h5py.File(source, "w", track_order=True) as h:
        h.attrs["sampling_rate"] = 1024
        for name, unit in zip(raw, ("V", "s", "V", "mV")):
            h.create_dataset(name, data=raw[name]).attrs["unit_string"] = unit
        assert list(h) == list(raw)
    verified_load(window, source)
    window.set_channel_calibration({"Z_I": dict(gain=10, unit="nA"), "A_V": dict(gain=.1, unit="V")})

    steps = [
        dict(operation=ProcessingOp.TRIM, params=dict(
            trim_mode="negative", negative_strategy="smart_fill", channel="Z_I",
            fill_seed=831, start_time=t[30], end_time=t[39])),
        dict(operation=ProcessingOp.TRIM, params=dict(
            trim_mode="negative", negative_strategy="delete_shift", start_time=t[60], end_time=t[67])),
        dict(operation=ProcessingOp.CONDUCTANCE, params=dict(
            current_channel="Z_I", voltage_channel="A_V", voltage_source="channel",
            current_scale=1e-9, voltage_scale=1.)),
    ]
    current = raw["Z_I"] * 10
    before, after = current[20:30], current[40:50]
    current[30:40] = np.random.RandomState(831).normal(
        (before.mean() + after.mean()) / 2, (before.std() + after.std()) / 2, 10)
    keep = (t < t[60]) | (t > t[67])
    shifted = t[keep].copy()
    shifted[shifted > t[67]] -= 8 / 1024
    expected = {"Z_I": current[keep], "A_V": raw["A_V"][keep] * .1,
                "Ref": raw["Ref"][keep], "time": shifted}
    expected["Conductance (nS)"] = expected["Z_I"] * 1e-9 / expected["A_V"] * 1e9
    units = {"Z_I": "nA", "A_V": "V", "Ref": "mV", "time": "s", "Conductance (nS)": "nS"}
    gains = {"Z_I": 10, "A_V": .1}
    parent = None
    operations = ["裁切", "裁切", "Conductance"]

    for generation in (1, 2):
        if generation == 2:
            steps = [dict(operation=ProcessingOp.TRIM, params=dict(
                trim_mode="positive", start_time=t[12], end_time=t[99]))]
            operations = ["裁切"]
            crop = (shifted >= t[12]) & (shifted <= t[99])
            expected = {name: values[crop] for name, values in expected.items()}

        assert window._replay(steps)
        wait_for_background(window)
        target = tmp_path / f"generation{generation}.h5"
        window.processing_tab.filename_input.setText(target.stem)
        window.save_processed_data()
        QMessageBox.warning.assert_not_called()
        ctx = verified_load(window, target)
        replay = replay_saved_h5(source, target)
        with h5py.File(target) as h:
            assert set(h) == set(replay) == set(expected)
            assert np.all(np.diff(h["time"][:]) > 0)
            for name, values in expected.items():
                ds = h[name]
                assert ds.attrs["unit_string"] == units[name]
                assert ds.attrs.get("unit_source") == ("user" if name in gains else "file"), (generation, name)
                assert ds.attrs.get("calibration_gain") == gains.get(name)
                if name in gains:
                    assert ds.attrs["raw_unit"] == "V"
                reopened = window.data_processor.current_data[name]
                for samples in (ds[:], reopened, replay[name]):
                    assert samples.dtype == values.dtype and samples.shape == values.shape
                    assert samples.tobytes() == values.tobytes(), name
                if name != "time":
                    assert ctx.channels[name].unit == units[name]
                    assert ctx.data[name].tobytes() == values.tobytes(), name

            assert h.attrs["npa_version"] == current_version().display
            assert h.attrs["npa_commit"] == (current_version().commit or "")
            assert h.attrs["npa_stage"] == APP_STAGE
            assert h.attrs["source_file"] == source.name
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            assert h.attrs["source_sha256"] == digest
            history = json.loads(h.attrs["processing_json"])
            assert history["parent"] == parent
            assert [s["operation"] for s in history["steps"]] == operations
            assert [s["params"] for s in history["steps"]] == [s["params"] for s in steps]
            if generation == 1:
                assert history["calibration"] == {
                    k: dict(gain=g, unit=units[k], raw_unit="V") for k, g in gains.items()}
            else:
                assert not history.get("calibration")
            parent = dict(source_file=source.name, source_sha256=digest,
                          npa_version=current_version().display, processing=history)
        source = target
