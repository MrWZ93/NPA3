"""第 2 期 2E 的界面：标为已审核和"已确认"、Reviewed 页、确认和归档运行、导出和导入记录。"""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox, QDialog
from gui.components.spikes_detector.save_version import SaveVersionDialog

from core.analysis.exchange import import_package
from gui.components.spikes_detector.review_panel import ReviewDialog
from gui.components.spikes_detector.window import SpikesWorkbench

# 第一套（conftest）：events [1100,1110) spike、[1500,1520) step、[3200,3290) step；1000 Hz，4000 点
SECOND = [[1101, 1111, "ep1/ev1", "ep1", "event", 7, "", ""], [1700, 1750, "ep1/ev2", "ep1", "event", 9, "", ""],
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
    app.processEvents()
    yield w, first_events, second_events, imported["result"]["run_id"], second["run_id"]
    w.close()
    app.processEvents()


def statuses(w):
    return [w.session.row_status(i) for i in range(len(w.session.active.starts))]


def bands(w):
    return [(round(p.get_x(), 3), round(p.get_width(), 3), p._npa_reviewed)
            for p in w.trace.ax_trace.patches if hasattr(p, "_npa_reviewed")]


def review_rows(w):
    table = w.review.table
    return [[table.item(r, c).text() for c in range(3)] for r in range(table.rowCount())]


def run_titles(w):
    tree = w.results.tree
    return [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]


# ------------------------------------------------------------------ 审核区间
def test_marking_a_range_reviewed_confirms_the_untouched_events_in_it(two):
    w, first, second, run1, run2 = two
    library, dataset = w.library, w.session.dataset
    assert statuses(w) == ["", "", ""] and bands(w) == [] and "Nothing marked" in w.review.summary.text()
    w.select_event(1)
    w.edit_relabel("burst")                                   # 改过的事件不算"已确认"
    region = w.mark_reviewed((1000, 2000, "complete", "including_gaps"))
    row = library.get_review_region(region)
    assert (row["layer_kind"], row["target_run_id"], row["actor_name"]) == ("event", run1, w.session.user_name)
    assert statuses(w) == ["confirmed", "edited", ""]         # 第三个事件在区间外
    assert "1 event of this result now count" in w.guide.text()
    assert bands(w) == [(1.0, 1.0, "complete")]
    assert w.session.status_counts() == {"edited": 1, "confirmed": 1}
    entries = [w.events.label_combo.itemText(i) for i in range(w.events.label_combo.count())]
    assert "Confirmed  (1)" in entries
    w.events.label_combo.setCurrentIndex(entries.index("Confirmed  (1)"))
    assert w.session.order().tolist() == [0]
    w.events.label_combo.setCurrentIndex(0)

    w.select_event(0)
    w.edit_uncertain()                                        # 标了不确定也不算
    assert statuses(w) == ["uncertain", "edited", ""]
    w.edit_uncertain()
    assert statuses(w)[0] == "confirmed"

    w.mark_reviewed((3000, 4000, "exploratory", "events_only"))          # 不是"全部"：不确认事件
    assert statuses(w)[2] == "" and "confirmed" not in w.guide.text()
    assert bands(w) == [(1.0, 1.0, "complete"), (3.0, 1.0, "exploratory")]
    w.page_buttons["Reviewed"].click()
    assert w.pages.currentWidget() is w.review
    assert review_rows(w) == [["1.000 – 2.000", "everything", "yes"], ["3.000 – 4.000", "suspicious", "no"]]
    w.review.table.selectRow(1)
    assert w.review.detail.text().startswith("test run · event · checked: the detected events\n")
    assert "does not confirm" in w.review.detail.text()
    assert w.review.summary.text() == "2 reviewed ranges · 1 s reviewed completely"

    w.set_active_layer(second)                                # 审核不跨运行：另一次运行没有已确认的事件，也没有细带
    assert statuses(w) == ["", "edited", "", ""] and bands(w) == []   # 修正对所有运行生效，审核不是
    w.set_active_layer(first)
    assert bands(w) == [(1.0, 1.0, "complete"), (3.0, 1.0, "exploratory")]
    assert len(library.list_review_regions(dataset.id)) == 2


def test_review_can_be_retracted_and_undone(two):
    w, first, second, run1, run2 = two
    library, dataset = w.library, w.session.dataset
    region = w.mark_reviewed((0, 4000, "complete", "events_only"))
    assert statuses(w) == ["confirmed"] * 3
    w.edit_undo()                                             # 撤销"标为已审核"= 撤回
    assert statuses(w) == ["", "", ""] and library.get_review_region(region)["status"] == "retracted"
    assert library.list_review_regions(dataset.id) == [] and bands(w) == []

    region = w.mark_reviewed((0, 4000, "complete", "events_only"))
    w.page_buttons["Reviewed"].click()
    w.review.table.selectRow(0)
    assert w.review.retract_btn.isVisible() and "count as confirmed" in w.review.detail.text()
    w.review.retract_btn.click()
    assert statuses(w) == ["", "", ""] and review_rows(w) == [] and "retracted" in w.guide.text()
    assert len(library.list_review_regions(dataset.id, active_only=False)) == 2          # 撤回的都留着
    w.edit_undo()                                             # 撤销"撤回"
    assert statuses(w) == ["confirmed"] * 3 and len(review_rows(w)) == 1


def test_mark_reviewed_offers_the_range_and_the_view_and_needs_a_listed_layer(two, monkeypatch):
    w, first, second, run1, run2 = two
    w._set_range(1)                                           # 第一个电压段
    current = w.session.range
    w.trace.set_view_samples(current.start + 100, current.start + 300)
    choices = w.review_choices()
    assert choices[0] == (f"Current range · {current.label}", current.start, current.end)
    assert choices[1][1:] == (current.start + 100, current.start + 300) and "on screen" in choices[1][0]
    dialog = ReviewDialog("test run / events", choices, w)
    assert dialog.values() == (current.start, current.end, "complete", "events_only")    # 默认值
    dialog.range_combo.setCurrentIndex(1)
    dialog.selection_combo.setCurrentIndex(1)
    dialog.scope_combo.setCurrentIndex(1)
    assert dialog.values() == (current.start + 100, current.start + 300, "systematic", "including_gaps")

    monkeypatch.setattr(ReviewDialog, "exec", lambda self: ReviewDialog.DialogCode.Rejected)
    assert w.mark_reviewed() is None                          # 对话框取消：什么都不记
    monkeypatch.setattr(ReviewDialog, "exec", lambda self: ReviewDialog.DialogCode.Accepted)
    region = w.mark_reviewed()
    row = w.library.get_review_region(region)
    assert (row["start_sample"], row["end_sample"], row["selection"]) == (current.start, current.end, "complete")

    w._on_visibility(first, False)
    assert w.session.active is None
    assert w.mark_reviewed((0, 100, "complete", "events_only")) is None
    assert "List a result first" in w.guide.text()
    assert len(w.library.list_review_regions(w.session.dataset.id)) == 1


def test_reviewed_row_moves_the_view_there(two):
    w, first, second, run1, run2 = two
    w.mark_reviewed((3100, 3400, "complete", "events_only"))
    w._set_range(1)                                           # 第一个电压段 [1000, 2000)：区间在它外面
    w.page_buttons["Reviewed"].click()
    w.review.table.selectRow(0)
    assert w.session.range.start <= 3100 and 3400 <= w.session.range.end
    assert w.trace.view_samples() == (3100, 3400)


# ------------------------------------------------------------------ 确认、归档运行
def test_confirming_a_run_shows_a_tick_and_only_asks_once(two, monkeypatch):
    w, first, second, run1, run2 = two
    assert run_titles(w) == ["second run · latest", "test run"]
    assert w.results.run_actions(run1) == ["confirm", "archive"]
    monkeypatch.setattr(SaveVersionDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    assert w.run_action(run1, "confirm") is False and w.library.get_run(run1).status == "draft"
    monkeypatch.setattr(SaveVersionDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    assert w.run_action(run1, "confirm") is True
    run = w.library.get_run(run1)
    assert (run.status, run.confirmed_by) == ("confirmed", w.session.user_name)
    assert run_titles(w) == ["second run · latest", "Saved · test run"] and "Confirmed by" in w.results.tree.topLevelItem(1).toolTip(0)
    assert w.results.run_actions(run1) == ["unconfirm", "archive"]
    assert [a.text() for a in w.results.run_menu(run1).actions()] == ["Remove confirmation", "Archive run"]
    assert w.session.active_id == first                       # 列着的图层没有因为刷新而丢
    w.results.run_menu(run1).actions()[0].trigger()
    assert w.library.get_run(run1).status == "draft" and run_titles(w) == ["second run · latest", "test run"]


def test_archived_run_is_hidden_left_out_of_checks_and_can_come_back(two):
    w, first, second, run1, run2 = two
    w.select_event(0)
    w.edit_not_event()
    colours = {layer.id: layer.color for layer in w.session.all_layers()}
    assert w.results._subs[run2].text(0).endswith("0 agree · 1 differ")
    w._on_visibility(second, True)
    w.set_active_layer(second)
    assert w.run_action(run2, "archive") is True
    assert run_titles(w) == ["test run · latest"] and w.session.layer(second) is None
    assert w.session.active_id == first                       # 表格换到还在的那套结果
    assert [w.check.run_combo.itemText(i) for i in range(w.check.run_combo.count())] == ["test run"]
    assert w.results.archived_action.text() == "Show archived runs (1)" and not w.results.archived_action.isChecked()
    assert w.library.get_run(run2).status == "archived" and len(w.library.get_run(run2).layers) == 4
    assert {i: l.color for i, l in ((l.id, l) for l in w.session.all_layers())} == \
        {i: c for i, c in colours.items() if w.session.layer(i) is not None}       # 其余运行的颜色不变

    w.results.archived_action.setChecked(True)
    assert run_titles(w) == ["second run (archived)", "test run · latest"]
    assert w.results._subs[run2].text(0).count("agree") == 0  # 归档的运行不参加比对
    assert w.results.run_actions(run2) == ["unarchive"]
    assert w.run_action(run2, "unarchive") is True
    assert run_titles(w) == ["second run · latest", "test run"] and w.library.get_run(run2).status == "draft"
    assert w.results._subs[run2].text(0).endswith("0 agree · 1 differ")
    assert w.results.archived_action.text() == "Show archived runs"

    w.results.archived_action.setChecked(False)
    w.run_action(run1, "archive")
    w.run_action(run2, "archive")
    assert run_titles(w) == [] and "archived" in w.results.empty.text()
    assert w.results.stack.currentWidget() is w.results.empty and w.session.active is None


# ------------------------------------------------------------------ 导出、导入记录
def test_export_and_import_records_from_the_window(two, tmp_path, monkeypatch):
    w, first, second, run1, run2 = two
    w.select_event(0)
    w.edit_relabel("blip")
    w.mark_reviewed((0, 4000, "complete", "events_only"))
    w.run_action(run1, "confirm", ask=False)
    path = str(tmp_path / "out" / "npa-records.json")
    os.makedirs(os.path.dirname(path))
    summary = w.export_records(folder=str(tmp_path), path=path)
    assert summary == {"datasets": 1, "corrections": 1, "review_regions": 1, "runs": 1}
    assert "Exported 1 corrections, 1 reviewed ranges and 1 run states of 1 recording" in w.guide.text()
    data = json.load(open(path, encoding="utf-8"))
    assert data["format"] == "npa-records/1" and len(data["datasets"][0]["corrections"]) == 1
    assert w.export_records(folder=str(tmp_path / "out"), path=str(tmp_path / "empty.json"))["datasets"] == 0
    assert "Nothing to export" in w.guide.text()

    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda parent, title, text: shown.append(text))
    monkeypatch.setattr(QMessageBox, "warning", lambda parent, title, text: shown.append("warning: " + text))
    w.session.undo_stack.clear()
    with w.library.transaction() as conn:                     # 把库里的记录清掉，再从文件读回来
        conn.execute("DELETE FROM correction")
        conn.execute("DELETE FROM review_region")
        conn.execute("UPDATE run SET status = 'draft', confirmed_by = NULL, confirmed_at = NULL")
    w.session.refresh_runs()
    w.session._rebuild_kind(None)
    w._runs_changed()
    assert statuses(w) == ["", "", ""] and run_titles(w) == ["second run · latest", "test run"]
    result = w.import_records(path)
    assert (result["corrections_added"], result["regions_added"], result["runs_updated"]) == (1, 1, 1)
    assert "Corrections: 1 added, 0 already here" in shown[-1] and "not in this library" not in shown[-1]
    assert statuses(w) == ["edited", "confirmed", "confirmed"]                # 界面跟着变
    assert run_titles(w) == ["second run · latest", "Saved · test run"]
    assert w.session.active.labels[w.session.active.codes[0]] == "blip"
    assert w.import_records(path)["corrections_existing"] == 1

    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    assert w.import_records(str(bad)) is None and shown[-1].startswith("warning: ")
