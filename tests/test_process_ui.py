"""Process chain integration using real Qt events, background jobs and synthetic traces."""
import gc
import weakref
from unittest.mock import Mock

import h5py
import numpy as np
import pytest
from PyQt6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (QApplication, QDialog, QFileDialog, QInputDialog, QMenu,
                             QMessageBox, QPushButton, QTextBrowser)

from core.data_processor import FileDataProcessor
from gui.main_window import FileExplorerApp
from utils.config_manager import ConfigManager


def recording(path, channel="Current", rate=50000, offset=0):
    with h5py.File(path, "w") as h:
        t = np.arange(5000) / rate
        h["Time"] = t
        h[channel] = offset + t + np.sin(t * 2 * np.pi * 60)
        h["Voltage"] = 1 + t
        h.attrs["sampling_rate"] = rate
    return str(path)


@pytest.fixture
def window(tmp_path, monkeypatch, wait_for_background):
    app = QApplication.instance() or QApplication([])
    w = FileExplorerApp()
    w.errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: w.errors.append(a[2]))
    w.resize(1200, 850)
    w.show()
    w.activateWindow()
    w.tabs.setCurrentIndex(1)
    w.current_folder = str(tmp_path)
    w._load_timeseries_file(recording(tmp_path / "source.h5"))
    wait_for_background(w)
    assert not w.errors
    yield w
    wait_for_background(w)
    w.close()
    app.processEvents()


def apply(w, name, wait, channel=None):
    tab = w.processing_tab
    tab.operation_buttons[name].click()
    if channel:
        tab.channel_combo.setCurrentText(channel)
    if name == "Trim":
        tab.param_widgets["start_time"].setValue(.01)
        tab.param_widgets["end_time"].setValue(.05)
    tab.process_button.click()
    wait(w)
    assert not w.errors
    return w.processed_data


def test_segmented_selection_and_empty_state(window):
    tab = window.processing_tab
    assert not hasattr(tab, "operation_combo")
    assert tab.applied_group.isHidden() and not tab.save_preset_button.isEnabled()
    for label, key in zip(["Trim", "Low-pass", "High-pass", "Notch", "Combo", "Baseline", "Conductance"],
                          ["start_time", "cutoff_hz", "cutoff_hz", "quality_factor", "filter_order",
                           "baseline_method", "current_channel"]):
        tab.operation_buttons[label].click()
        assert key in tab.param_widgets
        assert [k for k, b in tab.operation_buttons.items() if b.isChecked()] == [label]
        assert tab.channel_combo.isHidden() == (label == "Conductance")
        assert tab.preview_button.isEnabled() == (label != "Conductance")
    assert tab.process_button.text() == "Apply"


@pytest.fixture
def styled_window(window):
    # main.py also styles the app, including combos created before layout insertion.
    from gui.styles import app_style
    app = QApplication.instance()
    previous = app.styleSheet()
    app.setStyleSheet(app_style())
    yield window
    app.setStyleSheet(previous)


@pytest.mark.parametrize("operation, key, visible", [
    ("Conductance", "voltage_source", 3),
    ("Trim", "trim_mode", 2),
    ("Baseline", "baseline_method", 2),
    ("Low-pass", "channel", 10),
])
def test_combo_popup_shows_complete_rows_before_scrolling(styled_window, operation, key, visible):
    tab = styled_window.processing_tab
    # Switch away first so even Trim is built dynamically on the visible page.
    tab.operation_buttons["High-pass"].click()
    tab.operation_buttons[operation].click()
    if key == "channel":
        combo = tab.channel_combo
        combo.addItems([f"Extra {i}" for i in range(20)])
    else:
        combo = tab.param_widgets[key]

    QTest.qWait(30)
    combo.showPopup()
    try:
        QTest.qWait(30)
        view = combo.view()
        assert view.isVisible()
        rows = [view.visualRect(view.model().index(i, 0)) for i in range(combo.count())]
        height = view.viewport().height()
        assert sum(r.top() >= 0 and r.bottom() < height and r.isValid() for r in rows) == visible
        assert (view.verticalScrollBar().maximum() > 0) == (combo.count() > visible)
        assert rows[0].height() >= view.fontMetrics().height()
    finally:
        combo.hidePopup()


