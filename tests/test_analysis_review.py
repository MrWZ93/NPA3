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


@pytest.mark.parametrize("accept", [False, True])
@pytest.mark.parametrize("scenario", ["new_crossing", "left_tolerance", "new_shared_event"])
def test_rule_reaches_fixed_point_and_keeps_tolerated_events(library, make_package, write_lda, tmp_path, accept, scenario):
    source = write_lda(tmp_path / "rule.tdms", rate=50000.0)
    spans = {"new_crossing": [(850, 1008), (940, 1300)],
             "left_tolerance": [(795, 880), (900, 1200)],
             "new_shared_event": [(940, 1300), (1292, 1308)]}[scenario]
    def without_subevents(manifest, directory):
        manifest["layers"] = [item for item in manifest["layers"] if item["name"] != "subevents"]
    package, _ = make_package(lda=source, mutate=without_subevents, events=[
        [s, e, f"ep1/ev{i}", "ep1", "step", 1, "", ""] for i, (s, e) in enumerate(spans)])
    run = import_package(package, library)
    layer = next(item["layer_id"] for item in run["layers"] if item["name"] == "events")
    dataset = library.layer_dataset(layer)
    if scenario == "left_tolerance":
        library.add_correction(dataset.id, "event", 800, 950, "delete", "tester", events=[])
    if scenario == "new_shared_event":
        library.add_correction(dataset.id, "event", 1300, 1400, "delete", "tester", events=[])
    current = library.add_correction(dataset.id, "event", 1000, 1100, "delete", "tester", events=[])
    settled = review.rule(library, layer, current, accept, "tester")
    saved = library.get_correction(settled)
    assert all(saved["start_sample"] <= s < e <= saved["end_sample"] for s, e, *_ in saved["events"])
    assert review.check_run(library, run["run_id"])["counts"]["needs_ruling"] == 0
    result = review.effective(library, layer)[0]
    assert result.ruling == []
    if accept:
        assert [(r.start, r.end) for r in result.rows] == spans
        assert result.hidden == []
        assert review.check_run(library, run["run_id"])["counts"]["agree"] == 1
    else:
        assert result.rows == []
    assert library.get_correction(current)["superseded_by"] == settled


def test_keep_rule_encloses_events_from_older_tolerated_assertion(imported, events):
    library = imported["library"]
    dataset = library.layer_dataset(events)
    # An older rule may already have stored a tolerated event outside its range.
    old = library.add_correction(dataset.id, "event", 1505, 1515, "rule", "tester",
                                 events=[(1499, 1515, "kept", False)])
    settled = review.rule(library, events, old, False, "tester")
    saved = library.get_correction(settled)
    assert saved["events"] == [(1499, 1515, "kept", False)]
    assert all(saved["start_sample"] <= s < e <= saved["end_sample"] for s, e, *_ in saved["events"])


@pytest.mark.parametrize("mark", ["uncertain", "exclude"])
def test_missing_layer_still_skips_marked_assertions(imported, make_package, mark):
    library = imported["library"]
    layer = imported["layers"]["subevents"]
    review.apply_edit(library, layer, "delete", "tester", remove=[(1502, 1510)])
    review.add_mark(library, layer, mark, 1502, 1510, "tester")
    def without_subevents(manifest, directory):
        manifest["layers"] = [item for item in manifest["layers"] if item["name"] != "subevents"]
    package, _ = make_package(title="missing kind", mutate=without_subevents)
    run = import_package(package, library)
    result = review.check_run(library, run["run_id"])
    assert result["counts"]["skipped"] == 1 and result["counts"]["not_covered"] == 0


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
    conn.executescript("DROP TABLE correction; DROP TABLE review_region; ALTER TABLE run DROP COLUMN saved_name; ALTER TABLE run DROP COLUMN saved_note; UPDATE meta SET value='1' WHERE key='schema_version';")
    conn.commit()
    before = conn.execute("SELECT COUNT(*) FROM event").fetchone()[0]
    conn.close()

    lib = Library(directory)
    assert lib.meta("schema_version") == "3" and lib.get_run(run_id) is not None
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
    lib._conn().execute("UPDATE meta SET value = '4' WHERE key = 'schema_version'")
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


