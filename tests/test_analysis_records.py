"""第 2 期 2E：审核区间与"已确认"、确认和归档运行、按文件夹导出 / 导入记录、相应的权限和接口。"""
import json
import os

import numpy as np
import pytest

from api.service import ApiError, Service
from core.analysis import records, review
from core.analysis.corrections import EditError
from core.analysis.exchange import import_package
from core.analysis.store import Library

# conftest 的合成运行（1000 Hz，4000 点）：events 图层三个事件 [1100,1110)、[1500,1520)、[3200,3290)


@pytest.fixture
def events(imported):
    return imported["layers"]["events"]


def dataset_of(imported):
    return imported["library"].run_dataset(imported["result"]["run_id"])


@pytest.mark.parametrize("local_action", ["undo", "restore", "uncertain", "exclude"])
@pytest.mark.parametrize("source_update", [False, True])
def test_import_preserves_local_retirement(imported, events, tmp_path, local_action, source_update):
    source = imported["library"]
    if local_action in ("uncertain", "exclude"):
        original = review.add_mark(source, events, local_action, 1100, 1110, "source")
    else:
        original = review.apply_edit(source, events, "delete", "source", remove=[(1100, 1110)])
    other = Library(str(tmp_path / "local-retirement"))
    try:
        run = import_package(imported["package"], other)
        layer = next(item["layer_id"] for item in run["layers"] if item["name"] == "events")
        records.import_records(other, records.export_records(source, str(tmp_path)))
        target = other.list_corrections(other.layer_dataset(layer).id)[0]["id"]
        if local_action == "undo":
            log = review.undo(other, target, "local")
        elif local_action == "restore":
            log = review.restore_original(other, layer, 1100, 1110, "local")[0]
        else:
            log = review.remove_mark(other, target, "local")
        if source_update:
            retired = review.undo(source, original, "source")
            review.revive(source, retired, "source")  # New causal rows still cannot override local retirement.
        exported = records.export_records(source, str(tmp_path))
        for _ in range(2):
            records.import_records(other, exported)
            saved = other.get_correction(target)
            assert (saved["status"], saved["superseded_by"]) == ("superseded", log)
    finally:
        other.close()


@pytest.mark.parametrize("source_update", [False, True])
def test_import_preserves_local_replacement_link_for_later_undo(imported, events, tmp_path, source_update):
    source = imported["library"]
    original = review.apply_edit(source, events, "relabel", "source", remove=[(1100, 1110)], add=[(1100, 1110, "source")])
    other = Library(str(tmp_path / "local-replacement"))
    try:
        run = import_package(imported["package"], other)
        layer = next(item["layer_id"] for item in run["layers"] if item["name"] == "events")
        records.import_records(other, records.export_records(source, str(tmp_path)))
        target = other.list_corrections(other.layer_dataset(layer).id)[0]["id"]
        local = review.apply_edit(other, layer, "relabel", "local", remove=[(1100, 1110)], add=[(1100, 1110, "local")])
        if source_update:
            review.undo(source, original, "source")
        exported = records.export_records(source, str(tmp_path))
        for _ in range(2):
            result = records.import_records(other, exported)
            assert other.get_correction(target)["superseded_by"] == local
            assert result["corrections_conflicts"] == 0
        review.undo(other, local, "local")
        assert other.get_correction(target)["status"] == "active"
        assert review.effective(other, layer)[0].rows[0].label == "source"
    finally:
        other.close()


def test_known_tradeoff_reimport_overwrites_local_review_region_retraction(imported, events, tmp_path):
    source = imported["library"]
    review.add_review_region(source, events, 1000, 2000, "complete", "events_only", "source")
    exported = records.export_records(source, str(tmp_path))
    other = Library(str(tmp_path / "region-tradeoff"))
    try:
        run = import_package(imported["package"], other)
        dataset = other.run_dataset(run["run_id"])
        records.import_records(other, exported)
        target = other.list_review_regions(dataset.id)[0]["id"]
        review.set_review_region(other, target, False)
        records.import_records(other, exported)
        saved = other.get_review_region(target)
        assert (saved["status"], saved["retracted_at"]) == ("active", None)
    finally:
        other.close()


