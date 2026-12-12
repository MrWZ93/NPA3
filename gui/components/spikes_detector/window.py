"""The NPA4 Spikes Detector window: one trace, every result a layer (phase-1 design, section 4).

Results from the analysis library (imported or pushed by an AI) are shown, browsed, compared,
corrected and reviewed here (phase 2). The built-in Threshold / CUSUM detection, Levels and Manual
selection stay in the classic window (phase-1 design 7.9).
"""
import os
import time
from datetime import datetime

import numpy as np
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (QButtonGroup, QDialog, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel,
                             QMessageBox, QPushButton, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from api.http_bridge import Bridge
from api.service import ApiError, Service
from core.analysis import lda_file, settle
from core.analysis.store import Library
from gui import APP_VERSION
from gui.styles import UI, button_css, dialog_style

from .check_panel import CheckPanel
from .ai_connection import ConnectAIDialog
from .save_version import SaveVersionDialog
from .events_table import EventsPanel
from .inspect_panel import InspectPanel
from .modules.help_dialog import help_button
from .results_panel import ResultsPanel
from .review_panel import ReviewDialog, ReviewPanel
from .session import EditFailed, Session, whole_recording_only_reason
from .top_bar import TopBar
from .trace_panel import TracePanel
from .workbench_help import WORKBENCH_HELP

GUIDE = {
    "none": "Open a recording in the main window, then click Spikes Detector.",
    "loading": "Reading the file and computing its fingerprint…",
    "not_linked": "Open a recording in the main window, then click Spikes Detector.",
    "no_results": "No results yet. Import a run package, or turn on AI link and let your AI push one.",
    "no_layers_shown": "Tick a layer on the left to show it on the trace.",
    "no_active_layer": "Tick an event layer on the left to list its events.",
    "no_selection": "Click an event on the trace or in the table.",
    "event_selected": "← → step through events · F zoom to event · Esc clear selection",
}
CLASSIC_TIP = ("Open the previous Spikes Detector window with the current data:\n"
               "built-in Threshold / CUSUM detection, level analysis and manual selection.\n"
               "Its results are not stored in the analysis library and are not shown here.")
CONFIG_AI_LINK = "ai_bridge_enabled"
PAGES = ("Inspect", "Check", "Reviewed")
RECORDS_FILTER = "NPA records (*.json)"


def load_dataset(library, path, channel_key=None):
    """Register the file, read one channel and the command epochs. Runs in the loader thread."""
    dataset = library.register_dataset(path)
    if channel_key is None or dataset.channel(channel_key) is None:
        current = [c["key"] for c in dataset.channels if c.get("role") == "Current"]
        channel_key = current[0] if current else dataset.channels[0]["key"]
    values = lda_file.read_slice(path, channel_key, 0, dataset.n_samples)
    epochs = lda_file.command_epochs(path)
    # 瞬变长度始终按电流通道测，这样切换显示通道时 Range 不变
    current = [c["key"] for c in dataset.channels if c.get("role") == "Current"]
    if whole_recording_only_reason(epochs):
        settles = None
    elif not current:
        settles = [0] * len(epochs)
    elif current[0] == channel_key:
        settles = settle.epoch_settles(epochs, lambda a, b: values[a:b], dataset.sample_rate_hz)
    else:
        settles = settle.epoch_settles(epochs, lambda a, b: lda_file.read_slice(path, current[0], a, b),
                                       dataset.sample_rate_hz)
    return {"dataset": dataset, "path": path, "channel_key": channel_key, "values": values,
            "epochs": epochs, "settles": settles}


class _Loader(QThread):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, library, path, channel_key=None, parent=None):
        super().__init__(parent)
        self.library, self.path, self.channel_key = library, path, channel_key

    def run(self):
        try:
            self.done.emit(load_dataset(self.library, self.path, self.channel_key))
        except Exception as error:
            self.failed.emit(f"{type(error).__name__}: {error}")