# ------------------------------------------------------------------ 2C：AI 的只读接口
def api(service, method, **params):
    return service.call(method, params, actor_kind="ai", actor_name="Claude")


def test_ai_reads_corrections_and_run_checks_but_cannot_write(imported, events, make_package):
    library = imported["library"]
    service = Service(library)
    dataset = imported["result"]["dataset"]
    assert api(service, "list_corrections", dataset=dataset) == {"corrections": [], "total": 0}
    assert "check" not in api(service, "list_runs", dataset=dataset)["runs"][0]              # 还没有修正：不带小结
    service.apply_edit(events, "relabel", remove=[(1100, 1110)], add=[(1100, 1110, "step")], reason="plateau", actor_name="Zhe")
    service.apply_edit(events, "delete", remove=[(1500, 1520)], actor_name="Zhe")
    service.add_mark(events, "uncertain", 3200, 3290, actor_name="Zhe")
    undone = service.apply_edit(events, "delete", remove=[(3200, 3290)], actor_name="Zhe")
    service.undo_correction(undone, actor_name="Zhe")

    listed = api(service, "list_corrections", dataset=dataset)
    assert listed["total"] == 3 and [c["action"] for c in listed["corrections"]] == ["relabel", "delete", "uncertain"]
    first = listed["corrections"][0]
    assert first["asserted_events"] == [{"start_sample": 1100, "end_sample": 1110, "label": "step", "boundaries_asserted": False}]
    assert first["algorithm_result_then"] == [{"start_sample": 1100, "end_sample": 1110, "label": "spike"}]
    assert (first["reason"], first["actor_name"], first["made_on_run"], first["start_s"]) == (
        "plateau", "Zhe", imported["result"]["run_id"], pytest.approx(1.1))
    assert listed["corrections"][1]["asserted_events"] == [] and listed["corrections"][2]["asserted_events"] is None
    assert api(service, "list_corrections", dataset=dataset, include_superseded=True)["total"] == 4   # 被撤销的那条；记录行不列
    assert api(service, "list_corrections", dataset=dataset, layer_kind="subevent")["total"] == 0
    assert api(service, "list_corrections", dataset=dataset, start_sample=1400, end_sample=1600)["total"] == 1

    check = api(service, "check_run", run_id=imported["result"]["run_id"])
    assert check["counts"]["label_differs"] == 1 and check["counts"]["disagree"] == 1 and check["items_total"] == 2
    item = check["items"][1]
    assert (item["verdict"], item["detail"], item["action"]) == ("disagree", "still detected (1 event)", "delete")
    assert item["this_run_found"] == [{"start_sample": 1500, "end_sample": 1520, "label": "step"}]
    assert api(service, "check_run", run_id=imported["result"]["run_id"], verdicts=["agree"])["items"] == []
    assert api(service, "list_runs", dataset=dataset)["runs"][0]["check"]["disagree"] == 1

    # 新一版：类别改对了，误检去掉了 → 推送的返回里直接带比对小结
    package, _ = make_package(title="v2", events=[[1100, 1110, "ep1/ev2", "ep1", "step", 7, "", ""],
                                                  [3200, 3290, "ep2/ev1", "ep2", "step", 1e3, "", ""]])
    pushed = api(service, "push_run", package_path=package)
    assert pushed["check"]["agree"] == 2 and pushed["check"]["disagree"] == 0 and pushed["check"]["skipped"] == 0
    assert "check" not in api(service, "push_run", package_path=package, dry_run=True)

    for method in ("apply_edit", "add_mark", "undo_correction", "restore_original", "remove_mark", "revive_correction"):
        with pytest.raises(ApiError) as info:
            api(service, method, layer_id=events)
        assert info.value.code == "not_found"
    for bad in ({"run_id": "R_x"}, {"run_id": imported["result"]["run_id"], "tolerance_ms": -1},
                {"run_id": imported["result"]["run_id"], "limit": 0}):
        with pytest.raises(ApiError):
            api(service, "check_run", **bad)