def test_remove_replays_successors_undo_clear_and_stale(window, wait_for_background):
    w, wait = window, wait_for_background
    source = w.data_processor.current_data
    before = source["Current"].copy()
    tab = w.processing_tab
    observer = Mock()
    w._analysis_windows["observer"] = observer
    apply(w, "Trim", wait)
    assert not tab.applied_group.isHidden()
    filtered = apply(w, "Low-pass", wait, "Current")
    assert len(filtered["Current"]) < len(before)
    tab.applied_group.findChildren(QPushButton, "removeStep")[0].click()
    wait(w)
    reference = FileDataProcessor()
    reference.current_data = source
    ok, expected, _ = reference.process_data("低通滤波", dict(channel="Current", cutoff_hz=1000,
                                                        sampling_rate=50000))
    assert ok
    np.testing.assert_array_equal(w.processed_data["Current"], expected["Current"])
    apply(w, "Conductance", wait)
    assert "Conductance (nS)" in w.visualizer.visible_channels
    tab.undo_button.click()
    wait(w)
    assert "Conductance (nS)" not in w.visualizer.visible_channels
    np.testing.assert_array_equal(w.processed_data["Current"], expected["Current"])
    tab.clear_button.click()
    wait(w)
    assert w.data_processor.current_data is source and w.processed_data is None
    np.testing.assert_array_equal(source["Current"], before)
    assert tab.applied_group.isHidden() and not tab.save_button.isEnabled()
    assert observer.mark_data_stale.call_count == 6


def test_save_final_result_survives_undo_then_file_change(window, tmp_path, monkeypatch, wait_for_background):
    w, wait = window, wait_for_background
    tab = w.processing_tab
    apply(w, "Trim", wait)
    assert tab.get_output_filename() == "source_trim"
    tab.filename_input.setText("custom")
    final = apply(w, "Low-pass", wait)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    tab.save_button.click()
    assert not tab.get_output_filename()
    tab.undo_button.click()
    wait(w)
    with h5py.File(tmp_path / "custom.h5") as h:
        np.testing.assert_array_equal(h["Current"][:], final["Current"])
        assert not np.array_equal(h["Current"][:], w.processed_data["Current"])
    w._load_timeseries_file(recording(tmp_path / "next.h5"))
    wait(w)
    assert tab.applied_group.isHidden() and not w.undo_processing_action.isEnabled()
    assert not tab.get_output_filename()
    assert len(apply(w, "Notch", wait)["Current"]) == 5000


def test_busy_rejects_chain_edits_save_and_switch(window, tmp_path, monkeypatch, wait_for_background):
    w, wait = window, wait_for_background
    first = apply(w, "Trim", wait)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: pytest.fail("busy save"))
    w.processing_tab.operation_buttons["Notch"].click()
    assert w.process_data()
    assert not w.processing_tab.isEnabled()
    assert not w.undo_processing_step()
    assert not w.clear_processing_steps()
    assert not w.process_data()
    assert not w.save_processed_data()
    assert not w._load_timeseries_file(str(tmp_path / "missing.h5"))
    assert w.processed_data is first
    wait(w)
    assert len(w.processing_steps) == 2 and not w.errors


def test_invalid_apply_keeps_last_commit(window, wait_for_background):
    w = window
    first = apply(w, "Trim", wait_for_background)
    w.processing_tab.param_widgets["end_time"].setValue(0)
    w.process_data()
    assert w._job is None, "Reject invalid input before replaying the whole chain"
    assert w.errors and "Start time" in w.errors[0]
    assert w.processed_data is first and len(w.processing_steps) == 1


def test_preview_compares_to_current_result_and_accepts_one_step(window, monkeypatch, wait_for_background):
    from gui.components.filter_comparison_dialog import FilterComparisonDialog
    w, wait = window, wait_for_background
    first = apply(w, "Trim", wait)
    w.processing_tab.operation_buttons["Low-pass"].click()
    seen = []
    monkeypatch.setattr(FilterComparisonDialog, "exec",
                        lambda d: seen.append((d.original_data, d.filtered_data)) or 1)
    w.preview_filter_comparison()
    wait(w)
    assert seen[0][0] is first and seen[0][1] is w.processed_data
    assert len(w.processed_data["Current"]) == len(first["Current"])
    assert len(w.processing_steps) == 2


