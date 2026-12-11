"""服务层：十个方法的输入输出和权限（总设计文档 6.2、6.3）。"""
import base64
import inspect
import os

import numpy as np
import pytest

from api.service import ApiError, FocusSnapshot, Service
from core.analysis import lda_file

V, I, CMD = "Raw/Membrane Voltage", "Raw/Membrane Current", "Command/Voltage Command"


@pytest.fixture
def service(imported):
    return Service(imported["library"], npa_version="4.0.0a1")


def call(service, method, **params):
    return service.call(method, params, actor_kind="ai", actor_name="pytest")


def error_of(service, method, **params):
    with pytest.raises(ApiError) as caught:
        call(service, method, **params)
    return caught.value


# ------------------------------------------------------------------ 权限
def test_only_the_ten_methods_exist(service):
    assert Service.METHODS == ("get_focus", "get_dataset_info", "get_trace", "get_trace_image", "get_stats",
                               "list_runs", "query_events", "get_event", "push_run", "navigate",
                               "list_corrections", "check_run", "compare_layers", "list_review_regions")
    for forbidden in ("confirm_run", "delete_run", "delete_layer", "add_correction", "add_review_region",
                      "retract_review_region", "restore_review_region", "unconfirm_run", "archive_run",
                      "unarchive_run", "export_records", "import_records",
                      "apply_edit", "add_mark", "undo_correction", "restore_original", "effective_layer",
                      "remove_mark", "revive_correction", "rule_correction",
                      "check_run_for_ui", "import_package_from_ui", "_import", "library", "focus", "__init__"):
        error = error_of(service, forbidden)
        assert (error.code, error.http_status, error.details) == ("not_found", 404, {"what": "method"})
    # 第 2 期起服务层有"只有界面能调"的修改方法：它们不在 METHODS 里，并且拒绝用户以外的操作者
    public = {name for name, _ in inspect.getmembers(Service, inspect.isfunction) if not name.startswith("_")}
    readers = {"list_corrections", "check_run", "check_run_for_ui", "compare_layers",      # 只读，名字里带 correct / check
               "list_review_regions"}
    writers = {n for n in public - readers if any(w in n for w in ("confirm", "delete", "remove", "correct", "review", "freeze",
                                                          "edit", "mark", "undo", "restore", "revive", "archive", "rule",
                                                          "retract", "records"))}
    assert writers == {"apply_edit", "add_mark", "remove_mark", "undo_correction", "restore_original",
                       "revive_correction", "rule_correction", "add_review_region", "retract_review_region",
                       "restore_review_region", "confirm_run", "unconfirm_run", "archive_run", "unarchive_run",
                       "export_records", "import_records"}
    assert not writers & set(Service.METHODS)
    for name in writers:
        parameters = inspect.signature(getattr(Service, name)).parameters
        assert parameters["actor_kind"].default == "user"
        arguments = ["x"] * (len([p for p in parameters.values() if p.default is inspect.Parameter.empty]) - 1)
        with pytest.raises(ApiError) as caught:
            getattr(service, name)(*arguments, actor_kind="ai")
        assert caught.value.code == "actor_not_allowed"


def test_local_interface_never_acts_as_user(service, imported):
    with pytest.raises(ApiError) as caught:
        service.call("get_focus", {}, actor_kind="user", actor_name="me")
    assert (caught.value.code, caught.value.http_status) == ("actor_not_allowed", 403)
    with pytest.raises(ApiError) as caught:
        service.call("get_focus", [], actor_kind="ai")
    assert caught.value.code == "invalid_argument"


def test_user_manifest_only_from_the_gui(service, make_package):
    directory, _ = make_package(title="by user", mutate=lambda m, d: m["actor"].update(kind="user", name="me"))
    error = error_of(service, "push_run", package_path=directory)
    assert (error.code, error.http_status) == ("actor_not_allowed", 403)
    result = service.import_package_from_ui(directory)
    run = service.library.get_run(result["run_id"])
    assert (run.actor_kind, run.ingest_channel, run.status) == ("user", "ui", "draft")


# ------------------------------------------------------------------ 上下文
def test_get_focus(service):
    out = call(service, "get_focus")
    assert out == {"npa_version": "4.0.0a1", "api_version": 1, "library_id": service.library.library_id, "open_file": None}
    service.focus.set({"path": "/x.tdms", "dataset": "file-sha256:abc", "fingerprint_status": "ready",
                       "view": {"start_sample": 0, "end_sample": 10}, "selected_event": None})
    service.focus.update(selected_event={"layer_id": "L_1", "event_id": 3})
    out = call(service, "get_focus")
    assert out["open_file"]["selected_event"] == {"layer_id": "L_1", "event_id": 3}
    out["open_file"]["path"] = "changed"                      # 返回的是副本
    assert service.focus.get()["path"] == "/x.tdms"
    empty = FocusSnapshot()
    empty.update(x=1)
    assert empty.get() is None


