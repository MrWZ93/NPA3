"""第 2 期 2C：新运行与修正的比对（Check 页、裁决）、两套结果对比（点横带、Other layers here、表格筛选）。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication

from core.analysis import review
from core.analysis.exchange import import_package
from gui.components.spikes_detector.window import SpikesWorkbench

# 第一套（conftest）：events [1100,1110) spike、[1500,1520) step、[3200,3290) step
# 第二套：边界略不同的 [1101,1111)；一个跨过 [1500,1520) 的长事件 [1400,1600)；一个新的 [3600,3650)
SECOND = [[1101, 1111, "ep1/ev1", "ep1", "event", 7, "", ""], [1400, 1600, "ep1/ev2", "ep1", "event", 9, "", ""],
          [3600, 3650, "ep2/ev1", "ep2", "weak", 5, "", ""]]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def two(app, imported, lda, make_package, tmp_path):
    package, _ = make_package(title="second run", events=SECOND)
    second = import_package(package, imported["library"])
    w = SpikesWorkbench(library=imported["library"], bridge_config_dir=str(tmp_path / "config"), bridge_port=0)
    w.show()
    w.open_file(lda["path"], wait=True)
    first_events = imported["layers"]["events"]
    second_events = {i["name"]: i["layer_id"] for i in second["layers"]}["events"]
    w._on_visibility(first_events, True)
    w._on_visibility(second_events, True)
    app.processEvents()
    yield w, first_events, second_events, imported["result"]["run_id"], second["run_id"]
    w.close()
    app.processEvents()


def check_rows(w):
    table = w.check.table
    return [[table.item(r, c).text() for c in range(4)] for r in range(table.rowCount())]


def sub_text(w, run_id):
    return w.results._subs[run_id].text(0)


# ------------------------------------------------------------------ 比对
def test_run_list_and_check_page_show_how_each_run_agrees(two):
    w, first, second, run1, run2 = two
    assert "agree" not in sub_text(w, run1) and "No corrections yet" in w.check.summary.text()
    w.select_event(0)
    w.edit_relabel("event")                                  # 第二套在这里也叫 event
    w.select_event(2)
    w.edit_not_event()                                       # [3200,3290)：第二套没有 → 一致
    assert sub_text(w, run1).endswith("your corrections on this version: 2") and sub_text(w, run2).endswith("2 agree")
    w.show_check(run1)
    assert w.pages.currentWidget() is w.check and w.page_buttons["Check"].isChecked()
    assert w.check.summary.text() == "2 corrections: 1 label differs · 1 differs"
    assert check_rows(w) == [["1.1000", "event", "spike", "label differs"], ["3.2000", "no event", "step", "differs"]]
    w.check.show_run(run2)
    assert check_rows(w) == [] and w.check.summary.text() == "2 corrections: 2 agrees"       # 默认只列需要看的
    w.check.filter_combo.setCurrentIndex(w.check.filter_combo.findData("all"))
    assert [row[3] for row in check_rows(w)] == ["agrees", "agrees"]
    w.edit_undo()
    assert w.check.summary.text() == "1 correction: 1 agrees"                                 # 修正变了：页面跟着算


def test_choosing_a_row_shows_that_place_in_that_run(two):
    w, first, second, run1, run2 = two
    w.select_event(1)
    w.edit_not_event()                                       # [1500,1520)
    w.show_check(run2)
    assert check_rows(w) == [["1.5000", "no event", "event", "needs ruling"]]
    w.check.table.selectRow(0)
    assert w.session.active_id == second and w.session.selected_span() == (1400, 1600)
    lo, hi = w.trace.view_samples()
    assert lo <= 1400 and hi >= 1600 and hi - lo < 1500
    assert w.check.keep_btn.isVisibleTo(w.check) and "extends beyond" in w.check.detail.text()


def test_ruling_keep_or_accept(two):
    w, first, second, run1, run2 = two
    library, dataset = w.library, w.session.dataset
    w.select_event(1)
    w.edit_not_event()
    w.show_check(run2)
    w.check.table.selectRow(0)
    assert len(w.session.layer(second).starts) == 3 and bool(w.session.layer(second).needs_ruling[1])
    w.check.keep_btn.click()                                 # 我的修正算数：范围扩到包住那个长事件
    row = library.list_corrections(dataset.id, "event")[0]
    assert (row["action"], row["start_sample"], row["end_sample"], row["events"]) == ("rule", 1400, 1600, [])
    assert [int(s) for s in w.session.layer(second).starts] == [1101, 3600]                   # 长事件不再显示
    assert sub_text(w, run2).endswith("your corrections on this version: 1") and "kept" in w.guide.text()
    w.edit_undo()                                            # 回到需要裁决
    assert library.list_corrections(dataset.id, "event")[0]["action"] == "delete"
    w.check.refresh()
    w.check.table.selectRow(0)
    w.check.accept_btn.click()                               # 这版是对的：用它的结果当新的断言
    row = library.list_corrections(dataset.id, "event")[0]
    assert row["events"] == [(1400, 1600, "event", False)] and row["reason"] == "accepted this run's result"
    assert [int(s) for s in w.session.layer(second).starts] == [1101, 1400, 3600]
    assert sub_text(w, run2).endswith("your corrections on this version: 1")
    with pytest.raises(review.EditError):
        review.rule(library, second, row["id"], True, "Zhe")                                  # 已经不需要裁决


# ------------------------------------------------------------------ 两套结果对比
def test_clicking_a_lane_selects_that_layers_event(two):
    w, first, second, run1, run2 = two
    assert w.session.active_id == first
    w.trace.lane_clicked.emit(second, 3620, 5)
    assert w.session.active_id == second and w.session.selected_span() == (3600, 3650)
    w.trace.lane_clicked.emit(first, 1505, 5)
    assert w.session.active_id == first and w.session.selected_span() == (1500, 1520)
    assert "background" in w.events.swatch.styleSheet() and w.session.layer(first).color in w.events.swatch.styleSheet()


def test_inspect_lists_the_same_event_in_other_layers(two):
    w, first, second, run1, run2 = two
    w.select_event(0)
    text = w.inspect.others.text()
    assert w.inspect.others.isVisibleTo(w.inspect) and "second run" in text and "event" in text
    assert "start +1.00 ms, end +1.00 ms" in text
    w.inspect.goto_other.emit(second, 0)
    assert w.session.active_id == second and w.session.selected == 0 and "test run" in w.inspect.others.text()
    w.select_event(2)                                        # [3600,3650)：第一套没有
    assert "Nothing here" in w.inspect.others.text()
    w._on_visibility(first, False)                           # 只剩一套：这一栏不显示
    w.select_event(0)
    assert not w.inspect.others.isVisibleTo(w.inspect)


def test_table_and_gallery_filter_by_comparison(two, app):
    w, first, second, run1, run2 = two
    combo = w.events.label_combo
    texts = [combo.itemText(i) for i in range(combo.count())]
    assert "Only here vs second run  (1)" in texts and "In both vs second run  (2)" in texts
    combo.setCurrentIndex(texts.index("Only here vs second run  (1)"))
    assert [w.events.model.event_of(r) for r in range(w.events.model.rowCount())] == [2]      # [3200,3290)
    g = w.open_gallery()
    app.processEvents()
    assert [e for e in g.model.entries] == [("event", 2)] and g.counts.text().startswith("only here vs second run")
    combo.setCurrentIndex(0)
    assert w.events.model.rowCount() == 3 and len(g.model.entries) == 3
    w.set_active_layer(second)
    texts = [combo.itemText(i) for i in range(combo.count())]
    assert "Only here vs test run  (1)" in texts                                              # 反过来看另一套独有的
    w._on_visibility(first, False)
    assert not any("vs" in combo.itemText(i) for i in range(combo.count()))                   # 没有可比的了
