"""The wire format remains v1, while the entire UI chain uses enum members."""
from enum import Enum
from unittest.mock import Mock

import numpy as np
from PyQt6.QtWidgets import QInputDialog

from tests.test_b4_navigation import window


def test_operation_buttons_use_enum(window):
    from gui.process_controls import OPERATIONS
    for label, _, op in OPERATIONS:
        window.processing_tab.operation_buttons[label].click()
        assert isinstance(op, Enum)
        assert window.processing_tab.current_operation is op


def test_v1_preset_rebinds_rate_replays_and_roundtrips(window, wait_for_background, monkeypatch):
    from core.data_processor import FileDataProcessor
    from core.processing_chain import run_chain
    source = {"Current": np.sin(np.arange(4096.) / 2)}
    window._apply_timeseries("/tmp/synthetic.csv", source, {}, False)
    window.viz_controls_tab.sampling_rate_input.setValue(24000)
    steps = [dict(operation="裁切", params=dict(start_time=.01, end_time=.1)),
             dict(operation="低通滤波", params=dict(cutoff_hz=1000))]
    preset = {"version": 1, "steps": steps}
    expected, _ = run_chain(source, steps, 24000)
    window.config_manager.config["process_presets"] = {"old": preset}
    original = FileDataProcessor.process_data
    dispatch = []

    def observe(self, operation, *args):
        dispatch.append(operation)
        return original(self, operation, *args)

    monkeypatch.setattr(FileDataProcessor, "process_data", observe)
    assert window.apply_processing_preset("old")
    wait_for_background(window)
    assert len(dispatch) == 2 and all(isinstance(op, Enum) for op in dispatch)
    assert [s["operation"] for s in window.processing_steps] == dispatch
    assert all(s["params"]["sampling_rate"] == 24000 for s in window.processing_steps)
    for k, values in expected.items():
        assert values.tobytes() == window.processed_data[k].tobytes()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a: ("copy", True))
    window.save_processing_preset()
    assert window._presets()["copy"] == preset


def test_v1_keys_and_legacy_aliases():
    from core.processing_ops import ProcessingOp
    from gui.process_controls import OPERATIONS
    keys = ["裁切", "低通滤波", "高通滤波", "AC_Notch_Filter", "Combo_Filter", "基线校正", "Conductance"]
    assert [op.v1_key for _, _, op in OPERATIONS] == keys
    for key, (_, _, op) in zip(keys, OPERATIONS):
        assert ProcessingOp(key) is ProcessingOp(op.value) is op
    for first, second in [("Combo_Filter", "组合滤波"), ("Harmonic_Fit", "工频谐波拟合"),
                          ("陷波滤波", "交流电去噪")]:
        assert ProcessingOp(first) is ProcessingOp(second)


def test_invalid_preset_is_not_dispatched(window, monkeypatch):
    replay = Mock()
    monkeypatch.setattr(window, "_replay", replay)
    for op in ("bad key", [], None):
        window.config_manager.config["process_presets"] = {
            "bad": {"version": 1, "steps": [{"operation": op, "params": {}}]}}
        assert window.apply_processing_preset("bad") is False
    replay.assert_not_called()