def test_ai_compares_two_layers(imported, events, make_package):
    service = Service(imported["library"])
    package, _ = make_package(title="v2", events=[[1102, 1112, "ep1/ev1", "ep1", "event", 7, "", ""],
                                                  [1500, 1508, "ep1/ev2", "ep1", "event", 1, "", ""],
                                                  [1510, 1520, "ep1/ev3", "ep1", "event", 1, "", ""],
                                                  [3600, 3650, "ep2/ev1", "ep2", "weak", 5, "", ""]])
    other = {i["name"]: i["layer_id"] for i in api(service, "push_run", package_path=package)["layers"]}["events"]
    result = api(service, "compare_layers", layer_a=events, layer_b=other)
    assert result["counts"] == {"one_to_one": 1, "multi_a": 1, "multi_b": 2, "only_a": 1, "only_b": 1}
    assert [(i["start_sample"], i["label"]) for i in result["items"]] == [(3200, "step")] and result["relation"] == "only_a"
    only_b = api(service, "compare_layers", layer_a=events, layer_b=other, relation="only_b")
    assert [(i["start_sample"], i["label"]) for i in only_b["items"]] == [(3600, "weak")]
    paired = api(service, "compare_layers", layer_a=events, layer_b=other, relation="one_to_one")["items"][0]
    assert (paired["start_difference_ms"], paired["end_difference_ms"], paired["other_label"]) == (2.0, 2.0, "event")
    assert [i["start_sample"] for i in api(service, "compare_layers", layer_a=events, layer_b=other, relation="multi_b")["items"]] == [1500, 1510]
    with pytest.raises(ApiError):
        api(service, "compare_layers", layer_a=events, layer_b=imported["layers"]["baseline"])
    with pytest.raises(ApiError):
        api(service, "compare_layers", layer_a=events, layer_b=other, relation="nonsense")


def test_query_events_by_feature_and_in_the_corrected_view(imported, events):
    service = Service(imported["library"])
    big = api(service, "query_events", layer_id=events, where=[{"field": "peak_pA", "op": ">", "value": 10}],
              order_by="peak_pA", descending=True, fields=["peak_pA"])
    assert [(e["start_sample"], e["features"]) for e in big["events"]] == [(3200, {"peak_pA": 1000.0}), (1500, {"peak_pA": 12.5})]
    assert big["total_matching"] == 2 and big["next_cursor"] is None
    short = api(service, "query_events", layer_id=events, where=[{"field": "dur_ms", "op": "<=", "value": 20},
                                                                 {"field": "label", "op": "in", "value": ["spike", "step"]}])
    assert [e["start_sample"] for e in short["events"]] == [1100, 1500]
    page = api(service, "query_events", layer_id=events, order_by="dur_ms", limit=2)
    assert [e["start_sample"] for e in page["events"]] == [1100, 1500] and page["next_cursor"]
    rest = api(service, "query_events", layer_id=events, order_by="dur_ms", limit=2, cursor=page["next_cursor"])
    assert [e["start_sample"] for e in rest["events"]] == [3200] and rest["next_cursor"] is None

    service.apply_edit(events, "relabel", remove=[(1100, 1110)], add=[(1100, 1110, "step")], actor_name="Zhe")
    service.apply_edit(events, "delete", remove=[(1500, 1520)], actor_name="Zhe")
    plain = api(service, "query_events", layer_id=events)
    assert [(e["start_sample"], e["label"]) for e in plain["events"]] == [(1100, "spike"), (1500, "step"), (3200, "step")]
    corrected = api(service, "query_events", layer_id=events, view="corrected")
    assert [(e["start_sample"], e["label"], e["source"]) for e in corrected["events"]] == [
        (1100, "step", "relabelled"), (3200, "step", "algorithm")] and corrected["view"] == "corrected"
    for bad in ({"view": "x"}, {"where": "peak_pA > 3"}, {"where": [{"field": "peak_pA", "op": "~", "value": 1}]},
                {"order_by": "peak_pA", "cursor": "zzz"}):
        with pytest.raises(ApiError):
            api(service, "query_events", layer_id=events, **bad)
