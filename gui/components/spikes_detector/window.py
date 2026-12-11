"""The NPA4 Spikes Detector window: one trace, every result a layer (phase-1 design, section 4).

Step 1C: results from the analysis library (imported or pushed by an AI) are shown, browsed and
compared here. Detect, Levels and Manual still live in the classic window until steps 1E / 1F.
"""
import os

import numpy as np
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (QDialog, QFileDialog, QFrame, QInputDialog, QLabel, QMessageBox, QPushButton,
                             QSplitter, QVBoxLayout, QWidget)

from api.http_bridge import Bridge
from api.service import ApiError, Service
from core.analysis import lda_file, settle
from core.analysis.store import Library
from gui import APP_VERSION
from gui.styles import UI, button_css, dialog_style

from .events_table import EventsPanel
from .inspect_panel import InspectPanel
from .modules.help_dialog import help_button
from .results_panel import ResultsPanel
from .session import EditFailed, Session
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
    if not current:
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

    def __init__(self, parent=None, library=None, config=None, bridge_config_dir=None, bridge_port=None):
        super().__init__(parent)
        self.setWindowTitle("Spikes Detector")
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
        right.setMinimumWidth(270)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 8, 10, 8)
        right_layout.setSpacing(8)
        title = QLabel("Inspect")
        title.setStyleSheet(f"font-weight: 600; font-size: 12px; color: {UI['text']};")
        right_layout.addWidget(title)
        self.inspect = InspectPanel()
        right_layout.addWidget(self.inspect, 1)
        # 内置检测、台阶识别、手动标记留在旧窗口里（第 1 期设计文档 7.9）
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
        self.splitter.setSizes([230, 760, 290])
        root.addWidget(self.splitter, 1)

        self.guide = QLabel("")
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
        self.results.visibility_changed.connect(self._on_visibility)
        self.results.active_requested.connect(self.set_active_layer)
        self.results.show_only_requested.connect(self._show_only)
        self.results.import_requested.connect(self._choose_package)
        self.trace.event_clicked.connect(self._on_trace_click)
        self.trace.view_changed.connect(self._view_timer.start)
        self._view_timer.timeout.connect(self._publish_focus)
        self.events.selection_requested.connect(self.select_event)
        self.events.step_requested.connect(self.step)
        self.events.order_changed.connect(self._after_selection)
        self.events.layer_reloaded.connect(self._on_layer_reloaded)
        self.events.gallery_requested.connect(self.open_gallery)
        self.inspect.zoom_requested.connect(self.trace.zoom_to_selected)
        self.inspect.goto_event.connect(self.goto_event_id)
        self._navigate.connect(self._on_navigate)
        self._run_added.connect(self._on_run_added)
        self._notice_timer.timeout.connect(self._clear_notice)
        for key, slot in ((Qt.Key.Key_Left, lambda: self.step(-1)), (Qt.Key.Key_Right, lambda: self.step(+1)),
                          (Qt.Key.Key_F, self.trace.zoom_to_selected), (Qt.Key.Key_Escape, lambda: self.select_event(None)),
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
        self.events.view_mode_requested.connect(self.set_view_mode)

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
            edit = {"can_edit": session.can_edit, "labels": list(layer.labels), "current": row["label"],
                    "status": session.row_status(session.selected), "info": session.edit_info(session.selected),
                    "hint": "" if session.can_edit else "Switch Show to Corrected to edit."}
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
            self.notify(f"{text} · Undo with ⌘Z / Ctrl+Z")
        return result

    def after_edit(self):
        """Corrections changed: redraw lanes, table, Inspect and the Gallery without resetting filters."""
        self.results.sync()
        self.events.refresh_after_edit()
        self.trace.refresh_layers()
        self.trace.ensure_selected_visible()
        self._after_selection()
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
    def _update_guide(self):
        if self._notice:
            self.guide.setText(self._notice)
            return
        if self._status == "loading":
            key = "loading"
        elif self._status in ("none", "error"):
            key = "none"
        else:
            key = self.session.guide_state()
        self.guide.setText(GUIDE[key])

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
            new = self.refresh_runs()
            titles = [run.title for run in self.session.runs if run.id in new]
            if titles:
                self.notify(f"New run: {titles[-1]} — tick its layers on the left to show them.", 12000)

    def set_ai_link(self, on):
        try:
            if on:
                info = self.bridge.start()
                self.top.set_ai_link(True, info["port"])
                self.notify(f"AI link is on (local port {info['port']}). Your AI assistant can now read this file and push results.")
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
