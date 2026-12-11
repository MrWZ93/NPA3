"""运行包 npa-run-package/1 的校验、导入和查询（总设计文档第 5 节、6.2）。"""
import json
import os

import numpy as np
import pytest

from core.analysis.exchange import (ActorNotAllowed, PackageError, code_snapshot_sha256, import_package,
                                    parse_feature, validate_package)
from core.analysis.fingerprint import file_sha256

I_KEY = "Raw/Membrane Current"


def errors_of(directory, library, **kwargs):
    with pytest.raises(PackageError) as caught:
        import_package(directory, library, **kwargs)
    return caught.value.errors


def rewrite(directory, name, text):
    with open(os.path.join(directory, name), "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


# ------------------------------------------------------------------ 正常导入
def test_import_stores_everything(imported, lda):
    library, result, layers = imported["library"], imported["result"], imported["layers"]
    assert result["already_existed"] is False and result["reproducible"] is True
    assert result["run_id"].startswith("R_") and all(v.startswith("L_") for v in layers.values())
    assert {item["name"]: item.get("n_events", item.get("n_points")) for item in result["layers"]} == {
        "epochs": 2, "baseline": 2 * (lda["n"] // 40), "events": 3, "subevents": 3}
    assert [item["name"] for item in result["layers"]] == ["epochs", "baseline", "events", "subevents"]   # 依赖顺序

    run = library.list_runs(result["dataset"])[0]
    assert (run.id, run.status, run.execution_mode, run.actor_kind, run.ingest_channel) == (
        result["run_id"], "draft", "external", "ai", "http")
    assert run.params == {"k": 6.0} and run.note["what"] == "first version" and run.confirmed_by is None
    by_name = {layer.name: layer for layer in run.layers}
    assert by_name["events"].depends_on == [layers["baseline"]]
    assert by_name["events"].event_parent_layer_id == layers["epochs"]
    assert by_name["subevents"].event_parent_layer_id == layers["events"]
    assert by_name["events"].summary == {"n_events": 3, "label_counts": {"spike": 1, "step": 2},
                                         "first_sample": 1100, "last_sample": 3290}
    assert by_name["baseline"].summary["n_segments"] == 2 and by_name["baseline"].unit == "pA"

    code = library.get_code(run.code_sha256)
    assert code == {"entry": "python detect.py <file>", "files": {"code/detect.py": "print('detect')\n"}}


def test_events_are_sorted_and_linked(imported):
    library, layers = imported["library"], imported["layers"]
    total, events, cursor = library.query_events(layers["events"], fields=["peak_pA", "flags"])
    assert total == 3 and cursor is None
    assert [(e.ordinal, e.start_sample, e.end_sample, e.source_key, e.label) for e in events] == [
        (0, 1100, 1110, "ep1/ev1", "spike"), (1, 1500, 1520, "ep1/ev2", "step"), (2, 3200, 3290, "ep2/ev1", "step")]
    assert [e.features for e in events] == [{"peak_pA": 7, "flags": "x"}, {"peak_pA": 12.5, "flags": None},
                                            {"peak_pA": 1000.0, "flags": "low_only"}]
    full = library.get_event(events[1].id)
    assert full.rationale == {"rule": "dur>=0.5"} and full.features == {"peak_pA": 12.5, "flags": None}
    parent = library.get_event(full.parent_event_id)
    assert (parent.layer_id, parent.source_key) == (layers["epochs"], "ep1")
    children, truncated = library.event_children(full.id)
    assert [(c.start_sample, c.end_sample) for c in children] == [(1502, 1510), (1512, 1519)] and not truncated
    assert library.get_event(10 ** 9) is None


def test_query_filters_and_paging(imported):
    library, layer = imported["library"], imported["layers"]["events"]
    assert [e.ordinal for e in library.query_events(layer, start=1110, end=1500)[1]] == []       # 左闭右开
    assert [e.ordinal for e in library.query_events(layer, start=1109, end=1501)[1]] == [0, 1]
    assert [e.ordinal for e in library.query_events(layer, labels=["step"])[1]] == [1, 2]
    assert library.query_events(layer)[1][0].features == {}                                      # 缺省不带特征
    total, page, cursor = library.query_events(layer, limit=2)
    assert total == 3 and [e.ordinal for e in page] == [0, 1] and cursor
    total, page, cursor = library.query_events(layer, limit=2, cursor=cursor)
    assert total == 3 and [e.ordinal for e in page] == [2] and cursor is None


def test_layer_intervals_and_arrays(imported, lda):
    library, layers = imported["library"], imported["layers"]
    starts, ends, codes, table, ids = library.layer_intervals(layers["events"])
    assert starts.tolist() == [1100, 1500, 3200] and ends.tolist() == [1110, 1520, 3290]
    assert [table[c] for c in codes] == ["spike", "step", "step"] and len(ids) == 3
    assert library.layer_intervals(layers["subevents"])[2].tolist() == [-1, -1, -1]              # 没有类别
    segments = library.layer_array(layers["baseline"])
    assert [(a, b, len(v)) for a, b, v in segments] == [(lda["n"] // 4, 10, lda["n"] // 40), (3 * lda["n"] // 4, 10, lda["n"] // 40)]
    assert segments[0][2].dtype == np.float32
    assert os.path.isfile(os.path.join(library.directory, "arrays", layers["baseline"] + ".npz"))
    assert library.layer_array(layers["events"]) == []


def test_duplicate_push_returns_existing_run(imported, library):
    again = import_package(imported["package"], library)
    assert again["already_existed"] is True and again["run_id"] == imported["result"]["run_id"]
    assert {i["name"]: i["layer_id"] for i in again["layers"]} == imported["layers"]
    assert len(library.list_runs(again["dataset"])) == 1


def test_dry_run_writes_nothing(library, make_package, lda):
    directory, _ = make_package()
    result = import_package(directory, library, dry_run=True)
    assert result["run_id"] is None and all(i["layer_id"] is None for i in result["layers"])
    assert library.get_dataset(file_sha256(lda["path"])) is None
    assert os.listdir(library.arrays_dir) == []


def test_unregistered_dataset_is_registered_from_path(library, make_package, lda):
    directory, _ = make_package()
    result = import_package(directory, library)
    assert library.dataset_path(result["dataset"]) == os.path.abspath(lda["path"])


def test_registered_dataset_needs_no_path(library, make_package, lda):
    library.register_dataset(lda["path"])
    directory, _ = make_package(include_path=False)
    assert import_package(directory, library)["already_existed"] is False


def test_two_versions_and_based_on(imported, library, make_package):
    first = imported["result"]

    def second(manifest, directory):
        manifest["based_on_run"] = first["run_id"]
        manifest["layers"][3]["depends_on_existing"] = [imported["layers"]["baseline"]]

    directory, _ = make_package(title="v2", mutate=second)
    result = import_package(directory, library)
    runs = library.list_runs(result["dataset"])
    assert [r.title for r in runs] == ["v2", "test run"] and runs[0].based_on_run_id == first["run_id"]
    events = next(l for l in runs[0].layers if l.name == "events")
    assert imported["layers"]["baseline"] in events.depends_on


def test_reproducible_needs_code_params_env_entry(library, make_package):
    for kwargs in ({"with_code": False}, {"with_env": False},
                   {"mutate": lambda m, d: m["code"].update(entry=None)}):
        directory, _ = make_package(title=f"r {sorted(kwargs)}", **kwargs)
        assert import_package(directory, library)["reproducible"] is False


def test_overlap_is_a_warning_not_an_error(library, make_package):
    directory, _ = make_package(events=[[100, 200, "a", "", "x", 1, "", ""], [150, 160, "b", "", "x", 1, "", ""],
                                        [180, 300, "c", "", "x", 1, "", ""]])
    rewrite(directory, "subevents.csv", "start_sample,end_sample,parent_key\n110,120,a\n")
    result = import_package(directory, library)
    assert result["warnings"] == ["events.csv: 2 event(s) overlap an earlier event"]


def test_parse_feature():
    assert [parse_feature(t) for t in ("", "12", "-3", "1.50", "1e3", "-2.5E-2", "007", "1.", "nan", "台阶型-L1", "True")] == [
        None, 12, -3, 1.5, 1000.0, -0.025, "007", "1.", "nan", "台阶型-L1", "True"]


def test_code_snapshot_hash_ignores_file_order():
    files = [{"path": "b.py", "sha256": "2"}, {"path": "a.py", "sha256": "1"}]
    assert code_snapshot_sha256("run", files) == code_snapshot_sha256("run", files[::-1])
    assert code_snapshot_sha256("run", files) != code_snapshot_sha256("other", files)


# ------------------------------------------------------------------ 操作者
def test_user_actor_is_refused_over_http_but_allowed_from_ui(library, make_package):
    directory, _ = make_package(mutate=lambda m, d: m["actor"].update(kind="user", name="me"))
    with pytest.raises(ActorNotAllowed):
        import_package(directory, library, ingest_channel="http")
    result = import_package(directory, library, ingest_channel="ui")
    run = library.list_runs(result["dataset"])[0]
    assert (run.actor_kind, run.ingest_channel) == ("user", "ui")


# ------------------------------------------------------------------ 校验不过：什么都不写
def bad_step(manifest, directory):
    np.savez(os.path.join(directory, "baseline.npz"), start_sample=np.array([0]), step=np.array([0]),
             values_0=np.zeros(4, dtype=np.float32))


def overlapping_segments(manifest, directory):
    np.savez(os.path.join(directory, "baseline.npz"), start_sample=np.array([0, 30]), step=np.array([10, 10]),
             values_0=np.zeros(4, dtype=np.float32), values_1=np.zeros(4, dtype=np.float32))


def array_out_of_bounds(manifest, directory):
    np.savez(os.path.join(directory, "baseline.npz"), start_sample=np.array([3990]), step=np.array([10]),
             values_0=np.zeros(3, dtype=np.float32))


def integer_values(manifest, directory):
    np.savez(os.path.join(directory, "baseline.npz"), start_sample=np.array([0]), step=np.array([1]),
             values_0=np.arange(4))


def pickled_values(manifest, directory):
    np.savez(os.path.join(directory, "baseline.npz"), start_sample=np.array([0]), step=np.array([1]),
             values_0=np.array([{"a": 1}], dtype=object))


def missing_values(manifest, directory):
    np.savez(os.path.join(directory, "baseline.npz"), start_sample=np.array([0, 100]), step=np.array([1, 1]),
             values_0=np.zeros(4, dtype=np.float32))


def escape(manifest, directory):
    outside = os.path.join(os.path.dirname(directory), "outside.csv")
    with open(outside, "w") as handle:
        handle.write("start_sample,end_sample\n1,2\n")
    manifest["layers"][1]["file"] = "../outside.csv"


def cycle(manifest, directory):
    manifest["layers"][1]["depends_on"] = ["events"]          # epochs -> events -> baseline -> epochs


BAD_MANIFESTS = [
    ("format", lambda m, d: m.update(format="npa-run-package/2"), "format"),
    ("title", lambda m, d: m.update(title=" "), "title"),
    ("long title", lambda m, d: m.update(title="x" * 81), "title"),
    ("n_samples", lambda m, d: m["dataset"].update(n_samples=3999), "dataset.n_samples"),
    ("sample rate", lambda m, d: m["dataset"].update(sample_rate_hz=999.0), "dataset.sample_rate_hz"),
    ("input range", lambda m, d: m["dataset"].update(input_range=[10, 5000]), "dataset.input_range"),
    ("channel", lambda m, d: m["dataset"].update(channels=["Raw/Nope"]), "dataset.channels"),
    ("no channels", lambda m, d: m["dataset"].update(channels=[]), "dataset.channels"),
    ("mode", lambda m, d: m["execution"].update(mode="internal"), "execution.mode"),
    ("actor kind", lambda m, d: m["actor"].update(kind="robot"), "actor.kind"),
    ("actor name", lambda m, d: m["actor"].update(name=""), "actor.name"),
    ("based_on", lambda m, d: m.update(based_on_run="R_missing"), "based_on_run"),
    ("params", lambda m, d: m.update(params=[1, 2]), "params"),
    ("env", lambda m, d: m.update(env="3.13"), "env"),
    ("code sha", lambda m, d: m["code"]["files"][0].update(sha256="0" * 64), "code.files[0]"),
    ("code missing", lambda m, d: m["code"]["files"][0].update(path="code/nope.py"), "code.files[0]"),
    ("no layers", lambda m, d: m.update(layers=[]), "layers"),
    ("layer name", lambda m, d: m["layers"][0].update(name="sub events"), "layers[0].name"),
    ("duplicate name", lambda m, d: m["layers"][0].update(name="events"), "layers[3].name"),
    ("storage", lambda m, d: m["layers"][1].update(storage="table"), "layers[epochs].storage"),
    ("kind", lambda m, d: m["layers"][1].update(kind=""), "layers[epochs].kind"),
    ("file missing", lambda m, d: m["layers"][1].update(file="nope.csv"), "layers[epochs].file"),
    ("file outside package", escape, "layers[epochs].file"),
    ("layer channel", lambda m, d: m["layers"][1].update(channel="Raw/Nope"), "layers[epochs].channel"),
    ("array channel", lambda m, d: m["layers"][2].pop("channel"), "layers[baseline].channel"),
    ("depends_on", lambda m, d: m["layers"][3].update(depends_on=["nope"]), "layers[events].depends_on"),
    ("depends_on_existing", lambda m, d: m["layers"][3].update(depends_on_existing=["L_nope"]),
     "layers[events].depends_on_existing"),
    ("event_parent", lambda m, d: m["layers"][3].update(event_parent="baseline"), "layers[events].event_parent"),
    ("cycle", cycle, "layers["),
    ("array step", bad_step, "values_0"),
    ("array overlap", overlapping_segments, "values_1"),
    ("array bounds", array_out_of_bounds, "values_0"),
    ("array dtype", integer_values, "values_0"),
    ("array pickle", pickled_values, "values_0"),
    ("array missing segment", missing_values, "values_1"),
]


@pytest.mark.parametrize("name, mutate, where", BAD_MANIFESTS, ids=[b[0] for b in BAD_MANIFESTS])
def test_invalid_package_is_rejected_whole(library, make_package, lda, name, mutate, where):
    directory, _ = make_package(mutate=mutate)
    errors = errors_of(directory, library)
    assert any(e["where"].startswith(where) for e in errors), errors
    assert library.get_dataset(file_sha256(lda["path"])) is None            # 连数据集都没有登记
    assert os.listdir(library.arrays_dir) == []


BAD_CSV = [
    ("missing column", "events.csv", "start_sample,key\n1,a\n", "line 1"),
    ("empty file", "events.csv", "", "line 1"),
    ("duplicate column", "events.csv", "start_sample,end_sample,x,x\n1,2,3,4\n", "line 1"),
    ("not integer", "events.csv", "start_sample,end_sample,key\n1.5,9,a\n", "line 2"),
    ("start >= end", "events.csv", "start_sample,end_sample,key\n9,9,a\n", "line 2"),
    ("past the end", "events.csv", "start_sample,end_sample,key\n3990,4001,a\n", "line 2"),
    ("negative", "events.csv", "start_sample,end_sample,key\n-1,5,a\n", "line 2"),
    ("cell count", "events.csv", "start_sample,end_sample,key\n1,5\n", "line 2"),
    ("duplicate key", "events.csv", "start_sample,end_sample,key\n1,5,a\n6,9,a\n", "line 3"),
    ("parent needs key", "events.csv", "start_sample,end_sample\n1,5\n", "line 1"),
    ("empty key", "events.csv", "start_sample,end_sample,key\n1,5,\n", "line 2"),
    ("rationale", "events.csv", "start_sample,end_sample,key,rationale\n1,5,a,[1]\n", "line 2"),
    ("unknown parent", "subevents.csv", "start_sample,end_sample,parent_key\n1502,1510,ep9/ev9\n", "line 2"),
    ("parent_key without event_parent", "epochs.csv", "start_sample,end_sample,key,parent_key\n1,5,ep1,x\n", "line 1"),
]


@pytest.mark.parametrize("name, file, text, where", BAD_CSV, ids=[b[0] for b in BAD_CSV])
def test_invalid_interval_file(library, make_package, name, file, text, where):
    directory, _ = make_package()
    rewrite(directory, file, text)
    errors = errors_of(directory, library)
    assert any(e["file"] == file and e["where"] == where for e in errors), errors


def test_error_list_is_capped_and_names_lines(library, make_package):
    directory, _ = make_package()
    rewrite(directory, "subevents.csv", "start_sample,end_sample\n" + "5,1\n" * 80)
    errors = errors_of(directory, library)
    assert len(errors) == 50 and errors[0] == {"file": "subevents.csv", "where": "line 2",
                                               "message": "[5, 1) is not inside [0, 4000]"}


def test_manifest_problems(library, tmp_path, make_package, lda, write_lda):
    assert errors_of(str(tmp_path / "nope"), library)[0]["where"] == "package"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert errors_of(str(empty), library)[0]["message"] == "manifest.json not found"
    directory, _ = make_package()
    rewrite(directory, "manifest.json", "{not json")
    assert errors_of(directory, library)[0]["file"] == "manifest.json"
    directory, _ = make_package(include_path=False)                 # 未登记又不给路径
    assert errors_of(directory, library)[0]["where"] == "dataset.path"
    other = write_lda(tmp_path / "other.tdms", seed=5)              # 路径上的文件不是这个指纹
    directory, _ = make_package(mutate=lambda m, d: m["dataset"].update(path=other["path"]))
    assert errors_of(directory, library)[0]["where"] == "dataset.fingerprint"


def test_validate_reports_several_errors_at_once(library, make_package):
    def many(manifest, directory):
        manifest["title"] = ""
        manifest["params"] = None
        manifest["execution"]["mode"] = "x"

    directory, _ = make_package(mutate=many)
    with pytest.raises(PackageError) as caught:
        validate_package(directory, library)
    assert {e["where"] for e in caught.value.errors} == {"title", "params", "execution.mode"}
