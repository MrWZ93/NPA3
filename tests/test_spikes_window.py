"""新 Spikes Detector 窗口（1C）：无显示器模式下检查能建起来、各面板与会话状态同步、导入和 AI link。

运行: QT_QPA_PLATFORM=offscreen pytest --import-mode=importlib tests/test_spikes_window.py
"""
import http.client
import json
import os
import time
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from core.analysis import settle
from gui.components.spikes_detector.layer_artists import (LaneCollection, lane_band, lane_rectangles,
                                                          lanes_fraction)
from gui.components.spikes_detector.window import GUIDE, SpikesWorkbench, load_dataset

I_KEY, V_KEY = "Raw/Membrane Current", "Raw/Membrane Voltage"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class FakeConfig:
    def __init__(self, **values):
        self.config = dict(values)

    def update_config(self, key, value):
        self.config[key] = value


@pytest.fixture
def window(app, imported, tmp_path):
    w = SpikesWorkbench(library=imported["library"], bridge_config_dir=str(tmp_path / "config"), bridge_port=0)
    w.show()
    app.processEvents()
    yield w
    w.close()
    app.processEvents()


@pytest.fixture
def loaded(window, lda, app):
    window.open_file(lda["path"], wait=True)
    app.processEvents()
    return window


def write_command(tmp_path, write_lda, count, width):
    from nptdms import ChannelObject, RootObject, TdmsFile, TdmsWriter

    source = TdmsFile.read(write_lda(tmp_path / "source.tdms", n=count * width)["path"])
    path = str(tmp_path / "protocol.tdms")
    command = np.repeat(np.linspace(-1, 1, count), width)
    channels = []
    for group in source.groups():
        for channel in group.channels():
            values = command if group.name == "Command" else channel[:]
            channels.append(ChannelObject(group.name, channel.name, values, properties=channel.properties))
    with TdmsWriter(path) as writer:
        writer.write_segment([RootObject(source.properties), *channels])

    return path


@pytest.mark.parametrize("count, width, expected_ranges, tip", [
    (400, 1, 1, "sweep"),
    (5000, 1, 1, "sweep"),
    (200000, 1, 1, "sweep"),
    (500, 8, 501, "Everything in the file"),
    (501, 8, 1, "too many"),
])
def test_epoch_loading(window, tmp_path, write_lda, count, width, expected_ranges, tip):
    path = write_command(tmp_path, write_lda, count, width)
    with patch.object(settle, "epoch_settles", wraps=settle.epoch_settles) as compute:
        data = load_dataset(window.library, path)
    assert len(data["epochs"]) == count
    if expected_ranges == 1:
        compute.assert_not_called()
        assert data["settles"] is None
    else:
        compute.assert_called_once()
        assert len(data["settles"]) == count
    window._on_loaded(data)
    combo = window.top.range_combo
    assert len(window.session.epochs) == count
    assert combo.count() == len(window.session.ranges) == expected_ranges
    assert combo.currentText().startswith("Whole recording")
    assert tip in combo.itemData(0, Qt.ItemDataRole.ToolTipRole)
    assert not window.top.prev_btn.isEnabled()
    assert window.top.next_btn.isEnabled() == (expected_ranges > 1)


def test_switch_sweep_and_steps(window, tmp_path, write_lda, lda):
    sweep = write_command(tmp_path, write_lda, 400, 1)
    session = window.session
    combo = window.top.range_combo
    for path, expected, end, tip in [(sweep, 1, 400, "sweep"), (lda["path"], 5, 4000, "Everything in the file"),
                                     (sweep, 1, 400, "sweep")]:
        window.open_file(path, wait=True)
        assert window.session is session
        assert combo.count() == len(session.ranges) == expected
        assert combo.currentIndex() == session.range_index == 0
        assert (session.range.start, session.range.end) == (0, end)
        assert tip in combo.itemData(0, Qt.ItemDataRole.ToolTipRole)
        if path == lda["path"]:
            window.top.next_btn.click()
            assert combo.currentIndex() == session.range_index == 1
            assert (session.range.start, session.range.end) == (0, 1000)


def tree_item(window, layer_id):
    return window.results._items[layer_id]


