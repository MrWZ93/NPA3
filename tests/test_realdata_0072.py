"""真实数据测试：0072 的现有分析结果 → 运行包 → 分析库（第 1 期设计文档 8.3）。

只读原始数据，运行包和库都写在临时目录里。
NPA_REALDATA_DIR 须直接指向含 TDMS 和 Processed 的数据文件夹，未设置时跳过。
"""
import csv
import glob
import hashlib
import importlib.util
import json
import os
from pathlib import Path

import numpy as np
import pytest

from core.analysis import lda_file
from core.analysis.exchange import import_package
from core.analysis.fingerprint import file_sha256
from core.analysis.store import Library

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FINGERPRINT = "file-sha256:9c70745485e749ba37ed429c9ad642981bf73ab49d526b04c3f7681dcb74ac00"
I_KEY, CMD_KEY = "Raw/Membrane Current", "Command/Voltage Command"


def find_data():
    folder = os.environ.get("NPA_REALDATA_DIR")
    if not folder:
        return None
    tdms = glob.glob(os.path.join(glob.escape(folder), "0072-*.tdms"))
    by_file = os.path.join(folder, "Processed", "alamethicin_event_analysis", "by_file", "0072")
    if tdms and os.path.isdir(by_file):
        return tdms[0], by_file
    return None


DATA = find_data()
pytestmark = pytest.mark.skipif(
    DATA is None, reason="Set NPA_REALDATA_DIR to the data folder containing the 0072 TDMS and Processed results.")


def read_reference(folder):
    """Read the original analysis inputs independently of the conversion and import."""
    with (folder / "3_steps/steps.csv").open(encoding="utf-8", newline="") as handle:
        segments = sum(1 for _ in csv.DictReader(handle))
    with (np.load(folder / "1_events/state.npz") as state,
          np.load(folder / "1_events/traces_clean.npz") as traces):
        epochs = []
        counts = dict(events=0, subevents=0, segments=segments, baseline=0, cleaned=0)
        for ep in sorted(int(k[2:-5]) for k in state.files if k.endswith("_meta")):
            voltage, start, length = map(int, state[f"ep{ep}_meta"][:3])
            epochs.append((start, start + length, f"{voltage:+d} mV"))
            counts["events"] += len(state[f"ep{ep}_s"])
            counts["subevents"] += len(state[f"ep{ep}_s2"])
            counts["baseline"] += len(traces[f"ep{ep}_base"])
            counts["cleaned"] += len(traces[f"ep{ep}_xc"])
        counts["epochs"] = len(epochs)
        offset = epochs[0][0]
        first = (offset + int(state["ep1_s"][0]), offset + int(state["ep1_e"][0]))
        children = [(offset + int(a), offset + int(b))
                    for a, b, parent in zip(state["ep1_s2"], state["ep1_e2"], state["ep1_parent"], strict=True)
                    if parent == 0]
        code = folder.parents[1] / "code"
        return dict(counts=counts, epochs=epochs, first_event=first, children=children,
                    rate=float(state["fs"]), baseline_length=len(traces["ep1_base"]),
                    code_count=sum(not p.name.startswith(".") for p in code.glob("*.py") if p.is_file()))


def verify_reference(reference):
    # Pin the original expectations together so replacing the reference artifacts
    # cannot silently change the expected results along with the imported data.
    digest = hashlib.sha256(json.dumps(reference, sort_keys=True).encode()).hexdigest()
    assert digest == "dd588a615126e8c37ed5eccf67fc8da802a88b1600d339719e5671805684c1b1", (
        "The original analysis reference has changed")


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    tdms, by_file = DATA
    reference = read_reference(Path(by_file))
    verify_reference(reference)
    spec = importlib.util.spec_from_file_location("ala_to_run_package", os.path.join(ROOT, "tools", "ala_to_run_package.py"))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    package = str(tmp_path_factory.mktemp("package_0072"))
    tool.convert(by_file, tdms, package)
    library = Library(str(tmp_path_factory.mktemp("library")))
    result = import_package(package, library, ingest_channel="ui")
    yield {"tdms": tdms, "by_file": by_file, "reference": reference, "library": library, "result": result,
           "layers": {item["name"]: item["layer_id"] for item in result["layers"]}}
    library.close()


def test_fingerprint_is_the_reference_value(real):
    assert os.path.getsize(real["tdms"]) == 278_901_938
    assert file_sha256(real["tdms"]) == FINGERPRINT == real["result"]["dataset"]


def test_dataset_description(real):
    from nptdms import TdmsFile

    raw = TdmsFile.read_metadata(real["tdms"])
    dataset = real["library"].get_dataset(FINGERPRINT)
    assert dataset.n_samples == len(raw["Raw"]["Membrane Current"])
    assert dataset.sample_rate_hz == real["reference"]["rate"]
    assert dataset.channel_keys() == ["Raw/Membrane Voltage", I_KEY, CMD_KEY]
    assert dataset.time_base == {"daq_start_sample": int(raw.properties["start_sample"]), "gaps": []}
    assert dataset.metadata["amplifier"]["filter_khz"] == json.loads(
        raw.properties["hardware_json"])["amplifier"]["filter_khz"]