@pytest.mark.parametrize("accept", [False, True], ids=["cancel", "apply"])
@pytest.mark.parametrize("modal", [False, True], ids=["direct", "modal"])
def test_closed_preview_releases_both_waveforms(window, monkeypatch, wait_for_background, accept, modal):
    from gui.components.filter_comparison_dialog import FilterComparisonDialog

    apply(window, "Low-pass", wait_for_background)
    window.processing_tab.operation_buttons["High-pass"].click()
    waveforms = {}

    def execute(dialog):
        waveforms["original"] = weakref.ref(dialog.original_data["Current"])
        waveforms["filtered"] = weakref.ref(dialog.filtered_data["Current"])
        button = dialog.apply_button if accept else dialog.cancel_button
        if modal:
            QTimer.singleShot(0, button.click)
            return QDialog.exec(dialog)
        # Exercise caller-owned cleanup independently of PyQt's modal exec wrapper.
        button.click()
        return dialog.result()

    monkeypatch.setattr(FilterComparisonDialog, "exec", execute)
    assert window.preview_filter_comparison()
    wait_for_background(window)
    assert not window.errors
    assert len(window.processing_steps) == (2 if accept else 1)
    assert window.processed_data["Current"] is waveforms["filtered" if accept else "original"]()

    # Drop the active result too. Neither preview waveform is the immutable source.
    assert window.clear_processing_steps()
    wait_for_background(window)
    assert window.processed_data is None
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()
    assert [name for name, ref in waveforms.items() if ref() is not None] == []
    assert not window.findChildren(FilterComparisonDialog)


def test_undo_shortcut_respects_text_and_appears_in_help(window, monkeypatch, wait_for_background):
    w, wait = window, wait_for_background
    apply(w, "Trim", wait)
    tab = w.processing_tab
    action = w.undo_processing_action
    assert action.shortcut() == QKeySequence(QKeySequence.StandardKey.Undo)
    tab.filename_input.setFocus()
    QTest.qWait(20)
    before = tab.filename_input.text()
    QTest.keyClicks(tab.filename_input, "abcd")
    QTest.keySequence(tab.filename_input, action.shortcut())
    wait(w)
    assert tab.filename_input.text() == before and len(w.processing_steps) == 1
    QTest.keySequence(tab.filename_input, action.shortcut())
    wait(w)
    assert len(w.processing_steps) == 1
    w.file_list.setFocus()
    QTest.keySequence(w.file_list, action.shortcut())
    wait(w)
    assert not w.processing_steps
    help_text = []
    monkeypatch.setattr(QDialog, "exec", lambda d: help_text.append(d.findChild(QTextBrowser).toPlainText()))
    w.show_help()
    assert "Undo Processing Step" in help_text[0]


def save_preset(w, wait, monkeypatch):
    apply(w, "Trim", wait)
    expected = apply(w, "Low-pass", wait, "Current")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a: ("trim + low", True))
    w.processing_tab.save_preset_button.click()
    return expected


def test_replay_preserves_manual_view_across_chain_edits(window, wait_for_background, monkeypatch, tmp_path):
    w, wait = window, wait_for_background
    tab, viz = w.processing_tab, w.visualizer
    w.viz_controls_tab.auto_y_check.setChecked(False)
    x = (.022, .037)
    y = {"Current": (-2., 3.), "Voltage": (.9, 1.08)}
    for ax, name in viz.axes_channels.items():
        ax.set(xlim=x, ylim=y[name])

    def check_view():
        wait(w)
        QTest.qWait(20)
        assert not w.errors
        assert {name: (ax.get_xlim(), ax.get_ylim()) for ax, name in viz.axes_channels.items()} == {
            name: (x, limits) for name, limits in y.items()}

    save_preset(w, wait, monkeypatch)
    check_view()
    tab.applied_group.findChildren(QPushButton, "removeStep")[0].click()
    check_view()
    tab.undo_button.click()
    check_view()
    tab.findChild(QPushButton, "applyPreset").click()
    check_view()
    tab.clear_button.click()
    check_view()
    w._load_timeseries_file(recording(tmp_path / "other.h5"))
    wait(w)
    left, right = viz.axes[0].get_xlim()
    assert left <= 0 and right >= .09998


@pytest.mark.parametrize("before, expected", [
    ((.004, .025), (.01, .025)),
    ((.035, .065), (.035, .05)),
    ((.06, .08), (.01, .05)),
])
def test_trim_intersects_view_or_falls_back_to_new_extent(window, wait_for_background, before, expected):
    viz = window.visualizer
    viz.axes[0].set_xlim(before)
    apply(window, "Trim", wait_for_background)
    for ax in viz.axes:
        assert ax.get_xlim() == pytest.approx(expected)


