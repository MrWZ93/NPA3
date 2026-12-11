"""Gallery 的不依赖 Qt 的部分：每格显示哪一段、降采样、纵轴范围、筛选排序分组（第 1 期设计文档 4.12）。"""
import numpy as np
import pytest

from core.analysis import lda_file
from gui.components.spikes_detector import thumbnails
from gui.components.spikes_detector.gallery_state import NO_LABEL, GalleryState
from gui.components.spikes_detector.session import Session

I_KEY = "Raw/Membrane Current"


@pytest.fixture
def session(imported, lda):
    library = imported["library"]
    s = Session(library)
    s.open_dataset(library.get_dataset(imported["result"]["dataset"]), lda["path"], I_KEY,
                   lda_file.read_slice(lda["path"], I_KEY, 0, lda["n"]), lda_file.command_epochs(lda["path"]))
    s.set_active(imported["layers"]["events"])        # 3 个事件：#0 spike [1100,1110)，#1 step [1500,1520)，#2 step [3200,3290)
    return s


# ------------------------------------------------------------------ 纯函数
def test_fit_windows_add_a_margin_and_stay_inside_the_recording():
    lo, hi = thumbnails.event_windows([100, 1000, 3, 3990], [110, 1400, 9, 4000], 4000)
    assert list(lo) == [90, 800, 0, 3980] and list(hi) == [120, 1600, 19, 4000]


def test_fixed_windows_have_the_same_width_everywhere():
    lo, hi = thumbnails.event_windows([100, 1000, 3, 3990], [110, 1400, 9, 4000], 4000, fixed=50)
    assert list(hi - lo) == [50] * 4
    assert list(lo) == [80, 1175, 0, 3950]                                   # 居中；到头时平移而不是变窄
    lo, hi = thumbnails.event_windows([10], [20], 30, fixed=500)
    assert (int(lo[0]), int(hi[0])) == (0, 30)                               # 比整条记录还宽：就是整条记录