def test_incremental_import_reactivates_replaced_correction_after_undo(imported, events, tmp_path):
    library = imported["library"]
    first = review.apply_edit(library, events, "relabel", "tester", remove=[(1100, 1110)], add=[(1100, 1110, "new")])
    second = review.apply_edit(library, events, "delete", "tester", remove=[(1100, 1110)])
    other = Library(str(tmp_path / "undo-import"))
    try:
        run = import_package(imported["package"], other)
        dataset = other.run_dataset(run["run_id"])
        # Shift local ids to verify superseded_by is translated, not copied.
        other.add_correction(dataset.id, "event", 10, 20, "comment", "local")
        records.import_records(other, records.export_records(library, str(tmp_path)))
        review.undo(library, second, "tester")
        newer = records.export_records(library, str(tmp_path))
        for _ in range(2):
            records.import_records(other, newer)
            active = [r for r in other.list_corrections(dataset.id) if r["events"] is not None]
            assert [(r["action"], r["events"]) for r in active] == [("relabel", library.get_correction(first)["events"])]
            source = newer["datasets"][0]["corrections"]
            # list_corrections excludes log rows; raw export includes the undo record.
            exported = records.export_records(other, str(tmp_path))["datasets"][0]["corrections"]
            target = [r for r in exported if r["actor_name"] == "tester"]
            mapping = {s["id"]: t["id"] for s, t in zip(source, target)}
            assert len(target) == len(source)
            assert [(t["status"], t["superseded_by"]) for t in target] == [
                (s["status"], mapping.get(s["superseded_by"])) for s in source]
    finally:
        other.close()


def test_incremental_import_restores_retracted_review_region(imported, events, tmp_path):
    library = imported["library"]
    region = review.add_review_region(library, events, 1000, 2000, "complete", "events_only", "tester")
    other = Library(str(tmp_path / "region-import"))
    try:
        run = import_package(imported["package"], other)
        dataset = other.run_dataset(run["run_id"])
        records.import_records(other, records.export_records(library, str(tmp_path)))
        for active in (False, True):
            review.set_review_region(library, region, active)
            exported = records.export_records(library, str(tmp_path))
            for _ in range(2):
                records.import_records(other, exported)
                rows = other.list_review_regions(dataset.id, active_only=False)
                assert len(rows) == 1
                original = library.get_review_region(region)
                assert (rows[0]["status"], rows[0]["retracted_at"]) == (original["status"], original["retracted_at"])
    finally:
        other.close()


# ------------------------------------------------------------------ 审核区间
def test_review_region_is_stored_with_its_run_and_can_be_retracted(imported, events):
    library, run_id = imported["library"], imported["result"]["run_id"]
    dataset = dataset_of(imported)
    region = review.add_review_region(library, events, 1000, 2000, "complete", "including_gaps", "Zhe")
    row = library.get_review_region(region)
    assert (row["layer_kind"], row["start_sample"], row["end_sample"], row["target_run_id"], row["actor_name"]) == \
        ("event", 1000, 2000, run_id, "Zhe")
    assert (row["selection"], row["scope"], row["status"], row["retracted_at"]) == \
        ("complete", "including_gaps", "active", None)
    review.add_review_region(library, events, 3000, 9999, "exploratory", "events_only", "Zhe")     # 截到文件末尾
    assert [(r["start_sample"], r["end_sample"]) for r in library.list_review_regions(dataset.id)] == \
        [(1000, 2000), (3000, 4000)]
    assert [r["id"] for r in library.list_review_regions(dataset.id, start=0, end=1500)] == [region]
    assert library.list_review_regions(dataset.id, layer_kind="subevent") == []

    review.set_review_region(library, region, False)                              # 撤回：留着，标为已撤回
    assert [r["start_sample"] for r in library.list_review_regions(dataset.id)] == [3000]
    kept = library.list_review_regions(dataset.id, active_only=False)[0]
    assert kept["status"] == "retracted" and kept["retracted_at"]
    with pytest.raises(EditError):
        review.set_review_region(library, region, False)                          # 已经撤回了
    review.set_review_region(library, region, True)
    assert library.get_review_region(region)["status"] == "active"

    for bad in ((2000, 2000, "complete", "events_only"), (0, 10, "everything", "events_only"),
                (0, 10, "complete", "gaps")):
        with pytest.raises(EditError):
            review.add_review_region(library, events, *bad, "Zhe")
    with pytest.raises(EditError):
        review.add_review_region(library, imported["layers"]["baseline"], 0, 10, "complete", "events_only", "Zhe")


