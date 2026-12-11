"""修正 = 断言（第 2 期设计文档 3.2–3.5）：由修改生成断言、生效结果、与运行的比对。纯逻辑，不碰库。"""
import numpy as np
import pytest

from core.analysis import corrections as c
from core.analysis.corrections import Assertion

RATE = 50_000.0          # 0.2 ms = 10 个采样点


@pytest.mark.parametrize("event_end, assertion_end, ms, verdict", [
    (1007, 1008, 0.2, c.NEEDS_RULING), (1029, 1030, 1.0, c.NEEDS_RULING),
    (1004, 1008, 0.2, c.NEEDS_RULING), (1003, 1008, 0.2, c.AGREE)])
def test_partial_short_assertion_overlap_uses_same_fraction(event_end, assertion_end, ms, verdict):
    active = [Assertion(1, 1000, assertion_end, "delete", [])]
    starts, ends = np.array([900]), np.array([event_end])
    result = c.check_events(starts, ends, ["step"], active, RATE, tolerance=(ms, 0.25))
    assert result[0]["verdict"] == verdict
    shown = c.effective_events(starts, ends, ["step"], active, RATE, tolerance=(ms, 0.25))
    assert shown.ruling == ([1] if verdict == c.NEEDS_RULING else [])
    assert shown.rows[0].needs_ruling == (verdict == c.NEEDS_RULING)


@pytest.mark.parametrize("seam, owner", [((1092, 1106), 1), ((1094, 1108), 2)])
@pytest.mark.parametrize("action", ["delete", "relabel"])
def test_shared_inside_event_belongs_to_largest_overlap(seam, owner, action):
    starts, ends = np.array([1020, seam[0], 1140]), np.array([1040, seam[1], 1160])
    expected = {1: [(1020, 1040, "left")], 2: [(1140, 1160, "right")]}
    expected[owner].append((max(seam[0], 1000 if owner == 1 else 1100),
                            min(seam[1], 1100 if owner == 1 else 1200), "left" if owner == 1 else "right"))
    active = [Assertion(i, a, b, action, [] if action == "delete" else expected[i])
              for i, a, b in [(1, 1000, 1100), (2, 1100, 1200)]]
    for ordered in (active, active[::-1]):
        result = effective(ordered, starts, ends, ["old"] * 3)
        assert result.ruling == []
        if action == "delete":
            assert result.rows == [] and result.hidden == [(0, 1), (1, owner), (2, 2)]
        else:
            assert [(r.index, r.label) for r in result.rows] == [
                (0, "left"), (1, "left" if owner == 1 else "right"), (2, "right")]
            assert result.hidden == [] and not any(r.needs_ruling for r in result.rows)
        checked = check(ordered, starts, ends, ["old"] * 3)
        assert [r["verdict"] for r in checked.values()] == [c.DISAGREE if action == "delete" else c.LABEL_DIFFERS] * 2


@pytest.mark.parametrize("end", [1001, 1008, 1010])
def test_short_assertion_contained_by_long_event_needs_ruling(end):
    active = [Assertion(1, 1000, end, "delete", [])]
    assert check(active, np.array([900]), np.array([2000]), ["step"])[1]["verdict"] == c.NEEDS_RULING
    result = effective(active, np.array([900]), np.array([2000]), ["step"])
    assert result.ruling == [1] and result.hidden == []
    assert len(result.rows) == 1 and result.rows[0].needs_ruling


@pytest.mark.parametrize("actions", [("delete", "relabel"), ("relabel", "relabel")])
def test_adjacent_assertions_cannot_both_apply_to_one_event(actions):
    active = [Assertion(i, s, e, action, [] if action == "delete" else [(s, e, "new")])
              for i, s, e, action in [(1, 1000, 1100, actions[0]), (2, 1100, 1200, actions[1])]]
    starts, ends, labels = np.array([1092]), np.array([1108]), ["step"]
    for ordered in (active, active[::-1]):
        result = effective(ordered, starts, ends, labels)
        assert result.hidden == [] and result.ruling == [1, 2]
        assert [(r.index, r.label, r.needs_ruling) for r in result.rows] == [(0, "step", True)]
        assert [r["verdict"] for r in check(ordered, starts, ends, labels).values()] == [c.NEEDS_RULING] * 2