def test_minmax_points_keep_the_extremes():
    rng = np.random.default_rng(1)
    values = rng.normal(0, 1, 10_000)
    values[1234], values[8765] = 50.0, -40.0
    x, y = thumbnails.minmax_points(values, 120)
    assert len(x) == len(y) == 240 and np.all(np.diff(x) >= 0) and x[0] == 0 and x[-1] == 9_999
    assert y.max() == 50.0 and y.min() == -40.0
    for column in range(120):                                                # 每一列的最小、最大都在
        piece = values[column * 10_000 // 120:(column + 1) * 10_000 // 120]
        assert {y[2 * column], y[2 * column + 1]} == {piece.min(), piece.max()}


def test_minmax_points_short_input_and_nan():
    x, y = thumbnails.minmax_points([1.0, 3.0, 2.0], 50)
    assert list(x) == [0, 1, 2] and list(y) == [1.0, 3.0, 2.0]
    values = np.arange(1000, dtype=float)
    values[100:110] = np.nan
    x, y = thumbnails.minmax_points(values, 10)
    assert np.isfinite(y).all() and y.max() == 999 and y.min() == 0
    assert len(thumbnails.minmax_points([], 10)[0]) == 0


def test_window_extremes_and_padded_range():
    values = np.array([0, 1, 5, -2, 3, np.nan, 7, 7.0])
    low, high = thumbnails.window_extremes(values, [0, 3, 5, 8], [3, 5, 8, 8])
    assert list(low[:3]) == [0, -2, 7] and list(high[:3]) == [5, 3, 7] and np.isnan(low[3])
    lo, hi = thumbnails.padded_range(0.0, 10.0)
    assert lo == pytest.approx(-0.8) and hi == pytest.approx(10.8)
    lo, hi = thumbnails.padded_range(5.0, 5.0)
    assert lo < 5.0 < hi
    assert thumbnails.padded_range(np.nan, 1.0) == (-1.0, 1.0)


def test_array_at_interpolates_inside_segments_only():
    segments = [(100, 10, np.array([1.0, 2.0, 3.0])), (500, 50, np.array([10.0, 20.0]))]
    out = thumbnails.array_at(segments, [90, 100, 105, 120, 121, 525, 550, 600])
    assert np.isnan(out[0]) and np.isnan(out[4]) and np.isnan(out[7])
    assert list(out[[1, 2, 3, 5, 6]]) == [1.0, 1.5, 3.0, 15.0, 20.0]
    assert np.isnan(thumbnails.array_at(None, [1, 2])).all()


def test_label_colours_are_stable_and_cycle():
    assert thumbnails.label_color(0) == thumbnails.LABEL_COLORS[0]
    assert thumbnails.label_color(len(thumbnails.LABEL_COLORS) + 2) == thumbnails.LABEL_COLORS[2]
    assert thumbnails.label_color(-1) == thumbnails.NO_LABEL_COLOR == thumbnails.label_color(None)


# ------------------------------------------------------------------ Gallery 的状态
def test_default_order_counts_and_sort_choices(session):
    state = GalleryState(session)
    assert list(state.indices()) == [0, 1, 2]
    assert state.label_counts() == [("spike", 1), ("step", 2)]
    assert state.sort_choices() == [("Time", "start"), ("Duration", "dur"), ("peak_pA", "peak_pA")]   # flags 不是数值
    assert state.entries() == [("event", 0), ("event", 1), ("event", 2)]
    assert state.summary() == "3 events" and state.summary(2) == "3 events · 2 selected"


def test_label_filter_takes_several_labels(session):
    state = GalleryState(session)
    state.labels = {"step"}
    assert list(state.indices()) == [1, 2] and state.summary() == "3 events · 2 shown"
    state.labels = {"step", "spike"}
    assert list(state.indices()) == [0, 1, 2]
    state.labels = {"gone"}
    assert list(state.indices()) == []


def test_sorting(session):
    state = GalleryState(session)
    state.descending = True
    assert list(state.indices()) == [2, 1, 0]                                # 时间倒序
    state.sort, state.descending = "dur", False
    assert list(state.indices()) == [0, 1, 2]                                # 10、20、90 个采样点
    state.sort, state.descending = "peak_pA", True
    assert list(state.indices()) == [2, 1, 0]                                # 1000、12.5、7
    assert state.cell(1)["extra"] == "peak_pA 12.5"


def test_grouping_adds_a_header_per_label_and_keeps_the_sort_inside(session):
    state = GalleryState(session)
    state.group, state.sort, state.descending = True, "dur", True
    assert state.entries() == [("header", "spike", 1), ("event", 0), ("header", "step", 2), ("event", 2), ("event", 1)]
    state.labels = {"step"}
    assert state.entries() == [("header", "step", 2), ("event", 2), ("event", 1)]


def test_events_without_a_label_form_their_own_group(session):
    layer = session.active
    layer.codes = layer.codes.copy()
    layer.codes[1] = -1
    state = GalleryState(session)
    assert state.label_counts() == [("spike", 1), ("step", 1), (None, 1)]
    state.group = True
    assert state.entries()[-2:] == [("header", None, 1), ("event", 1)]
    state.group, state.labels = False, {None}
    assert list(state.indices()) == [1] and NO_LABEL == "(no label)"


def test_cell_contents(session):
    state = GalleryState(session)
    cell = state.cell(0)
    assert cell["window"] == (1090, 1120) and cell["event_offsets"] == (10, 20) and len(cell["values"]) == 30
    assert cell["label"] == "spike" and cell["dur_ms"] == pytest.approx(10.0) and cell["start_s"] == pytest.approx(1.1)
    assert list(cell["baseline"]) == [20.0, 20.0] and cell["extra"] == ""    # 同一次运行里的基线曲线
    base = state.cell(2)["baseline"]
    assert 20.0 < base[0] < base[1] <= 21.0
    state.fixed_ms = 20.0                                                    # 1000 Hz：20 个采样点
    state.invalidate()
    assert state.cell(0)["window"] == (1095, 1115) and state.cell(2)["window"] == (3235, 3255)


def test_shared_and_per_event_vertical_range(session):
    session.values = session.values.copy()
    session.values[1105] = 80.0
    session.values[3250] = -30.0
    state = GalleryState(session)
    shared = state.cell(0)["y_range"]
    assert shared == state.cell(2)["y_range"] and shared[0] < -30.0 and shared[1] > 80.0
    state.labels = {"spike"}                                                 # 只看一类：范围跟着变
    assert state.cell(0)["y_range"][0] > -30.0
    state.labels, state.shared_y = set(), False
    own = state.cell(1)["y_range"]
    assert own != state.cell(0)["y_range"] and own[1] < 80.0 and own[0] > -30.0


def test_switching_the_active_layer_resets_filter_and_sort(session, imported):
    state = GalleryState(session)
    state.labels, state.sort, state.descending = {"step"}, "peak_pA", True
    session.set_active(imported["layers"]["subevents"])
    assert list(state.indices()) == [0, 1, 2] and state.labels == set() and state.sort == "start"
    assert state.label_counts() == []                                        # 子事件没有类别
    session.active_id = None
    assert state.layer is None and state.entries() == [] and state.summary() == ""