def test_reviewed_mask_needs_a_complete_region_of_the_same_run(imported, events):
    library, run_id = imported["library"], imported["result"]["run_id"]
    dataset = dataset_of(imported)
    starts, ends = np.array([1100, 1500, 3200]), np.array([1110, 1520, 3290])

    def mask():
        return review.reviewed_mask(starts, ends, library.list_review_regions(dataset.id, "event"), run_id).tolist()

    assert mask() == [False, False, False]
    review.add_review_region(library, events, 1000, 1515, "complete", "events_only", "Zhe")
    assert mask() == [True, False, False]                                         # 第二个事件只有一部分在区间里
    review.add_review_region(library, events, 3000, 4000, "exploratory", "including_gaps", "Zhe")
    review.add_review_region(library, events, 3000, 4000, "systematic", "including_gaps", "Zhe")
    assert mask() == [True, False, False]                                         # 只有"全部"类才算
    whole = review.add_review_region(library, events, 0, 4000, "complete", "including_gaps", "Zhe")
    assert mask() == [True, True, True]
    regions = library.list_review_regions(dataset.id, "event")
    assert review.reviewed_mask(starts, ends, regions, "R_another").tolist() == [False, False, False]   # 不跨运行
    review.set_review_region(library, whole, False)
    assert mask() == [True, False, False]


# ------------------------------------------------------------------ 确认、归档运行
def test_confirm_and_archive_a_run(imported):
    library, run_id = imported["library"], imported["result"]["run_id"]
    assert library.get_run(run_id).status == "draft"
    review.set_run_confirmed(library, run_id, "Zhe")
    run = library.get_run(run_id)
    assert (run.status, run.confirmed_by) == ("confirmed", "Zhe") and run.confirmed_at
    review.set_run_archived(library, run_id, True)
    assert library.get_run(run_id).status == "archived" and library.get_run(run_id).confirmed_by == "Zhe"
    with pytest.raises(EditError, match="archive"):
        review.set_run_confirmed(library, run_id, None)                           # 归档的运行先取回
    review.set_run_archived(library, run_id, False)
    assert library.get_run(run_id).status == "confirmed"                          # 确认状态还在
    review.set_run_confirmed(library, run_id, None)
    run = library.get_run(run_id)
    assert (run.status, run.confirmed_by, run.confirmed_at) == ("draft", None, None)
    review.set_run_archived(library, run_id, True)
    review.set_run_archived(library, run_id, False)
    assert library.get_run(run_id).status == "draft"
    assert len(library.get_run(run_id).layers) == 4                               # 什么都没删
    for call in (lambda: review.set_run_confirmed(library, "R_missing", "Zhe"),
                 lambda: review.set_run_archived(library, "R_missing", True)):
        with pytest.raises(EditError):
            call()