def test_crossing_event_cannot_be_hidden_by_adjacent_assertion():
    active = [Assertion(1, 1000, 1100, "delete", []), Assertion(2, 1100, 1300, "delete", [])]
    starts, ends, labels = np.array([1060]), np.array([1260]), ["step"]
    result = effective(active, starts, ends, labels)
    assert result.hidden == [] and result.ruling == [1, 2]
    assert len(result.rows) == 1 and result.rows[0].needs_ruling
    assert [r["verdict"] for r in check(active, starts, ends, labels).values()] == [c.NEEDS_RULING] * 2

# 一个图层的算法结果：四个事件
STARTS = np.array([1000, 2000, 3000, 4000])
ENDS = np.array([1100, 2400, 3050, 4200])
LABELS = ["spike", "step", "spike", "step"]


def effective(assertions=(), starts=STARTS, ends=ENDS, labels=LABELS):
    return c.effective_events(starts, ends, labels, list(assertions), RATE)


def spans(rows):
    return [(row.start, row.end, row.label) for row in rows]


def check(assertions, starts=STARTS, ends=ENDS, labels=LABELS, **kwargs):
    return {r["id"]: r for r in c.check_events(starts, ends, labels, list(assertions), RATE, **kwargs)}


# ------------------------------------------------------------------ 没有修正
def test_without_assertions_the_effective_result_is_the_algorithm_result():
    result = effective()
    assert spans(result.rows) == list(zip(STARTS, ENDS, LABELS)) and result.hidden == [] and result.ruling == []
    assert all(row.source == c.ALGORITHM and row.index == i for i, row in enumerate(result.rows))


# ------------------------------------------------------------------ 每种操作生成的断言（3.2）
def test_relabel_asserts_the_same_event_with_a_new_label():
    rows = effective().rows
    made = c.relabel(rows, [], rows[0], "step")
    assert made == {"start": 1000, "end": 1100, "events": [(1000, 1100, "step", False)], "replaces": []}
    with pytest.raises(c.EditError):
        c.relabel(rows, [], rows[0], "spike")                                # 没有变化


def test_delete_asserts_that_nothing_is_there():
    rows = effective().rows
    assert c.delete(rows, [], rows[2]) == {"start": 3000, "end": 3050, "events": [], "replaces": []}


def test_move_boundary_covers_old_and_new_span_and_states_the_boundaries():
    rows = effective().rows
    made = c.make_assertion(rows, [], "move_boundary", remove=[rows[1]], add=[(2050, 2500, "step")])
    assert made == {"start": 2000, "end": 2500, "events": [(2050, 2500, "step", True)], "replaces": []}


def test_split_merge_and_add():
    rows = effective().rows
    split = c.make_assertion(rows, [], "split", remove=[rows[1]], add=[(2000, 2150, "step"), (2150, 2400, "step")])
    assert split["events"] == [(2000, 2150, "step", True), (2150, 2400, "step", True)] and (split["start"], split["end"]) == (2000, 2400)
    merge = c.make_assertion(rows, [], "merge", remove=[rows[2], rows[3]], add=[(3000, 4200, "step")])
    assert (merge["start"], merge["end"]) == (3000, 4200) and merge["events"] == [(3000, 4200, "step", True)]
    add = c.make_assertion(rows, [], "add", add=[(5000, 5100, "spike")])
    assert add == {"start": 5000, "end": 5100, "events": [(5000, 5100, "spike", True)], "replaces": []}


