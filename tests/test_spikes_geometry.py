"""第 2 期 2D：改边界、拆分、合并、补漏检、排除区间。前半部分只用会话，后半部分是界面和鼠标工具。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from core.analysis import lda_file
from gui.components.spikes_detector.session import EditFailed, Session

I_KEY = "Raw/Membrane Current"
# events 图层：#0 [1100,1110) spike，#1 [1500,1520) step，#2 [3200,3290) step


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


def active_rows(session):
    return session.library.list_corrections(session.dataset.id, "event")


# ------------------------------------------------------------------ 会话
def test_move_boundary(session):
    session.select(1)
    assert session.neighbours(1) == (1110, 3200) and session.neighbours(0) == (0, 1500) and session.neighbours(2) == (1520, 4000)
    assert session.move_boundary(1, 1490, 1540) == 1
    assert shown(session)[1] == (1490, 1540, "step") and session.selected == 1 and session.row_status(1) == "edited"
    row = active_rows(session)[0]
    assert (row["action"], row["start_sample"], row["end_sample"], row["events"]) == (
        "move_boundary", 1490, 1540, [(1490, 1540, "step", True)])               # 边界是用户断言的
    assert session.active.features[1] == {} and int(session.active.event_ids[1]) == -1   # 新的范围：没有原来的特征
    assert list(session.active.hidden_starts) == [1500]
    assert session.move_boundary(1, 1490, 1540) == 0
    with pytest.raises(EditFailed, match="overlaps another event"):
        session.move_boundary(1, 1100, 1540)                                      # 压到前一个事件上
    assert session.undo() == 1 and shown(session)[1] == (1500, 1520, "step")


def test_split_and_merge(session):
    assert session.split(2, 3240) == 1
    assert shown(session)[2:] == [(3200, 3240, "step"), (3240, 3290, "step")]
    with pytest.raises(EditFailed, match="inside the event"):
        session.split(2, 3200)
    assert session.merge([2, 3]) == 1                                             # 合回去：一条断言取代上一条
    assert shown(session)[2:] == [(3200, 3290, "step")] and len(active_rows(session)) == 1
    assert active_rows(session)[0]["action"] == "merge"
    assert session.merge([0, 1]) == 1 and shown(session)[0] == (1100, 1520, "spike")   # 用第一个的类别
    with pytest.raises(EditFailed, match="next to each other"):
        session.merge([0])
    session.undo()
    with pytest.raises(EditFailed, match="next to each other"):
        session.merge([0, 2])


def test_add_missed_event_and_exclude_a_range(session):
    assert session.add_event(2000, 2050, "spike") == 1
    assert shown(session)[2] == (2000, 2050, "spike") and session.selected == 2   # 新事件被选中
    assert session.row_status(2) == "edited" and active_rows(session)[0]["events"] == [(2000, 2050, "spike", True)]
    with pytest.raises(EditFailed, match="overlaps another event"):
        session.add_event(1505, 1600, "x")
    session.add_event(2500, 2510, "")                                             # 可以没有类别
    assert shown(session)[3] == (2500, 2510, None)
    assert session.excluded_ranges() == []
    session.exclude(3100, 3300)
    assert session.excluded_ranges() == [(3100, 3300)] and bool(session.active.excluded[4])
    session.exclude(3250, 3400)                                                   # 重叠：合并
    assert session.excluded_ranges() == [(3100, 3400)]
    session.undo()
    assert session.excluded_ranges() == [(3100, 3300)]


def test_geometry_edits_are_checked_with_boundaries(session, imported):
    from core.analysis import review

    session.move_boundary(1, 1500, 1560)                                          # 用户说终点在 1560
    check = review.check_run(session.library, imported["result"]["run_id"])
    assert check["layers"][0]["results"][0]["detail"] == "boundaries differ by more than the tolerance"
    loose = review.check_run(session.library, imported["result"]["run_id"], tolerance=(50.0, 0.25))
    assert loose["counts"]["agree"] == 1


# ------------------------------------------------------------------ 界面
from PyQt6.QtCore import Qt                                                     # noqa: E402
from PyQt6.QtTest import QTest                                                   # noqa: E402
from PyQt6.QtWidgets import QApplication, QInputDialog                           # noqa: E402

from gui.components.spikes_detector.edit_tools import HINTS                      # noqa: E402
from gui.components.spikes_detector.window import SpikesWorkbench                # noqa: E402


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


class Click:
    """A matplotlib mouse event for the tools: position given in data coordinates of an axes."""

    def __init__(self, ax, x, button=1):
        self.inaxes, self.xdata, self.button = ax, x, button
        self.x, self.y = ax.transData.transform((x, sum(ax.get_ylim()) / 2))


def spans(w):
    layer = w.session.active
    return [(int(a), int(b)) for a, b in zip(layer.starts, layer.ends)]


def test_boundaries_are_moved_by_dragging_the_lines(window, app):
    w = window
    tools = w.trace.tools
    w.select_event(1)                                        # [1500,1520)，1000 Hz：1 个采样点 = 1 ms
    w.inspect.boundaries_btn.click()
    assert tools.mode == "boundaries" and tools.edges == [1500, 1520] and tools.limits == (1110, 3200)
    assert w.guide.text() == HINTS["boundaries"] and w.inspect.boundaries_btn.isChecked() and len(tools._lines) == 2
    ax = w.trace.ax_zoom
    tools._press(Click(ax, 20.0))                            # 抓住终点那条线（距起点 20 ms）
    tools._motion(Click(ax, 31.0))
    tools._release(Click(ax, 31.0))
    assert tools.edges == [1500, 1531]
    tools._press(Click(ax, 0.0))
    tools._motion(Click(ax, -500.0))                         # 拖过头：停在前一个事件的终点
    tools._release(Click(ax, -500.0))
    assert tools.edges == [1110, 1531]
    tools.move_edge(0, 1495)
    QTest.keyClick(w, Qt.Key.Key_Return)                     # 回车确认
    assert tools.mode == "" and spans(w)[1] == (1495, 1531) and not w.inspect.boundaries_btn.isChecked()
    assert "Boundaries changed" in w.guide.text() and w.session.selected == 1
    w.inspect.boundaries_btn.click()
    tools.move_edge(1, 1600)
    QTest.keyClick(w, Qt.Key.Key_Escape)                     # Esc 放弃，不取消选中
    assert tools.mode == "" and spans(w)[1] == (1495, 1531) and w.session.selected == 1
    w.inspect.boundaries_btn.click()
    tools.move_edge(1, 1540)
    w.inspect.boundaries_btn.click()                         # 再点一次按钮也是确认
    assert spans(w)[1] == (1495, 1540)


def test_split_by_clicking_and_merge_from_the_menu(window, app):
    w = window
    w.select_event(2)
    w.inspect.split_btn.click()
    assert w.trace.tools.mode == "split"
    w.trace.tools._press(Click(w.trace.ax_zoom, 40.0))       # 距起点 40 ms → 3240
    assert w.trace.tools.mode == "" and spans(w)[2:] == [(3200, 3240), (3240, 3290)]
    w.select_event(2)
    w.inspect.merge_requested.emit(+1)
    assert spans(w)[2:] == [(3200, 3290)]
    w.select_event(0)
    w.inspect.merge_requested.emit(-1)                       # 前面没有事件：提示，不改
    assert spans(w)[0] == (1100, 1110) and "next to each other" in w.guide.text()


def test_add_and_exclude_by_dragging_on_the_trace(window, app, monkeypatch):
    w = window
    tools, ax = w.trace.tools, w.trace.ax_trace
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a, **k: ("spike", True)))
    w.add_btn.click()
    assert tools.mode == "add" and w.trace.controller.suspended
    tools._press(Click(ax, 2.0))
    tools._motion(Click(ax, 2.05))
    tools._release(Click(ax, 2.05))
    assert tools.mode == "" and not w.trace.controller.suspended
    assert (2000, 2050) in spans(w) and w.session.selected_span() == (2000, 2050) and w.inspect.label.text() == "spike"
    w.exclude_btn.click()
    tools._press(Click(ax, 3.1))
    tools._motion(Click(ax, 3.3))
    tools._release(Click(ax, 3.3))
    assert w.session.excluded_ranges() == [(3100, 3300)]
    assert sum(1 for p in w.trace.ax_trace.patches if getattr(p, "_npa_excluded", False)) == 1
    w.add_btn.click()
    QTest.keyClick(w, Qt.Key.Key_Escape)
    assert tools.mode == "" and not w.trace.controller.suspended
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a, **k: ("", False)))
    w.add_btn.click()
    tools._press(Click(ax, 2.5))
    tools._release(Click(ax, 2.6))
    assert (2500, 2600) not in spans(w)                      # 取消了类别对话框：不加
    w.edit_undo()
    w.edit_undo()
    assert w.session.excluded_ranges() == [] and (2000, 2050) not in spans(w)


def test_tools_need_the_corrected_view_and_a_selection(window):
    w = window
    w.inspect.boundaries_btn.click()                         # 没有选中事件
    assert w.trace.tools.mode == "" and not w.inspect.boundaries_btn.isChecked()
    w.set_view_mode("original")
    w.add_btn.click()
    assert w.trace.tools.mode == "" and "Corrected" in w.guide.text()
    w.select_event(0)
    assert not w.inspect.boundaries_btn.isEnabled() and not w.inspect.split_btn.isEnabled()