# ------------------------------------------------------------------ 服务层和接口
def test_only_the_user_can_review_confirm_archive_or_move_records(imported, events, tmp_path):
    library, run_id = imported["library"], imported["result"]["run_id"]
    service = Service(library)
    target = str(tmp_path / "records.json")
    calls = {"add_review_region": (events, 0, 100, "complete", "events_only"), "retract_review_region": (1,),
             "restore_review_region": (1,), "confirm_run": (run_id,), "unconfirm_run": (run_id,),
             "archive_run": (run_id,), "unarchive_run": (run_id,), "export_records": (str(tmp_path), target),
             "import_records": (target,)}
    for name, arguments in calls.items():
        assert name not in Service.METHODS
        for kind in ("ai", "script"):
            with pytest.raises(ApiError) as info:
                getattr(service, name)(*arguments, actor_kind=kind, actor_name="Claude")
            assert info.value.code == "actor_not_allowed" and info.value.http_status == 403
        with pytest.raises(ApiError) as info:
            service.call(name, {"run_id": run_id}, actor_kind="ai")
        assert info.value.code == "not_found"
    assert library.get_run(run_id).status == "draft" and not os.path.exists(target)
    assert library.list_review_regions(dataset_of(imported).id, active_only=False) == []

    region = service.add_review_region(events, 0, 2000, "complete", "events_only", actor_name="Zhe")
    service.confirm_run(run_id, actor_name="Zhe")
    assert library.get_run(run_id).confirmed_by == "Zhe"
    service.retract_review_region(region, actor_name="Zhe")
    with pytest.raises(ApiError) as info:
        service.retract_review_region(region, actor_name="Zhe")
    assert info.value.code == "invalid_argument"
    with pytest.raises(ApiError) as info:
        service.import_records(str(tmp_path / "missing.json"))
    assert info.value.code == "invalid_argument"


def test_interface_lists_review_regions_and_run_status(imported, events):
    library, run_id = imported["library"], imported["result"]["run_id"]
    service, fingerprint = Service(library), imported["result"]["dataset"]
    assert service.call("list_review_regions", {"dataset": fingerprint}, actor_kind="ai") == \
        {"review_regions": [], "total": 0}
    first = service.add_review_region(events, 1000, 2000, "complete", "including_gaps", actor_name="Zhe")
    second = service.add_review_region(events, 3000, 3500, "exploratory", "events_only", actor_name="Zhe")
    service.retract_review_region(second, actor_name="Zhe")
    service.add_review_region(imported["layers"]["subevents"], 0, 500, "systematic", "events_only", actor_name="Zhe")
    listed = service.call("list_review_regions", {"dataset": fingerprint, "layer_kind": "event"}, actor_kind="ai")
    assert listed["total"] == 1
    assert listed["review_regions"][0] == {
        "region_id": first, "layer_kind": "event", "start_sample": 1000, "end_sample": 2000, "start_s": 1.0,
        "end_s": 2.0, "selection": "complete", "scope": "including_gaps", "made_on_run": run_id,
        "actor_name": "Zhe", "created_at": library.get_review_region(first)["created_at"]}
    assert service.call("list_review_regions", {"dataset": fingerprint, "start_sample": 0, "end_sample": 600},
                        actor_kind="ai")["total"] == 1                            # 只有子事件那一条落在这里

    stored = service.call("query_events", {"layer_id": events}, actor_kind="ai")["events"]
    assert "corrections" not in service.call("get_event", {"event_id": stored[0]["event_id"]}, actor_kind="ai")
    service.apply_edit(events, "delete", remove=[(1100, 1110)], actor_name="Zhe")
    detail = service.call("get_event", {"event_id": stored[0]["event_id"]}, actor_kind="ai")      # 被用户去掉的那个事件
    assert (detail["start_sample"], [c["action"] for c in detail["corrections"]]) == (1100, ["delete"])
    assert detail["corrections"][0]["asserted_events"] == [] and detail["corrections"][0]["actor_name"] == "Zhe"
    assert "corrections" not in service.call("get_event", {"event_id": stored[1]["event_id"]}, actor_kind="ai")
    runs = service.call("list_runs", {"dataset": fingerprint}, actor_kind="ai")["runs"]
    assert runs[0]["status"] == "draft" and runs[0]["check"]["disagree"] == 1
    service.confirm_run(run_id, actor_name="Zhe")
    assert service.call("list_runs", {"dataset": fingerprint}, actor_kind="ai")["runs"][0]["status"] == "confirmed"
    service.archive_run(run_id, actor_name="Zhe")
    archived = service.call("list_runs", {"dataset": fingerprint}, actor_kind="ai")["runs"][0]
    assert archived["status"] == "archived" and "check" not in archived           # 归档的运行不参加比对


