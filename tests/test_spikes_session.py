"""Spikes Detector 的会话状态（不需要 Qt）：范围、图层、活动图层、选中、表格顺序、导出。"""
import csv

import numpy as np
import pytest

from core.analysis import lda_file
from core.analysis.exchange import import_package
from gui.components.spikes_detector.session import LANE_COLORS, Range, Session

I_KEY = "Raw/Membrane Current"


@pytest.fixture
def session(imported, lda):
    library = imported["library"]
    dataset = library.get_dataset(imported["result"]["dataset"])
    s = Session(library)
    s.open_dataset(dataset, lda["path"], I_KEY, lda_file.read_slice(lda["path"], I_KEY, 0, lda["n"]),
                   lda_file.command_epochs(lda["path"]))
    return s


def test_open_dataset(session, imported, lda):
    assert session.linked and session.unit == "pA" and session.sample_rate == 1000.0 and session.n_samples == 4000
    assert session.default_channel() == I_KEY and len(session.values) == 4000
    assert [(r.kind, r.start, r.end) for r in session.ranges] == [
        ("whole", 0, 4000), ("epoch", 0, 1000), ("epoch", 1000, 2000), ("epoch", 2000, 3000), ("epoch", 3000, 4000)]
    assert session.ranges[0].label == "Whole recording · 4.0 s"
    assert session.ranges[2].label == "Epoch 2 · +160 mV · 1.0–2.0 s" and session.ranges[3].label.startswith("Epoch 3 · -120 mV")
    assert [run.title for run in session.runs] == ["test run"]
    run = session.runs[0]
    assert run.subtitle == "external · pytest" and "What changed: first version" in run.tooltip()
    assert [(l.name, l.storage, l.n_events) for l in run.layers] == [
        ("epochs", "interval", 2), ("baseline", "array", None), ("events", "interval", 3), ("subevents", "interval", 3)]
    assert [l.color for l in run.layers if l.storage == "interval"] == list(LANE_COLORS[:3])
    assert not any(l.visible for l in session.all_layers()) and session.guide_state() == "no_layers_shown"


@pytest.mark.parametrize("count, width", [(400, 1), (400, 2), (5000, 1), (501, 2), (501, 8), (500, 8)])
def test_epoch_list_limit(library, write_lda, tmp_path, count, width):
    lda = write_lda(tmp_path / "epochs.tdms", n=count * width)
    epochs = [(i * width, (i + 1) * width, float(i)) for i in range(count)]
    s = Session(library)
    s.open_dataset(library.register_dataset(lda["path"]), lda["path"], I_KEY, lda["raw"][I_KEY], epochs)
    assert s.epochs == epochs
    if count == 500:
        assert len(s.ranges) == 501
        assert s.ranges[-1] == Range("Epoch 500 · +499 mV · 4.0–4.0 s", 3992, 4000, "epoch")
        return
    assert len(s.ranges) == 1
    assert s.range_index == 0 and s.range.kind == "whole"
    if width <= 2:
        assert s.range.note == "The command voltage changes continuously (sweep), so voltage epochs are not listed."
    else:
        assert s.range.note == "501 voltage epochs are too many to list; only the whole recording is shown."
    for delta in (1, -1):
        s.step_range(delta)
        assert s.range_index == 0


def test_epoch_ranges_leave_out_the_transient(imported, lda):
    library = imported["library"]
    s = Session(library)
    s.open_dataset(library.get_dataset(imported["result"]["dataset"]), lda["path"], I_KEY,
                   lda_file.read_slice(lda["path"], I_KEY, 0, lda["n"]), lda_file.command_epochs(lda["path"]),
                   settles=[0, 50, 9999, 0])
    assert [(r.start, r.end, r.skipped) for r in s.ranges] == [
        (0, 4000, 0), (0, 1000, 0), (1050, 2000, 50), (2500, 3000, 500), (3000, 4000, 0)]     # 最多跳过半段
    assert s.ranges[2].label == "Epoch 2 · +160 mV · 1.1–2.0 s"
    assert s.ranges[0].note == "Everything in the file, including the transients after voltage steps."
    assert s.ranges[1].note == ""
    assert s.ranges[2].note == ("Starts 50 ms after the voltage step: the capacitive transient is left out. "
                                "Choose Whole recording to see it.")
    assert s.range_containing(1100, 1200) == 2 and s.range_containing(1010, 1020) == 0        # 落在瞬变里的归整条记录