def test_single_sample_trim_cannot_leave_empty_view(window, tmp_path, wait_for_background):
    window._load_timeseries_file(recording(tmp_path / "slow.h5", rate=20))
    wait_for_background(window)
    window.visualizer.axes[0].set_xlim(1., 2.)
    data = apply(window, "Trim", wait_for_background)
    assert list(data["Time"]) == [.05]
    left, right = window.visualizer.axes[0].get_xlim()
    assert left < .05 < right


def test_replay_auto_y_uses_visible_samples_and_one_idle_frame(window, wait_for_background, monkeypatch):
    viz = window.visualizer
    window.viz_controls_tab.auto_y_check.setChecked(True)
    x = (.021, .022)
    viz.axes[0].set_xlim(x)
    viz.draw()
    QTest.qWait(30)
    frames = []
    viz.mpl_connect("draw_event", lambda event: frames.append([a.get_xlim() for a in viz.axes]))
    idle = Mock(wraps=viz.draw_idle)
    monkeypatch.setattr(viz, "draw_idle", idle)
    data = apply(window, "Low-pass", wait_for_background, "Current")
    QTest.qWait(30)
    assert (idle.call_count, frames) == (1, [[x, x]])
    visible = (data["Time"] >= x[0]) & (data["Time"] <= x[1])
    for ax, name in viz.axes_channels.items():
        lo, hi = np.min(data[name][visible]), np.max(data[name][visible])
        pad = (hi - lo) * viz.auto_y_margin
        assert ax.get_ylim() == pytest.approx((lo - pad, hi + pad))


def test_channel_apply_keeps_independent_view_by_name(window, monkeypatch):
    tab, viz = window.viz_controls_tab, window.visualizer
    tab.auto_y_check.setChecked(False)
    tab.sync_check.setChecked(False)
    assert not viz.sync_mode
    x, y = (.034, .036), (1.03, 1.04)
    viz.axes[0].set(xlim=(.01, .015), ylim=(-3., 3.))
    viz.axes[1].set(xlim=x, ylim=y)
    for i in range(tab.channel_list.count()):
        item = tab.channel_list.item(i)
        item.setSelected(item.text() == "Voltage")
    QTest.qWait(30)
    idle = Mock(wraps=viz.draw_idle)
    monkeypatch.setattr(viz, "draw_idle", idle)
    tab.apply_channel_button.click()
    QTest.qWait(30)
    assert len(viz.axes) == 1
    assert (viz.axes[0].get_xlim(), viz.axes[0].get_ylim()) == (x, y)
    assert idle.call_count == 1


def test_array_channel_apply_keeps_original_column_view(window):
    viz = window.visualizer
    viz.set_auto_y(False)
    window.data_processor.replace_data(np.arange(200).reshape(100, 2))
    viz.plot_data(viz.data, channels_to_plot=[], sampling_rate=100)
    viz.axes[0].set(xlim=(.3, .4), ylim=(1, 3))
    viz.axes[1].set_ylim(50, 80)
    viz.set_visible_channels(["Channel 2"])
    ax, = viz.axes
    assert viz.axes_channels[ax] == "Channel 2"
    assert ax.get_xlim() == (.3, .4)
    assert ax.get_ylim() == (50, 80)


def test_preset_round_trip_replace_delete(window, monkeypatch, wait_for_background):
    w, wait = window, wait_for_background
    expected = save_preset(w, wait, monkeypatch)
    saved = ConfigManager().config["process_presets"]["trim + low"]
    assert saved["version"] == 1 and len(saved["steps"]) == 2
    other = FileExplorerApp()
    try:
        other._load_timeseries_file(w.current_file_path)
        wait(other)
        other.processing_tab.operation_buttons["High-pass"].click()
        other.process_data()
        wait(other)
        tab = other.processing_tab
        tab.findChild(QPushButton, "applyPreset").click()
        wait(other)
        assert len(other.processing_steps) == 2
        np.testing.assert_array_equal(other.processed_data["Current"], expected["Current"])
        tab.findChild(QPushButton, "deletePreset").click()
        assert not ConfigManager().config["process_presets"]
    finally:
        other.close()