# ------------------------------------------------------------------ 导出、导入记录
def normalised(exported):
    """What an export says, without what legitimately differs between two libraries (ids, time, library)."""
    out = []
    for entry in exported["datasets"]:
        rank = {item["id"]: n for n, item in enumerate(sorted(entry["corrections"], key=lambda item: item["id"]))}
        rows = []
        for item in sorted(entry["corrections"], key=lambda item: item["id"]):
            before = {key: value for key, value in item["before"].items() if key != "layer_id"}
            before["events"] = [{k: v for k, v in e.items() if k != "event_id"} for e in before.get("events", [])]
            before["replaces"] = [rank[i] for i in before.get("replaces", [])]
            for key in ("retires", "revives"):
                if key in before:
                    before[key] = rank[before[key]]
            rows.append(dict(item, id=rank[item["id"]], before=before, superseded_by=rank.get(item["superseded_by"])))
        out.append(dict(entry, corrections=rows))
    return out


def edit_everything(library, events, run_id):
    """A history with every kind of record: replaced, undone, restored, revived, marks, review regions, run state."""
    first = review.apply_edit(library, events, "relabel", "Zhe", remove=[(1100, 1110)], add=[(1100, 1110, "blip")])
    review.apply_edit(library, events, "move_boundary", "Zhe", remove=[(1100, 1110)], add=[(1098, 1112, "blip")])
    deleted = review.apply_edit(library, events, "delete", "Zhe", remove=[(1500, 1520)])
    review.undo(library, deleted, "Zhe")
    gone = review.apply_edit(library, events, "delete", "Zhe", remove=[(3200, 3290)], reason="artefact")
    log = review.restore_original(library, events, 3200, 3290, "Zhe")[0]
    review.revive(library, log, "Zhe")
    review.add_mark(library, events, "uncertain", 1500, 1520, "Zhe", reason="odd shape")
    review.add_mark(library, events, "exclude", 2000, 2100, "Zhe")
    review.add_review_region(library, events, 1000, 2000, "complete", "including_gaps", "Zhe")
    retracted = review.add_review_region(library, events, 3000, 4000, "exploratory", "events_only", "Zhe")
    review.set_review_region(library, retracted, False)
    review.set_run_confirmed(library, run_id, "Zhe")
    return first, gone


def test_export_then_import_into_another_library_keeps_everything(imported, events, tmp_path, lda):
    library, run_id = imported["library"], imported["result"]["run_id"]
    edit_everything(library, events, run_id)
    path = str(tmp_path / "npa-records.json")
    summary = records.write_records(library, str(tmp_path), path)
    assert summary == {"datasets": 1, "corrections": 6, "review_regions": 2, "runs": 1}
    exported = json.load(open(path, encoding="utf-8"))
    assert exported["format"] == "npa-records/1" and exported["datasets"][0]["path"] == "0001-test.tdms"
    assert exported["datasets"][0]["fingerprint"] == imported["result"]["dataset"]
    assert records.export_records(library, str(tmp_path / "elsewhere"))["datasets"] == []      # 别的文件夹下没有数据

    other = Library(str(tmp_path / "second-library"))
    try:
        unknown = records.import_records(other, records.read_records(path))       # 这个库还没见过这个文件
        assert unknown["datasets"] == 0 and unknown["datasets_unknown"] == ["0001-test.tdms"]
        new_run = import_package(imported["package"], other)["run_id"]
        result = records.import_records(other, records.read_records(path))
        assert (result["datasets"], result["corrections_added"], result["corrections_existing"]) == (1, 6, 0)
        assert (result["regions_added"], result["regions_skipped"], result["runs_updated"]) == (2, 0, 1)
        assert result["corrections_conflicts"] == 0 and result["datasets_unknown"] == []
        again = records.export_records(other, str(tmp_path))
        assert normalised(again) == normalised(exported)                          # 导出再导入，内容不变
        assert again["library_id"] != exported["library_id"]

        new_events = [layer.id for layer in other.get_run(new_run).layers if layer.name == "events"][0]
        shown = [(row.start, row.end, row.label) for row in review.effective(other, new_events)[0].rows]
        assert shown == [(row.start, row.end, row.label) for row in review.effective(library, events)[0].rows]
        assert shown == [(1098, 1112, "blip"), (1500, 1520, "step")]
        assert other.get_run(new_run).confirmed_by == "Zhe"
        dataset = other.run_dataset(new_run)
        assert {row["target_run_id"] for row in other.list_corrections(dataset.id)} == {new_run}
        assert [row["target_run_id"] for row in other.list_review_regions(dataset.id)] == [new_run]
        move = [row for row in other.list_corrections(dataset.id) if row["action"] == "move_boundary"][0]
        review.undo(other, move["id"], "Zhe")                                     # 链接跟着换了编号：撤销照常
        assert (1100, 1110, "blip") in [(r.start, r.end, r.label) for r in review.effective(other, new_events)[0].rows]

        second = records.import_records(other, records.read_records(path))        # 再导一次：全部已有
        assert (second["corrections_added"], second["corrections_existing"]) == (0, 6)
        assert (second["regions_added"], second["regions_existing"], second["runs_updated"]) == (0, 2, 0)
    finally:
        other.close()


