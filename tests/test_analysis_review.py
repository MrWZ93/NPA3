"""修正落到分析库里（第 2 期 2A）：库第 2 版、写入、取代、撤销、恢复、对一次运行的比对、权限。"""
import os
import sqlite3

import numpy as np
import pytest

from api.service import ApiError, Service
from core.analysis import corrections as c
from core.analysis import review
from core.analysis.exchange import import_package
from core.analysis.store import Library

# conftest 的合成运行（1000 Hz，4000 点）：events 图层三个事件
#   [1100,1110) spike、[1500,1520) step、[3200,3290) step；subevents 图层三个；epochs 两个


@pytest.fixture
def events(imported):
    return imported["layers"]["events"]


def rows(library, layer_id):
    return [(row.start, row.end, row.label, row.source) for row in review.effective(library, layer_id)[0].rows]


# ------------------------------------------------------------------ 库升级
def test_version_1_library_is_upgraded_in_place_with_a_backup(tmp_path, lda, make_package):
    directory = str(tmp_path / "old")
    lib = Library(directory)
    package, _ = make_package()
    run_id = import_package(package, lib)["run_id"]
    lib.close()
    conn = sqlite3.connect(os.path.join(directory, "library.sqlite"))           # 退回第 1 版的样子
    conn.executescript("DROP TABLE correction; DROP TABLE review_region; UPDATE meta SET value='1' WHERE key='schema_version';")
    conn.commit()
    before = conn.execute("SELECT COUNT(*) FROM event").fetchone()[0]
    conn.close()

    lib = Library(directory)
    assert lib.meta("schema_version") == "2" and lib.get_run(run_id) is not None
    backup = os.path.join(directory, "library.sqlite.v1.bak")
    assert os.path.exists(backup)
    old = sqlite3.connect(backup)
    assert old.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == "1"
    assert old.execute("SELECT COUNT(*) FROM event").fetchone()[0] == before
    old.close()
    assert lib._conn().execute("SELECT COUNT(*) FROM event").fetchone()[0] == before          # 原有数据没动
    assert lib.list_corrections(lib.run_dataset(run_id).id) == []
    lib.close()


def test_newer_library_is_refused(tmp_path):
    lib = Library(str(tmp_path / "lib"))
    lib._conn().execute("UPDATE meta SET value = '3' WHERE key = 'schema_version'")
    lib.close()
    with pytest.raises(RuntimeError, match="newer"):
        Library(str(tmp_path / "lib"))


# ------------------------------------------------------------------ 修正的写入和读回
def test_relabel_is_stored_as_an_assertion_with_what_the_algorithm_said(imported, events):
    library = imported["library"]
    correction_id = review.apply_edit(library, events, "relabel", "Zhe", remove=[(1100, 1110)],
                                      add=[(1100, 1110, "step")], reason="clearly a plateau")
    row = library.get_correction(correction_id)
    assert (row["start_sample"], row["end_sample"], row["layer_kind"], row["action"]) == (1100, 1110, "event", "relabel")
    assert row["events"] == [(1100, 1110, "step", False)] and row["status"] == "active" and row["superseded_by"] is None
    assert row["target_run_id"] == imported["result"]["run_id"] and row["actor_name"] == "Zhe"
    assert row["reason"] == "clearly a plateau" and row["created_at"]
    before = row["before"]
    assert before["layer_id"] == events and before["replaces"] == []
    assert [(e["start_sample"], e["end_sample"], e["label"]) for e in before["events"]] == [(1100, 1110, "spike")]
    assert rows(library, events) == [(1100, 1110, "step", c.RELABELLED), (1500, 1520, "step", c.ALGORITHM),
                                     (3200, 3290, "step", c.ALGORITHM)]
    stored = library.layer_intervals(events)                                     # 算法结果原样还在
    assert list(stored[0]) == [1100, 1500, 3200] and [stored[3][k] for k in stored[2]] == ["spike", "step", "step"]