def test_get_dataset_info(service, imported, lda):
    fingerprint = imported["result"]["dataset"]
    out = call(service, "get_dataset_info", dataset=fingerprint)
    assert out["dataset"] == fingerprint and out["file_type"] == "tdms-lda1"
    assert out["path"] == os.path.abspath(lda["path"]) and out["available"] is True
    assert (out["n_samples"], out["sample_rate_hz"], out["duration_s"]) == (4000, 1000.0, 4.0)
    assert out["channels"][1] == {"key": I, "role": "Current", "unit": "pA", "scale": 1000.0, "offset": 0.0}
    assert out["time_base"] == {"gaps": []} and out["amplifier"]["filter_khz"] == 5.0
    assert out["recording"]["created"].startswith("2026-12-07") and out["source"] is None
    assert error_of(service, "get_dataset_info", dataset="file-sha256:nope").details == {"what": "dataset"}
    assert error_of(service, "get_dataset_info").code == "invalid_argument"


def test_missing_file_is_reported(service, imported, lda):
    fingerprint = imported["result"]["dataset"]
    os.rename(lda["path"], lda["path"] + ".moved")
    info = call(service, "get_dataset_info", dataset=fingerprint)
    assert info["available"] is False and info["path"] == os.path.abspath(lda["path"])
    error = error_of(service, "get_trace", dataset=fingerprint, channels=[I], start_sample=0, end_sample=10)
    assert (error.code, error.http_status) == ("dataset_unavailable", 409)
    assert call(service, "list_runs", dataset=fingerprint)["runs"]        # 库里的记录仍然能看


# ------------------------------------------------------------------ 数据
def test_get_trace_raw_and_binned(service, imported, lda):
    fingerprint = imported["result"]["dataset"]
    out = call(service, "get_trace", dataset=fingerprint, channels=[I, CMD], start_sample=995, end_sample=1005)
    assert (out["mode"], out["start_sample"], out["end_sample"], out["unit_time"]) == ("raw", 995, 1005, "sample")
    np.testing.assert_allclose(out["channels"][I]["values"], lda["raw"][I][995:1005] * 1000, rtol=1e-5)
    assert out["channels"][CMD] == {"unit": "mV", "values": [0.0] * 5 + [160.0] * 5}
    out = call(service, "get_trace", dataset=fingerprint, channels=[I], start_sample=0, end_sample=4000, max_points=100)
    assert (out["mode"], out["bin_size"], out["n_bins"]) == ("binned", 80, 50)
    np.testing.assert_allclose(out["channels"][I]["max"][3], (lda["raw"][I][240:320] * 1000).max(), rtol=1e-5)


def test_get_trace_argument_errors(service, imported):
    fp = imported["result"]["dataset"]
    base = dict(dataset=fp, channels=[I], start_sample=0, end_sample=10)
    assert error_of(service, "get_trace", **{**base, "end_sample": 4001}).code == "range_out_of_bounds"
    assert error_of(service, "get_trace", **{**base, "start_sample": 10}).code == "range_out_of_bounds"
    assert error_of(service, "get_trace", **{**base, "start_sample": 1.5}).code == "invalid_argument"
    assert error_of(service, "get_trace", **{**base, "start_sample": True}).code == "invalid_argument"
    assert error_of(service, "get_trace", **{**base, "channels": ["Raw/Nope"]}).code == "invalid_argument"
    assert error_of(service, "get_trace", **{**base, "channels": []}).code == "invalid_argument"
    assert error_of(service, "get_trace", **{**base, "channels": [I] * 5}).code == "too_large"
    assert error_of(service, "get_trace", **{**base, "max_points": 20001}).code == "invalid_argument"
    assert error_of(service, "get_trace", **{k: v for k, v in base.items() if k != "end_sample"}).code == "invalid_argument"