def test_links_between_corrections_follow_the_new_ids(imported, events, tmp_path):
    library, run_id = imported["library"], imported["result"]["run_id"]
    edit_everything(library, events, run_id)
    exported = records.export_records(library, str(tmp_path))
    other = Library(str(tmp_path / "second-library"))
    try:
        new_run = import_package(imported["package"], other)["run_id"]
        layers = {layer.name: layer.id for layer in other.get_run(new_run).layers}
        for start in (0, 100, 200):                                               # 这个库里编号 1–3 已经被占了
            review.add_mark(other, layers["subevents"], "comment", start, start + 10, "Lab mate", reason="note")
        records.import_records(other, exported)
        dataset = other.run_dataset(new_run)
        rows = {row["action"]: row for row in other.list_corrections(dataset.id, "event", active_only=False)
                if row["status"] != "log"}
        assert rows["move_boundary"]["before"]["replaces"] == [rows["relabel"]["id"]]
        assert rows["relabel"]["superseded_by"] == rows["move_boundary"]["id"] and rows["relabel"]["id"] > 3
        review.undo(other, rows["move_boundary"]["id"], "Zhe")                    # 撤销改边界：改类别那条重新生效
        shown = [(r.start, r.end, r.label) for r in review.effective(other, layers["events"])[0].rows]
        assert shown == [(1100, 1110, "blip"), (1500, 1520, "step")]
        logs = [row for row in other.list_corrections(dataset.id, "event", active_only=False) if row["status"] == "log"]
        known = {row["id"] for row in other.list_corrections(dataset.id, "event", active_only=False)}
        assert all(row["before"].get(key) in known for row in logs for key in ("retires", "revives") if key in row["before"])
        assert len(other.list_corrections(dataset.id, "subevent")) == 3           # 原有的没动
    finally:
        other.close()


def test_import_into_the_same_library_changes_nothing(imported, events, tmp_path):
    library, run_id = imported["library"], imported["result"]["run_id"]
    edit_everything(library, events, run_id)
    before = records.export_records(library, str(tmp_path))
    result = records.import_records(library, before)
    assert (result["corrections_added"], result["corrections_existing"], result["regions_existing"]) == (0, 6, 2)
    after = records.export_records(library, str(tmp_path))
    assert after["datasets"] == before["datasets"]


def test_a_newer_export_updates_what_an_older_one_brought(imported, events, tmp_path):
    library, run_id = imported["library"], imported["result"]["run_id"]
    review.apply_edit(library, events, "relabel", "Zhe", remove=[(1100, 1110)], add=[(1100, 1110, "blip")])
    region = review.add_review_region(library, events, 0, 2000, "complete", "events_only", "Zhe")
    older = records.export_records(library, str(tmp_path))
    review.apply_edit(library, events, "delete", "Zhe", remove=[(1100, 1110)])    # 取代了前一条
    review.set_review_region(library, region, False)
    review.set_run_archived(library, run_id, True)
    newer = records.export_records(library, str(tmp_path))

    other = Library(str(tmp_path / "second-library"))
    try:
        new_run = import_package(imported["package"], other)["run_id"]
        records.import_records(other, older)
        result = records.import_records(other, newer)
        assert (result["corrections_added"], result["corrections_existing"], result["runs_updated"]) == (1, 1, 1)
        dataset = other.run_dataset(new_run)
        active = other.list_corrections(dataset.id)
        assert [(row["action"], row["events"]) for row in active] == [("delete", [])]
        assert other.list_review_regions(dataset.id) == []                        # 撤回也带过来了
        assert other.get_run(new_run).status == "archived"
        assert normalised(records.export_records(other, str(tmp_path))) == normalised(newer)
    finally:
        other.close()


