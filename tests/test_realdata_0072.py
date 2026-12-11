"""真实数据测试：0072 的现有分析结果 → 运行包 → 分析库（第 1 期设计文档 8.3）。

数据在外置硬盘上；找不到时整个文件跳过。只读原始数据；运行包和库都写在临时目录里。
可以用环境变量 NPA_REALDATA_DIR 指定 Pipette-02 文件夹的位置。
"""
import glob
import importlib.util
import os

import numpy as np
import pytest

from core.analysis import lda_file
from core.analysis.exchange import import_package
from core.analysis.fingerprint import file_sha256
from core.analysis.store import Library

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = "Pipette-02__Program 039__150 mM KCl+10 mM HEPES__DPhPC__Alamethicin 0.5 µM"
FINGERPRINT = "file-sha256:9c70745485e749ba37ed429c9ad642981bf73ab49d526b04c3f7681dcb74ac00"
I_KEY, CMD_KEY = "Raw/Membrane Current", "Command/Voltage Command"


def find_data():
    candidates = [os.environ.get("NPA_REALDATA_DIR"),
                  os.path.join("/Volumes/T7/Experiment/12_squalene biphase coating trial/Nanolipid Tube-018", FOLDER),
                  os.path.join(os.path.expanduser("~"), "mnt", FOLDER)]
    for folder in candidates:
        if folder and os.path.isdir(folder):
            tdms = glob.glob(os.path.join(folder, "0072-*.tdms"))
            by_file = os.path.join(folder, "Processed", "alamethicin_event_analysis", "by_file", "0072")
            if tdms and os.path.isdir(by_file):
                return tdms[0], by_file
    return None


DATA = find_data()
pytestmark = pytest.mark.skipif(DATA is None, reason="0072 real data (external drive) not available")


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    tdms, by_file = DATA
    spec = importlib.util.spec_from_file_location("ala_to_run_package", os.path.join(ROOT, "tools", "ala_to_run_package.py"))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    package = str(tmp_path_factory.mktemp("package_0072"))
    summary = tool.convert(by_file, tdms, package)
    library = Library(str(tmp_path_factory.mktemp("library")))
    result = import_package(package, library, ingest_channel="ui")
    yield {"tdms": tdms, "by_file": by_file, "summary": summary, "library": library, "result": result,
           "layers": {item["name"]: item["layer_id"] for item in result["layers"]}}
    library.close()


def test_fingerprint_is_the_reference_value(real):
    assert os.path.getsize(real["tdms"]) == 278_901_938
    assert file_sha256(real["tdms"]) == FINGERPRINT == real["result"]["dataset"]


def test_dataset_description(real):
    dataset = real["library"].get_dataset(FINGERPRINT)
    assert (dataset.n_samples, dataset.sample_rate_hz) == (11_600_000, 50_000.0)
    assert dataset.channel_keys() == ["Raw/Membrane Voltage", I_KEY, CMD_KEY]
    assert dataset.time_base == {"daq_start_sample": 323920013, "gaps": []}
    assert dataset.metadata["amplifier"]["filter_khz"] == 5.0


def test_counts(real):
    counts = {item["name"]: item.get("n_events", item.get("n_points")) for item in real["result"]["layers"]}
    assert counts == {"epochs": 3, "baseline": 3 * 29_800, "cleaned": 3 * 1_490_000, "events": 993,
                      "subevents": 1394, "segments": 8517}
    assert real["result"]["warnings"] == []


def test_voltage_epochs_agree_with_the_command_channel(real):
    _, epochs, _ = real["library"].query_events(real["layers"]["epochs"], fields=["voltage_mV"])
    assert [(e.start_sample, e.end_sample, e.label) for e in epochs] == [
        (110_000, 1_600_000, "+160 mV"), (5_110_000, 6_600_000, "+180 mV"), (10_110_000, 11_600_000, "+200 mV")]
    positive = [(a, b, v) for a, b, v in lda_file.command_epochs(real["tdms"]) if v > 0]
    assert [(a + 10_000, b, int(v)) for a, b, v in positive] == [(e.start_sample, e.end_sample, e.features["voltage_mV"]) for e in epochs]


def test_every_event_matches_state_npz(real):
    state = np.load(os.path.join(real["by_file"], "1_events", "state.npz"))
    expected_events, expected_subs = [], []
    for ep in (1, 2, 3):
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
    assert (first.start_sample, first.end_sample, first.label, first.source_key) == (150_097, 150_287, "台阶型-L1", "ep1/ev1")
    inside = lda_file.read_slice(real["tdms"], I_KEY, first.start_sample, first.end_sample)
    before = lda_file.read_slice(real["tdms"], I_KEY, first.start_sample - 500, first.start_sample - 50)
    assert 7.0 < inside.mean() - np.median(before) < 8.5                 # pA；CSV 记的是 7.57
    assert abs(np.median(before) - first.features["baseline_pA"]) < 0.5


def test_subevents_and_segments_hang_under_their_event(real):
    library = real["library"]
    _, events, _ = library.query_events(real["layers"]["events"], limit=1)
    children, truncated = library.event_children(events[0].id)
    by_layer = {}
    for child in children:
        by_layer.setdefault(child.layer_id, []).append((child.start_sample, child.end_sample))
    assert not truncated and by_layer[real["layers"]["subevents"]] == [(150_098, 150_104), (150_110, 150_285)]
    assert len(by_layer[real["layers"]["segments"]]) >= 2


def test_baseline_layer_is_close_to_the_trace_baseline(real):
    start, step, values = real["library"].layer_array(real["layers"]["baseline"])[0]
    assert (start, step, len(values)) == (110_000, 50, 29_800)
    raw = lda_file.read_slice(real["tdms"], I_KEY, 110_000, 110_000 + 50_000)
    assert abs(np.median(raw) - float(np.median(values[:1000]))) < 1.0   # pA


def test_code_snapshot_is_stored_but_run_is_not_reproducible(real):
    run = real["library"].list_runs(FINGERPRINT)[0]
    code = real["library"].get_code(run.code_sha256)
    assert "ala_stage1.py" in " ".join(code["files"]) and len(code["files"]) == 12
    assert run.reproducible is False and run.execution_mode == "imported" and run.status == "draft"
    assert run.params["ala_stage1.P"]["trim_s"] == 0.2


def test_capacitive_transients_are_measured(real):
    """每次变压后跳过的长度在合理范围内；跳过之后，段内不再有饱和值（第 1 期设计文档 7.6）。"""
    from core.analysis import settle

    tdms = DATA[0]
    epochs = lda_file.command_epochs(tdms)
    current = lda_file.read_slice(tdms, I_KEY, 0, epochs[-1][1])
    skipped = settle.epoch_settles(epochs, lambda a, b: current[a:b], 50_000.0)
    assert skipped[0] == 0
    for (start, end, level), n in zip(epochs[1:], skipped[1:]):
        assert 20 <= n * 1000 / 50_000.0 <= 200, (level, n)
        assert np.abs(current[start:start + n]).max() > 5_000                # 跳过的部分里确实有瞬变
        assert np.abs(current[start + n:start + n + 5_000]).max() < 200