def test_preset_missing_channel_is_atomic(window, tmp_path, monkeypatch, wait_for_background):
    w, wait = window, wait_for_background
    save_preset(w, wait, monkeypatch)
    w._load_timeseries_file(recording(tmp_path / "other.h5", "Different"))
    wait(w)
    prior = apply(w, "Notch", wait)
    w.processing_tab.findChild(QPushButton, "applyPreset").click()
    wait(w)
    assert "Current" in w.errors[0] and "Step 2" in w.errors[0]
    assert w.processed_data is prior and len(w.processing_steps) == 1


def test_context_preset_loads_target_before_replay(window, tmp_path, monkeypatch, wait_for_background):
    w, wait = window, wait_for_background
    save_preset(w, wait, monkeypatch)
    target = recording(tmp_path / "target.h5", offset=100)
    w.load_folder_contents(str(tmp_path))
    item = w.file_list.findItems("target.h5", Qt.MatchFlag.MatchExactly)[0]

    def choose(menu, *_):
        sub = next(a.menu() for a in menu.actions() if a.text() == "Apply Preset")
        return next(a for a in sub.actions() if a.text() == "trim + low")

    monkeypatch.setattr(QMenu, "exec", choose)
    w._on_file_list_context_menu(w.file_list.visualItemRect(item).center())
    wait(w)
    assert w.current_file_path == target and len(w.processing_steps) == 2
    assert np.min(w.processed_data["Current"]) > 98
    assert len(w.processed_data["Current"]) < 5000


def test_selected_channel_survives_replay_but_resets_on_new_file(window, tmp_path, wait_for_background):
    w, wait = window, wait_for_background
    apply(w, "Low-pass", wait, "Current")
    assert w.processing_tab.channel_combo.currentText() == "Current"
    w._load_timeseries_file(recording(tmp_path / "next.h5"))
    wait(w)
    assert w.processing_tab.channel_combo.currentText() == "All Channels"


def test_overflow_keeps_newest_step_and_preset_reachable(window, monkeypatch, wait_for_background):
    w, wait = window, wait_for_background
    tab = w.processing_tab
    for number in range(4):
        apply(w, "Low-pass", wait)
        monkeypatch.setattr(QInputDialog, "getText", lambda *a: (f"Long preset name {number}", True))
        tab.save_preset_button.click()
    QTest.qWait(50)
    for row in (tab.step_row, tab.preset_row):
        scroll = row.horizontalScrollBar()
        assert scroll.maximum() > 0
        assert scroll.value() == scroll.maximum()
        scroll.setValue(0)
        assert scroll.value() == 0


def test_preset_rechecks_nyquist_on_new_recording(window, tmp_path, monkeypatch, wait_for_background):
    w, wait = window, wait_for_background
    save_preset(w, wait, monkeypatch)
    w._load_timeseries_file(recording(tmp_path / "slow.h5", rate=1000))
    wait(w)
    source = w.data_processor.current_data
    w.apply_processing_preset("trim + low")
    wait(w)
    assert "Nyquist" in w.errors[0]
    assert w.data_processor.current_data is source and not w.processing_steps


def test_undo_on_processed_file_restores_saveable_source(window, tmp_path, wait_for_background):
    w, wait = window, wait_for_background
    w._load_timeseries_file(recording(tmp_path / "previous.h5"), is_processed=True)
    wait(w)
    source = w.processed_data
    apply(w, "Trim", wait)
    w.undo_processing_step()
    wait(w)
    assert w.processed_data is source and w.data_processor.current_data is source
    assert w.processing_tab.save_button.isEnabled()


def test_cannot_remove_step_needed_by_successor(window, wait_for_background):
    w, wait = window, wait_for_background
    apply(w, "Conductance", wait)
    result = apply(w, "Low-pass", wait, "Conductance (nS)")
    w.remove_processing_step(0)
    wait(w)
    assert "Conductance (nS)" in w.errors[0]
    assert w.processed_data is result and len(w.processing_steps) == 2


def test_reclick_selected_segment_keeps_edits(window):
    tab = window.processing_tab
    tab.operation_buttons["Low-pass"].click()
    tab.param_widgets["cutoff_hz"].setValue(9999)
    tab.operation_buttons["Low-pass"].click()
    assert tab.get_parameters()["cutoff_hz"] == 9999
