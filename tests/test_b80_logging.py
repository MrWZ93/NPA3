"""Privacy checks for processing and loader diagnostics, including DEBUG."""
import ast
import logging
from pathlib import Path

import numpy as np

from core.data_processor import FileDataProcessor
from gui.components.psd_analyzer import psd_worker


def test_csv_and_processing_logs_are_private(tmp_path, caplog, capsys):
    path = tmp_path / "PrivateFile.csv"
    processor = FileDataProcessor()
    with caplog.at_level(logging.DEBUG):
        for content in (
            "Model,PrivateScope\nTraceName,PrivateChannel,B\nHResolution,0.001\n"
            "HUnit,s\n,98273.25,2\n,3,4\n,5,6\n",
            "# Sampling rate 87654 Hz\nTime,PrivateChannel,PrivateEmpty\n"
            "0,98273.25,x\n0.001,3,y\n0.002,5,z\n",
        ):
            path.write_text(content)
            ok, data, info = processor.load_file(str(path))
            assert ok and "PrivateChannel" in data, info
        processor.sampling_rate = 1000
        processor._update_processors_sampling_rate()
        processor.current_data = {"Time": np.arange(1000) / 1000,
                                  "PrivateChannel": np.full(1000, 98273.25)}
        for operation, params in (("trim", {"end_time": 0.753}),
                                  ("baseline", {"first_n_seconds": 0.5})):
            ok, _, msg = processor.process_data(operation, params, processor.current_data["Time"])
            assert ok, msg
    output = capsys.readouterr()
    diagnostics = caplog.text + output.out + output.err
    for marker in (str(tmp_path), "Private", "98273", "87654", "0.753"):
        assert marker not in diagnostics
    assert any(r.name == "core.load_oscilloscope_csv" for r in caplog.records)


def test_psd_exception_logs_only_type(monkeypatch, caplog, capsys, tmp_path):
    def fail(*args, **kwargs):
        raise ValueError(f"{tmp_path}/PrivateChannel 98273.25")

    monkeypatch.setattr(psd_worker, "compute_psd", fail)
    psd_worker.PSDWorker([], 1000, 256, "hann", 0, False).run()
    output = capsys.readouterr()
    diagnostics = caplog.text + output.out + output.err
    for marker in (str(tmp_path), "PrivateChannel", "98273", "Traceback"):
        assert marker not in diagnostics
    assert "ValueError" in caplog.text
    assert all(r.exc_info is None for r in caplog.records)


def test_invalid_scope_channel_is_rejected_privately(caplog, capsys):
    from core.load_oscilloscope_csv import self_validation

    # Object arrays can have extrema even when the samples are nonnumeric.
    samples = np.array(["PrivateSample"], dtype=object)
    assert not self_validation({"PrivateChannel": samples}, (1, 1), np.array([0.0]))
    output = capsys.readouterr()
    assert "Private" not in caplog.text + output.out + output.err
    assert "ValueError" in caplog.text


def test_workbench_plot_failures_log_only_type(monkeypatch, caplog, capsys):
    from types import SimpleNamespace
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import RendererAgg
    from gui.components.spikes_detector.layer_artists import LaneCollection
    from gui.components.spikes_detector.trace_panel import TracePanel

    def fail():
        raise ValueError("PrivatePath/PrivateSignal")

    panel = SimpleNamespace(_apply_auto_y=fail, view_changed=SimpleNamespace(emit=lambda: None))
    TracePanel._on_xlim_changed(panel, None)
    lane = LaneCollection(SimpleNamespace(color="blue"), 0, None, None)
    monkeypatch.setattr(lane, "refresh_for_view", fail)
    lane.set_figure(Figure())
    lane.draw(RendererAgg(32, 32, 72))
    output = capsys.readouterr()
    assert "Private" not in caplog.text + output.out + output.err
    assert {r.name.split(".")[-1] for r in caplog.records if "ValueError" in r.message} == {
        "layer_artists", "trace_panel"}


def test_no_direct_console_diagnostics():
    root = Path(__file__).resolve().parents[1]
    paths = [root / "main.py"]
    for package in ("core", "gui", "utils"):
        paths.extend((root / package).rglob("*.py"))
    # Issue #8: A owns both legacy Spikes and the new workbench.
    # B excludes only gui/components/spikes_detector/ and its descendants.
    spikes = root / "gui/components/spikes_detector"
    violations = []
    for path in paths:
        if spikes in path.parents:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                if name in {"print", "print_exc"}:
                    violations.append(f"{path.relative_to(root)}:{node.lineno}")
    assert not violations, violations