def test_default_active_prefers_shown_event_layers(session, imported):
    layers = imported["layers"]
    assert session.default_active() is None
    session.set_visible(layers["baseline"], True)
    assert session.default_active() is None                                 # 曲线图层不算
    session.set_visible(layers["epochs"], True)
    session.set_visible(layers["subevents"], True)
    assert session.default_active() == layers["epochs"]
    session.set_visible(layers["events"], True)
    assert session.default_active() == layers["events"]


def test_ranges_and_coordinates(session):
    session.set_range(2)
    assert (session.range.start, session.range.end) == (1000, 2000)
    session.step_range(+1)
    session.step_range(+5)
    assert session.range_index == 4
    session.step_range(-99)
    assert session.range_index == 0
    assert session.range_containing(1100, 1200) == 2 and session.range_containing(900, 1200) == 0
    assert session.time_of(1500) == 1.5 and session.sample_of(1.5) == 1500 and session.sample_of(1.4999) == 1499
    assert session.sample_of(-3) == 0 and session.sample_of(99) == 4000
    assert session.sample_ceil(1.5) == 1500 and session.sample_ceil(1.5001) == 1501 and session.sample_ceil(99) == 4000
    assert all(session.sample_of(session.time_of(k)) == k == session.sample_ceil(session.time_of(k)) for k in range(0, 4000, 7))


def test_coordinates_with_gaps(tmp_path, write_lda, library, make_package):
    gappy = write_lda(tmp_path / "gappy.tdms", gaps=[[600, 40]])             # 文件采样点 500 之后时间多出 40 个采样点
    directory, _ = make_package(lda=gappy)
    result = import_package(directory, library)
    s = Session(library)
    s.open_dataset(library.get_dataset(result["dataset"]), gappy["path"], I_KEY,
                   lda_file.read_slice(gappy["path"], I_KEY, 0, gappy["n"]), [])
    assert s.time_of(499) == 0.499 and s.time_of(500) == 0.54 and s.time_of(1100) == 1.14
    assert s.sample_of(0.499) == 499 and s.sample_of(0.52) == 500 and s.sample_of(0.54) == 500 and s.sample_of(1.14) == 1100
    assert [r.kind for r in s.ranges] == ["whole"]


def test_visibility_loads_data_lazily(session, imported, lda):
    layers = imported["layers"]
    events, baseline = session.layer(layers["events"]), session.layer(layers["baseline"])
    assert events.starts is None and baseline.segments is None
    session.set_visible(layers["events"], True)
    session.set_visible(layers["baseline"], True)
    assert events.starts.tolist() == [1100, 1500, 3200] and len(baseline.segments) == 2
    assert [l.name for l in session.visible_interval_layers()] == ["events"]
    assert [l.name for l in session.visible_array_layers()] == ["baseline"]
    session.set_channel("Raw/Membrane Voltage", np.zeros(4000))            # 换通道后电流的基线不再画
    assert session.visible_array_layers() == []
    session.set_channel(I_KEY, session.values)
    session.show_only(layers["subevents"])
    assert [l.name for l in session.visible_interval_layers()] == ["subevents"]
    assert session.layer(layers["baseline"]).visible                        # 只影响区间型图层
    assert session.guide_state() == "no_active_layer"


def test_active_layer_selection_and_stepping(session, imported):
    layers = imported["layers"]
    assert session.set_active(layers["baseline"]) is False and session.active is None
    assert session.set_active(layers["events"]) is True
    layer = session.active
    assert layer.visible and layer.feature_names == ["peak_pA", "flags"] and layer.source_keys[0] == "ep1/ev1"
    assert session.default_columns() == ["peak_pA"] and session.guide_state() == "no_selection"
    assert session.order().tolist() == [0, 1, 2]
    assert session.step(+1) == 0 and session.step(+1) == 1 and session.step(+1) == 2 and session.step(+1) == 2
    assert session.step(-1) == 1 and session.guide_state() == "event_selected"
    assert session.selected_span() == (1500, 1520)
    assert session.zoom_window() == (1480, 1540)                     # 两侧各留一倍事件长度
    session.select(0)
    assert session.zoom_window() == (1090, 1120)                     # 事件 10 点，留边 10 点（2 ms = 2 点更小）
    assert session.event_row(1) == {"index": 1, "event_id": session.active.event_ids[1], "start_sample": 1500,
                                    "end_sample": 1520, "start_s": 1.5, "dur_ms": pytest.approx(20.0), "label": "step"}
    session.select(None)
    assert session.selected is None and session.step(-1) == 2
    session.select(99)
    assert session.selected is None
    session.set_active(layers["subevents"])                          # 换活动图层清掉选中
    assert session.selected is None and session.order().tolist() == [0, 1, 2]