def test_delete_and_geometry_edits(imported, events):
    library = imported["library"]
    review.apply_edit(library, events, "delete", "Zhe", remove=[(1100, 1110)])
    review.apply_edit(library, events, "move_boundary", "Zhe", remove=[(1500, 1520)], add=[(1495, 1530, "step")])
    review.apply_edit(library, events, "add", "Zhe", add=[(2000, 2040, "spike")])
    assert rows(library, events) == [(1495, 1530, "step", c.CORRECTED), (2000, 2040, "spike", c.CORRECTED),
                                     (3200, 3290, "step", c.ALGORITHM)]
    listed = library.list_corrections(library.layer_dataset(events).id, "event")
    assert [(r["action"], r["start_sample"], r["end_sample"]) for r in listed] == [
        ("delete", 1100, 1110), ("move_boundary", 1495, 1530), ("add", 2000, 2040)]
    assert [r["action"] for r in library.list_corrections(library.layer_dataset(events).id, "event", 1900, 2100)] == ["add"]
    assert library.list_corrections(library.layer_dataset(events).id, "subevent") == []       # 按图层种类分开


def test_editing_again_supersedes_and_undo_brings_the_earlier_one_back(imported, events):
    library = imported["library"]
    first = review.apply_edit(library, events, "relabel", "Zhe", remove=[(1100, 1110)], add=[(1100, 1110, "step")])
    second = review.apply_edit(library, events, "relabel", "Zhe", remove=[(1100, 1110)], add=[(1100, 1110, "burst")])
    assert library.get_correction(first)["status"] == "superseded" and library.get_correction(first)["superseded_by"] == second
    assert library.get_correction(second)["before"]["replaces"] == [first]
    assert rows(library, events)[0] == (1100, 1110, "burst", c.RELABELLED)

    log = review.undo(library, second, "Zhe")
    assert library.get_correction(second)["status"] == "superseded" and library.get_correction(second)["superseded_by"] == log
    assert library.get_correction(first)["status"] == "active" and library.get_correction(first)["superseded_by"] is None
    entry = library.get_correction(log)
    assert (entry["action"], entry["status"], entry["events"], entry["before"]["retires"]) == ("undo", "log", None, second)
    assert rows(library, events)[0] == (1100, 1110, "step", c.RELABELLED)
    review.undo(library, first, "Zhe")
    assert rows(library, events)[0] == (1100, 1110, "spike", c.ALGORITHM)
    with pytest.raises(ValueError):
        review.undo(library, first, "Zhe")                                        # 已经不是有效的了
    everything = library.list_corrections(library.layer_dataset(events).id, active_only=False)
    assert len(everything) == 4                                                   # 两次修改 + 两条撤销记录，一行没删


def test_restore_original_drops_the_assertions_in_a_range(imported, events):
    library = imported["library"]
    first = review.apply_edit(library, events, "relabel", "Zhe", remove=[(1100, 1110)], add=[(1100, 1110, "step")])
    second = review.apply_edit(library, events, "relabel", "Zhe", remove=[(1100, 1110)], add=[(1100, 1110, "burst")])
    review.apply_edit(library, events, "delete", "Zhe", remove=[(3200, 3290)])
    retired = review.restore_original(library, events, 1100, 1110, "Zhe")
    assert len(retired) == 1 and library.get_correction(second)["status"] == "superseded"
    assert library.get_correction(first)["status"] == "superseded"               # 恢复算法结果：更早的也不回来
    assert rows(library, events) == [(1100, 1110, "spike", c.ALGORITHM), (1500, 1520, "step", c.ALGORITHM)]


def test_marks(imported, events):
    library = imported["library"]
    review.add_mark(library, events, "uncertain", 1500, 1520, "Zhe", "not sure")
    first = review.add_mark(library, events, "exclude", 3000, 3250, "Zhe")
    second = review.add_mark(library, events, "exclude", 3240, 3400, "Zhe")       # 重叠的排除区间合并
    result = review.effective(library, events)[0]
    assert [(row.uncertain, row.excluded) for row in result.rows] == [(False, False), (True, False), (False, True)]
    merged = library.get_correction(second)
    assert (merged["start_sample"], merged["end_sample"], merged["events"]) == (3000, 3400, None)
    assert library.get_correction(first)["status"] == "superseded"
    with pytest.raises(c.EditError):
        review.add_mark(library, events, "relabel", 0, 10, "Zhe")
    with pytest.raises(c.EditError):
        review.add_mark(library, events, "exclude", 3900, 5000, "Zhe")            # 超出记录