def test_import_keeps_the_local_correction_where_the_two_disagree(imported, events, tmp_path):
    library = imported["library"]
    review.apply_edit(library, events, "delete", "Zhe", remove=[(1100, 1110)])
    exported = records.export_records(library, str(tmp_path))
    other = Library(str(tmp_path / "second-library"))
    try:
        new_run = import_package(imported["package"], other)["run_id"]
        new_events = [layer.id for layer in other.get_run(new_run).layers if layer.name == "events"][0]
        review.apply_edit(other, new_events, "relabel", "Lab mate", remove=[(1100, 1110)],
                          add=[(1100, 1110, "blip")])
        result = records.import_records(other, exported)
        assert (result["corrections_added"], result["corrections_conflicts"]) == (1, 1)
        dataset = other.run_dataset(new_run)
        assert [(row["action"], row["actor_name"]) for row in other.list_corrections(dataset.id)] == \
            [("relabel", "Lab mate")]                                             # 本地的算数，导入的留作记录
        assert len(other.list_corrections(dataset.id, active_only=False)) == 2
        again = records.import_records(other, exported)
        assert again["corrections_added"] == 0
        assert [(row["action"], row["actor_name"]) for row in other.list_corrections(dataset.id)] == \
            [("relabel", "Lab mate")]                                             # 状态同步不能复活冲突断言
        assert len(other.list_corrections(dataset.id, active_only=False)) == 2
    finally:
        other.close()


def test_review_regions_wait_for_their_run_and_bad_files_are_refused(imported, events, tmp_path, lda, make_package):
    library, run_id = imported["library"], imported["result"]["run_id"]
    review.add_review_region(library, events, 0, 2000, "complete", "events_only", "Zhe")
    review.apply_edit(library, events, "delete", "Zhe", remove=[(1100, 1110)])
    review.set_run_confirmed(library, run_id, "Zhe")
    exported = records.export_records(library, str(tmp_path))
    other = Library(str(tmp_path / "second-library"))
    try:
        other.register_dataset(lda["path"])                                       # 文件见过，但那次运行没导入
        result = records.import_records(other, exported)
        assert (result["corrections_added"], result["regions_skipped"], result["runs_missing"]) == (1, 1, 1)
        dataset = other.get_dataset(imported["result"]["dataset"])
        assert other.list_corrections(dataset.id)[0]["target_run_id"] is None     # 断言对所有运行成立，照样导入
        import_package(imported["package"], other)
        result = records.import_records(other, exported)                          # 运行导入之后再导一次
        assert (result["corrections_added"], result["regions_added"], result["runs_updated"]) == (0, 1, 1)
    finally:
        other.close()

    bad = tmp_path / "bad.json"
    for text in ("not json", '{"format": "something-else", "datasets": []}',
                 '{"format": "npa-records/1", "datasets": [{"fingerprint": "x"}]}'):
        bad.write_text(text, encoding="utf-8")
        with pytest.raises(records.RecordsError):
            records.read_records(str(bad))
    broken = json.loads(json.dumps(exported))
    broken["datasets"][0]["corrections"][0]["start_sample"] = None                # 写到一半出错：整个导入不留痕迹
    fresh = Library(str(tmp_path / "third-library"))
    try:
        import_package(imported["package"], fresh)
        with pytest.raises(Exception):
            records.import_records(fresh, broken)
        dataset = fresh.get_dataset(imported["result"]["dataset"])
        assert fresh.list_corrections(dataset.id, active_only=False) == []
        assert fresh.list_review_regions(dataset.id, active_only=False) == []
        assert fresh.list_runs(dataset.fingerprint)[0].confirmed_by is None
    finally:
        fresh.close()