def click_layer(window, layer_id, on="check", app=None):
    """A real left click on a layer row: on its check box or on its name."""
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QStyle, QStyleOptionViewItem

    tree = window.results.tree
    index = tree.indexFromItem(tree_item(window, layer_id), 0)
    tree.scrollTo(index)
    option = QStyleOptionViewItem()
    tree.initViewItemOption(option)
    option.rect = tree.visualRect(index)
    option.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
    box = tree.style().subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, tree)
    point = box.center()
    if on == "name":
        point.setX(box.right() + 40)
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    (app or QApplication.instance()).processEvents()


def lanes(window, ax=None):
    ax = ax or window.trace.ax_trace
    return [c for c in ax.collections if isinstance(c, LaneCollection)]


def call(window, method, params=None):
    connection = http.client.HTTPConnection("127.0.0.1", window.bridge.port, timeout=30)
    connection.request("POST", f"/v1/{method}", body=json.dumps(params or {}).encode(),
                       headers={"Authorization": f"Bearer {window.bridge.token}", "X-NPA-Actor-Kind": "ai"})
    response = connection.getresponse()
    payload = json.loads(response.read().decode())
    connection.close()
    return response.status, payload


# ------------------------------------------------------------------ 横带（不需要窗口）
def test_lane_geometry():
    assert lanes_fraction(0) == 0.0 and lanes_fraction(2) == pytest.approx(0.1)
    (b0, t0), (b1, t1) = lane_band(0), lane_band(1)
    assert t0 < 1.0 and b0 < t0 and t1 < b0 and b1 < t1                 # 自上而下，互不重叠


def test_lane_rectangles_exact_then_merged():
    starts = np.arange(0, 100_000, 10)
    ends = starts + 4
    left, right, merged = lane_rectangles(starts, ends, 1000, 3000, 800)
    assert not merged and len(left) == 200 and left[0] == 1000 and right[-1] == 2994
    left, right, merged = lane_rectangles(starts, ends, 0, 100_000, 800)
    assert merged and len(left) <= 400 and left[0] == 0.0             # 一万个事件合并成不超过像素列数一半的矩形
    left, right, merged = lane_rectangles(starts, ends, 5, 9, 800)
    assert not merged and len(left) == 0


# ------------------------------------------------------------------ 空状态与载入
def test_empty_window_explains_what_to_do(window):
    assert window.windowTitle() == "Spikes Workbench"
    assert window.guide.text() == GUIDE["none"]
    assert window.top.status.text() == "No file" and not window.top.channel_combo.isEnabled()
    assert window.results.stack.currentWidget() is window.results.empty
    assert window.events.stack.currentWidget() is window.events.empty and not window.events.export_btn.isEnabled()
    assert window.inspect.stack.currentIndex() == 0
    assert window.classic_btn.text() == "Classic Spikes Detector…" and "Threshold / CUSUM" in window.classic_btn.toolTip()
    assert not hasattr(window, "mode_stack")                                # 右栏只有 Inspect（第 1 期设计文档 7.9）
    assert not window.bridge.running and window.service.get_focus()["open_file"] is None


def test_open_file(loaded, lda, imported):
    w = loaded
    assert w.top.status.text() == "Linked" and w.top.file_label.full_text() == os.path.basename(lda["path"])
    assert [w.top.channel_combo.itemText(i) for i in range(w.top.channel_combo.count())] == [
        "Membrane Voltage (mV)", "Membrane Current (pA)", "Voltage Command (mV)"]
    assert w.top.channel_combo.currentData() == I_KEY                   # 默认电流通道
    assert w.top.range_combo.count() == 5 and w.top.range_combo.itemText(0) == "Whole recording · 4.0 s"
    assert not w.top.prev_btn.isEnabled() and w.top.next_btn.isEnabled()
    assert w.results.stack.currentWidget() is w.results.tree and len(w.results._items) == 4
    assert w.guide.text() == "Check the events. Fix mistakes: 1–9 relabel · Del not an event · Add event for a miss."
    assert w.trace.ax_trace.get_xlim() == pytest.approx((0.0, 4.0)) and w.trace.ax_trace.get_ylabel() == "Membrane Current (pA)"
    assert w.trace.view_samples() == (0, 4000)
    focus = w.service.get_focus()["open_file"]
    assert focus["dataset"] == imported["result"]["dataset"] and focus["view"]["end_sample"] == 4000