def test_edits_that_make_no_sense_are_refused():
    rows = effective().rows
    with pytest.raises(c.EditError, match="overlaps another event"):
        c.make_assertion(rows, [], "add", add=[(2300, 2600, "spike")])        # 压在已有事件上
    with pytest.raises(c.EditError, match="overlap each other"):
        c.make_assertion(rows, [], "split", remove=[rows[1]], add=[(2000, 2200, "a"), (2100, 2400, "a")])
    with pytest.raises(c.EditError, match="one sample"):
        c.make_assertion(rows, [], "add", add=[(5000, 5000, "x")])
    with pytest.raises(c.EditError):
        c.make_assertion(rows, [], "relabel")
    with pytest.raises(c.EditError):
        c.make_assertion(rows, [], "uncertain", remove=[rows[0]])             # 标记不是断言


# ------------------------------------------------------------------ 生效结果（3.4）
def test_relabel_keeps_the_algorithm_event_and_its_index():
    result = effective([Assertion(1, 1000, 1100, "relabel", [(1000, 1100, "step")])])
    assert spans(result.rows)[0] == (1000, 1100, "step")
    row = result.rows[0]
    assert row.source == c.RELABELLED and row.index == 0 and row.correction_id == 1 and not row.exact
    assert result.hidden == [] and len(result.rows) == 4


def test_delete_hides_the_event():
    result = effective([Assertion(1, 3000, 3050, "delete", [])])
    assert spans(result.rows) == [(1000, 1100, "spike"), (2000, 2400, "step"), (4000, 4200, "step")]
    assert result.hidden == [(2, 1)]


def test_geometry_edits_replace_the_events():
    result = effective([Assertion(1, 2000, 2500, "move_boundary", [(2050, 2500, "step")]),
                        Assertion(2, 3000, 4200, "merge", [(3000, 4200, "step")]),
                        Assertion(3, 5000, 5100, "add", [(5000, 5100, "spike")])])
    assert spans(result.rows) == [(1000, 1100, "spike"), (2050, 2500, "step"), (3000, 4200, "step"), (5000, 5100, "spike")]
    assert [row.source for row in result.rows] == [c.ALGORITHM, c.CORRECTED, c.CORRECTED, c.CORRECTED]
    assert [row.index for row in result.rows] == [0, None, None, None] and all(row.exact for row in result.rows[1:])
    assert result.hidden == [(1, 1), (2, 2), (3, 2)]


def test_marks_flag_rows_without_changing_them():
    result = effective([Assertion(1, 1000, 1100, "uncertain"), Assertion(2, 2900, 4100, "exclude")])
    assert spans(result.rows) == list(zip(STARTS, ENDS, LABELS))
    assert [row.uncertain for row in result.rows] == [True, False, False, False]
    assert [row.excluded for row in result.rows] == [False, False, True, True]


# ------------------------------------------------------------------ 取代（3.3）
def test_editing_an_edited_event_replaces_the_earlier_assertion():
    first = Assertion(1, 1000, 1100, "relabel", [(1000, 1100, "step")])
    rows = effective([first]).rows
    made = c.relabel(rows, [first], rows[0], "burst")
    assert made == {"start": 1000, "end": 1100, "events": [(1000, 1100, "burst", False)], "replaces": [1]}


def test_region_grows_to_swallow_overlapping_assertions_and_keeps_their_events():
    merged = Assertion(1, 3000, 4200, "merge", [(3000, 4200, "step")])
    rows = effective([merged]).rows
    target = next(row for row in rows if row.start == 2000)
    made = c.make_assertion(rows, [merged], "move_boundary", remove=[target], add=[(2000, 2900, "step")])
    assert (made["start"], made["end"]) == (2000, 2900) and made["replaces"] == []       # 没碰到：不取代
    made = c.make_assertion(rows, [merged], "move_boundary", remove=[target], add=[(2000, 3000, "step")])
    assert made["replaces"] == []                                                         # 只是相接
    rows = effective([merged]).rows
    big = next(row for row in rows if row.start == 3000)
    made = c.make_assertion(rows, [merged], "split", remove=[big], add=[(3000, 3050, "spike"), (4000, 4200, "step")])
    assert made == {"start": 3000, "end": 4200, "replaces": [1],
                    "events": [(3000, 3050, "spike", True), (4000, 4200, "step", True)]}


