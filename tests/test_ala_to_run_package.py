"""外部转换脚本 tools/ala_to_run_package.py：用一个很小的 by_file 目录检查对应关系（总设计文档 5.5）。"""
import csv
import importlib.util
import json
import os

import numpy as np
import pytest

from core.analysis.exchange import import_package

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
I_KEY = "Raw/Membrane Current"


def load_tool():
    spec = importlib.util.spec_from_file_location("ala_to_run_package", os.path.join(ROOT, "tools", "ala_to_run_package.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(path, header, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def make_by_file(root, fs=1000.0, shift_event_time=0.0):
    """Analysis tree with one epoch [1010, 1910): two events, three sub-events, four fitted segments."""
    by_file = os.path.join(root, "analysis", "by_file", "0001")
    code = os.path.join(root, "analysis", "code")
    os.makedirs(code)
    with open(os.path.join(code, "ala_stage1.py"), "w", encoding="utf-8") as handle:
        handle.write("import os\nP = dict(trim_s=0.2, k_fast_hi=6.0, n_fast=3)\nDEC = 50\n")
    with open(os.path.join(code, "run_all.py"), "w", encoding="utf-8") as handle:
        handle.write("print('run')\n")
    a2, n = 1010, 900
    s, e = np.array([100, 400]), np.array([130, 480])
    s2, e2, parent = np.array([102, 115, 405]), np.array([110, 128, 470]), np.array([0, 0, 1])
    os.makedirs(os.path.join(by_file, "1_events"))
    np.savez(os.path.join(by_file, "1_events", "state.npz"), fs=fs, ep1_s=s, ep1_e=e, ep1_s2=s2, ep1_e2=e2,
             ep1_parent=parent, ep1_meta=np.array([160, a2, n, 1.1, 0.4, 1000], dtype=np.float64))
    np.savez(os.path.join(by_file, "1_events", "traces_clean.npz"), ep1_xc=np.zeros(n, dtype=np.float32),
             ep1_base=np.full(n // 50, 20.0, dtype=np.float32))
    t = lambda sample: round((a2 + sample) / fs + shift_event_time, 6)
    write(os.path.join(by_file, "1_events", "epochs.csv"), ["file", "created", "epoch", "voltage_mV", "t_step_s", "t_start_s", "dur_s", "quality"],
          [["0001", "2026-12-07", 1, 160, 1.0, 1.01, 0.9, "ok"]])
    write(os.path.join(by_file, "1_events", "events.csv"), ["file", "epoch", "voltage_mV", "event", "start_s", "end_s", "dur_ms"],
          [["0001", 1, 160, 1, t(100), t(130), 30.0], ["0001", 1, 160, 2, t(400), t(480), 80.0]])
    write(os.path.join(by_file, "2_features", "events_features.csv"), ["file", "epoch", "voltage_mV", "event", "class", "start_s", "end_s", "dur_ms", "peak_pA"],
          [["0001", 1, 160, 1, "main", t(100), t(130), 30.0, 12.5], ["0001", 1, 160, 2, "low", t(400), t(480), 80.0, 4.0]])
    write(os.path.join(by_file, "2_features", "subevents_features.csv"), ["file", "epoch", "voltage_mV", "event", "sub", "event_class", "start_s", "end_s", "dur_ms"],
          [["0001", 1, 160, 1, 1, "main", round((a2 + 102) / fs, 6), round((a2 + 110) / fs, 6), 8.0],
           ["0001", 1, 160, 1, 2, "main", round((a2 + 115) / fs, 6), round((a2 + 128) / fs, 6), 13.0],
           ["0001", 1, 160, 2, 1, "low", round((a2 + 405) / fs, 6), round((a2 + 470) / fs, 6), 65.0]])
    write(os.path.join(by_file, "3_steps", "events_shape.csv"), ["file", "epoch", "voltage_mV", "event", "class", "class_final", "shape"],
          [["0001", 1, 160, 1, "main", "main", "step"], ["0001", 1, 160, 2, "low", "low", "hw_noise"]])
    write(os.path.join(by_file, "3_steps", "steps.csv"), ["file", "epoch", "voltage_mV", "event", "seg", "start_s", "dur_ms", "mean_pA", "mean_pS", "inside"],
          [["0001", 1, 160, 1, 1, round((a2 + 75) / fs, 6), 25.0, 0.5, 3.1, 0], ["0001", 1, 160, 1, 2, round((a2 + 100) / fs, 6), 30.0, 8.0, 50.0, 1],
           ["0001", 1, 160, 1, 3, round((a2 + 130) / fs, 6), 25.0, 0.4, 2.5, 0], ["0001", 1, 160, 2, 1, round((a2 + 400) / fs, 6), 80.0, 4.0, 25.0, 1]])
    write(os.path.join(by_file, "4_levels", "events_levels.csv"), ["file", "epoch", "voltage_mV", "event", "max_level_plateau"],
          [["0001", 1, 160, 1, "L1"], ["0001", 1, 160, 2, "L0"]])
    write(os.path.join(by_file, "4_levels", "segments_levels.csv"), ["file", "epoch", "voltage_mV", "event", "seg", "start_s", "dur_ms", "mean_pA", "mean_pS", "level", "is_plateau"],
          [["0001", 1, 160, 1, 2, round((a2 + 100) / fs, 6), 30.0, 8.0, 50.0, "L1", 1]])
    write(os.path.join(by_file, "5_classified", "events_classified.csv"), ["file", "epoch", "voltage_mV", "event", "start_s", "end_s", "usable", "family", "top_level", "signal_type", "filter_tier", "shape", "class_final", "flags"],
          [["0001", 1, 160, 1, t(100), t(130), 1, "step", "L1", "台阶型-L1", "", "step", "main", ""],
           ["0001", 1, 160, 2, t(400), t(480), 0, "hw_noise", "", "受硬件影响·噪声", "", "hw_noise", "low", "low_only"]])
    return by_file


def test_conversion_and_import(tmp_path, lda, library):
    tool = load_tool()
    by_file = make_by_file(str(tmp_path))
    out = str(tmp_path / "package")
    summary = tool.convert(by_file, lda["path"], out)
    assert {k: summary[k] for k in ("epochs", "events", "subevents", "segments")} == {"epochs": 1, "events": 2, "subevents": 3, "segments": 4}

    manifest = json.load(open(os.path.join(out, "manifest.json"), encoding="utf-8"))
    assert manifest["execution"]["mode"] == "imported" and manifest["env"] is None
    assert manifest["params"] == {"ala_stage1.P": {"trim_s": 0.2, "k_fast_hi": 6.0, "n_fast": 3}}     # 读出来的，不是执行出来的
    assert [f["path"] for f in manifest["code"]["files"]] == ["code/ala_stage1.py", "code/run_all.py"]

    result = import_package(out, library, ingest_channel="ui")
    assert result["warnings"] == [] and result["reproducible"] is False                               # 没有环境记录
    layers = {item["name"]: item["layer_id"] for item in result["layers"]}
    assert list(layers) == ["epochs", "baseline", "cleaned", "events", "subevents", "segments"]

    _, epochs, _ = library.query_events(layers["epochs"], fields=["quality"])
    assert [(e.start_sample, e.end_sample, e.label, e.features) for e in epochs] == [(1010, 1910, "+160 mV", {"quality": "ok"})]
    _, events, _ = library.query_events(layers["events"], fields=["peak_pA", "shape", "max_level_plateau", "class"])
    assert [(e.start_sample, e.end_sample, e.label, e.source_key) for e in events] == [
        (1110, 1140, "台阶型-L1", "ep1/ev1"), (1410, 1490, "受硬件影响·噪声", "ep1/ev2")]
    assert events[0].features == {"peak_pA": 12.5, "shape": "step", "max_level_plateau": "L1", "class": "main"}
    full = library.get_event(events[0].id)
    assert full.rationale["values"]["family"] == "step" and full.parent_event_id == epochs[0].id
    children, _ = library.event_children(events[0].id)
    assert sorted((c.layer_id, c.start_sample, c.end_sample) for c in children) == sorted([
        (layers["subevents"], 1112, 1120), (layers["subevents"], 1125, 1138),
        (layers["segments"], 1085, 1110), (layers["segments"], 1110, 1140), (layers["segments"], 1140, 1165)])
    _, segments, _ = library.query_events(layers["segments"], fields=["inside", "is_plateau"])
    assert [(s.label, s.features["inside"]) for s in segments] == [(None, 0), ("L1", 1), (None, 0), (None, 1)]
    baseline = library.layer_array(layers["baseline"])
    assert [(a, b, len(v)) for a, b, v in baseline] == [(1010, 50, 18)]
    assert [(a, b, len(v)) for a, b, v in library.layer_array(layers["cleaned"])] == [(1010, 1, 900)]


def test_mismatch_between_csv_and_state_aborts(tmp_path, lda):
    tool = load_tool()
    by_file = make_by_file(str(tmp_path), shift_event_time=0.002)        # CSV 时间整体错开 2 个采样点
    with pytest.raises(SystemExit) as caught:
        tool.convert(by_file, lda["path"], str(tmp_path / "package"))
    assert "CSV time does not match state.npz" in str(caught.value)


def test_recording_with_gaps_is_refused(tmp_path, write_lda):
    tool = load_tool()
    gappy = write_lda(tmp_path / "gappy.tdms", gaps=[[600, 40]])
    with pytest.raises(SystemExit) as caught:
        tool.convert(make_by_file(str(tmp_path)), gappy["path"], str(tmp_path / "package"))
    assert "gaps" in str(caught.value)


def test_recorded_path_option(tmp_path, lda, capsys):
    tool = load_tool()
    out = str(tmp_path / "package")
    assert tool.main([make_by_file(str(tmp_path)), lda["path"], out, "--title", "t", "--recorded-path", "/Volumes/T7/x.tdms"]) == 0
    manifest = json.load(open(os.path.join(out, "manifest.json"), encoding="utf-8"))
    assert manifest["dataset"]["path"] == "/Volumes/T7/x.tdms" and manifest["title"] == "t"
    assert json.loads(capsys.readouterr().out)["events"] == 2