def test_open_file_in_background_thread(window, lda, app):
    window.open_file(lda["path"])
    assert window.top.status.text() == "Fingerprinting…" and window.guide.text() == GUIDE["loading"]
    deadline = time.time() + 20
    while window.top.status.text() != "Linked" and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert window.top.status.text() == "Linked" and window.session.linked


def test_file_that_is_not_lda_is_reported(window, tmp_path, app):
    other = tmp_path / "data.csv"
    other.write_text("a,b\n1,2\n")
    window.open_file(str(other), wait=True)
    assert window.top.status.text() == "Could not open" and not window.session.linked
    assert "UnsupportedDataset" in window.top.status.toolTip() and window.guide.text().startswith("Could not open the file")


# ------------------------------------------------------------------ 图层
def test_ticking_a_layer_draws_a_lane(loaded, imported, app):
    w, layers = loaded, imported["layers"]
    assert lanes(w) == []
    tree_item(w, layers["events"]).setCheckState(0, Qt.CheckState.Checked)        # 和用户点勾选框一样
    tree_item(w, layers["subevents"]).setCheckState(0, Qt.CheckState.Checked)
    assert [lane.layer.name for lane in lanes(w)] == ["events", "subevents"]
    assert [lane.lane for lane in lanes(w)] == [0, 1]
    w.trace.canvas.draw()
    assert [lane.n_visible for lane in lanes(w)] == [3, 3] and not lanes(w)[0].merged
    assert w.session.active_id == layers["events"]                          # 第一个勾上的事件图层自动列进表格
    assert w.events.model.rowCount() == 3 and w.guide.text() == "Check the events. Fix mistakes: 1–9 relabel · Del not an event · Add event for a miss."
    tree_item(w, layers["baseline"]).setCheckState(0, Qt.CheckState.Checked)
    assert sum(1 for line in w.trace.ax_trace.get_lines() if getattr(line, "_npa_layer", False)) == 2   # 两段基线
    assert w.session.active_id == layers["events"]                          # 曲线图层不会成为活动图层
    tree_item(w, layers["events"]).setCheckState(0, Qt.CheckState.Unchecked)
    assert [lane.layer.name for lane in lanes(w)] == ["subevents"] and lanes(w)[0].lane == 0
    assert w.session.active_id == layers["subevents"]                       # 表格换成还在显示的那一层
    assert w.service.get_focus()["open_file"]["visible_layers"] == [layers["baseline"], layers["subevents"]]


def test_lanes_leave_room_above_the_data(loaded, imported):
    w, layers = loaded, imported["layers"]
    w.trace.canvas.draw()
    lo0, hi0 = w.trace.ax_trace.get_ylim()
    w._on_visibility(layers["events"], True)
    w._on_visibility(layers["subevents"], True)
    lo1, hi1 = w.trace.ax_trace.get_ylim()
    assert lo1 == pytest.approx(lo0) and hi1 > hi0
    data_top = float(np.nanmax(w.session.values))
    assert (data_top - lo1) / (hi1 - lo1) < 1 - lanes_fraction(2)        # 数据最高点在横带下面


def test_active_layer_fills_the_table(loaded, imported, app):
    w, layers = loaded, imported["layers"]
    w.results.tree.itemClicked.emit(tree_item(w, layers["events"]), 0)
    assert w.session.active_id == layers["events"] and tree_item(w, layers["events"]).font(0).bold()
    assert tree_item(w, layers["events"]).checkState(0) == Qt.CheckState.Checked          # 设为活动图层时一并显示
    model = w.events.model
    assert w.events.stack.currentWidget() is w.events.table and model.rowCount() == 3
    assert [model.headerData(c, Qt.Orientation.Horizontal) for c in range(model.columnCount())] == [
        "#", "Start (s)", "Dur (ms)", "Label", "Status", "peak_pA"]
    assert [model.data(model.index(1, c)) for c in range(6)] == ["2", "1.5000", "20.000", "step", "", "12.5"]
    assert w.events.subtitle.full_text() == "test run / events · 3 events"
    assert [w.events.label_combo.itemText(i) for i in range(3)] == ["All labels", "spike  (1)", "step  (2)"]
    assert w.guide.text() == "Check the events. Fix mistakes: 1–9 relabel · Del not an event · Add event for a miss."
    w.results.tree.itemClicked.emit(tree_item(w, layers["baseline"]), 0)                   # 曲线图层不能当活动图层
    assert w.session.active_id == layers["events"]


