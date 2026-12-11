"""Inspect tool: everything stored about the selected event."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QGridLayout, QHeaderView, QLabel, QMenu, QPushButton,
                             QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from gui.styles import UI, button_css

from .events_table import format_value

EMPTY_TEXT = "Select an event on the trace or in the table to see its details here."
NO_RATIONALE = "No rationale provided by this run."


def _section(text):
    label = QLabel(text)
    label.setStyleSheet(f"color: {UI['muted']}; font-size: 11px; font-weight: 600; margin-top: 6px;")
    return label


def rationale_text(rationale):
    if not rationale:
        return NO_RATIONALE
    lines = []
    for key, value in rationale.items():
        if isinstance(value, dict):
            inner = ", ".join(f"{k} = {format_value(v)}" for k, v in value.items() if v not in (None, ""))
            lines.append(f"{key}: {inner}" if inner else f"{key}: —")
        else:
            lines.append(f"{key}: {format_value(value)}")
    return "\n".join(lines)


class InspectPanel(QWidget):
    zoom_requested = pyqtSignal()
    goto_event = pyqtSignal(int)             # event id (parent or child)
    relabel_requested = pyqtSignal(str)      # an existing label
    new_label_requested = pyqtSignal()
    not_event_requested = pyqtSignal()
    uncertain_requested = pyqtSignal()
    note_requested = pyqtSignal()
    restore_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.detail = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)

        self.empty = QLabel(EMPTY_TEXT)
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet(f"color: {UI['muted']}; font-size: 12px; padding: 16px;")
        self.stack.addWidget(self.empty)

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 4, 2, 2)
        layout.setSpacing(3)
        self.position = QLabel("")
        self.position.setStyleSheet(f"color: {UI['muted']}; font-size: 11px;")
        self.label = QLabel("")
        self.label.setWordWrap(True)
        self.label.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {UI['text']};")
        self.timing = QLabel("")
        self.timing.setStyleSheet(f"font-size: 12px; color: {UI['text']};")
        self.timing.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.samples = QLabel("")
        self.samples.setStyleSheet(f"color: {UI['muted']}; font-size: 11px;")
        self.samples.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.source = QLabel("")
        self.source.setWordWrap(True)
        self.source.setStyleSheet(f"color: {UI['muted']}; font-size: 11px;")
        for widget in (self.position, self.label, self.timing, self.samples, self.source):
            layout.addWidget(widget)

        layout.addWidget(_section("Features"))
        self.features = QTableWidget(0, 2)
        self.features.horizontalHeader().setVisible(False)
        self.features.verticalHeader().setVisible(False)
        self.features.verticalHeader().setDefaultSectionSize(22)
        self.features.setShowGrid(False)
        self.features.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.features.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.features.setAlternatingRowColors(True)
        self.features.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.features.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.features, 1)

        layout.addWidget(_section("Why this label"))
        self.rationale = QLabel("")
        self.rationale.setWordWrap(True)
        self.rationale.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.rationale.setStyleSheet(f"font-size: 12px; color: {UI['text']};")
        layout.addWidget(self.rationale)

        layout.addWidget(_section("Related events"))
        self.related = QLabel("")
        self.related.setWordWrap(True)
        self.related.setTextFormat(Qt.TextFormat.RichText)
        self.related.setStyleSheet(f"font-size: 12px; color: {UI['text']};")
        self.related.linkActivated.connect(self._on_link)
        layout.addWidget(self.related)

        layout.addWidget(_section("Edit"))
        grid = QGridLayout()
        grid.setSpacing(4)
        self.relabel_btn = QPushButton("Relabel ▾")
        self.not_event_btn = QPushButton("Not an event")
        self.uncertain_btn = QPushButton("Uncertain")
        self.uncertain_btn.setCheckable(True)
        self.note_btn = QPushButton("Note…")
        self.restore_btn = QPushButton("Restore original")
        for button, tip in ((self.relabel_btn, "Give this event another label (keys 1–9 for the first nine)"),
                            (self.not_event_btn, "This is not an event: remove it (Delete)"),
                            (self.uncertain_btn, "Mark as uncertain: it is left out of comparisons (U)"),
                            (self.note_btn, "Attach a note to this event"),
                            (self.restore_btn, "Drop your corrections here and show the algorithm's result again")):
            button.setStyleSheet(button_css("normal"))
            button.setToolTip(tip)
        grid.addWidget(self.relabel_btn, 0, 0)
        grid.addWidget(self.not_event_btn, 0, 1)
        grid.addWidget(self.uncertain_btn, 1, 0)
        grid.addWidget(self.note_btn, 1, 1)
        layout.addLayout(grid)
        self.edit_info = QLabel("")
        self.edit_info.setWordWrap(True)
        self.edit_info.setStyleSheet(f"font-size: 11px; color: {UI['muted']};")
        layout.addWidget(self.edit_info)
        layout.addWidget(self.restore_btn)
        self.label_menu = QMenu(self)
        self.relabel_btn.clicked.connect(self._show_label_menu)
        self.not_event_btn.clicked.connect(self.not_event_requested)
        self.uncertain_btn.clicked.connect(self.uncertain_requested)
        self.note_btn.clicked.connect(self.note_requested)
        self.restore_btn.clicked.connect(self.restore_requested)
        self._labels, self._current = [], None
        self.set_edit(None)

        self.zoom_btn = QPushButton("Zoom to event")
        self.zoom_btn.setStyleSheet(button_css("normal"))
        self.zoom_btn.setToolTip("Fit the trace view to this event (F)")
        self.zoom_btn.clicked.connect(self.zoom_requested)
        layout.addSpacing(6)
        layout.addWidget(self.zoom_btn)
        self.stack.addWidget(page)

    def set_event(self, detail, position="", layer_names=None):
        """detail: the dict of Service.get_event (or None). layer_names: {layer id: display name}."""
        self.detail = detail
        if detail is None:
            self.stack.setCurrentIndex(0)
            return
        names = layer_names or {}
        self.position.setText(position)
        self.label.setText(detail["label"] or "(no label)")
        self.timing.setText(f"{detail['start_s']:.4f} s · {detail['duration_ms']:.3g} ms")
        self.samples.setText(f"samples {detail['start_sample']:,} – {detail['end_sample']:,}")
        self.source.setText(names.get(detail["layer_id"], detail["layer_id"])
                            + (f" · {detail['source_key']}" if detail.get("source_key") else ""))
        features = detail.get("features") or {}
        self.features.setRowCount(len(features))
        for row, (name, value) in enumerate(features.items()):
            self.features.setItem(row, 0, QTableWidgetItem(name))
            item = QTableWidgetItem(format_value(value))
            item.setTextAlignment(int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            self.features.setItem(row, 1, item)
        self.rationale.setText(rationale_text(detail.get("rationale")))
        self.rationale.setStyleSheet(f"font-size: 12px; color: {UI['text'] if detail.get('rationale') else UI['muted']};")
        self.related.setText(self._related_html(detail, names))
        self.stack.setCurrentIndex(1)

    def set_edit(self, state):
        """state: None, or {"can_edit", "labels", "current", "status", "info"} for the selected event."""
        state = state or {"can_edit": False, "labels": [], "current": None, "status": "", "info": None}
        can = bool(state["can_edit"])
        info = state.get("info") or {}
        self._labels, self._current = list(state["labels"]), state.get("current")
        for button in (self.relabel_btn, self.not_event_btn, self.uncertain_btn, self.note_btn):
            button.setEnabled(can)
        self.uncertain_btn.setChecked(bool(info.get("uncertain")))
        edited = info.get("action") is not None or state.get("status") == "removed"
        self.restore_btn.setVisible(edited)
        lines = []
        if state.get("status") == "removed":
            lines.append("Removed by you: not an event." if info.get("action") == "delete" else "Replaced by your correction.")
        elif info.get("action"):
            who = f"{info.get('actor') or 'you'} · {(info.get('when') or '')[:16].replace('T', ' ')}"
            lines.append(f"Edited ({info['action'].replace('_', ' ')}) · {who}")
            was = [label or "(no label)" for label in info.get("was") or []]
            if was:
                lines.append("was: " + ", ".join(was))
            if info.get("reason"):
                lines.append(f"reason: {info['reason']}")
        if info.get("uncertain"):
            lines.append("Marked uncertain.")
        lines.extend(f"note: {text}" for text in info.get("notes") or [])
        if not can and state.get("hint"):
            lines.append(state["hint"])
        self.edit_info.setText("\n".join(lines))
        self.edit_info.setVisible(bool(lines))

    def _show_label_menu(self):
        menu = self.label_menu
        menu.clear()
        for number, label in enumerate(self._labels, start=1):        # 编号固定，和 Gallery 的类别按钮一致
            action = menu.addAction(f"{number}  {label}" if number <= 9 else label)
            action.setEnabled(label != self._current)
            action.triggered.connect(lambda checked=False, text=label: self.relabel_requested.emit(text))
        if self._labels:
            menu.addSeparator()
        menu.addAction("New label…").triggered.connect(lambda checked=False: self.new_label_requested.emit())
        menu.exec(self.relabel_btn.mapToGlobal(self.relabel_btn.rect().bottomLeft()))

    def relabel_choices(self):
        """Labels in menu order; the number keys 1–9 pick the first nine (the same numbers as in the Gallery)."""
        return list(self._labels)

    @staticmethod
    def _related_html(detail, names):
        link = f"color: {UI['accent_text']}; text-decoration: none;"
        parts = []
        parent = detail.get("parent")
        if parent:
            text = parent["label"] or names.get(parent["layer_id"], "parent")
            parts.append(f"Inside: <a style='{link}' href='event:{parent['event_id']}'>{text}</a>")
        groups = {}
        for child in detail.get("children") or []:
            groups.setdefault(child["layer_id"], []).append(child)
        for layer_id, children in groups.items():
            name = names.get(layer_id, layer_id).split(" / ")[-1]
            first = children[0]
            more = " (first 200)" if detail.get("children_truncated") else ""
            parts.append(f"Contains {len(children)} in <a style='{link}' href='event:{first['event_id']}'>{name}</a>{more}")
        return "<br>".join(parts) if parts else f"<span style='color:{UI['muted']}'>None</span>"

    def _on_link(self, href):
        if href.startswith("event:"):
            self.goto_event.emit(int(href.split(":", 1)[1]))