def test_taking_a_mark_off_and_undoing_a_restore(imported, events):
    library = imported["library"]
    mark = review.add_mark(library, events, "uncertain", 1500, 1520, "Zhe")
    assert [m["id"] for m in review.marks_at(library, events, 1500, 1520, "uncertain")] == [mark]
    assert review.marks_at(library, events, 1100, 1110) == []
    log = review.remove_mark(library, mark, "Zhe")
    assert review.marks_at(library, events, 1500, 1520) == [] and not review.effective(library, events)[0].rows[1].uncertain
    review.revive(library, log, "Zhe")                                            # 撤销"取消标记"
    assert review.effective(library, events)[0].rows[1].uncertain
    with pytest.raises(ValueError):
        review.revive(library, log, "Zhe")                                        # 只能撤一次
    with pytest.raises(c.EditError):
        review.remove_mark(library, 999, "Zhe")

    edit = review.apply_edit(library, events, "delete", "Zhe", remove=[(1100, 1110)])
    logs = review.restore_original(library, events, 1100, 1110, "Zhe")
    assert len(review.effective(library, events)[0].rows) == 3
    review.revive(library, logs[0], "Zhe")                                        # 撤销"恢复算法结果"
    assert len(review.effective(library, events)[0].rows) == 2 and library.get_correction(edit)["status"] == "active"
    logs = review.restore_original(library, events, 1100, 1110, "Zhe")
    review.apply_edit(library, events, "relabel", "Zhe", remove=[(1100, 1110)], add=[(1100, 1110, "x")])
    with pytest.raises(ValueError, match="since"):
        review.revive(library, logs[0], "Zhe")                                    # 那里已经有了新的修正


def test_edits_that_cannot_be_made(imported, events):
    library = imported["library"]
    with pytest.raises(c.EditError, match="No event at"):
        review.apply_edit(library, events, "delete", "Zhe", remove=[(1, 2)])
    with pytest.raises(c.EditError, match="overlaps another event"):
        review.apply_edit(library, events, "add", "Zhe", add=[(1505, 1600, "x")])
    with pytest.raises(c.EditError, match="outside the recording"):
        review.apply_edit(library, events, "add", "Zhe", add=[(3990, 4100, "x")])
    with pytest.raises(c.EditError):
        review.apply_edit(library, imported["layers"]["baseline"], "delete", "Zhe", remove=[(1, 2)])
    assert library.list_corrections(library.layer_dataset(events).id, active_only=False) == []


# ------------------------------------------------------------------ 修正对另一次运行（3.1、3.5）
def second_run(imported, make_package, tmp_path, events_rows):
    package, _ = make_package(title="second run", events=events_rows)
    result = import_package(package, imported["library"])
    return result, {item["name"]: item["layer_id"] for item in result["layers"]}


def test_corrections_apply_to_a_later_run_and_are_checked_against_it(imported, events, make_package, tmp_path):
    library = imported["library"]
    review.apply_edit(library, events, "relabel", "Zhe", remove=[(1100, 1110)], add=[(1100, 1110, "step")])
    review.apply_edit(library, events, "delete", "Zhe", remove=[(1500, 1520)])
    review.apply_edit(library, events, "add", "Zhe", add=[(2000, 2040, "spike")])
    # 新一版：第一个事件边界略有不同、类别改对了；误检还在；漏检补上了；多出一个新的
    result, layers = second_run(imported, make_package, tmp_path, [
        [1101, 1111, "ep1/ev1", "ep1", "step", 7, "", ""], [1500, 1520, "ep1/ev2", "ep1", "step", 12.5, "", ""],
        [1998, 2042, "ep1/ev3", "ep1", "spike", 9, "", ""], [3200, 3290, "ep2/ev1", "ep2", "step", 1e3, "", ""],
        [3600, 3650, "ep2/ev2", "ep2", "spike", 5, "", ""]])
    assert rows(library, layers["events"]) == [
        (1101, 1111, "step", c.ALGORITHM),            # 用这版自己的边界；类别本来就对，不算被改
        (2000, 2040, "spike", c.CORRECTED),           # 用户断言的边界
        (3200, 3290, "step", c.ALGORITHM), (3600, 3650, "spike", c.ALGORITHM)]
    check = review.check_run(library, result["run_id"])
    assert check["counts"] == {"agree": 2, "label_differs": 0, "disagree": 1, "needs_ruling": 0, "not_covered": 0, "skipped": 0}
    layer = check["layers"][0]
    assert layer["layer_kind"] == "event" and layer["layer_id"] == layers["events"]
    assert [(r["verdict"], r["detail"]) for r in layer["results"]] == [
        ("agree", ""), ("disagree", "still detected (1 event)"), ("agree", "")]
    first = review.check_run(library, imported["result"]["run_id"])             # 原来那版：三处都没做对
    assert first["counts"]["agree"] == 0 and first["counts"]["label_differs"] == 1 and first["counts"]["disagree"] == 2