class SpikesWorkbench(QDialog):
    classic_requested = pyqtSignal()
    _navigate = pyqtSignal(object)          # from request threads to the GUI thread
    _run_added = pyqtSignal(object)
    _activity = pyqtSignal(object)

    def __init__(self, parent=None, library=None, config=None, bridge_config_dir=None, bridge_port=None):
        super().__init__(parent)
        self.setWindowTitle("Spikes Workbench")
        self.setWindowFlags(Qt.WindowType.Window)
        self.resize(1280, 820)
        self.setMinimumSize(1100, 700)
        self.setStyleSheet(dialog_style())

        self.library = library if library is not None else Library()
        self.config = config                # ConfigManager or None (None: nothing is remembered)
        self.service = Service(self.library, npa_version=APP_VERSION)
        self.session = Session(self.library, self.service)
        self.gallery = None                 # the Gallery window, created when first opened
        self.bridge = (Bridge(self.service, config_dir=bridge_config_dir) if bridge_port is None
                       else Bridge(self.service, config_dir=bridge_config_dir, port=bridge_port))
        self.service.navigate_handler = self._navigate.emit
        self.service.on_run_added = self._run_added.emit
        self.service.on_activity = self._activity.emit
        self._edit_times = {}
        self._edit_revisions = {}
        self.connect_dialog = None
        self._link_started = 0
        self._loader = None
        self._status = "none"
        self._notice = None

        self._build()
        self._connect()
        self._update_guide()

    # ------------------------------------------------------------ construction
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.top = TopBar(help_button(self, WORKBENCH_HELP, tooltip="界面与操作 / Interface guide"), self)
        root.addWidget(self.top)

        self.results = ResultsPanel(self.session)
        self.trace = TracePanel(self.session)
        self.events = EventsPanel(self.session)

        center = QSplitter(Qt.Orientation.Vertical)
        center.setChildrenCollapsible(False)
        for widget in (self.trace, self.events):
            card = QFrame()
            card.setStyleSheet(f"QFrame {{ background: {UI['surface']}; }}")
            inner = QVBoxLayout(card)
            inner.setContentsMargins(0, 0, 0, 0)
            inner.addWidget(widget)
            center.addWidget(card)
        center.setStretchFactor(0, 3)
        center.setStretchFactor(1, 1)
        center.setSizes([520, 220])

        right = QWidget()
        right.setMinimumWidth(320)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 8, 10, 8)
        right_layout.setSpacing(8)
        # 右栏三页：Inspect（选中的事件）、Check（一次运行与修正的比对，第 2 期设计文档 4.3）、
        # Reviewed（审核区间，4.5）
        switch = QHBoxLayout()
        switch.setSpacing(0)
        self.page_group = QButtonGroup(self)
        self.page_buttons = {}
        for index, name in enumerate(PAGES):
            button = QPushButton(name)
            button.setCheckable(True)
            button.setStyleSheet(button_css("normal"))
            self.page_group.addButton(button, index)
            self.page_buttons[name] = button
            switch.addWidget(button)
        self.page_buttons["Inspect"].setChecked(True)
        self.page_buttons["Check"].setToolTip("How each run's own result agrees with your corrections")
        self.page_buttons["Reviewed"].setToolTip("The ranges you have marked as reviewed")
        right_layout.addLayout(switch)
        self.inspect = InspectPanel()
        self.check = CheckPanel(self.session)
        self.review = ReviewPanel(self.session)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.inspect)
        self.pages.addWidget(self.check)
        self.pages.addWidget(self.review)
        right_layout.addWidget(self.pages, 1)
        self.page_group.idClicked.connect(self._show_page)
        # 内置检测、台阶识别、手动标记留在旧窗口里（第 1 期设计文档 7.9）
        # 没有选中事件也能用的两个修改工具（第 2 期 2D）
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        right_layout.addWidget(separator)
        tools_row = QHBoxLayout()
        tools_row.setSpacing(4)
        self.add_btn = QPushButton("Add event")
        self.exclude_btn = QPushButton("Exclude range")
        for button, tip in ((self.add_btn, "A missed event: drag across it on the trace"),
                            (self.exclude_btn, "Leave a range out (an artefact, a bad stretch): drag across it on the trace")):
            button.setStyleSheet(button_css("normal"))
            button.setToolTip(tip)
            tools_row.addWidget(button)
        right_layout.addLayout(tools_row)
        self.classic_btn = QPushButton("Classic Spikes Detector…")
        self.classic_btn.setStyleSheet(button_css("normal"))
        self.classic_btn.setToolTip(CLASSIC_TIP)
        self.classic_btn.clicked.connect(self.classic_requested)
        right_layout.addWidget(self.classic_btn)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.results)
        self.splitter.addWidget(center)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([270, 690, 320])
        root.addWidget(self.splitter, 1)

        self.guide = QLabel("")
        self.guide.setWordWrap(True)
        self.guide.setObjectName("spikesGuide")
        self.guide.setStyleSheet(f"#spikesGuide {{ background: {UI['surface']}; border-top: 1px solid {UI['border']};"
                                 f" color: {UI['muted']}; font-size: 12px; padding: 6px 12px; }}")
        root.addWidget(self.guide)

        self._view_timer = QTimer(self)
        self._view_timer.setSingleShot(True)
        self._view_timer.setInterval(150)
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)

    def _connect(self):
        self.top.channel_changed.connect(self._on_channel_changed)
        self.top.range_changed.connect(self._set_range)
        self.top.range_step.connect(lambda delta: self._set_range(self.session.range_index + delta))
        self.top.ai_link_toggled.connect(self.set_ai_link)
        self.top.ai_setup_requested.connect(self.open_ai_setup)
        self._activity.connect(self._on_activity)
        self.results.save_requested.connect(self.save_version)
        self.results.visibility_changed.connect(self._on_visibility)
        self.results.active_requested.connect(self.set_active_layer)
        self.results.show_only_requested.connect(self._show_only)
        self.results.import_requested.connect(self._choose_package)
        self.trace.event_clicked.connect(self._on_trace_click)
        self.trace.view_changed.connect(self._view_timer.start)
        self._view_timer.timeout.connect(self._publish_focus)
        self.events.selection_requested.connect(self.select_event)
        self.events.step_requested.connect(self.step)
        self.events.order_changed.connect(self._on_table_order)
        self.events.layer_reloaded.connect(self._on_layer_reloaded)
        self.events.gallery_requested.connect(self.open_gallery)
        self.inspect.zoom_requested.connect(self.trace.zoom_to_selected)
        self.inspect.goto_event.connect(self.goto_event_id)
        self._navigate.connect(self._on_navigate)
        self._run_added.connect(self._on_run_added)
        self._notice_timer.timeout.connect(self._clear_notice)
        for key, slot in ((Qt.Key.Key_Left, lambda: self.step(-1)), (Qt.Key.Key_Right, lambda: self.step(+1)),
                          (Qt.Key.Key_F, self.trace.zoom_to_selected), (Qt.Key.Key_Escape, self._escape),
                          (Qt.Key.Key_Return, self.trace.tools.commit), (Qt.Key.Key_Enter, self.trace.tools.commit),
                          (Qt.Key.Key_Home, self.trace.reset_view)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(slot)
        # 修改（第 2 期 2B）：对选中的事件
        edits = [(Qt.Key.Key_Delete, self.edit_not_event), (Qt.Key.Key_Backspace, self.edit_not_event),
                 (Qt.Key.Key_U, self.edit_uncertain), (QKeySequence.StandardKey.Undo, self.edit_undo)]
        edits += [(getattr(Qt.Key, f"Key_{n}"), lambda n=n: self.edit_relabel_number(n)) for n in range(1, 10)]
        for key, slot in edits:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(slot)
        self.inspect.relabel_requested.connect(lambda label: self.edit_relabel(label))
        self.inspect.new_label_requested.connect(lambda: self.edit_relabel(self.ask_new_label(self)))
        self.inspect.not_event_requested.connect(self.edit_not_event)
        self.inspect.uncertain_requested.connect(self.edit_uncertain)
        self.inspect.note_requested.connect(self.edit_note)
        self.inspect.restore_requested.connect(self.edit_restore)
        self.inspect.goto_other.connect(self.goto_other)
        self.inspect.boundaries_requested.connect(self.edit_boundaries)
        self.inspect.split_requested.connect(self.edit_split)
        self.inspect.merge_requested.connect(self.edit_merge)
        self.add_btn.clicked.connect(lambda: self._start_tool("add"))
        self.exclude_btn.clicked.connect(lambda: self._start_tool("exclude"))
        tools = self.trace.tools
        tools.boundaries_picked.connect(self._on_boundaries)
        tools.split_picked.connect(self._on_split)
        tools.span_picked.connect(self._on_span)
        tools.mode_changed.connect(self._on_tool_mode)
        self.trace.lane_clicked.connect(self._on_lane_click)
        self.check.goto_requested.connect(self._goto_check_item)
        self.check.rule_requested.connect(self._rule)
        self.events.view_mode_requested.connect(self.set_view_mode)
        # 2E：审核区间、确认和归档运行、导出和导入记录
        self.top.review_requested.connect(self.mark_reviewed)
        self.review.goto_requested.connect(self._goto_range)
        self.review.retract_requested.connect(self.retract_review)
        self.results.run_action_requested.connect(self.run_action)
        self.results.show_archived_toggled.connect(self.set_show_archived)
        self.results.export_records_requested.connect(self.export_records)
        self.results.import_records_requested.connect(self.import_records)

    # ------------------------------------------------------------ opening data
    def open_file(self, path, wait=False):
        """Show the LDA TDMS recording at `path`. With wait=True the file is loaded before returning."""
        path = os.path.abspath(path)
        if self.session.linked and self.session.path == path and self._status == "linked":
            return
        self._start_load(path, None, wait)

    def _start_load(self, path, channel_key, wait):
        self._set_status("loading")
        self.top.set_file(path)
        self.top.set_enabled_controls(False)
        if wait:
            try:
                self._on_loaded(load_dataset(self.library, path, channel_key))
            except Exception as error:
                self._on_load_failed(f"{type(error).__name__}: {error}")
            return
        if self._loader is not None and self._loader.isRunning():
            self._loader.done.disconnect()
            self._loader.failed.disconnect()
            self._loader.wait(10000)
        self._loader = _Loader(self.library, path, channel_key, self)
        self._loader.done.connect(self._on_loaded)
        self._loader.failed.connect(self._on_load_failed)
        self._loader.start()

    def _on_loaded(self, loaded):
        session = self.session
        same_file = session.linked and session.dataset.fingerprint == loaded["dataset"].fingerprint
        session.open_dataset(loaded["dataset"], loaded["path"], loaded["channel_key"], loaded["values"],
                             loaded["epochs"], loaded.get("settles"))
        self.top.set_file(session.path)
        self.top.set_channels(session.dataset.channels, session.channel_key)
        self.top.set_ranges(session.ranges, session.range_index)
        self.top.set_enabled_controls(True)
        self._set_status("linked")
        self.trace.rebuild(keep_view=same_file)
        self.results.reload()
        self.events.reload_layer()
        self._after_selection()

    def _on_load_failed(self, message):
        self.session.close()
        self._set_status("error", message)
        self.top.set_enabled_controls(False)
        self.trace.rebuild()
        self.results.reload()
        self.events.reload_layer()
        self._after_selection()
        self.notify(f"Could not open the file: {message}", 15000)

    def _set_status(self, key, detail=""):
        self._status = key
        self.top.set_status(key, detail)
        self._update_guide()

    def _on_channel_changed(self, channel_key):
        if self.session.linked and channel_key != self.session.channel_key:
            self._start_load(self.session.path, channel_key, wait=False)

    def _set_range(self, index):
        session = self.session
        if not session.linked or not 0 <= index < len(session.ranges) or index == session.range_index:
            self.top.set_range_index(session.range_index)
            return
        session.set_range(index)
        self.top.set_range_index(index)
        self.trace.rebuild()
        self._publish_focus()

    # ------------------------------------------------------------ layers
    def _on_visibility(self, layer_id, visible):
        """A layer was ticked or unticked. The table always lists a shown event layer when there is one."""
        session = self.session
        session.set_visible(layer_id, visible)
        if not visible and layer_id == session.active_id:
            session.active_id, session.selected = None, None
        if session.active_id is None:
            fallback = session.default_active()
            if fallback is not None:
                self.set_active_layer(fallback)                 # 刷新左栏、表格、trace、详情
                return
            self.events.reload_layer()
        else:
            self.events.refresh_after_edit()             # 可对比的图层变了：筛选框里的"与另一套对比"跟着变
        self.results.sync()
        self.trace.refresh_layers()
        self._after_selection()

    def set_active_layer(self, layer_id):
        if not self.session.set_active(layer_id):
            return
        self.results.sync()
        self.events.reload_layer()
        self.trace.refresh_layers()
        self._after_selection()

    def _show_only(self, layer_id):
        self.session.show_only(layer_id)
        self.set_active_layer(layer_id)

    def refresh_runs(self):
        new = self.session.refresh_runs()
        self.results.reload()
        self.events.reload_layer()
        self.trace.refresh_layers()
        self._after_selection()
        return new

    # ------------------------------------------------------------ selection
    def select_event(self, index):
        session = self.session
        session.select(index)
        span = session.selected_span()
        if span is not None and not (session.range.start <= span[0] and span[1] <= session.range.end):
            session.set_range(session.range_containing(*span))        # 选中的事件不在当前 Range 里：换到包含它的 Range
            self.top.set_range_index(session.range_index)
            self.trace.rebuild()
        self.events.sync_selection()
        self.trace.refresh_selection(draw=False)
        self.trace.ensure_selected_visible()
        self.trace.canvas.draw_idle()
        self._after_selection()

    def step(self, delta):
        if self.session.active is not None:
            self.select_event(self.session.step(delta))

    def _on_trace_click(self, sample, tolerance):
        index = self.session.event_at(sample, tolerance)
        if index is not None:
            self.select_event(index)

    def _on_table_order(self):
        """The table's filter or sort changed. The Gallery follows the "compared with another layer" filter."""
        self._after_selection()
        if self.gallery is not None and self.gallery.state.indices_key() != self.session.compare_filter:
            self.gallery.after_edit()

    def _on_lane_click(self, layer_id, sample, tolerance):
        """A click on one layer's lane: list that layer and select its event there (design doc 4.4)."""
        if layer_id != self.session.active_id:
            self.set_active_layer(layer_id)
        self._on_trace_click(sample, tolerance)

    def goto_other(self, layer_id, index):
        """Inspect's "Other layers here": switch to that layer and select the same event there."""
        if self.session.layer(layer_id) is None:
            return
        self.set_active_layer(layer_id)
        self.select_event(index)

    # ------------------------------------------------------------ check (runs against corrections)
    def _show_page(self, index):
        self.pages.setCurrentIndex(index)
        self.page_buttons[PAGES[index]].setChecked(True)
        if index == 1:
            self.check.reload_runs(self.session.active.run_id if self.session.active is not None else None)
        elif index == 2:
            self.review.reload()

    def show_check(self, run_id=None):
        self._show_page(1)
        if run_id:
            self.check.show_run(run_id)

    def _goto_check_item(self, item):
        """A row of the Check list was chosen: show that place with the run's own events."""
        correction = item.get("correction")
        if correction is None:
            return
        layer_id = item.get("layer_id")
        if layer_id and self.session.layer(layer_id) is not None and layer_id != self.session.active_id:
            self.set_active_layer(layer_id)
        start, end = correction["start_sample"], correction["end_sample"]
        for s, e, _ in item.get("found") or []:
            start, end = min(start, s), max(end, e)
        margin = max(2 * (end - start), int(0.002 * self.session.sample_rate))
        layer = self.session.active
        hit = None
        if layer is not None and len(layer.starts):
            near = np.flatnonzero((layer.starts < end) & (layer.ends > start))
            hit = int(near[0]) if len(near) else None
        self.session.select(hit)
        span = (max(0, start - margin), min(self.session.n_samples, end + margin))
        if not (self.session.range.start <= span[0] and span[1] <= self.session.range.end):
            self.session.set_range(self.session.range_containing(start, end))
            self.top.set_range_index(self.session.range_index)
            self.trace.rebuild()
        self.events.sync_selection()
        self.trace.refresh_selection(draw=False)
        self.trace.set_view_samples(*span)
        self._publish_focus()

    def _rule(self, item, accept):
        if item.get("layer_id") is None or item.get("correction") is None:
            return
        try:
            self.session.rule(item["layer_id"], item["correction"]["id"], accept)
        except EditFailed as error:
            self.notify(str(error))
            return
        self.after_edit()
        self.notify(("This run's result accepted" if accept else "Your correction kept")
                    + " · saved · your AI can read it · Undo with ⌘Z / Ctrl+Z")

    def goto_event_id(self, event_id):
        """Select a stored event by id (used by Inspect links and by navigate)."""
        event = self.library.get_event(int(event_id))
        if event is None or self.session.layer(event.layer_id) is None:
            return False
        if self.session.active_id != event.layer_id:
            self.set_active_layer(event.layer_id)
        self.session.set_label_filter(None)
        self.session.set_status_filter(None)
        self.events.reload_layer()
        layer = self.session.active
        rows = np.flatnonzero(layer.event_ids == event.id)          # 显示的是修正后的结果，序号不一定等于库里的序号
        if len(rows) == 0:
            rows = np.flatnonzero((layer.starts < event.end_sample) & (layer.ends > event.start_sample))
        self.select_event(int(rows[0]) if len(rows) else None)
        return True

    def _after_selection(self):
        """Refresh everything that depends on the selection: Inspect, guide line, focus snapshot."""
        session = self.session
        detail, edit = None, None
        if session.active is not None and session.selected is not None:
            row = session.event_row(session.selected)
            if row["event_id"] >= 0:
                try:
                    detail = self.service.get_event({"event_id": row["event_id"]})
                except ApiError:
                    detail = None
            if detail is None:                           # 用户修正出来的事件：库里没有对应的算法事件
                detail = {"event_id": None, "layer_id": session.active_id, "source_key": None, "features": {},
                          "rationale": None, "parent": None, "children": []}
            detail.update(label=row["label"], start_sample=row["start_sample"], end_sample=row["end_sample"],
                          start_s=row["start_s"], duration_ms=row["dur_ms"])
            layer = session.active
            self.inspect.set_others(session.others_at(session.selected) if session.comparable_layers() else None)
            edit = {"can_edit": session.can_edit, "labels": list(layer.labels), "current": row["label"],
                    "status": session.row_status(session.selected), "info": session.edit_info(session.selected),
                    "hint": "" if session.can_edit else "Switch Show to Corrected to edit."}
        if edit is None:
            self.inspect.set_others(None)
        self.inspect.set_edit(edit)
        position = ""
        if detail is not None:
            order = session.order()
            rows = [i for i, value in enumerate(order) if int(value) == session.selected]
            position = f"Event {rows[0] + 1} of {len(order)}" if rows else f"Event #{session.selected + 1}"
        self.inspect.set_event(detail, position, {layer.id: layer.title for layer in session.all_layers()})
        self._update_guide()
        self._publish_focus()
        if self.gallery is not None:
            self.gallery.sync_selection()

    # ------------------------------------------------------------ editing (phase 2)
    def _targets(self, indices):
        if indices is not None:
            return list(indices)
        return [] if self.session.selected is None else [self.session.selected]

    def _run_edit(self, call, done):
        """Run one edit on the session, refresh both windows and say what happened. Returns its result or None."""
        session = self.session
        order = session.order()
        rows = np.flatnonzero(order == session.selected) if session.selected is not None else []
        try:
            result = call()
        except EditFailed as error:
            self.notify(str(error))
            self.after_edit()
            return None
        if session.selected is None and len(rows):                # 选中的事件没了：选中表格里同一位置上的那个
            order = session.order()
            if len(order):
                session.select(int(order[min(int(rows[0]), len(order) - 1)]))
        self.after_edit()
        text = done(result) if callable(done) else done
        if text:
            self.notify(f"{text} · saved · your AI can read it · Undo with ⌘Z / Ctrl+Z")
        return result

    def after_edit(self):
        """Corrections changed: redraw lanes, table, Inspect and the Gallery without resetting filters."""
        self.results.sync()
        self._refresh_collaboration()
        self.events.refresh_after_edit()
        self.trace.refresh_layers()
        self.trace.ensure_selected_visible()
        self._after_selection()
        if self.pages.currentIndex() == 1:
            self.check.refresh()
        elif self.pages.currentIndex() == 2:
            self.review.reload()
        if self.gallery is not None:
            self.gallery.after_edit()

    def ask_new_label(self, parent):
        text, ok = QInputDialog.getText(parent, "New label", "Label for the selected event(s):")
        return text.strip() if ok and text.strip() else None

    def edit_relabel(self, label, indices=None):
        targets = self._targets(indices)
        if not label or not targets:
            return None
        return self._run_edit(lambda: self.session.relabel(targets, label),
                              lambda n: f"{n} event{'s' if n != 1 else ''} relabelled {label}" if n else "")

    def edit_relabel_number(self, number, indices=None):
        """Number keys: the n-th label of the layer, as numbered in the Relabel menu and on the Gallery's buttons."""
        layer = self.session.active
        if layer is None or not self._targets(indices):
            return None
        if 1 <= number <= len(layer.labels):
            return self.edit_relabel(layer.labels[number - 1], indices)
        return None

    def edit_not_event(self, indices=None):
        targets = self._targets(indices)
        if not targets:
            return None
        return self._run_edit(lambda: self.session.mark_not_event(targets),
                              lambda n: f"{n} event{'s' if n != 1 else ''} removed as not an event")

    def edit_uncertain(self, indices=None):
        targets = self._targets(indices)
        if not targets:
            return None
        return self._run_edit(lambda: self.session.toggle_uncertain(targets),
                              lambda on: "Marked uncertain" if on else "Uncertain mark removed")

    def edit_note(self, text=None):
        if self.session.selected is None:
            return None
        if not text:
            text, ok = QInputDialog.getText(self, "Note", "Note for this event:")
            if not ok or not text.strip():
                return None
        return self._run_edit(lambda: self.session.add_note(self.session.selected, text), "Note added")

    def edit_restore(self, indices=None):
        targets = self._targets(indices)
        if not targets:
            return None
        return self._run_edit(lambda: self.session.restore(targets), lambda n: "Original result restored" if n else "")

    # ------------------------------------------------------------ editing with the mouse (step 2D)
    def _escape(self):
        if self.trace.tools.mode:
            self.trace.tools.cancel()
        else:
            self.select_event(None)

    def _start_tool(self, mode):
        if not self.session.can_edit and mode != "exclude":
            self.notify("Switch Show to Corrected to edit.")
            return False
        if self.session.active is None:
            self.notify("Tick an event layer first.")
            return False
        limits = self.session.neighbours(self.session.selected) if mode == "boundaries" else None
        return self.trace.tools.start(mode, limits)

    def _on_tool_mode(self, mode):
        from .edit_tools import HINTS

        self.inspect.boundaries_btn.setChecked(mode == "boundaries")
        if mode:
            self.notify(HINTS[mode], 600000)
        elif self._notice in HINTS.values():
            self._clear_notice()

    def edit_boundaries(self):
        """Inspect's Boundaries button: start moving the two lines, or apply them when already moving."""
        if self.trace.tools.mode == "boundaries":
            self.trace.tools.commit()
        elif self.session.selected is None or not self._start_tool("boundaries"):
            self.inspect.boundaries_btn.setChecked(False)

    def _on_boundaries(self, start, end):
        if self.session.selected is not None:
            self._run_edit(lambda: self.session.move_boundary(self.session.selected, start, end),
                           lambda n: "Boundaries changed" if n else "")

    def edit_split(self):
        if self.session.selected is not None:
            self._start_tool("split")

    def _on_split(self, sample):
        if self.session.selected is not None:
            self._run_edit(lambda: self.session.split(self.session.selected, sample), "Event split in two")

    def edit_merge(self, direction):
        selected = self.session.selected
        if selected is None:
            return None
        return self._run_edit(lambda: self.session.merge([selected, selected + direction]), "Events merged")

    def _on_span(self, mode, start, end):
        if mode == "exclude":
            self._run_edit(lambda: self.session.exclude(start, end), "Range excluded")
            return
        layer = self.session.active
        label, ok = QInputDialog.getItem(self, "Add event", "Label of the new event:", list(layer.labels) or [""], 0, True)
        if ok:
            self._run_edit(lambda: self.session.add_event(start, end, label), "Event added")

    def edit_undo(self):
        if not self.session.undo_stack:
            self.notify("Nothing to undo")
            return 0
        try:
            count = self.session.undo()
        except EditFailed as error:
            self.notify(str(error))
            count = 0
        self.after_edit()
        if count:
            self.notify("Undone")
        return count

    # ------------------------------------------------------------ review regions (2E)
    def review_choices(self):
        """[(caption, start, end)] offered by "Mark reviewed…": the current Range first, then the current view."""
        session = self.session
        current = session.range
        choices = [(f"Current range · {current.label}", current.start, current.end)]
        view = self.trace.view_samples()
        if view is not None and (int(view[0]), int(view[1])) != (current.start, current.end):
            t0, t1 = (float(v) for v in session.time_of([int(view[0]), int(view[1])]))
            choices.append((f"What is on screen · {t0:.3f} – {t1:.3f} s", int(view[0]), int(view[1])))
        return choices

    def mark_reviewed(self, values=None):
        """Ask what was reviewed (or take `values` = (start, end, selection, scope)) and record it."""
        layer = self.session.active
        if layer is None:
            self.notify("List a result first (click a layer on the left): a review is about one run's result.")
            return None
        if values is None:
            dialog = ReviewDialog(layer.title, self.review_choices(), self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return None
            values = dialog.values()
        try:
            region = self.session.mark_reviewed(*values)
        except EditFailed as error:
            self.notify(str(error))
            return None
        self.after_edit()
        confirmed = int(layer.confirmed.sum()) if values[2] == "complete" else 0
        text = "Marked as reviewed"
        if values[2] == "complete":
            text += f" · {confirmed:,} event{'s' if confirmed != 1 else ''} of this result now count as confirmed"
        self.notify(text + " · Undo with ⌘Z / Ctrl+Z")
        return region

    def retract_review(self, region_id):
        try:
            self.session.retract_review(region_id)
        except EditFailed as error:
            self.notify(str(error))
            return
        self.after_edit()
        self.notify("Review retracted · Undo with ⌘Z / Ctrl+Z")

    def _goto_range(self, start, end):
        """Show [start, end) of the recording, switching the Range when it lies outside the current one."""
        session = self.session
        if not session.linked:
            return
        if not (session.range.start <= start and end <= session.range.end):
            session.set_range(session.range_containing(start, end))
            self.top.set_range_index(session.range_index)
            self.trace.rebuild()
        self.trace.set_view_samples(max(start, session.range.start), min(end, session.range.end))
        self._publish_focus()

    # ------------------------------------------------------------ runs: confirm, archive (2E)
    def run_action(self, run_id, action, ask=True):
        run = next((run for run in self.session.runs if run.id == run_id), None)
        if run is None:
            return False
        if action == "confirm" and ask:
            return self.save_version(run_id)
        try:
            self.session.set_run_state(run_id, action)
        except EditFailed as error:
            self.notify(str(error))
            return False
        self._runs_changed()
        self.notify({"confirm": f"Confirmed: {run.title}", "unconfirm": f"Confirmation removed: {run.title}",
                     "archive": f"Archived: {run.title} — More ▾ → Show archived runs brings it back into view",
                     "unarchive": f"Back from the archive: {run.title}"}[action])
        return True

    def save_version(self, run_id=None, values=None):
        run_id = run_id or (self.session.active.run_id if self.session.active else None)
        run = next((r for r in self.session.runs if r.id == run_id and not r.archived), None)
        if run is None:
            return False
        if values is None:
            dialog = SaveVersionDialog(run, self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
            values = (dialog.name.text(), dialog.note.toPlainText())
        try:
            self.service.save_version(run_id, *values, actor_name=self.session.user_name)
        except ApiError as error:
            self.notify(error.message)
            return False
        self.session.refresh_runs()
        self._runs_changed()
        self.notify(f"Saved version: {values[0]}")
        return True

    def set_show_archived(self, on):
        self.session.show_archived = bool(on)
        self.session.refresh_runs()
        self._runs_changed()

    def _runs_changed(self):
        """The run list changed (the session is already up to date): redraw everything that shows runs."""
        if self.session.active_id is None:
            fallback = self.session.default_active()
            if fallback is not None:
                self.session.set_active(fallback)
        self.results.reload()
        self.events.reload_layer()
        self.trace.refresh_layers()
        self._after_selection()
        self.check.reload_runs()
        self.review.reload()

    # ------------------------------------------------------------ records: export, import (2E)
    def export_records(self, folder=None, path=None):
        """Write the corrections, reviews and run confirmations of the recordings in a folder to one file."""
        start = os.path.dirname(self.session.path) if self.session.path else ""
        if folder is None:
            folder = QFileDialog.getExistingDirectory(
                self, "Export records: choose the folder whose recordings to include", start)
            if not folder:
                return None
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Export records: save as",
                                                  os.path.join(folder, "npa-records.json"), RECORDS_FILTER)
            if not path:
                return None
        try:
            summary = self.service.export_records(folder, path, actor_kind="user", actor_name=self.session.user_name)
        except ApiError as error:
            QMessageBox.warning(self, "Export records", error.message)
            return None
        if not summary["datasets"]:
            self.notify("Nothing to export: no recording in that folder has corrections, reviews or confirmed runs. "
                        "An empty file was written.", 12000)
        else:
            self.notify(f"Exported {summary['corrections']:,} corrections, {summary['review_regions']:,} reviewed "
                        f"ranges and {summary['runs']:,} run states of {summary['datasets']:,} recording"
                        f"{'s' if summary['datasets'] != 1 else ''} → {path}", 15000)
        return summary

    def import_records(self, path=None):
        """Read an exported records file into the library; what is already there is skipped."""
        if path is None:
            start = os.path.dirname(self.session.path) if self.session.path else ""
            path, _ = QFileDialog.getOpenFileName(self, "Import records", start, RECORDS_FILTER)
            if not path:
                return None
        try:
            summary = self.service.import_records(path, actor_kind="user", actor_name=self.session.user_name)
        except ApiError as error:
            QMessageBox.warning(self, "Import records", error.message)
            return None
        if self.session.linked:
            self.session.refresh_runs()
            self.session._rebuild_kind(None)
            self._runs_changed()
        lines = [f"Corrections: {summary['corrections_added']:,} added, {summary['corrections_existing']:,} "
                 f"already here", f"Reviewed ranges: {summary['regions_added']:,} added, "
                 f"{summary['regions_existing']:,} already here", f"Run states updated: {summary['runs_updated']:,}"]
        if summary["corrections_conflicts"]:
            lines.append(f"{summary['corrections_conflicts']:,} corrections disagree with ones you already have here; "
                         "yours were kept, the imported ones are stored as superseded.")
        if summary["regions_skipped"] or summary["runs_missing"]:
            lines.append(f"{summary['regions_skipped']:,} reviewed ranges and {summary['runs_missing']:,} run states "
                         "refer to runs that are not in this library. Import those run packages, then import this "
                         "file again.")
        if summary["datasets_unknown"]:
            names = ", ".join(summary["datasets_unknown"][:5]) + (" …" if len(summary["datasets_unknown"]) > 5 else "")
            lines.append(f"{len(summary['datasets_unknown']):,} recordings are not known to this library yet "
                         f"({names}). Open them once in the Spikes Detector, then import this file again.")
        QMessageBox.information(self, "Import records", "\n".join(lines))
        return summary

    def set_view_mode(self, mode):
        """Show the corrected result or the algorithm's original result."""
        if mode == self.session.view_mode:
            return
        self.session.set_view_mode(mode)
        self.events.view_combo.blockSignals(True)
        self.events.view_combo.setCurrentIndex(self.events.view_combo.findData(mode))
        self.events.view_combo.blockSignals(False)
        self.results.sync()
        self.events.reload_layer()                                 # 也会让 Gallery 重新载入
        self.trace.refresh_layers()
        self._after_selection()

    # ------------------------------------------------------------ gallery
    def open_gallery(self):
        """Open (or bring forward) the Gallery window for the active layer."""
        if self.session.active is None:
            return None
        if self.gallery is None:
            from .gallery import GalleryWindow                   # 用到时才导入

            self.gallery = GalleryWindow(self)
        self.gallery.show()
        self.gallery.raise_()
        self.gallery.activateWindow()
        self.gallery.sync_selection()
        return self.gallery

    def _on_layer_reloaded(self):
        if self.gallery is not None:
            self.gallery.reload_layer()

    # ------------------------------------------------------------ guidance
    def _refresh_collaboration(self):
        dataset = self.session.dataset
        self._correction_count, self._ai_read = 0, False
        if dataset is None:
            self.results.correction_status.setText("")
            return
        rows = self.library.raw_corrections(dataset.id)
        revision = max((r["id"] for r in rows), default=0)
        fingerprint = dataset.fingerprint
        latest = max((datetime.fromisoformat(r["created_at"]).timestamp() for r in rows), default=0)
        if fingerprint in self._edit_revisions and self._edit_revisions[fingerprint] != revision:
            self._edit_times[fingerprint] = time.time()
        self._edit_revisions[fingerprint] = revision
        latest = max(latest, self._edit_times.get(fingerprint, 0))
        self._correction_count = sum(r["status"] == "active" for r in rows)
        read = self.service.activity(fingerprint)["corrections_read"]
        self._ai_read = bool(read and read >= latest)
        if not self._correction_count:
            text = "No corrections yet"
        elif self._ai_read:
            text = f"AI read your corrections at {datetime.fromtimestamp(read):%H:%M}"
        else:
            noun = "correction" if self._correction_count == 1 else "corrections"
            text = f"{self._correction_count} {noun} · AI has not read them yet"
        self.results.correction_status.setText(text)

    def _update_guide(self):
        self._refresh_collaboration()
        if self._notice:
            self.guide.setText(self._notice)
            return
        if self._status == "loading":
            key = "loading"
        elif self._status in ("none", "error"):
            key = "none"
        else:
            key = self.session.guide_state()
        text = GUIDE[key]
        if self._status == "linked":
            latest = self.session.latest_run
            if latest is None and self.session.archived_count:
                text = "All runs are archived. Retrieve them in More → Show archived runs."
            elif not self.session.runs:
                text = ("Discuss with your AI how to detect the signals; its results will appear on the left."
                        if self.bridge.running else "Connect your AI (AI link) and ask it to look at this recording.")
            elif latest is not None and latest.confirmed_by:
                text = f"Saved “{latest.saved_name or latest.title}”. Keep refining with your AI, or open another recording."
            elif self._correction_count:
                counts = latest.check or {}
                if counts.get("agree") and counts["agree"] == sum(counts.values()):
                    text = f"All your corrections agree with v{self.session.runs.index(latest) + 1}. Save it as a version when you're happy."
                elif not self._ai_read:
                    text = "When you're done, tell your AI you've finished checking — it can read your corrections."
                else:
                    text = "Discuss the corrections with your AI; compare its next version in Check."
            else:
                text = "Check the events. Fix mistakes: 1–9 relabel · Del not an event · Add event for a miss."
        self.guide.setText(text)

    def notify(self, text, milliseconds=8000):
        """Show a temporary message in the guide line."""
        self._notice = text
        self.guide.setText(text)
        self._notice_timer.start(milliseconds)

    def _clear_notice(self):
        self._notice = None
        self._update_guide()

    # ------------------------------------------------------------ import and AI link
    def _choose_package(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a run package folder")
        if folder:
            self.import_package(folder)

    def import_package(self, folder, quiet=False):
        """Import a run package chosen by the user. Returns the import result, or None on failure."""
        try:
            result = self.service.import_package_from_ui(folder)
        except ApiError as error:
            if not quiet:
                lines = [f"{e['file']} · {e['where']}: {e['message']}" for e in error.details.get("errors", [])[:10]]
                QMessageBox.warning(self, "Import run", "This folder could not be imported.\n\n"
                                    + ("\n".join(lines) if lines else error.message))
            self.notify("Import failed: " + error.message, 12000)
            return None
        if self.session.linked and result["dataset"] != self.session.dataset.fingerprint:
            self.notify("Imported, but the run belongs to another recording. Open that file to see it.", 12000)
        elif result["already_existed"]:
            self.refresh_runs()
            self.notify("This run was already in the library.")
        return result

    def _on_run_added(self, result):
        if self.session.linked and result.get("dataset") == self.session.dataset.fingerprint:
            previous = self.session.active
            new = self.refresh_runs()
            added = [run for run in self.session.runs if run.id in new]
            if added:
                run = added[-1]
                intervals = [l for l in run.layers if l.storage == "interval"]
                preferred = previous.kind if previous is not None and previous.visible else "event"
                candidates = [l for l in intervals if l.kind == preferred] or [l for l in intervals if l.kind == "event"] or intervals
                if candidates:
                    chosen = candidates[0]
                    old = previous if previous and previous.visible and previous.kind == chosen.kind else next(
                        (l for l in reversed(self.session.all_layers()) if l.visible and l.kind == chosen.kind and l.run_id != run.id), None)
                    for layer in self.session.all_layers():
                        if layer.storage == "interval" and layer.kind == chosen.kind:
                            self.session.set_visible(layer.id, layer.id == chosen.id or (old is not None and layer.id == old.id))
                    self.set_active_layer(chosen.id)
                    self.trace.refresh_layers()
                    self.results.sync()
                counts = run.check or {}
                text = (f"New version v{len(self.session.runs)}: {counts.get('agree', 0)} agree · "
                        f"{counts.get('disagree', 0) + counts.get('label_differs', 0)} differ · "
                        f"{counts.get('needs_ruling', 0)} to rule — see Check." if counts else
                        f"New version v{len(self.session.runs)}: check the events and fix any mistakes.")
                self.notify(text, 15000)
            self.check.reload_runs(prefer=added[-1].id if added else None)
            self.review.reload()

    def open_ai_setup(self):
        if self.connect_dialog is not None and self.connect_dialog.isVisible():
            self.connect_dialog.raise_()
            return self.connect_dialog
        self.connect_dialog = ConnectAIDialog(self)
        self.connect_dialog.show()
        return self.connect_dialog

    def _on_activity(self, activity):
        if self.bridge.running and activity["time"] >= self._link_started:
            self.top.ai_btn.setText(f"AI: {activity['actor_name']} · {datetime.fromtimestamp(activity['time']):%H:%M}")
        if self.connect_dialog is not None:
            self.connect_dialog.refresh()
        self._update_guide()

    def set_ai_link(self, on):
        try:
            if on:
                if not self.bridge.running:
                    self._link_started = time.time()
                info = self.bridge.start()
                self.top.set_ai_link(True, info["port"])
            else:
                self.bridge.stop()
                self.top.set_ai_link(False)
        except OSError as error:
            self.top.set_ai_link(False)
            self.notify(f"AI link could not start: {error}", 12000)
            return
        if self.config is not None:
            self.config.update_config(CONFIG_AI_LINK, bool(on))
        self._publish_focus()
        self._clear_notice()

    def _publish_focus(self):
        if not self.isVisible() or self._status != "linked":
            self.service.focus.set(None)
            return
        self.service.focus.set(self.session.focus(self.trace.view_samples()))

    def _on_navigate(self, target):
        session = self.session
        if not session.linked or target.get("dataset") != session.dataset.fingerprint:
            return
        for layer_id in target.get("show_layers") or []:
            if session.layer(layer_id) is not None:
                session.set_visible(layer_id, True)
        start, end = target["start_sample"], target["end_sample"]
        if not (session.range.start <= start and end <= session.range.end):
            session.set_range(session.range_containing(start, end))
            self.top.set_range_index(session.range_index)
            self.trace.rebuild()
        self.results.sync()
        self.trace.refresh_layers()
        if target.get("event_id") is not None:
            self.goto_event_id(target["event_id"])
        self.trace.set_view_samples(start, end)
        self._after_selection()

    # ------------------------------------------------------------ window events
    def showEvent(self, event):
        super().showEvent(event)
        if self.config is not None and self.config.config.get(CONFIG_AI_LINK) and not self.bridge.running:
            self.set_ai_link(True)
        self._publish_focus()

    def closeEvent(self, event):
        if self.gallery is not None:
            self.gallery.close()
        if self._loader is not None and self._loader.isRunning():
            self._loader.wait(10000)
        was_on = self.bridge.running
        self.bridge.stop()                  # 窗口关着时不留端口
        self.top.set_ai_link(False)
        self.service.focus.set(None)
        if self.config is not None and was_on:
            self.config.update_config(CONFIG_AI_LINK, True)      # 下次打开窗口时恢复
        super().closeEvent(event)