def test_get_stats(service, imported, lda):
    fp = imported["result"]["dataset"]
    out = call(service, "get_stats", dataset=fp, channel=I, start_sample=0, end_sample=4000, bins=20)
    values = lda["raw"][I] * 1000
    assert out["unit"] == "pA" and out["n"] == 4000 and out["n_nan"] == 0
    assert out["mean"] == pytest.approx(values.mean(), rel=1e-5) and out["median"] == pytest.approx(np.median(values), rel=1e-5)
    assert len(out["histogram"]["counts"]) == 20 and sum(out["histogram"]["counts"]) == 4000
    assert error_of(service, "get_stats", dataset=fp, channel=I, start_sample=0, end_sample=10, bins=1001).code == "invalid_argument"
    assert error_of(service, "get_stats", dataset=fp, channel=I, start_sample=0, end_sample=10, range=[2, 1]).code == "invalid_argument"
    assert error_of(service, "get_stats", dataset=fp, channel="x", start_sample=0, end_sample=10).code == "invalid_argument"


def test_get_trace_image(service, imported):
    fp, layers = imported["result"]["dataset"], imported["layers"]
    out = call(service, "get_trace_image", dataset=fp, channels=[I, V], start_sample=1000, end_sample=2000,
               layers=[layers["events"], layers["baseline"]], width_px=600, height_px=400)
    png = base64.b64decode(out["image_png_base64"])
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and (out["width_px"], out["height_px"]) == (600, 400)
    drawn = {d["layer_id"]: d for d in out["layers_drawn"]}
    assert drawn[layers["events"]]["n_events"] == 2 and layers["baseline"] in drawn
    assert error_of(service, "get_trace_image", dataset=fp, channels=[I], start_sample=0, end_sample=10, width_px=100).code == "invalid_argument"
    assert error_of(service, "get_trace_image", dataset=fp, channels=[I], start_sample=0, end_sample=10, layers=["L_x"]).details == {"what": "layer"}
    assert error_of(service, "get_trace_image", dataset=fp, channels=[I], start_sample=0, end_sample=10, layers=["L"] * 9).code == "too_large"


# ------------------------------------------------------------------ 结果
def test_list_runs(service, imported):
    out = call(service, "list_runs", dataset=imported["result"]["dataset"])
    run = out["runs"][0]
    assert run["run_id"] == imported["result"]["run_id"] and run["status"] == "draft"
    assert run["actor"] == {"kind": "ai", "name": "pytest"} and run["reproducible"] is True
    assert run["input_range"] == [0, 4000] and run["based_on_run"] is None
    events = next(l for l in run["layers"] if l["name"] == "events")
    assert events == {"layer_id": imported["layers"]["events"], "name": "events", "kind": "event", "storage": "interval",
                      "channel": I, "unit": None, "stale": False, "depends_on": [imported["layers"]["baseline"]],
                      "event_parent_layer": imported["layers"]["epochs"],
                      "summary": {"n_events": 3, "label_counts": {"spike": 1, "step": 2}, "first_sample": 1100, "last_sample": 3290}}


def test_query_events_and_get_event(service, imported):
    layers = imported["layers"]
    out = call(service, "query_events", layer_id=layers["events"], fields=["peak_pA"], limit=2)
    assert out["total_matching"] == 3 and out["next_cursor"]
    assert out["events"][0] == {"event_id": out["events"][0]["event_id"], "ordinal": 0, "start_sample": 1100,
                                "end_sample": 1110, "label": "spike", "features": {"peak_pA": 7}}
    page = call(service, "query_events", layer_id=layers["events"], limit=2, cursor=out["next_cursor"])
    assert [e["ordinal"] for e in page["events"]] == [2] and page["next_cursor"] is None
    assert call(service, "query_events", layer_id=layers["events"], start_sample=1400, end_sample=1600, labels=["step"])["total_matching"] == 1
    assert error_of(service, "query_events", layer_id=layers["events"], cursor="bad").code == "invalid_argument"
    assert error_of(service, "query_events", layer_id=layers["events"], start_sample=5).code == "invalid_argument"
    assert error_of(service, "query_events", layer_id=layers["events"], start_sample=5, end_sample=9999).code == "range_out_of_bounds"
    assert error_of(service, "query_events", layer_id=layers["events"], limit=1001).code == "invalid_argument"
    assert error_of(service, "query_events", layer_id=layers["baseline"]).code == "invalid_argument"
    assert error_of(service, "query_events", layer_id="L_nope").details == {"what": "layer"}

    event = call(service, "get_event", event_id=out["events"][1]["event_id"])
    assert (event["start_sample"], event["end_sample"], event["start_s"], event["end_s"], event["duration_ms"]) == (1500, 1520, 1.5, 1.52, 20.0)
    assert event["label"] == "step" and event["source_key"] == "ep1/ev2" and event["rationale"] == {"rule": "dur>=0.5"}
    assert event["features"] == {"peak_pA": 12.5, "flags": None}
    assert event["parent"]["label"] == "+160 mV" and event["parent"]["layer_id"] == layers["epochs"]
    assert [(c["start_sample"], c["end_sample"]) for c in event["children"]] == [(1502, 1510), (1512, 1519)]
    assert event["run_id"] == imported["result"]["run_id"] and event["dataset"] == imported["result"]["dataset"]
    assert error_of(service, "get_event", event_id=999999).details == {"what": "event"}


