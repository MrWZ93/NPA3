"""Check tool: how one run's own events agree with the user's corrections (phase-2 design doc 3.5, 4.3)."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel,
                             QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core.analysis import corrections, matching
from gui.styles import UI, button_css

VERDICT_TEXT = {corrections.AGREE: "agrees", corrections.LABEL_DIFFERS: "label differs",
                corrections.DISAGREE: "differs", corrections.NEEDS_RULING: "needs ruling",
                corrections.NOT_COVERED: "not covered", corrections.SKIPPED: "skipped"}
VERDICT_COLOR = {corrections.AGREE: "#1c7d57", corrections.LABEL_DIFFERS: "#a8861c", corrections.DISAGREE: "#c0392b",
                 corrections.NEEDS_RULING: "#c0392b"}
ATTENTION = (corrections.DISAGREE, corrections.LABEL_DIFFERS, corrections.NEEDS_RULING)
EMPTY = ("No corrections yet.\n\nChange an event (Inspect → Edit) and this page shows how every run\n"
         "agrees with what you stated.")


def events_text(events):
    if events is None:
        return ""
    if not events:
        return "no event"
    return ", ".join((item[2] or "(no label)") for item in events) if len(events) <= 3 else f"{len(events)} events"


class CheckPanel(QWidget):
    goto_requested = pyqtSignal(object)           # one item of Session.check_run()["items"]
    rule_requested = pyqtSignal(object, bool)     # item, accept this run's result?

    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self.items = []
        self._filling = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 4, 2, 2)
        layout.setSpacing(6)

        self.run_combo = QComboBox()
        self.run_combo.setToolTip("The run whose own result is compared with your corrections")
        layout.addWidget(self.run_combo)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet(f"font-size: 12px; color: {UI['text']};")
        layout.addWidget(self.summary)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("Needs attention", "attention")
        self.filter_combo.addItem("All", "all")
        for verdict in corrections.VERDICTS:
            self.filter_combo.addItem(VERDICT_TEXT[verdict].capitalize(), verdict)
        layout.addWidget(self.filter_combo)
        row.addWidget(QLabel("Tolerance"))
        self.tolerance_ms = QDoubleSpinBox()
        self.tolerance_ms.setRange(0.0, 50.0)
        self.tolerance_ms.setDecimals(2)
        self.tolerance_ms.setSingleStep(0.1)
        self.tolerance_ms.setSuffix(" ms")
        self.tolerance_ms.setValue(matching.TOLERANCE_MS)
        self.tolerance_percent = QSpinBox()
        self.tolerance_percent.setRange(0, 100)
        self.tolerance_percent.setSuffix(" %")
        self.tolerance_percent.setValue(int(round(matching.TOLERANCE_FRACTION * 100)))
        tip = ("Boundary tolerance: the larger of the two (time, share of the event's duration).\n"
               "Only used where you stated the boundaries yourself.")
        for box in (self.tolerance_ms, self.tolerance_percent):
            box.setToolTip(tip)
            row.addWidget(box)
            if box is self.tolerance_ms:
                row.addWidget(QLabel("or"))
        layout.addLayout(row)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Time (s)", "You said", "This run", "Result"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet(f"font-size: 11px; color: {UI['muted']};")
        layout.addWidget(self.detail)
        buttons = QHBoxLayout()
        self.keep_btn = QPushButton("Keep my correction")
        self.accept_btn = QPushButton("Accept this result")
        self.keep_btn.setToolTip("Your correction stands; it is widened to cover the longer event of this run")
        self.accept_btn.setToolTip("This run is right here: its events replace your earlier correction")
        for button in (self.keep_btn, self.accept_btn):
            button.setStyleSheet(button_css("normal"))
            buttons.addWidget(button)
        layout.addLayout(buttons)

        self.run_combo.currentIndexChanged.connect(lambda *_: self.refresh())
        self.filter_combo.currentIndexChanged.connect(lambda *_: self._fill())
        self.tolerance_ms.valueChanged.connect(lambda *_: self.refresh())
        self.tolerance_percent.valueChanged.connect(lambda *_: self.refresh())
        self.table.itemSelectionChanged.connect(self._on_row)
        self.keep_btn.clicked.connect(lambda: self._rule(False))
        self.accept_btn.clicked.connect(lambda: self._rule(True))
        self.reload_runs()

    # ------------------------------------------------------------ content
    def reload_runs(self, prefer=None):
        """The run list changed: refill the run box (newest first), keeping the chosen run when it still exists."""
        current = prefer or self.run_combo.currentData()
        self._filling = True
        self.run_combo.clear()
        for run in reversed(self.session.runs):
            self.run_combo.addItem(run.saved_name or run.title, run.id)
        index = self.run_combo.findData(current)
        if index < 0 and self.session.active is not None:
            index = self.run_combo.findData(self.session.active.run_id)
        self.run_combo.setCurrentIndex(max(index, 0) if self.run_combo.count() else -1)
        self._filling = False
        self.refresh()

    def show_run(self, run_id):
        index = self.run_combo.findData(run_id)
        if index >= 0:
            self.run_combo.setCurrentIndex(index)

    def tolerance(self):
        return self.tolerance_ms.value(), self.tolerance_percent.value() / 100.0

    def refresh(self):
        """Recompute for the chosen run and tolerance."""
        if self._filling:
            return
        run_id = self.run_combo.currentData()
        self.result = self.session.check_run(run_id, self.tolerance()) if run_id and self.session.linked else None
        counts = self.result["counts"] if self.result else {}
        total = sum(counts.values())
        if not total:
            self.summary.setText(EMPTY)
        else:
            parts = [f"{counts[v]} {VERDICT_TEXT[v]}" for v in corrections.VERDICTS if counts.get(v)]
            self.summary.setText(f"{total} correction{'s' if total != 1 else ''}: " + " · ".join(parts))
        for widget in (self.filter_combo, self.tolerance_ms, self.tolerance_percent, self.table):
            widget.setEnabled(bool(total))
        self._fill()

    def _fill(self):
        wanted = self.filter_combo.currentData()
        items = self.result["items"] if getattr(self, "result", None) else []
        if wanted == "attention":
            items = [item for item in items if item["verdict"] in ATTENTION]
        elif wanted != "all":
            items = [item for item in items if item["verdict"] == wanted]
        self.items = items
        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            correction = item["correction"] or {}
            time_s = float(self.session.time_of(correction.get("start_sample", 0)))
            cells = [f"{time_s:.4f}", events_text(correction.get("events")), events_text(item["found"]),
                     VERDICT_TEXT[item["verdict"]]]
            for column, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                if column == 3 and item["verdict"] in VERDICT_COLOR:
                    cell.setForeground(QBrush(QColor(VERDICT_COLOR[item["verdict"]])))
                if column == 3:
                    cell.setToolTip(item["detail"])
                self.table.setItem(row, column, cell)
        self._on_row()

    def current_item(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return self.items[rows[0].row()] if rows and rows[0].row() < len(self.items) else None

    def _on_row(self):
        item = self.current_item()
        ruling = item is not None and item["verdict"] == corrections.NEEDS_RULING and item["layer_id"] is not None
        self.keep_btn.setVisible(ruling)
        self.accept_btn.setVisible(ruling)
        if item is None:
            self.detail.setText("")
            return
        correction = item["correction"] or {}
        text = f"{correction.get('action', '').replace('_', ' ')} · {item['detail'] or VERDICT_TEXT[item['verdict']]}"
        if correction.get("reason"):
            text += f"\nreason: {correction['reason']}"
        self.detail.setText(text)
        self.goto_requested.emit(item)

    def _rule(self, accept):
        item = self.current_item()
        if item is not None:
            self.rule_requested.emit(item, accept)