def test_counts(real):
    counts = {item["name"]: item.get("n_events", item.get("n_points")) for item in real["result"]["layers"]}
    assert counts == real["reference"]["counts"]
    assert real["result"]["warnings"] == []


def test_voltage_epochs_agree_with_the_command_channel(real):
    _, epochs, _ = real["library"].query_events(real["layers"]["epochs"], fields=["voltage_mV"])
    assert [(e.start_sample, e.end_sample, e.label) for e in epochs] == real["reference"]["epochs"]
    positive = [(a, b, v) for a, b, v in lda_file.command_epochs(real["tdms"]) if v > 0]
    trim = round(0.2 * real["reference"]["rate"])
    assert [(a + trim, b, int(v)) for a, b, v in positive] == [
        (e.start_sample, e.end_sample, e.features["voltage_mV"]) for e in epochs]


def test_every_event_matches_state_npz(real):
    state = np.load(os.path.join(real["by_file"], "1_events", "state.npz"))
    expected_events, expected_subs = [], []
    for ep in range(1, len(real["reference"]["epochs"]) + 1):
        a2 = int(state[f"ep{ep}_meta"][1])
        expected_events += [(a2 + int(s), a2 + int(e)) for s, e in zip(state[f"ep{ep}_s"], state[f"ep{ep}_e"])]
        expected_subs += [(a2 + int(s), a2 + int(e)) for s, e in zip(state[f"ep{ep}_s2"], state[f"ep{ep}_e2"])]
    starts, ends, _, labels, _ = real["library"].layer_intervals(real["layers"]["events"])
    assert list(zip(starts.tolist(), ends.tolist())) == expected_events
    assert len(labels) > 5 and "台阶型-L1" in labels
    starts, ends, _, _, _ = real["library"].layer_intervals(real["layers"]["subevents"])
    assert list(zip(starts.tolist(), ends.tolist())) == expected_subs


def test_first_event_sits_on_a_real_excursion(real):
    _, events, _ = real["library"].query_events(real["layers"]["events"], limit=1, fields=["mean_pA", "baseline_pA"])
    first = events[0]
    assert (first.start_sample, first.end_sample) == real["reference"]["first_event"]
    assert (first.label, first.source_key) == ("台阶型-L1", "ep1/ev1")
    inside = lda_file.read_slice(real["tdms"], I_KEY, first.start_sample, first.end_sample)
    before = lda_file.read_slice(real["tdms"], I_KEY, first.start_sample - 500, first.start_sample - 50)
    assert 7.0 < inside.mean() - np.median(before) < 8.5  # pA
    assert abs(np.median(before) - first.features["baseline_pA"]) < 0.5


def test_subevents_and_segments_hang_under_their_event(real):
    library = real["library"]
    _, events, _ = library.query_events(real["layers"]["events"], limit=1)
    children, truncated = library.event_children(events[0].id)
    by_layer = {}
    for child in children:
        by_layer.setdefault(child.layer_id, []).append((child.start_sample, child.end_sample))
    assert not truncated and by_layer[real["layers"]["subevents"]] == real["reference"]["children"]
    assert len(by_layer[real["layers"]["segments"]]) >= 2


def test_baseline_layer_is_close_to_the_trace_baseline(real):
    start, step, values = real["library"].layer_array(real["layers"]["baseline"])[0]
    ref = real["reference"]
    assert (start, step, len(values)) == (ref["epochs"][0][0], 50, ref["baseline_length"])
    raw = lda_file.read_slice(real["tdms"], I_KEY, start, start + int(ref["rate"]))
    assert abs(np.median(raw) - float(np.median(values[:1000]))) < 1.0   # pA


def test_code_snapshot_is_stored_but_run_is_not_reproducible(real):
    run = real["library"].list_runs(FINGERPRINT)[0]
    code = real["library"].get_code(run.code_sha256)
    assert "ala_stage1.py" in " ".join(code["files"]) and len(code["files"]) == real["reference"]["code_count"]
    assert run.reproducible is False and run.execution_mode == "imported" and run.status == "draft"
    assert run.params["ala_stage1.P"]["trim_s"] == 0.2


def test_capacitive_transients_are_measured(real):
    """每次变压后跳过的长度在合理范围内；跳过之后，段内不再有饱和值（第 1 期设计文档 7.6）。"""
    from core.analysis import settle

    tdms = DATA[0]
    epochs = lda_file.command_epochs(tdms)
    current = lda_file.read_slice(tdms, I_KEY, 0, epochs[-1][1])
    rate = real["reference"]["rate"]
    skipped = settle.epoch_settles(epochs, lambda a, b: current[a:b], rate)
    assert skipped[0] == 0
    for (start, end, level), n in zip(epochs[1:], skipped[1:]):
        assert 20 <= n * 1000 / rate <= 200, (level, n)
        assert np.abs(current[start:start + n]).max() > 5_000                # 跳过的部分里确实有瞬变
        assert np.abs(current[start + n:start + n + 5_000]).max() < 200