def test_event_time_uses_the_gap_aware_time_base(tmp_path, write_lda, library, make_package):
    gappy = write_lda(tmp_path / "gappy.tdms", gaps=[[600, 40]])           # 文件采样点 500 之后的时间多出 40 个采样点
    directory, _ = make_package(lda=gappy)
    from core.analysis.exchange import import_package
    result = import_package(directory, library)
    service = Service(library)
    layer = next(i["layer_id"] for i in result["layers"] if i["name"] == "events")
    first = call(service, "query_events", layer_id=layer)["events"][0]
    event = call(service, "get_event", event_id=first["event_id"])
    assert (event["start_sample"], event["start_s"]) == (1100, 1.14)


# ------------------------------------------------------------------ 推送
def test_push_run(service, imported, make_package):
    added = []
    service.on_run_added = added.append
    directory, _ = make_package(title="second")
    dry = call(service, "push_run", package_path=directory, dry_run=True)
    assert dry["run_id"] is None and added == []
    out = call(service, "push_run", package_path=directory)
    assert out["already_existed"] is False and [a["run_id"] for a in added] == [out["run_id"]]
    again = call(service, "push_run", package_path=directory)
    assert again["already_existed"] is True and len(added) == 1
    assert [r["title"] for r in call(service, "list_runs", dataset=out["dataset"])["runs"]] == ["second", "test run"]


def test_push_run_errors(service, make_package, tmp_path):
    directory, _ = make_package(mutate=lambda m, d: m.update(title=""))
    error = error_of(service, "push_run", package_path=directory)
    assert (error.code, error.http_status) == ("package_invalid", 422)
    assert error.details["errors"] == [{"file": "manifest.json", "where": "title", "message": "Must be 1-80 characters"}]
    assert error_of(service, "push_run", package_path="relative/folder").code == "invalid_argument"
    assert error_of(service, "push_run", package_path=directory, dry_run="yes").code == "invalid_argument"
    plain = tmp_path / "plain.tdms"
    from nptdms import ChannelObject, RootObject, TdmsWriter
    with TdmsWriter(str(plain)) as writer:
        writer.write_segment([RootObject({}), ChannelObject("G", "c", np.arange(5.0))])
    directory, _ = make_package(fingerprint="file-sha256:" + "1" * 64, title="other file",
                                mutate=lambda m, d: m["dataset"].update(path=str(plain)))
    assert error_of(service, "push_run", package_path=directory).code == "package_invalid"


# ------------------------------------------------------------------ 跳转
def test_navigate(service, imported):
    fp, layers = imported["result"]["dataset"], imported["layers"]
    event_id = call(service, "query_events", layer_id=layers["events"])["events"][1]["event_id"]
    assert call(service, "navigate", event_id=event_id) == {"accepted": False, "reason": "dataset_not_open"}
    seen = []
    service.navigate_handler = seen.append
    assert call(service, "navigate", event_id=event_id) == {"accepted": False, "reason": "dataset_not_open"}   # 窗口没开
    service.focus.set({"dataset": "file-sha256:other"})
    assert call(service, "navigate", event_id=event_id)["accepted"] is False                                      # 开的是别的文件
    service.focus.set({"dataset": fp})
    assert call(service, "navigate", event_id=event_id, show_layers=[layers["events"]]) == {"accepted": True}
    assert seen == [{"dataset": fp, "event_id": event_id, "layer_id": layers["events"], "start_sample": 1460,
                     "end_sample": 1560, "show_layers": [layers["events"]]}]                 # 两侧各留 2 倍事件长度
    assert call(service, "navigate", dataset=fp, start_sample=100, end_sample=200) == {"accepted": True}
    assert seen[-1]["event_id"] is None and (seen[-1]["start_sample"], seen[-1]["end_sample"]) == (100, 200)
    assert error_of(service, "navigate", dataset=fp, start_sample=100, end_sample=99999).code == "range_out_of_bounds"
    assert error_of(service, "navigate", event_id=10 ** 9).details == {"what": "event"}
    assert error_of(service, "navigate", event_id=event_id, show_layers=["L_nope"]).details == {"what": "layer"}
