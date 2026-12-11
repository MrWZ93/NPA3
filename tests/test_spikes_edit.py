"""第 2 期 2B：在主窗口和 Gallery 里做简单修正 —— 改类别、标误检、不确定、批注、撤销、恢复。

前半部分只用会话（不需要 Qt），后半部分在无显示器模式下测界面动作 → 库里的记录 → 显示三者一致。
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

from core.analysis import lda_file
from gui.components.spikes_detector.session import CORRECTED, ORIGINAL, EditFailed, Session

I_KEY = "Raw/Membrane Current"
# 合成运行的 events 图层：#0 [1100,1110) spike，#1 [1500,1520) step，#2 [3200,3290) step


@pytest.fixture
def session(imported, lda):
    library = imported["library"]
    s = Session(library, user_name="Zhe")
    s.open_dataset(library.get_dataset(imported["result"]["dataset"]), lda["path"], I_KEY,
                   lda_file.read_slice(lda["path"], I_KEY, 0, lda["n"]), lda_file.command_epochs(lda["path"]))
    s.set_active(imported["layers"]["events"])
    return s


def shown(session):
    layer = session.active
    return [(int(a), int(b), layer.labels[c] if c >= 0 else None) for a, b, c in zip(layer.starts, layer.ends, layer.codes)]


def corrections_of(session, active_only=True):
    return session.library.list_corrections(session.dataset.id, "event", active_only=active_only)


# ------------------------------------------------------------------ 会话
def test_relabel_changes_the_shown_label_and_keeps_features(session):
    assert session.can_edit and session.relabel([0], "step") == 1
    assert shown(session)[0] == (1100, 1110, "step") and session.row_status(0) == "edited"
    assert session.active.features[0]["peak_pA"] == 7 and int(session.active.event_ids[0]) >= 0     # 还是原来那个事件
    row = corrections_of(session)[0]
    assert (row["action"], row["actor_name"], row["events"]) == ("relabel", "Zhe", [(1100, 1110, "step", False)])
    assert session.status_counts() == {"edited": 1}
    info = session.edit_info(0)
    assert info["action"] == "relabel" and info["was"] == ["spike"] and info["actor"] == "Zhe"
    assert session.relabel([0], "step") == 0 and len(corrections_of(session)) == 1                  # 没变化：不记
    assert session.relabel([1, 2], "burst") == 2 and "burst" in session.active.labels              # 新类别
    with pytest.raises(EditFailed):
        session.relabel([0], "  ")


def test_not_an_event_removes_it_and_selection_survives_by_position(session):
    session.select(2)
    assert session.mark_not_event([0]) == 1
    assert shown(session) == [(1500, 1520, "step"), (3200, 3290, "step")]
    assert session.selected == 1 and session.selected_span() == (3200, 3290)                        # 序号变了，选中的还是它
    assert list(session.active.hidden_starts) == [1100]
    session.select(0)
    session.mark_not_event([0])
    assert session.selected is None and len(shown(session)) == 1                                    # 选中的被删了
    assert [r["action"] for r in corrections_of(session)] == ["delete", "delete"]


def test_uncertain_and_notes(session):
    assert session.toggle_uncertain([1]) is True
    assert session.row_status(1) == "uncertain" and session.status_counts() == {"uncertain": 1}
    assert session.toggle_uncertain([0, 1]) is True and list(session.active.uncertain) == [True, True, False]
    assert session.toggle_uncertain([0, 1]) is False and not session.active.uncertain.any()        # 都有标记：取消
    session.add_note(2, "looks like two overlapping openings")
    assert session.edit_info(2)["notes"] == ["looks like two overlapping openings"] and session.row_status(2) == ""
    with pytest.raises(EditFailed):
        session.add_note(2, "")


def test_undo_goes_back_one_step_at_a_time(session):
    session.relabel([0], "step")
    session.mark_not_event([1, 2])                           # 一步里两条
    session.toggle_uncertain([0])
    assert len(session.undo_stack) == 3 and len(shown(session)) == 1
    assert session.undo() == 1 and not session.active.uncertain.any()
    assert session.undo() == 2 and len(shown(session)) == 3
    assert session.undo() == 1 and shown(session)[0] == (1100, 1110, "spike")
    assert session.undo() == 0 and session.status_counts() == {}
    assert len(corrections_of(session, active_only=False)) == 8                                     # 4 条修改 + 4 条撤销记录，都在
    session.toggle_uncertain([0])
    session.toggle_uncertain([0])                            # 取消标记这一步也能撤销
    session.undo()
    assert session.active.uncertain[0]


def test_restore_original_and_undoing_it(session):
    session.relabel([0], "step")
    session.relabel([0], "burst")
    assert session.restore([0]) == 1 and shown(session)[0] == (1100, 1110, "spike")
    assert session.undo() == 1 and shown(session)[0] == (1100, 1110, "burst")


def test_original_view_shows_the_algorithm_result_and_what_was_changed(session):
    session.relabel([1], "burst")
    session.mark_not_event([0])
    session.select(0)                                        # 现在的 #0 是 [1500,1520)
    session.set_view_mode(ORIGINAL)
    assert shown(session) == [(1100, 1110, "spike"), (1500, 1520, "step"), (3200, 3290, "step")]
    assert [session.row_status(i) for i in range(3)] == ["removed", "edited", ""]
    assert session.selected == 1 and not session.can_edit
    with pytest.raises(EditFailed, match="corrected view"):
        session.relabel([0], "x")
    assert session.restore([0]) == 1                         # 恢复在两种视图里都能用
    session.set_view_mode(CORRECTED)
    assert shown(session) == [(1100, 1110, "spike"), (1500, 1520, "burst"), (3200, 3290, "step")]
    assert session.selected == 1


def test_filter_sort_and_export_follow_the_corrected_result(session, tmp_path):
    session.relabel([0], "step")
    session.set_label_filter("step")
    assert list(session.order()) == [0, 1, 2]
    session.set_label_filter(None)
    session.set_status_filter("edited")
    assert list(session.order()) == [0]
    session.set_status_filter(None)
    session.set_sort("status")
    assert list(session.order()) == [0, 1, 2]                # 改过的排前面
    path = tmp_path / "out.csv"
    assert session.export_csv(str(path)) == 3
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]
    assert lines[1].split(",")[5] == "step"                  # 导出的是修正后的类别


def test_corrections_show_on_every_run_of_the_same_kind(session, imported, make_package):
    from core.analysis.exchange import import_package

    session.mark_not_event([0])
    package, _ = make_package(title="second run")
    result = import_package(package, imported["library"])
    session.refresh_runs()
    other = {item["name"]: item["layer_id"] for item in result["layers"]}["events"]
    session.set_active(other)
    assert shown(session) == [(1500, 1520, "step"), (3200, 3290, "step")] and list(session.active.hidden_starts) == [1100]
    session.undo()
    assert len(shown(session)) == 3 and len(session.layer(imported["layers"]["events"]).starts) == 3


def test_layers_that_cannot_be_edited(session, imported):
    session.set_active(imported["layers"]["epochs"])
    assert not session.can_edit
    session.set_active(imported["layers"]["subevents"])
    assert session.can_edit and session.mark_not_event([0]) == 1
    assert session.library.list_corrections(session.dataset.id, "subevent")[0]["action"] == "delete"
    assert len(session.library.list_corrections(session.dataset.id, "event")) == 0                  # 各种类分开


# ------------------------------------------------------------------ 界面
from PyQt6.QtCore import Qt                                                    # noqa: E402
from PyQt6.QtTest import QTest                                                  # noqa: E402
from PyQt6.QtWidgets import QApplication                                        # noqa: E402

from gui.components.spikes_detector.layer_artists import LaneDecoration         # noqa: E402
from gui.components.spikes_detector.window import SpikesWorkbench               # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, imported, lda, tmp_path):
    w = SpikesWorkbench(library=imported["library"], bridge_config_dir=str(tmp_path / "config"), bridge_port=0)
    w.show()
    w.open_file(lda["path"], wait=True)
    w.set_active_layer(imported["layers"]["events"])
    app.processEvents()
    yield w
    w.close()
    app.processEvents()


def table(w):
    model = w.events.model
    return [[model.data(model.index(r, c)) for c in (3, 4)] for r in range(model.rowCount())]


def test_inspect_offers_the_edit_buttons_for_the_selected_event(window):
    w = window
    assert not w.inspect.relabel_btn.isEnabled()
    w.select_event(0)
    assert w.inspect.relabel_btn.isEnabled() and w.inspect.not_event_btn.isEnabled()
    assert w.inspect.relabel_choices() == ["spike", "step"] and not w.inspect.restore_btn.isVisibleTo(w.inspect)
    w.inspect.relabel_requested.emit("step")
    assert w.inspect.label.text() == "step" and table(w)[0] == ["step", "edited"]
    assert "Edited (relabel)" in w.inspect.edit_info.text() and "was: spike" in w.inspect.edit_info.text()
    assert w.inspect.restore_btn.isVisibleTo(w.inspect) and "Undo" in w.guide.text()
    assert [w.events.label_combo.itemText(i) for i in range(w.events.label_combo.count())] == [
        "All labels", "step  (3)", "", "Edited  (1)"]                        # 计数按修正后的结果
    w.inspect.restore_btn.click()
    assert w.inspect.label.text() == "spike" and table(w)[0] == ["spike", ""]


def test_keys_in_the_main_window(window, app):
    w = window
    w.select_event(0)
    QTest.keyClick(w, Qt.Key.Key_1)                                          # 1 = spike，本来就是：不变
    assert table(w)[0] == ["spike", ""]
    QTest.keyClick(w, Qt.Key.Key_2)                                          # 2 = step，编号和 Gallery 的按钮一致
    assert table(w)[0] == ["step", "edited"]
    QTest.keyClick(w, Qt.Key.Key_U)
    assert table(w)[0] == ["step", "uncertain"] and w.inspect.uncertain_btn.isChecked()
    QTest.keyClick(w, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert table(w)[0] == ["step", "edited"]
    QTest.keyClick(w, Qt.Key.Key_Delete)
    assert len(table(w)) == 2 and w.session.selected == 0                    # 删掉后选中同一位置上的下一个
    assert w.session.selected_span() == (1500, 1520) and w.inspect.label.text() == "step"
    QTest.keyClick(w, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(w, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert table(w) == [["spike", ""], ["step", ""], ["step", ""]]
    QTest.keyClick(w, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert w.guide.text() == "Nothing to undo"
    w.select_event(None)
    QTest.keyClick(w, Qt.Key.Key_Delete)                                     # 没有选中：什么都不做
    assert len(table(w)) == 3


def test_new_label_and_note_dialogs(window, monkeypatch):
    from PyQt6.QtWidgets import QInputDialog

    w = window
    w.select_event(1)
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("burst-L1", True)))
    w.inspect.new_label_requested.emit()
    assert table(w)[1] == ["burst-L1", "edited"] and "burst-L1" in w.session.active.labels
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("check with Zhe", True)))
    w.inspect.note_btn.click()
    assert "note: check with Zhe" in w.inspect.edit_info.text()
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("", False)))
    w.inspect.new_label_requested.emit()                                     # 取消对话框：不改
    assert table(w)[1] == ["burst-L1", "edited"]


def test_lanes_mark_corrected_and_removed_events(window, app):
    w = window
    decorations = lambda: [c for c in w.trace.ax_trace.collections if isinstance(c, LaneDecoration)]
    assert decorations() == []
    w.select_event(0)
    w.edit_relabel("step")
    w.select_event(1)
    w.edit_not_event()
    w.trace.canvas.draw()
    marks = decorations()
    assert len(marks) == 2 and [m.n_visible for m in marks] == [1, 1]        # 一条下划线、一个空心条
    assert list(marks[0].layer.starts) == [1100] and list(marks[1].layer.starts) == [1500]
    w.edit_undo()
    w.edit_undo()
    assert decorations() == []


def test_original_view_switch(window):
    w = window
    w.select_event(0)
    w.edit_not_event()
    w.events.view_combo.setCurrentIndex(1)
    assert w.session.view_mode == ORIGINAL and [row[1] for row in table(w)] == ["removed", "", ""]
    w.select_event(0)
    assert not w.inspect.relabel_btn.isEnabled() and "Removed by you" in w.inspect.edit_info.text()
    assert "Switch Show to Corrected" in w.inspect.edit_info.text()
    w.inspect.restore_btn.click()
    assert [row[1] for row in table(w)] == ["", "", ""]
    w.events.view_combo.setCurrentIndex(0)
    assert w.session.view_mode == CORRECTED and len(table(w)) == 3


def test_status_filter_in_the_table(window):
    w = window
    w.select_event(2)
    w.edit_relabel("spike")
    combo = w.events.label_combo
    combo.setCurrentIndex(combo.findText("Edited  (1)"))
    assert table(w) == [["spike", "edited"]]
    w.edit_undo()                                                            # 筛选的那一类没有了：回到全部
    assert len(table(w)) == 3 and combo.currentIndex() == 0


def test_ai_can_see_corrected_selection_but_cannot_edit(window, imported):
    w = window
    w.select_event(0)
    w.edit_relabel("step")
    focus = w.service.get_focus()["open_file"]["selected_event"]
    assert focus["start_sample"] == 1100 and focus["event_id"] == int(w.session.active.event_ids[0])
    for method in ("apply_edit", "add_mark", "undo_correction", "restore_original", "remove_mark", "revive_correction"):
        assert method not in w.service.METHODS


# ------------------------------------------------------------------ Gallery
@pytest.fixture
def gallery(window, app):
    g = window.open_gallery()
    app.processEvents()
    return g


def cells(g):
    return [(g.state.cell(e[1])["label"], g.state.cell(e[1])["status"]) for e in g.model.entries if e[0] == "event"]


def test_gallery_keys_edit_the_selected_cells(gallery, window, app):
    g, w = gallery, window
    assert not g.relabel_btn.isEnabled() and not g.undo_btn.isEnabled()
    g.select_events([0, 1], current=0)
    assert g.relabel_btn.isEnabled()
    QTest.keyClick(g.view, Qt.Key.Key_2)                                     # 第二个类别：step
    assert cells(g) == [("step", "edited"), ("step", ""), ("step", "")]      # #1 本来就是 step，不算改
    assert g.selected_events() == [0, 1] and table(w)[0] == ["step", "edited"]
    assert [chip.text() for chip in g._chips.values()] == ["All  3", "2 · step  3", "Edited  1"]
    QTest.keyClick(g.view, Qt.Key.Key_U)
    assert [status for _, status in cells(g)] == ["uncertain", "uncertain", ""]
    QTest.keyClick(g.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert [status for _, status in cells(g)] == ["edited", "", ""] and g.undo_btn.isEnabled()
    g.view.viewport().grab()                                                 # 带标记的格子能画出来


def test_gallery_delete_moves_on_to_the_next_cell(gallery, window, app):
    g, w = gallery, window
    g.select_events([0], current=0)
    QTest.keyClick(g.view, Qt.Key.Key_Delete)
    assert len(cells(g)) == 2 and g.counts.text().startswith("2 events")
    assert g.selected_events() == [0] and w.session.selected_span() == (1500, 1520)      # 同一位置上的下一个
    QTest.keyClick(g.view, Qt.Key.Key_Delete)
    QTest.keyClick(g.view, Qt.Key.Key_Delete)
    assert cells(g) == [] and g.selected_events() == []
    g.undo_btn.click()
    g.undo_btn.click()
    g.undo_btn.click()
    assert len(cells(g)) == 3 and not g.undo_btn.isEnabled()


def test_gallery_status_chips_and_buttons(gallery, window, app, monkeypatch):
    from PyQt6.QtWidgets import QInputDialog

    g, w = gallery, window
    g.select_events([2], current=2)
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("burst", True)))
    QTest.keyClick(g.view, Qt.Key.Key_L)
    assert cells(g)[2] == ("burst", "edited") and "3 · burst  1" in [c.text() for c in g._chips.values()]
    g._chips[("status", "edited")].click()
    assert cells(g) == [("burst", "edited")] and g.counts.text() == "3 events · 1 shown · 1 selected"
    g._chips["__all__"].click()
    assert len(cells(g)) == 3
    g.select_events([0], current=0)
    g.not_event_btn.click()
    assert len(cells(g)) == 2
    w.set_view_mode(ORIGINAL)                                                # 原始视图：能看到被删的，不能改
    assert [status for _, status in cells(g)] == ["removed", "", "edited"]
    g.select_events([0], current=0)
    assert not g.relabel_btn.isEnabled() and "Corrected" in g.edit_hint.text()
    QTest.keyClick(g.view, Qt.Key.Key_Delete)
    assert len(w.session.library.list_corrections(w.session.dataset.id, "event")) == 2


def test_edit_in_the_main_window_updates_the_gallery(gallery, window, app):
    g, w = gallery, window
    g._chips["step"].click()
    w.select_event(1)
    w.edit_relabel("spike")                                                  # 改成被筛掉的类别
    assert cells(g) == [("step", "")] and g.state.labels == {"step"}        # 筛选保持
    w.edit_undo()
    assert len(cells(g)) == 2