def test_check_box_clicks_tick_and_untick_event_layers(loaded, imported, app):
    """用鼠标真实点击勾选框：事件图层要能勾上也能取消（之前取消后会被"点击即设为活动图层"又勾回去）。"""
    w, layers = loaded, imported["layers"]
    click_layer(w, layers["events"])
    assert w.session.layer(layers["events"]).visible and [lane.layer.name for lane in lanes(w)] == ["events"]
    assert w.session.active_id == layers["events"] and w.events.model.rowCount() == 3   # 没有活动图层时，勾上即列出
    click_layer(w, layers["subevents"])
    assert w.session.active_id == layers["events"]                          # 已有活动图层时，勾选只管显示
    click_layer(w, layers["subevents"])
    assert not w.session.layer(layers["subevents"]).visible
    click_layer(w, layers["events"])
    assert not w.session.layer(layers["events"]).visible and lanes(w) == []
    assert tree_item(w, layers["events"]).checkState(0) == Qt.CheckState.Unchecked
    assert w.session.active_id is None and w.events.stack.currentWidget() is w.events.empty
    click_layer(w, layers["baseline"])
    click_layer(w, layers["baseline"])
    assert not w.session.layer(layers["baseline"]).visible


def test_unticking_the_active_layer_moves_the_table_to_another_shown_layer(loaded, imported, app):
    w, layers = loaded, imported["layers"]
    click_layer(w, layers["epochs"])                                        # 先勾的成为活动图层
    click_layer(w, layers["subevents"])
    click_layer(w, layers["events"])
    assert w.session.active_id == layers["epochs"]
    click_layer(w, layers["epochs"])                                        # 取消它：优先换到 kind 为 event 的图层
    assert w.session.active_id == layers["events"] and w.events.model.rowCount() == 3
    assert w.events.subtitle.full_text() == "test run / events · 3 events"
    click_layer(w, layers["events"])
    assert w.session.active_id == layers["subevents"]
    click_layer(w, layers["subevents"])
    assert w.session.active_id is None and w.guide.text() == "Check the events. Fix mistakes: 1–9 relabel · Del not an event · Add event for a miss."


def test_clicking_the_name_makes_the_layer_active(loaded, imported, app):
    w, layers = loaded, imported["layers"]
    click_layer(w, layers["events"], on="name")
    assert w.session.active_id == layers["events"] and w.session.layer(layers["events"]).visible
    assert w.events.model.rowCount() == 3


def test_unticking_the_active_layer_clears_the_table(loaded, imported, app):
    """取消活动图层的勾选：表格清空，列数与表头一致（之前这里会 IndexError 并让程序退出）。"""
    w, layers = loaded, imported["layers"]
    click_layer(w, layers["events"], on="name")
    model, header = w.events.model, w.events.table.horizontalHeader()
    assert model.columnCount() == 6 and header.count() == 6
    click_layer(w, layers["events"])                                        # 取消勾选活动图层
    assert w.session.active_id is None and not w.session.layer(layers["events"]).visible
    assert model.columnCount() == 5 and header.count() == 5 and model.rowCount() == 0
    assert w.events.stack.currentWidget() is w.events.empty
    for _ in range(6):                                                      # 连续快速点击
        click_layer(w, layers["events"])
        click_layer(w, layers["subevents"], on="name")
        click_layer(w, layers["subevents"])
        click_layer(w, layers["events"], on="name")
        assert header.count() == model.columnCount()
    assert w.session.active_id == layers["events"]


def test_table_model_never_raises_for_stale_sections(loaded, imported):
    """视图在刷新途中可能还按旧的行列数来问；模型要答 None，不能抛异常（PyQt 里抛异常会让程序退出）。"""
    w, layers = loaded, imported["layers"]
    w.set_active_layer(layers["events"])
    model = w.events.model
    assert model.headerData(model.columnCount() + 3, Qt.Orientation.Horizontal) is None
    stale = model.index(0, model.columnCount() - 1)
    w._on_visibility(layers["events"], False)
    assert model.data(stale) is None
    assert model.headerData(5, Qt.Orientation.Horizontal) is None