def test_default_columns_prefer_physical_quantities(session, imported):
    session.set_active(imported["layers"]["events"])
    layer = session.active
    layer.features = [{"epoch": 1, "event": i, "t_in_epoch_s": 0.5, "dur_ms": 2.0, "mean_pA": 7.5, "peak_pA": 12.0,
                       "class": "main", "charge_fC": 3.1, "peak_pS": 78.0, "n_sub": 2, "sd_pA": 1.0, "rise_ms": 0.04,
                       "flags": None} for i in range(3)]
    layer.feature_names = list(layer.features[0])
    assert session.default_columns() == ["peak_pA", "mean_pA", "peak_pS", "charge_fC", "t_in_epoch_s", "n_sub"]


def test_event_at(session, imported):
    session.set_active(imported["layers"]["events"])
    assert session.event_at(1100) == 0 and session.event_at(1109) == 0 and session.event_at(1110) is None
    assert session.event_at(1112, tolerance=3) == 0 and session.event_at(1495, tolerance=5) == 1
    assert session.event_at(1300, tolerance=50) is None and session.event_at(1099) is None


def test_table_order_filter_and_sort(session, imported):
    session.set_active(imported["layers"]["events"])
    session.set_label_filter("step")
    assert session.order().tolist() == [1, 2]
    session.select(0)                                                # 被筛掉的事件：下一步回到第一行
    assert session.step(+1) == 1
    session.set_label_filter(None)
    session.set_sort("peak_pA")
    assert session.order().tolist() == [0, 1, 2]
    session.set_sort("peak_pA", descending=True)
    assert session.order().tolist() == [2, 1, 0]
    session.set_sort("dur", descending=True)
    assert session.order().tolist() == [2, 1, 0]
    session.set_sort("label")
    assert session.order().tolist() == [0, 1, 2]
    session.set_sort("flags")                                        # 文字列；没有值的排最后
    assert session.order().tolist() == [2, 0, 1]
    session.set_sort("flags", descending=True)
    assert session.order().tolist() == [0, 2, 1]
    session.set_sort(None, descending=True)
    assert session.order().tolist() == [2, 1, 0]
    session.set_label_filter("nope")
    assert session.order().tolist() == [] and session.step(+1) is None


def test_refresh_runs_keeps_state_and_reports_new_runs(session, imported, make_package):
    layers = imported["layers"]
    session.set_active(layers["events"])
    session.select(1)
    directory, _ = make_package(title="v2")
    result = import_package(directory, session.library)
    assert session.refresh_runs() == [result["run_id"]]
    assert [run.title for run in session.runs] == ["test run", "v2"]
    assert session.active_id == layers["events"] and session.selected == 1 and session.layer(layers["events"]).visible
    colors = [l.color for l in session.all_layers() if l.storage == "interval"]
    assert colors == list(LANE_COLORS[:6])                           # 旧图层颜色不变，新图层接着往后取
    assert session.refresh_runs() == []


def test_export_csv(session, imported, tmp_path):
    assert session.export_csv(str(tmp_path / "none.csv")) == 0
    session.set_active(imported["layers"]["events"])
    path = tmp_path / "events.csv"
    assert session.export_csv(str(path)) == 3
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == f"# dataset: {imported['result']['dataset']}" and lines[3] == "# sample_rate_hz: 1000.0"
    rows = list(csv.DictReader([l for l in lines if not l.startswith("#")]))
    assert [r["start_sample"] for r in rows] == ["1100", "1500", "3200"]
    assert rows[1] == {"ordinal": "1", "start_sample": "1500", "end_sample": "1520", "start_s": "1.500000",
                       "dur_ms": "20.0000", "label": "step", "key": "ep1/ev2", "peak_pA": "12.5", "flags": ""}


def test_focus(session, imported):
    layers = imported["layers"]
    focus = session.focus()
    assert focus["dataset"] == imported["result"]["dataset"] and focus["view"] is None and focus["selected_event"] is None
    session.set_active(layers["events"])
    session.select(2)
    focus = session.focus(view=(1000, 2000))
    assert focus["view"] == {"start_sample": 1000, "end_sample": 2000, "start_s": 1.0, "end_s": 2.0}
    assert focus["visible_layers"] == [layers["events"]] and focus["active_layer"] == layers["events"]
    assert focus["selected_event"] == {"layer_id": layers["events"], "event_id": int(session.active.event_ids[2]),
                                       "start_sample": 3200, "end_sample": 3290}
    assert focus["displayed_channels"] == [I_KEY] and focus["displayed_data"] == "raw"
    session.close()
    assert session.focus() is None and session.guide_state() == "not_linked"