def test_check_run_with_no_layer_of_that_kind_and_custom_tolerance(imported, events, make_package, tmp_path):
    library = imported["library"]
    review.apply_edit(library, imported["layers"]["subevents"], "delete", "Zhe", remove=[(1502, 1510)])
    review.apply_edit(library, events, "move_boundary", "Zhe", remove=[(3200, 3290)], add=[(3200, 3260, "step")])

    def drop_subevents(manifest, directory):
        manifest["layers"] = [l for l in manifest["layers"] if l["name"] != "subevents"]

    package, _ = make_package(title="third run", mutate=drop_subevents)
    result = import_package(package, library)
    check = review.check_run(library, result["run_id"])
    by_kind = {layer["layer_kind"]: layer for layer in check["layers"]}
    assert by_kind["subevent"]["layer_id"] is None and by_kind["subevent"]["results"][0]["verdict"] == "not_covered"
    assert by_kind["event"]["results"][0]["verdict"] == "disagree"               # 终点差 30 个点，容差 15
    loose = review.check_run(library, result["run_id"], tolerance=(0.2, 0.6))
    assert {l["layer_kind"]: l for l in loose["layers"]}["event"]["results"][0]["verdict"] == "agree"
    assert loose["tolerance"] == {"ms": 0.2, "fraction": 0.6}
    with pytest.raises(c.EditError):
        review.check_run(library, "R_missing")


# ------------------------------------------------------------------ 服务层：只有用户能改
def test_service_lets_only_the_user_edit(imported, events):
    service = Service(imported["library"])
    for method in ("apply_edit", "add_mark", "undo_correction", "restore_original", "effective_layer", "check_run_for_ui"):
        assert method not in Service.METHODS                                      # 本机接口里没有这些名字
    for kind in ("ai", "script"):
        with pytest.raises(ApiError) as info:
            service.apply_edit(events, "delete", remove=[(1100, 1110)], actor_kind=kind, actor_name="Claude")
        assert info.value.code == "actor_not_allowed" and info.value.http_status == 403
        with pytest.raises(ApiError):
            service.add_mark(events, "uncertain", 1100, 1110, actor_kind=kind)
        with pytest.raises(ApiError):
            service.undo_correction(1, actor_kind=kind)
        with pytest.raises(ApiError):
            service.restore_original(events, 0, 4000, actor_kind=kind)
    with pytest.raises(ApiError) as info:
        service.call("apply_edit", {"layer_id": events}, actor_kind="ai")
    assert info.value.code == "not_found"
    assert imported["library"].list_corrections(imported["library"].layer_dataset(events).id, active_only=False) == []

    correction_id = service.apply_edit(events, "delete", remove=[(1100, 1110)], actor_name="Zhe")
    assert len(service.effective_layer(events)[0].rows) == 2
    assert service.check_run_for_ui(imported["result"]["run_id"])["counts"]["disagree"] == 1
    service.undo_correction(correction_id, actor_name="Zhe")
    assert len(service.effective_layer(events)[0].rows) == 3
    with pytest.raises(ApiError) as info:                                         # 做不了的修改变成清楚的错误
        service.apply_edit(events, "add", add=[(1105, 1300, "x")])
    assert info.value.code == "invalid_argument" and "overlaps another event" in info.value.message