def test_two_quick_clicks_on_a_check_box_do_not_hide_other_layers(loaded, imported, app):
    """连点勾选框 = 勾两次；不能当成双击去执行"只显示这一层"。"""
    from PyQt6.QtCore import QEvent, QPointF
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtTest import QTest

    w, layers = loaded, imported["layers"]
    click_layer(w, layers["events"], on="name")
    click_layer(w, layers["epochs"])
    tree = w.results.tree
    row = tree.visualRect(tree.indexFromItem(tree_item(w, layers["subevents"]), 0))
    point = next(p for p in (row.topLeft() + type(row.topLeft())(dx, row.height() // 2) for dx in range(60))
                 if tree.on_check_box(p))
    left, none, view = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, tree.viewport()
    QTest.mouseClick(view, left, none, point)                               # 人手双击的事件顺序：按、放、双击、放
    QApplication.sendEvent(view, QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(point),
                                             QPointF(view.mapToGlobal(point)), left, left, none))
    QTest.mouseRelease(view, left, none, point)
    app.processEvents()
    assert w.session.active_id == layers["events"]                          # 没有触发"只显示这一层"
    assert w.session.layer(layers["events"]).visible and w.session.layer(layers["epochs"]).visible
    assert not w.session.layer(layers["subevents"]).visible                 # 勾上又取消


def test_double_click_shows_only_that_layer(loaded, imported):
    w, layers = loaded, imported["layers"]
    w._on_visibility(layers["events"], True)
    w._on_visibility(layers["epochs"], True)
    w.results.tree.itemDoubleClicked.emit(tree_item(w, layers["subevents"]), 0)
    assert [lane.layer.name for lane in lanes(w)] == ["subevents"] and w.session.active_id == layers["subevents"]


# ------------------------------------------------------------------ 选中同步
def test_selection_is_shared_by_table_trace_zoom_and_inspect(loaded, imported, app):
    w, layers = loaded, imported["layers"]
    w.set_active_layer(layers["events"])
    w.events.table.selectRow(1)                                           # 在表格里点第二行
    assert w.session.selected == 1 and w.guide.text() == "Check the events. Fix mistakes: 1–9 relabel · Del not an event · Add event for a miss."
    assert w.inspect.stack.currentIndex() == 1 and w.inspect.label.text() == "step"
    assert w.inspect.position.text() == "Event 2 of 3" and w.inspect.timing.text() == "1.5000 s · 20 ms"
    assert w.inspect.samples.text() == "samples 1,500 – 1,520"
    assert w.inspect.features.rowCount() == 2 and w.inspect.features.item(0, 1).text() == "12.5"
    assert w.inspect.rationale.text() == "rule: dur>=0.5"
    assert "Contains 2 in" in w.inspect.related.text() and "+160 mV" in w.inspect.related.text()
    assert len(w.trace._selection_artists) == 2 and w.trace.ax_zoom.get_title(loc="left") == "Event 2 of 3 · step · 20 ms"
    assert w.trace.ax_zoom.get_xlabel() == "Time from event start (ms)"
    assert w.trace.ax_zoom.get_xlim() == pytest.approx((-20.0, 40.0))
    focus = w.service.get_focus()["open_file"]
    assert focus["selected_event"] == {"layer_id": layers["events"], "event_id": int(w.session.active.event_ids[1]),
                                       "start_sample": 1500, "end_sample": 1520}

    w.trace.event_clicked.emit(1105, 0)                                    # 在 trace 上点第一个事件
    assert w.session.selected == 0 and w.events.table.selectionModel().selectedRows()[0].row() == 0
    w.trace.event_clicked.emit(2500, 5)                                    # 点在空白处：不改变选中
    assert w.session.selected == 0
    w.step(+1)
    w.step(+1)
    assert w.session.selected == 2 and w.inspect.position.text() == "Event 3 of 3"
    w.select_event(None)                                                  # Esc
    assert w.session.selected is None and w.inspect.stack.currentIndex() == 0
    assert w.trace._selection_artists == [] and w.events.table.selectionModel().selectedRows() == []


def test_caption_fonts_fall_back_to_installed_cjk_fonts():
    from matplotlib import font_manager
    from gui.components.spikes_detector.trace_panel import CJK_FONTS, caption_fonts

    fonts = caption_fonts()
    installed = {font.name for font in font_manager.fontManager.ttflist}
    assert fonts and all(name in installed for name in fonts)             # 只列出系统里真有的字体，不产生"找不到字体"的警告
    assert [name for name in fonts if name in CJK_FONTS] == [name for name in CJK_FONTS if name in installed]


def test_inspect_links_jump_to_parent_and_children(loaded, imported):
    w, layers = loaded, imported["layers"]
    w.set_active_layer(layers["events"])
    w.select_event(1)
    parent_id = w.inspect.detail["parent"]["event_id"]
    w.inspect.related.linkActivated.emit(f"event:{parent_id}")
    assert w.session.active_id == layers["epochs"] and w.session.selected == 0 and w.inspect.label.text() == "+160 mV"
    assert w.goto_event_id(10 ** 9) is False


def test_filter_and_sort(loaded, imported):
    w, layers = loaded, imported["layers"]
    w.set_active_layer(layers["events"])
    w.select_event(0)
    w.events.label_combo.setCurrentIndex(2)                               # step
    assert w.events.model.rowCount() == 2 and w.events.table.selectionModel().selectedRows() == []
    assert w.inspect.position.text() == "Event #1"                        # 被筛掉的事件仍然选中，但不在表里
    w.step(+1)
    assert w.session.selected == 1
    w.events.label_combo.setCurrentIndex(0)
    header = w.events.table.horizontalHeader()
    header.sectionClicked.emit(5)                                         # peak_pA 升序
    assert [w.events.model.event_of(r) for r in range(3)] == [0, 1, 2] and w.session.sort_column == "peak_pA"
    header.sectionClicked.emit(5)                                         # 再点一次降序
    assert [w.events.model.event_of(r) for r in range(3)] == [2, 1, 0]
    assert w.events.table.selectionModel().selectedRows()[0].row() == 1   # 选中的事件跟着移动
    header.sectionClicked.emit(0)                                         # 回到时间顺序
    assert [w.events.model.event_of(r) for r in range(3)] == [0, 1, 2]
    w.events.set_columns(["flags", "peak_pA"])
    assert w.events.model.columnCount() == 7 and w.events.model.data(w.events.model.index(2, 5)) == "low_only"


def test_export_button_writes_the_layer(loaded, imported, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QFileDialog, QMessageBox
    w = loaded
    w.set_active_layer(imported["layers"]["events"])
    target = tmp_path / "out.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), "CSV (*.csv)"))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    w.events.export_btn.click()
    assert target.read_text(encoding="utf-8").count("\n") == 8          # 4 行注释 + 表头 + 3 个事件


# ------------------------------------------------------------------ Range 和通道
def test_epoch_ranges_start_after_the_capacitive_transient(window, lda, app, monkeypatch):
    from core.analysis import settle

    asked = []

    def fake(epochs, read, rate):
        asked.append([len(read(a, a + 10)) for a, b, level in epochs])
        return [0, 30, 0, 45]

    monkeypatch.setattr(settle, "epoch_settles", fake)
    window.open_file(lda["path"], wait=True)
    app.processEvents()
    w = window
    assert asked == [[10, 10, 10, 10]]
    assert [(r.start, r.end, r.skipped) for r in w.session.ranges] == [
        (0, 4000, 0), (0, 1000, 0), (1030, 2000, 30), (2000, 3000, 0), (3045, 4000, 45)]
    combo = w.top.range_combo
    assert combo.itemText(2) == "Epoch 2 · +160 mV · 1.0–2.0 s" and combo.itemText(4).startswith("Epoch 4 · +180 mV · 3.0")
    assert "30 ms after the voltage step" in combo.itemData(2, Qt.ItemDataRole.ToolTipRole)
    assert combo.itemData(1, Qt.ItemDataRole.ToolTipRole) is None
    assert "including the transients" in combo.itemData(0, Qt.ItemDataRole.ToolTipRole)
    combo.setCurrentIndex(2)
    assert w.trace.view_samples() == (1030, 2000)
    assert w.service.get_focus()["open_file"]["view"]["start_sample"] == 1030


def test_transient_length_is_measured_on_the_current_channel(app, imported, lda, monkeypatch):
    """显示电压通道时，也用电流通道来测，这样切换通道时 Range 不变。"""
    from core.analysis import lda_file, settle
    from gui.components.spikes_detector.window import load_dataset

    seen = []
    monkeypatch.setattr(settle, "epoch_settles", lambda epochs, read, rate: seen.append(read(1000, 1005)) or [0] * 4)
    for key in (I_KEY, V_KEY):
        load_dataset(imported["library"], lda["path"], key)
    expected = lda_file.read_slice(lda["path"], I_KEY, 1000, 1005)
    assert len(seen) == 2 and all(np.array_equal(values, expected) for values in seen)


def test_range_switching(loaded, imported):
    w, layers = loaded, imported["layers"]
    w.top.range_combo.setCurrentIndex(2)                                  # Epoch 2 · +160 mV
    assert w.session.range_index == 2 and w.trace.ax_trace.get_xlim() == pytest.approx((1.0, 2.0))
    assert w.trace.view_samples() == (1000, 2000)
    w.top.next_btn.click()
    assert w.session.range_index == 3 and w.top.range_combo.currentIndex() == 3
    w.set_active_layer(layers["events"])
    w.select_event(2)                                                     # 这个事件在 Epoch 4 里
    assert w.session.range_index == 4 and w.top.range_combo.currentIndex() == 4
    assert w.trace.ax_trace.get_xlim() == pytest.approx((3.0, 4.0))
    w.trace.zoom_to_selected()
    assert w.trace.view_samples() == (3020, 3470)                        # 两侧各留 2 倍事件长度
    w.trace.reset_view()
    assert w.trace.view_samples() == (3000, 4000)


def test_changing_channel_reloads_the_trace(loaded, app):
    w = loaded
    w.top.channel_combo.setCurrentIndex(0)                                # Membrane Voltage
    deadline = time.time() + 20
    while w.session.channel_key != V_KEY and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert w.session.channel_key == V_KEY and w.trace.ax_trace.get_ylabel() == "Membrane Voltage (mV)"
    assert w.top.status.text() == "Linked" and len(w.session.runs) == 1  # 运行和图层还在


# ------------------------------------------------------------------ 导入
def test_import_run_from_the_window(loaded, make_package):
    w = loaded
    directory, _ = make_package(title="second version")
    result = w.import_package(directory)
    assert result["already_existed"] is False
    assert [run.title for run in w.session.runs] == ["test run", "second version"] and len(w.results._items) == 8
    assert w.results.tree.topLevelItem(0).text(0) == "second version · latest"     # 新的在上面
    assert w.guide.text().startswith("New version v2:")
    assert w.import_package(directory)["already_existed"] is True
    assert w.guide.text() == "This run was already in the library."


def test_import_of_a_bad_folder_changes_nothing(loaded, make_package, tmp_path):
    w = loaded
    directory, _ = make_package(mutate=lambda m, d: m.update(title=""))
    assert w.import_package(directory, quiet=True) is None
    assert len(w.session.runs) == 1 and w.guide.text().startswith("Import failed")
    assert w.import_package(str(tmp_path / "missing"), quiet=True) is None


def test_user_may_import_a_run_they_made_themselves(loaded, make_package):
    directory, _ = make_package(title="mine", mutate=lambda m, d: m["actor"].update(kind="user", name="me"))
    result = loaded.import_package(directory)
    assert loaded.library.get_run(result["run_id"]).actor_kind == "user"


# ------------------------------------------------------------------ AI link
def test_ai_link_is_off_until_switched_on(loaded, imported, tmp_path, app):
    w = loaded
    assert not w.bridge.running and w.top.ai_btn.text() == "AI link: Off"
    assert not os.path.exists(tmp_path / "config" / "bridge.json")
    w.top.ai_btn.click()
    w.connect_dialog.toggle.click()
    assert w.bridge.running and w.top.ai_btn.text() == "AI link: waiting"
    assert os.path.exists(tmp_path / "config" / "bridge.json")
    status, payload = call(w, "get_focus")
    assert status == 200 and payload["result"]["open_file"]["dataset"] == imported["result"]["dataset"]
    w.connect_dialog.toggle.click()
    assert not w.bridge.running and not os.path.exists(tmp_path / "config" / "bridge.json")


def test_run_pushed_over_the_local_interface_appears(loaded, make_package, app):
    w = loaded
    w.set_ai_link(True)
    directory, _ = make_package(title="pushed by AI")
    status, payload = call(w, "push_run", {"package_path": directory})
    assert status == 200 and payload["result"]["run_id"].startswith("R_")
    app.processEvents()                                                   # 信号排队回到界面线程
    assert [run.title for run in w.session.runs] == ["test run", "pushed by AI"]
    assert w.guide.text().startswith("New version v2:")
    assert w.session.active.kind == "event" and w.session.active.visible  # 新结果立即可检查


def test_navigate_over_the_local_interface(loaded, imported, app):
    w, layers = loaded, imported["layers"]
    w.set_ai_link(True)
    event_id = int(w.library.query_events(layers["events"])[1][2].id)
    status, payload = call(w, "navigate", {"event_id": event_id, "show_layers": [layers["subevents"]]})
    assert status == 200 and payload["result"] == {"accepted": True}
    app.processEvents()
    assert w.session.active_id == layers["events"] and w.session.selected == 2
    assert w.session.layer(layers["subevents"]).visible
    assert w.trace.view_samples() == (3020, 3470)
    status, payload = call(w, "navigate", {"dataset": imported["result"]["dataset"], "start_sample": 1200, "end_sample": 1300})
    app.processEvents()
    assert payload["result"] == {"accepted": True} and w.trace.view_samples() == (1200, 1300)


def test_closing_the_window_closes_the_port_and_remembers_the_setting(app, imported, lda, tmp_path):
    config = FakeConfig()
    w = SpikesWorkbench(library=imported["library"], config=config, bridge_config_dir=str(tmp_path / "config"), bridge_port=0)
    w.show()
    w.open_file(lda["path"], wait=True)
    assert not w.bridge.running                                           # 默认关闭
    w.set_ai_link(True)
    assert config.config == {"ai_bridge_enabled": True}
    w.close()
    assert not w.bridge.running and w.service.get_focus()["open_file"] is None
    assert config.config == {"ai_bridge_enabled": True}
    w.show()                                                              # 再打开：按上次的设置恢复
    assert w.bridge.running
    w.set_ai_link(False)
    assert config.config == {"ai_bridge_enabled": False}
    w.close()
    w.show()
    assert not w.bridge.running
    w.close()


def test_classic_window_is_one_click_away(window):
    seen = []
    window.classic_requested.connect(lambda: seen.append(True))
    window.classic_btn.click()
    assert seen == [True]


def test_help_page_describes_what_the_window_does_now():
    from gui.components.spikes_detector.workbench_help import WORKBENCH_HELP

    for language in ("zh", "en"):
        text = WORKBENCH_HELP[language]
        for word in ("Gallery", "Classic Spikes Detector", "Whole recording", "Follow in main window", "Import run"):
            assert word in text, (language, word)
        assert text.count("<table>") == text.count("</table>") and text.count("<tr>") == text.count("</tr>")


def test_main_window_routes_lda_files_to_the_new_window(app, lda, tmp_path, monkeypatch):
    monkeypatch.setenv("NPA_LIBRARY_DIR", str(tmp_path / "library"))
    monkeypatch.setenv("NPA_CONFIG_DIR", str(tmp_path / "config"))
    from gui.main_window import FileExplorerApp

    opened = []
    fake = type("Fake", (), {})()
    fake._busy = lambda: False
    fake.visualizer = type("V", (), {"data": {"x": np.zeros(3)}})()
    fake.current_file_path = lda["path"]
    fake._open_spikes_workbench = lambda path: opened.append(("new", path))
    fake._open_classic_spikes_detector = lambda: opened.append(("classic", None))
    FileExplorerApp.open_spikes_detector(fake)
    other = tmp_path / "plain.csv"
    other.write_text("a\n1\n")
    fake.current_file_path = str(other)
    FileExplorerApp.open_spikes_detector(fake)
    assert opened == [("new", lda["path"]), ("classic", None)]