def test_a_relabel_inside_a_wider_assertion_keeps_the_other_events_and_their_exactness():
    wide = Assertion(1, 2000, 4200, "split", [(2000, 2400, "step"), (3000, 3050, "spike"), (4000, 4200, "step")])
    rows = effective([wide]).rows
    middle = next(row for row in rows if row.start == 3000)
    assert middle.exact
    made = c.relabel(rows, [wide], middle, "noise")
    assert made == {"start": 2000, "end": 4200, "replaces": [1],
                    "events": [(2000, 2400, "step", True), (3000, 3050, "noise", True), (4000, 4200, "step", True)]}


# ------------------------------------------------------------------ 另一版算法：生效结果
OTHER_STARTS = np.array([1004, 1990, 3500, 3990])        # 边界略有不同；3000 那个没检到；3500 是新的
OTHER_ENDS = np.array([1098, 2410, 3560, 4190])
OTHER_LABELS = ["event", "event", "weak", "event"]


def test_relabel_made_on_one_run_applies_to_another_run_with_that_runs_boundaries():
    result = effective([Assertion(1, 1000, 1100, "relabel", [(1000, 1100, "step")])],
                       OTHER_STARTS, OTHER_ENDS, OTHER_LABELS)
    row = result.rows[0]
    assert (row.start, row.end, row.label) == (1004, 1098, "step") and row.source == c.RELABELLED and row.index == 0


def test_delete_made_on_one_run_hides_the_event_in_another_run():
    result = effective([Assertion(1, 1000, 1100, "delete", [])], OTHER_STARTS, OTHER_ENDS, OTHER_LABELS)
    assert spans(result.rows)[0] == (1990, 2410, "event") and result.hidden == [(0, 1)]


def test_asserted_boundaries_win_over_the_other_runs_boundaries():
    result = effective([Assertion(1, 2000, 2500, "move_boundary", [(2050, 2500, "step")])],
                       OTHER_STARTS, OTHER_ENDS, OTHER_LABELS)
    row = result.rows[1]
    assert (row.start, row.end, row.label, row.source, row.index) == (2050, 2500, "step", c.CORRECTED, None)
    assert result.hidden == [(1, 1)]


def test_event_reaching_beyond_the_assertion_needs_a_ruling():
    starts, ends = np.array([900, 3000]), np.array([2300, 3050])              # 一个大事件跨过断言区间 [1000, 1100)
    result = effective([Assertion(7, 1000, 1100, "delete", [])], starts, ends, ["step", "spike"])
    assert result.ruling == [7] and result.hidden == []
    assert spans(result.rows) == [(900, 2300, "step"), (3000, 3050, "spike")]
    assert [row.needs_ruling for row in result.rows] == [True, False]


def test_small_overhang_within_tolerance_is_not_a_ruling():
    starts, ends = np.array([995]), np.array([1108])                           # 各伸出几个点，容差 28 个点
    result = effective([Assertion(7, 1000, 1100, "delete", [])], starts, ends, ["spike"])
    assert result.ruling == [] and result.rows == [] and result.hidden == [(0, 7)]
    starts, ends = np.array([400]), np.array([1005])                           # 邻居只碰到 5 个点：不算在里面
    result = effective([Assertion(7, 1000, 1100, "delete", [])], starts, ends, ["step"])
    assert result.ruling == [] and len(result.rows) == 1 and result.hidden == []


# ------------------------------------------------------------------ 比对（3.5）
def test_check_on_the_run_the_corrections_were_made_on():
    results = check([Assertion(1, 1000, 1100, "relabel", [(1000, 1100, "step")]),
                     Assertion(2, 3000, 3050, "delete", []),
                     Assertion(3, 5000, 5100, "add", [(5000, 5100, "spike")]),
                     Assertion(4, 4000, 4200, "relabel", [(4000, 4200, "step")])])
    assert results[1]["verdict"] == c.LABEL_DIFFERS and results[1]["detail"] == "expected step, found spike"
    assert results[2]["verdict"] == c.DISAGREE and results[2]["detail"] == "still detected (1 event)"
    assert results[3]["verdict"] == c.DISAGREE and results[3]["detail"] == "missed"
    assert results[4]["verdict"] == c.AGREE and results[4]["found"] == [(4000, 4200, "step")]


