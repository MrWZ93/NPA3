"""Reviewed tool: the ranges the user has gone through, and the dialog that records one
(phase-2 design doc 3.7, 4.5; design rule 7)."""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QHeaderView, QLabel,
                             QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from gui.styles import UI, button_css

SELECTION_TEXT = {"complete": "everything", "systematic": "by a rule", "exploratory": "suspicious"}
SCOPE_TEXT = {"events_only": "the detected events", "including_gaps": "the events and the stretches between them"}
SELECTION_CHOICES = (
    ("complete", "Everything in the range"),
    ("systematic", "A sample chosen by a rule (every n-th, at random)"),
    ("exploratory", "Places that looked suspicious"))
SCOPE_CHOICES = (
    ("events_only", "The detected events"),
    ("including_gaps", "The detected events and the stretches between them"))
REVIEW_COLORS = {"complete": "#1c7d57", "systematic": "#a8861c", "exploratory": "#a8861c"}
EMPTY = ("Nothing marked as reviewed yet.\n\nWhen you have gone through a stretch, use “Mark reviewed…” in the top "
         "bar. Events in a completely reviewed range that you left as they are count as confirmed.")


class ReviewDialog(QDialog):
    """Asks which range was reviewed, how it was chosen and what was checked."""

    def __init__(self, target, ranges, parent=None):
        """target: text naming the run and layer; ranges: [(caption, start, end)], the first is the default."""
        super().__init__(parent)
        self.setWindowTitle("Mark reviewed")
        self.ranges = list(ranges)
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        about = QLabel(f"Result: {target}")
        about.setWordWrap(True)
        about.setStyleSheet(f"font-weight: 600; color: {UI['text']};")
        layout.addWidget(about)

        def box(caption, choices, tip):
            label = QLabel(caption)
            label.setStyleSheet(f"color: {UI['muted']}; font-size: 12px; margin-top: 6px;")
            layout.addWidget(label)
            combo = QComboBox()
            for value, text in choices:
                combo.addItem(text, value)
            combo.setToolTip(tip)
            layout.addWidget(combo)
            return combo

        self.range_combo = box("Range", [(n, caption) for n, (caption, _, _) in enumerate(self.ranges)],
                               "The stretch of the recording you went through")
        self.selection_combo = box(
            "What did you look at in it?", SELECTION_CHOICES,
            "Only “everything” makes the untouched events count as confirmed.\n"
            "Suspicious places are a biased sample: fine for finding mistakes, not for statistics.")
        self.scope_combo = box(
            "What did you check?", SCOPE_CHOICES,
            "If you also looked at the stretches between events, missed events would have been noticed there.")
        note = QLabel("The review is about this result only; it does not carry over to another run.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {UI['muted']}; font-size: 11px; margin-top: 6px;")
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Mark reviewed")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        """(start, end, selection, scope) as chosen."""
        _, start, end = self.ranges[self.range_combo.currentData()]
        return start, end, self.selection_combo.currentData(), self.scope_combo.currentData()


class ReviewPanel(QWidget):
    goto_requested = pyqtSignal(int, int)         # start and end sample of the chosen region
    retract_requested = pyqtSignal(int)           # region id

    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self.regions = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 4, 2, 2)
        layout.setSpacing(6)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet(f"font-size: 12px; color: {UI['text']};")
        layout.addWidget(self.summary)

        self.table = QTableWidget(0, 3)                # 右栏窄：针对哪次运行写在下面的说明里
        self.table.setHorizontalHeaderLabels(["Range (s)", "Looked at", "Gaps"])
        self.table.horizontalHeaderItem(2).setToolTip("Were the stretches between the events checked too?")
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
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet(f"font-size: 11px; color: {UI['muted']};")
        layout.addWidget(self.detail)
        self.retract_btn = QPushButton("Retract")
        self.retract_btn.setStyleSheet(button_css("normal"))
        self.retract_btn.setToolTip("Take this review back. It is kept in the library, marked as retracted.")
        layout.addWidget(self.retract_btn)

        self.table.itemSelectionChanged.connect(self._on_row)
        self.retract_btn.clicked.connect(self._retract)
        self.reload()

    def reload(self):
        """Refill from the library."""
        session = self.session
        self.regions = session.review_regions()
        if not self.regions:
            self.summary.setText(EMPTY)
        else:
            complete = sum(float(session.time_of(r["end_sample"]) - session.time_of(r["start_sample"]))
                           for r in self.regions if r["selection"] == "complete")
            count = len(self.regions)
            self.summary.setText(f"{count} reviewed range{'s' if count != 1 else ''} · "
                                 f"{complete:.3g} s reviewed completely")
        self.table.setRowCount(len(self.regions))
        for row, region in enumerate(self.regions):
            t0, t1 = (float(v) for v in session.time_of([region["start_sample"], region["end_sample"]]))
            cells = [f"{t0:.3f} – {t1:.3f}", SELECTION_TEXT[region["selection"]],
                     "yes" if region["scope"] == "including_gaps" else "no"]
            for column, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                cell.setToolTip(f"{region['run_title']} · {region['layer_kind']}\nchecked: {SCOPE_TEXT[region['scope']]}\n"
                                f"{region['actor_name']}, {region['created_at']}")
                self.table.setItem(row, column, cell)
        self.table.setEnabled(bool(self.regions))
        self._on_row(goto=False)

    def current_region(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return self.regions[rows[0].row()] if rows and rows[0].row() < len(self.regions) else None

    def _on_row(self, goto=True):
        region = self.current_region()
        self.retract_btn.setVisible(region is not None)
        if region is None:
            self.detail.setText("")
            return
        confirmed = "untouched events in it count as confirmed" if region["selection"] == "complete" else \
            "does not confirm events (only a part was looked at)"
        self.detail.setText(f"{region['run_title']} · {region['layer_kind']} · checked: {SCOPE_TEXT[region['scope']]}\n"
                            f"{region['actor_name']}, {region['created_at']} · {confirmed}")
        if goto:
            self.goto_requested.emit(region["start_sample"], region["end_sample"])

    def _retract(self):
        region = self.current_region()
        if region is not None:
            self.retract_requested.emit(region["id"])
