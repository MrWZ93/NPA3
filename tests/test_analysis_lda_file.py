"""LDA TDMS 的只读访问：按文件采样点读取，数值与 core/lda_recording.py 一致。"""
import json

import numpy as np
import pytest
from nptdms import ChannelObject, RootObject, TdmsFile, TdmsWriter

from core.analysis import lda_file
from core.lda_recording import _recorded_samples, read_lda_tdms

V, I, CMD = "Raw/Membrane Voltage", "Raw/Membrane Current", "Command/Voltage Command"
LABEL = {V: "Membrane Voltage (mV)", I: "Membrane Current (pA)", CMD: "Voltage Command (mV)"}


def reference(path):
    with TdmsFile.open(path) as tdms:
        recording, rate, _ = read_lda_tdms(tdms, None)
    return recording, rate


def test_is_lda_tdms(tmp_path, lda):
    assert lda_file.is_lda_tdms(lda["path"])
    other = tmp_path / "plain.tdms"
    with TdmsWriter(str(other)) as writer:
        writer.write_segment([RootObject({}), ChannelObject("G", "c", np.arange(5.0))])
    assert not lda_file.is_lda_tdms(str(other))
    text = tmp_path / "notes.txt"
    text.write_text("x")
    assert not lda_file.is_lda_tdms(str(text))
    assert not lda_file.is_lda_tdms(str(tmp_path / "missing.tdms"))


def test_read_info(lda):
    info = lda_file.read_info(lda["path"])
    assert info["file_type"] == "tdms-lda1"
    assert info["n_samples"] == lda["n"] and info["sample_rate_hz"] == lda["rate"]
    assert [c["key"] for c in info["channels"]] == [V, I, CMD]
    current = info["channels"][1]
    assert (current["role"], current["unit"], current["scale"]) == ("Current", "pA", 1000.0)
    assert info["time_base"] == {"daq_start_sample": 100, "gaps": []}
    assert info["metadata"]["created"].startswith("2026-12-07")
    assert info["metadata"]["amplifier"]["filter_khz"] == 5.0


@pytest.mark.parametrize("gaps, history", [
    ((), None),
    ((), [[None, {"ai_vm": [100.0, 1.0], "ai_im": [1000.0, -3.0]}], [1500, {"ai_im": [2000.0, -1.0]}],
          [2500, {"ai_im": [500.0, 0.5], "ao_cmd": [50.0, 2.0]}]]),
    ([[600, 40], [2000, 300]], [[None, {"ai_im": [1000.0, 0.0]}], [1800, {"ai_im": [2000.0, 1.0]}],
                                [2100, {"ai_im": [3000.0, 2.0]}]]),
    ([[50, 100]], None),                  # 缺口跨过记录起点
])
def test_slices_match_full_reader(tmp_path, write_lda, gaps, history):
    lda = write_lda(tmp_path / "r.tdms", gaps=gaps, history=history)
    recording, rate = reference(lda["path"])
    n = lda["n"]
    for key in (V, I, CMD):
        full = lda_file.read_slice(lda["path"], key, 0, n)
        np.testing.assert_allclose(full, recording[LABEL[key]], rtol=0, atol=1e-12)
        for start, end in ((0, 1), (1234, 1240), (1400, 2700), (n - 3, n)):
            np.testing.assert_allclose(lda_file.read_slice(lda["path"], key, start, end),
                                       recording[LABEL[key]][start:end], rtol=0, atol=1e-12)
    info = lda_file.read_info(lda["path"])
    time = lda_file.sample_to_time(np.arange(n), rate, info["time_base"])
    np.testing.assert_allclose(time, recording["Time"], rtol=0, atol=1e-12)


def test_time_base_matches_recorded_samples():
    rng = np.random.default_rng(3)
    for _ in range(200):
        start, count = int(rng.integers(0, 500)), int(rng.integers(1, 400))
        gaps = [[int(rng.integers(0, 1200)), int(rng.integers(1, 60))] for _ in range(int(rng.integers(0, 5)))]
        expected = _recorded_samples({"start_sample": start, "gaps_json": json.dumps(gaps)}, count)
        base = lda_file.TimeBase(start, gaps, count)
        np.testing.assert_array_equal(base.recorded(np.arange(count)), expected)
        for daq in rng.integers(0, 2500, 20):
            assert base.index_of(int(daq)) == int(np.searchsorted(expected, daq))


def test_no_gaps_time_is_sample_over_rate():
    np.testing.assert_array_equal(lda_file.sample_to_time([0, 5, 50000], 50000.0, {"daq_start_sample": 323920013, "gaps": []}),
                                  [0.0, 1e-4, 1.0])


def test_read_slice_rejects_bad_requests(lda):
    with pytest.raises(IndexError):
        lda_file.read_slice(lda["path"], I, 10, 10)
    with pytest.raises(IndexError):
        lda_file.read_slice(lda["path"], I, 0, lda["n"] + 1)
    with pytest.raises(KeyError):
        lda_file.read_slice(lda["path"], "Raw/Nope", 0, 10)
    with pytest.raises(KeyError):
        lda_file.read_slice(lda["path"], "XE Stage/Z", 0, 10)


def test_command_epochs(lda):
    n = lda["n"]
    epochs = lda_file.command_epochs(lda["path"])
    assert [(a, b) for a, b, _ in epochs] == [(0, n // 4), (n // 4, n // 2), (n // 2, 3 * n // 4), (3 * n // 4, n)]
    np.testing.assert_allclose([level for _, _, level in epochs], [0.0, 160.0, -120.0, 180.0])