def test_check_another_run():
    assertions = [Assertion(1, 1000, 1100, "relabel", [(1000, 1100, "event")]),      # 位置对、类别也对
                  Assertion(2, 2000, 2400, "relabel", [(2000, 2400, "step")]),       # 位置对、类别不同
                  Assertion(3, 3000, 3050, "delete", []),                            # 这版没有再误检
                  Assertion(4, 3500, 3560, "add", [(3500, 3560, "spike")]),          # 这版检到了，边界在容差内
                  Assertion(5, 4000, 4200, "move_boundary", [(4000, 4100, "step")])] # 断言了边界：差 90 个点
    results = check(assertions, OTHER_STARTS, OTHER_ENDS, OTHER_LABELS)
    assert [results[i]["verdict"] for i in range(1, 6)] == [c.AGREE, c.LABEL_DIFFERS, c.AGREE, c.LABEL_DIFFERS, c.DISAGREE]
    assert results[5]["detail"] == "boundaries differ by more than the tolerance"
    assert c.summarize(results.values()) == {c.AGREE: 2, c.LABEL_DIFFERS: 2, c.DISAGREE: 1, c.NEEDS_RULING: 0,
                                             c.NOT_COVERED: 0, c.SKIPPED: 0}


def test_boundaries_are_only_compared_where_the_user_stated_them():
    relabel = Assertion(1, 2000, 2400, "relabel", [(2000, 2400, "event")])
    moved = Assertion(1, 2000, 2400, "move_boundary", [(2000, 2400, "event")])
    starts, ends = np.array([2000]), np.array([2250])                          # 终点差 150 个点，容差 100
    assert check([relabel], starts, ends, ["event"])[1]["verdict"] == c.AGREE
    assert check([moved], starts, ends, ["event"])[1]["verdict"] == c.DISAGREE
    assert check([moved], starts, np.array([2310]), ["event"])[1]["verdict"] == c.AGREE
    wide = (0.2, 0.5)
    assert c.check_events(starts, ends, ["event"], [moved], RATE, tolerance=wide)[0]["verdict"] == c.AGREE


def test_check_counts_and_positions():
    two = Assertion(1, 2000, 2400, "split", [(2000, 2150, "a"), (2150, 2400, "a")])
    assert check([two])[1]["detail"] == "expected 2 events, found 1"
    elsewhere = Assertion(2, 1000, 1400, "add", [(1300, 1400, "spike")])
    assert check([elsewhere])[2]["detail"] == "found at a different position"
    no_label = Assertion(3, 1000, 1100, "relabel", [(1000, 1100, None)])
    assert check([no_label])[3]["verdict"] == c.AGREE                            # 没有断言类别


def test_check_needs_ruling_not_covered_and_skipped():
    crossing = check([Assertion(1, 1000, 1100, "delete", [])], np.array([900]), np.array([2300]), ["step"])
    assert crossing[1]["verdict"] == c.NEEDS_RULING and crossing[1]["found"] == [(900, 2300, "step")]
    outside = check([Assertion(1, 1000, 1100, "delete", []), Assertion(2, 3000, 3050, "delete", [])],
                    input_range=(2000, 5000))
    assert outside[1]["verdict"] == c.NOT_COVERED and outside[2]["verdict"] == c.DISAGREE
    marked = check([Assertion(1, 1000, 1100, "delete", []), Assertion(2, 1000, 1100, "uncertain"),
                    Assertion(3, 3000, 3050, "delete", []), Assertion(4, 2900, 3200, "exclude")])
    assert marked[1]["verdict"] == c.SKIPPED and marked[3]["verdict"] == c.SKIPPED and set(marked) == {1, 3}
