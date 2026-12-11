"""Gallery 窗口（1D）：无显示器模式下检查能打开、筛选排序分组、多选、与主窗口联动、放大预览。

运行: QT_QPA_PLATFORM=offscreen pytest --import-mode=importlib tests/test_spikes_gallery.py
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PyQt6.QtCore import QItemSelectionModel, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from gui.components.spikes_detector import thumbnails
from gui.components.spikes_detector.gallery import ENTRY_ROLE, cell_size
from gui.components.spikes_detector.window import SpikesWorkbench


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, imported, lda, tmp_path):
    w = SpikesWorkbench(library=imported["library"], bridge_config_dir=str(tmp_path / "config"), bridge_port=0)
    w.show()
    w.open_file(lda["path"], wait=True)
    app.processEvents()
    yield w
    w.close()
    app.processEvents()


@pytest.fixture
def gallery(window, imported, app):
    window.set_active_layer(imported["layers"]["events"])     # 3 个事件：#0 spike，#1 step，#2 step
    g = window.open_gallery()
    app.processEvents()
    return g


def rows(g):
    return [g.model.entry(r) for r in range(g.model.rowCount())]


def pick(g, event, flag=QItemSelectionModel.SelectionFlag.ClearAndSelect):
    g.view.selectionModel().setCurrentIndex(g.model.index(g.model.row_of(event), 0), flag)
    QApplication.instance().processEvents()


def cell_center(g, event):
    return g.view.visualRect(g.model.index(g.model.row_of(event), 0)).center()


# ------------------------------------------------------------------ 打开
def test_gallery_button_needs_an_event_layer(window, imported, app):
    assert not window.events.gallery_btn.isEnabled() and window.open_gallery() is None and window.gallery is None
    window._on_visibility(imported["layers"]["events"], True)
    assert window.events.gallery_btn.isEnabled()
    window.events.gallery_btn.click()
    app.processEvents()
    g = window.gallery
    assert g is not None and g.isVisible() and g.isWindow()
    assert window.open_gallery() is g                                        # 再点一次：还是同一个窗口


def test_gallery_shows_the_active_layer(gallery):
    g = gallery
    assert g.title.text() == "Gallery · test run / events" and g.windowTitle() == g.title.text()
    assert g.counts.text() == "3 events" and g.stack.currentWidget() is g.view
    assert rows(g) == [("event", 0), ("event", 1), ("event", 2)]
    assert [chip.text() for chip in g._chips.values()] == ["All  3", "1 · spike  1", "2 · step  2"]   # 数字键对应的类别
    assert g._chips["__all__"].isChecked() and not g._chips["step"].isChecked()
    assert [g.sort_combo.itemText(i) for i in range(g.sort_combo.count())] == ["Time", "Duration", "peak_pA"]
    assert g.follow_check.isChecked() and g.scale_combo.currentText() == "Shared" and g.window_combo.currentText() == "Fit event"


def test_cells_are_painted_and_cached(gallery, app):
    g = gallery
    image = g.view.viewport().grab().toImage()
    assert len(g._pixmaps) == 3                                              # 三格都画了
    center = cell_center(g, 1)
    colours = {image.pixelColor(center.x() + dx, center.y() + dy).name() for dx in range(-40, 41, 2) for dy in range(-30, 21, 2)}
    assert len(colours) > 3                                                  # 格子里有曲线，不是一块纯色
    g.view.viewport().grab()
    assert len(g._pixmaps) == 3                                              # 第二次用缓存
    tip = g.model.data(g.model.index(1, 0), Qt.ItemDataRole.ToolTipRole)
    assert tip.startswith("#2 · step") and "1.5000 s · 20.000 ms" in tip


def test_thumbnail_pixmap_has_the_trace(app):
    values = np.sin(np.linspace(0, 20, 5000)) * 10
    pixmap = thumbnails.draw_thumbnail(120, 60, 2.0, values, (1000, 3000), (-12, 12), "#2370cd", baseline=(0.0, 0.0))
    assert (pixmap.width(), pixmap.height(), pixmap.devicePixelRatio()) == (240, 120, 2.0)
    image = pixmap.toImage()
    blue = sum(1 for x in range(240) for y in range(120)
               if image.pixelColor(x, y).alpha() > 200 and image.pixelColor(x, y).blue() > 150 and image.pixelColor(x, y).red() < 90)
    assert blue > 300
    assert image.pixelColor(5, 5).alpha() == 0 and image.pixelColor(120, 5).alpha() > 0      # 事件那一段有底色
    assert thumbnails.draw_thumbnail(120, 60, 1.0, values[:1], (0, 1), (-1, 1), "#2370cd").width() == 120


# ------------------------------------------------------------------ 筛选、排序、分组
def test_label_chips_filter(gallery, app):
    g = gallery
    g._chips["step"].click()
    assert rows(g) == [("event", 1), ("event", 2)] and g.counts.text() == "3 events · 2 shown"
    assert g._chips["step"].isChecked() and not g._chips["__all__"].isChecked()
    g._chips["spike"].click()                                                # 可多选
    assert rows(g) == [("event", 0), ("event", 1), ("event", 2)] and g.state.labels == {"step", "spike"}
    g._chips["step"].click()
    assert rows(g) == [("event", 0)]
    g._chips["__all__"].click()
    assert len(rows(g)) == 3 and g._chips["__all__"].isChecked() and not g._chips["spike"].isChecked()
    assert g.counts.text() == "3 events"


def test_sort_and_group(gallery, app):
    g = gallery
    g.sort_combo.setCurrentIndex(g.sort_combo.findData("peak_pA"))
    g.order_btn.click()
    assert rows(g) == [("event", 2), ("event", 1), ("event", 0)] and g.order_btn.text() == "↓"
    g.group_check.setChecked(True)
    assert rows(g) == [("header", "spike", 1), ("event", 0), ("header", "step", 2), ("event", 2), ("event", 1)]
    header = g.model.index(0, 0)
    assert g.model.flags(header) == Qt.ItemFlag.NoItemFlags                  # 分节标题不能选
    assert g.delegate.sizeHint(None, header).width() > 3 * g.cell_width or g.view.viewport().width() < 4 * g.cell_width
    assert g.delegate.sizeHint(None, g.model.index(1, 0)) == cell_size(g.cell_width)
    g.view.viewport().grab()                                                 # 带标题时也能画
    g.group_check.setChecked(False)
    assert rows(g)[0] == ("event", 2)


def test_scale_window_and_size_controls(gallery, app):
    g = gallery
    g.view.viewport().grab()
    assert len(g._pixmaps) == 3
    g.scale_combo.setCurrentIndex(1)
    assert g.state.shared_y is False and len(g._pixmaps) == 0                # 重新画
    g.window_combo.setCurrentIndex(g.window_combo.findData(20.0))
    assert g.state.fixed_ms == 20.0 and g.state.cell(0)["window"] == (1095, 1115)
    g.size_slider.setValue(200)
    app.processEvents()
    assert g.cell_width == 200 and g.delegate.sizeHint(None, g.model.index(0, 0)).width() == 200
    assert g.view.visualRect(g.model.index(0, 0)).width() == 200


# ------------------------------------------------------------------ 选中与联动
def test_selecting_a_cell_selects_the_event_in_the_main_window(gallery, window, app):
    g = gallery
    pick(g, 1)
    assert window.session.selected == 1
    assert window.events.table.selectionModel().selectedRows()[0].row() == 1
    assert window.inspect.label.text() == "step"
    window.top.range_combo.setCurrentIndex(2)                                # 主窗口正在看 Epoch 2
    pick(g, 2)                                                               # 这个事件在 Epoch 4：主窗口跟过去
    assert window.session.selected == 2 and window.session.range_index == 4
    assert g.current_event() == 2 and g.selected_events() == [2]


def test_selecting_in_the_main_window_selects_the_cell(gallery, window, app):
    g = gallery
    window.select_event(2)
    assert g.current_event() == 2 and g.selected_events() == [2] and g.counts.text() == "3 events · 1 selected"
    window.step(-1)
    assert g.current_event() == 1
    g._chips["spike"].click()                                                # 主窗口选中的事件被筛掉了
    window.select_event(2)
    assert g.current_event() is None and g.selected_events() == []
    window.select_event(None)
    assert g.selected_events() == []


def test_follow_off_keeps_the_two_selections_apart(gallery, window, app):
    g = gallery
    window.select_event(0)
    g.follow_check.setChecked(False)
    pick(g, 2)
    assert window.session.selected == 0 and g.current_event() == 2
    window.select_event(1)
    assert g.current_event() == 2
    g.follow_check.setChecked(True)
    pick(g, 0)
    assert window.session.selected == 0


def test_several_cells_can_be_selected(gallery, window, app):
    g = gallery
    pick(g, 0)
    pick(g, 2, QItemSelectionModel.SelectionFlag.Select)
    assert g.selected_events() == [0, 2] and g.counts.text() == "3 events · 2 selected"
    g.select_events([1, 2], current=2)
    assert g.selected_events() == [1, 2] and g.current_event() == 2
    g.sort_combo.setCurrentIndex(1)                                          # 重新排序后选中的还在
    assert g.selected_events() == [1, 2]
    g._chips["spike"].click()                                                # 被筛掉的不再算选中
    assert g.selected_events() == [] and g.counts.text() == "3 events · 1 shown"


def test_real_mouse_clicks(gallery, window, app):
    g = gallery
    view = g.view.viewport()
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, cell_center(g, 1))
    app.processEvents()
    assert g.selected_events() == [1] and window.session.selected == 1
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, cell_center(g, 2))
    app.processEvents()
    assert g.selected_events() == [1, 2]
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, cell_center(g, 0))
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, cell_center(g, 2))
    app.processEvents()
    assert g.selected_events() == [0, 1, 2]


def test_double_click_and_enter_open_the_event_in_the_main_window(gallery, window, app):
    g = gallery
    g.view.doubleClicked.emit(g.model.index(g.model.row_of(1), 0))
    assert window.session.selected == 1
    assert window.trace.view_samples() == window.session.zoom_window(2.0) or window.trace.view_samples()[0] <= 1500
    lo, hi = window.trace.view_samples()
    assert lo <= 1500 and hi >= 1520 and hi - lo < 200                       # 放大到这个事件
    pick(g, 0)
    QTest.keyClick(g.view, Qt.Key.Key_Return)
    lo, hi = window.trace.view_samples()
    assert window.session.selected == 0 and lo <= 1100 and hi >= 1110 and hi - lo < 200


def test_focusing_the_grid_does_not_select_anything(gallery, window, app):
    """Qt 在网格得到键盘焦点时会把第一格设为"当前"，这不应该让主窗口跳到第一个事件。"""
    g = gallery
    window.select_event(2)
    g.view.selectionModel().clearSelection()
    g.view.selectionModel().setCurrentIndex(g.model.index(0, 0), QItemSelectionModel.SelectionFlag.NoUpdate)
    app.processEvents()
    assert window.session.selected == 2 and g.current_event() is None


def test_space_shows_a_larger_view(gallery, app):
    g = gallery
    QTest.keyClick(g.view, Qt.Key.Key_Space)                                 # 没有选中：不弹
    assert not g.preview.isVisible()
    pick(g, 1)
    QTest.keyClick(g.view, Qt.Key.Key_Space)
    assert g.preview.isVisible() and g.preview.event_index == 1
    assert g.preview.axes.get_xlabel() == "Time from event start (ms)" and g.preview.axes.get_ylabel() == "pA"
    assert len(g.preview.axes.get_lines()) == 2                              # 曲线 + 基线
    pick(g, 2)
    assert g.preview.event_index == 2                                        # 跟着当前格子换
    QTest.keyClick(g.view, Qt.Key.Key_Space)
    assert not g.preview.isVisible()
    QTest.keyClick(g.view, Qt.Key.Key_Space)
    QTest.keyClick(g.view, Qt.Key.Key_Escape)
    assert not g.preview.isVisible() and g.selected_events() == [2]
    QTest.keyClick(g.view, Qt.Key.Key_Escape)                                # 再按一次：清除选中
    assert g.selected_events() == []


# ------------------------------------------------------------------ 跟着主窗口变
def test_gallery_follows_the_active_layer(gallery, window, imported, app):
    g, layers = gallery, imported["layers"]
    g._chips["step"].click()
    window.set_active_layer(layers["subevents"])
    assert g.title.text() == "Gallery · test run / subevents" and len(rows(g)) == 3
    assert list(g._chips) == ["__all__"] and g.state.labels == set()         # 子事件没有类别
    window._on_visibility(layers["subevents"], False)                        # 表格回到 events
    assert g.title.text() == "Gallery · test run / events"
    window._on_visibility(layers["events"], False)
    assert g.stack.currentWidget() is g.empty and g.title.text() == "Gallery" and not g.sort_combo.isEnabled()
    assert g.counts.text() == "" and rows(g) == []
    window._on_visibility(layers["events"], True)
    assert g.stack.currentWidget() is g.view and len(rows(g)) == 3


def test_changing_the_channel_redraws_the_cells(gallery, window, app):
    g = gallery
    g.view.viewport().grab()
    before = g.state.cell(0)["values"].copy()
    window.top.channel_combo.setCurrentIndex(window.top.channel_combo.findData("Raw/Membrane Voltage"))
    if window._loader is not None:
        window._loader.wait(10000)
    app.processEvents()
    assert window.session.channel_key == "Raw/Membrane Voltage"
    assert not np.array_equal(g.state.cell(0)["values"], before) and len(g._pixmaps) == 0
    assert g.state.cell(0)["baseline"] is None                               # 基线是电流通道的


def test_model_answers_none_for_rows_that_are_gone(gallery):
    g = gallery
    stale = g.model.index(2, 0)
    g._chips["spike"].click()
    assert g.model.data(stale, ENTRY_ROLE) is None and g.model.flags(stale) == Qt.ItemFlag.NoItemFlags
    assert g.model.event_of(99) is None and g.model.row_of(99) == -1 and g.model.row_of(None) == -1


def test_closing_the_main_window_closes_the_gallery(app, imported, lda, tmp_path):
    w = SpikesWorkbench(library=imported["library"], bridge_config_dir=str(tmp_path / "config"), bridge_port=0)
    w.show()
    w.open_file(lda["path"], wait=True)
    w.set_active_layer(imported["layers"]["events"])
    g = w.open_gallery()
    app.processEvents()
    assert g.isVisible()
    w.close()
    app.processEvents()
    assert not g.isVisible()
