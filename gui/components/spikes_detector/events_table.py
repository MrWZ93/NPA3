"""Event table of the active layer: a virtual model, so tens of thousands of rows stay fast."""
import numpy as np
from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMenu,
                             QMessageBox, QPushButton, QStackedWidget, QTableView, QVBoxLayout, QWidget)

from gui.styles import UI, button_css

from .top_bar import ElidedLabel

BASE_COLUMNS = ("#", "Start (s)", "Dur (ms)", "Label", "Status")
SORT_KEYS = (None, "start", "dur", "label", "status")
STATUS_TEXT = {"edited": "Edited", "uncertain": "Uncertain", "removed": "Removed", "needs ruling": "Needs ruling",
               "confirmed": "Confirmed"}
ALL_LABELS = "All labels"


def format_value(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


class EventsModel(QAbstractTableModel):
    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self.columns = []                 # feature names shown after the base columns
        self._order = []
        self._cache = {}

    def reload(self, columns=None):
        """Re-read rows from the session; `columns` replaces the feature columns in the same reset.

        Columns only ever change between beginResetModel and endResetModel, so the view never asks
        for a section that the model no longer has.
        """
        self.beginResetModel()
        if columns is not None:
            self.columns = list(columns)
        self._order = self.session.order()
        self._cache = {name: self.session.feature_column(name) for name in self.columns}
        self.endResetModel()

    def set_columns(self, columns):
        self.reload(columns)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._order)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(BASE_COLUMNS) + len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.TextAlignmentRole:
            left = section in (3, 4)
            return int((Qt.AlignmentFlag.AlignLeft if left else Qt.AlignmentFlag.AlignRight) | Qt.AlignmentFlag.AlignVCenter)
        if role != Qt.ItemDataRole.DisplayRole or not 0 <= section < len(BASE_COLUMNS) + len(self.columns):
            return None                   # 越界时答 None：在 PyQt 里从这里抛异常会让整个程序退出
        return BASE_COLUMNS[section] if section < len(BASE_COLUMNS) else self.columns[section - len(BASE_COLUMNS)]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        column = index.column()
        if role == Qt.ItemDataRole.TextAlignmentRole:
            left = column in (3, 4)
            return int((Qt.AlignmentFlag.AlignLeft if left else Qt.AlignmentFlag.AlignRight) | Qt.AlignmentFlag.AlignVCenter)
        if (role != Qt.ItemDataRole.DisplayRole or not 0 <= index.row() < len(self._order)
                or not 0 <= column < len(BASE_COLUMNS) + len(self.columns)):
            return None
        event = int(self._order[index.row()])
        if column >= len(BASE_COLUMNS):
            values = self._cache.get(self.columns[column - len(BASE_COLUMNS)])
            return format_value(values[event]) if values is not None and event < len(values) else None
        row = self.session.event_row(event)
        if column == 0:
            return str(event + 1)
        if column == 1:
            return f"{row['start_s']:.4f}"
        if column == 2:
            return f"{row['dur_ms']:.3f}"
        if column == 4:
            return self.session.row_status(event)
        return row["label"] or ""

    def sort_key(self, column):
        if not 0 <= column < len(BASE_COLUMNS) + len(self.columns):
            return None
        return SORT_KEYS[column] if column < len(BASE_COLUMNS) else self.columns[column - len(BASE_COLUMNS)]

    def row_of(self, event_index):
        """Table row showing event `event_index`, or -1 when it is filtered out."""
        if event_index is None:
            return -1
        for row, value in enumerate(self._order):
            if int(value) == event_index:
                return row
        return -1

    def event_of(self, row):
        return int(self._order[row]) if 0 <= row < len(self._order) else None


class EventsPanel(QWidget):
    selection_requested = pyqtSignal(object)      # event index or None
    step_requested = pyqtSignal(int)
    order_changed = pyqtSignal()
    layer_reloaded = pyqtSignal()                 # the listed layer or its data changed
    gallery_requested = pyqtSignal()
    view_mode_requested = pyqtSignal(str)         # "corrected" | "original"

    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self._syncing = False
        self._column_choice = {}                  # layer kind -> chosen feature columns

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 8)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.setSpacing(6)
        self.title = QLabel("Events")
        self.title.setStyleSheet(f"font-weight: 600; font-size: 12px; color: {UI['text']};")
        self.swatch = QLabel("")                     # 列出的是哪个图层：和它的横带同色
        self.swatch.setFixedSize(10, 10)
        self.subtitle = ElidedLabel("")              # 放不下时中间省略，不会被右边的按钮截断
        self.subtitle.setStyleSheet(f"color: {UI['muted']}; font-size: 11px;")
        self.subtitle.setMinimumWidth(60)
        self.label_combo = QComboBox()
        self.label_combo.setMinimumWidth(130)
        self.label_combo.setToolTip("Show only events with this label")
        self.prev_btn = QPushButton("◀")
        self.next_btn = QPushButton("▶")
        self.columns_btn = QPushButton("Columns…")
        self.export_btn = QPushButton("Export CSV…")
        self.gallery_btn = QPushButton("Gallery")
        self.view_combo = QComboBox()
        self.view_combo.addItem("Corrected", "corrected")
        self.view_combo.addItem("Original", "original")
        self.view_combo.setToolTip("Corrected: the algorithm's result with your corrections.\n"
                                   "Original: the algorithm's result as it was pushed; nothing can be edited.")
        for button, tip in ((self.prev_btn, "Previous event (←)"), (self.next_btn, "Next event (→)"),
                            (self.gallery_btn, "Open a second window showing many events of this layer at once"),
                            (self.columns_btn, "Choose which features are shown as columns"),
                            (self.export_btn, "Save every event of this layer with all its features")):
            button.setStyleSheet(button_css("normal"))
            button.setToolTip(tip)
        self.prev_btn.setFixedWidth(34)
        self.next_btn.setFixedWidth(34)
        header.addWidget(self.title)
        header.addWidget(self.swatch)
        header.addWidget(self.subtitle, 1)
        header.addWidget(self.view_combo)
        header.addWidget(self.label_combo)
        header.addWidget(self.prev_btn)
        header.addWidget(self.next_btn)
        header.addSpacing(8)
        header.addWidget(self.gallery_btn)
        header.addWidget(self.columns_btn)
        header.addWidget(self.export_btn)
        layout.addLayout(header)

        self.model = EventsModel(session, self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setWordWrap(False)
        horizontal = self.table.horizontalHeader()
        horizontal.setSectionsClickable(True)
        horizontal.setSortIndicatorShown(True)
        horizontal.setHighlightSections(False)
        horizontal.setStretchLastSection(False)
        self.empty = QLabel("Tick an event layer on the left to list its events here.\n"
                            "With several layers shown, click a layer's name to switch.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet(f"color: {UI['muted']}; font-size: 12px;")
        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.table)
        layout.addWidget(self.stack, 1)

        self.label_combo.currentIndexChanged.connect(self._on_label_changed)
        self.prev_btn.clicked.connect(lambda: self.step_requested.emit(-1))
        self.next_btn.clicked.connect(lambda: self.step_requested.emit(+1))
        self.columns_btn.clicked.connect(self._choose_columns)
        self.export_btn.clicked.connect(self._export)
        self.gallery_btn.clicked.connect(self.gallery_requested)
        self.view_combo.currentIndexChanged.connect(
            lambda index: self.view_mode_requested.emit(self.view_combo.itemData(index)))
        horizontal.sectionClicked.connect(self._on_header_clicked)
        self.table.selectionModel().selectionChanged.connect(self._on_table_selection)
        self.reload_layer()

    # ------------------------------------------------------------ content
    def reload_layer(self):
        """The active layer changed (or was cleared): rebuild the label filter, the columns and the rows."""
        layer = self.session.active
        has = layer is not None
        for widget in (self.label_combo, self.prev_btn, self.next_btn, self.columns_btn, self.export_btn,
                       self.gallery_btn, self.view_combo):
            widget.setEnabled(has)
        self._fill_filter()
        self.swatch.setStyleSheet(f"background: {layer.color}; border-radius: 2px;" if has else "")
        self._syncing = True
        if has:
            self.subtitle.set_full_text(f"{layer.title} · {len(layer.starts):,} events")
            self.subtitle.setToolTip(self.subtitle.full_text())
            columns = self._column_choice.get(layer.kind) or self.session.default_columns()
        else:
            self.subtitle.set_full_text("")
            self.subtitle.setToolTip("")
            columns = []
        self._syncing = False
        self.reload_rows(columns)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.stack.setCurrentIndex(1 if has else 0)
        if has:
            self.table.resizeColumnsToContents()
            for column in range(self.model.columnCount()):
                self.table.setColumnWidth(column, min(max(self.table.columnWidth(column) + 14, 64), 220))
        self.layer_reloaded.emit()

    def _fill_filter(self):
        """Rebuild the filter list: every label with its count, then the statuses that occur."""
        layer = self.session.active
        self._syncing = True
        self.label_combo.clear()
        self.label_combo.addItem(ALL_LABELS)
        if layer is not None:
            counts = np.bincount(layer.codes[layer.codes >= 0], minlength=len(layer.labels))
            for code, label in enumerate(layer.labels):
                if counts[code]:
                    self.label_combo.addItem(f"{label}  ({counts[code]})", label)
            statuses = self.session.status_counts()
            if statuses:
                self.label_combo.insertSeparator(self.label_combo.count())
                for name, count in statuses.items():
                    self.label_combo.addItem(f"{STATUS_TEXT[name]}  ({count})", ("status", name))
            for other in self.session.comparable_layers():       # 与另一套同类结果对比（设计文档 4.4）
                self.label_combo.insertSeparator(self.label_combo.count())
                for relation, flags in self.session.compare_flags(other.id).items():
                    self.label_combo.addItem(f"{relation.capitalize()} vs {other.run_title}  ({int(flags.sum())})",
                                             ("compare", other.id, relation))
            if self.session.compare_filter:
                wanted = ("compare",) + tuple(self.session.compare_filter)
            elif self.session.status_filter:
                wanted = ("status", self.session.status_filter)
            else:
                wanted = self.session.label_filter
            found = next((i for i in range(self.label_combo.count()) if self.label_combo.itemData(i) == wanted), 0)
            if wanted is not None and found == 0:                   # 筛选的那一类已经没有了
                self.session.set_label_filter(None)
                self.session.set_status_filter(None)
                self.session.set_compare_filter(None)
            self.label_combo.setCurrentIndex(found)
        self._syncing = False

    def refresh_after_edit(self):
        """Corrections changed: same layer, same columns, new rows and counts."""
        self._fill_filter()
        self.reload_rows()

    def reload_rows(self, columns=None):
        self._syncing = True
        self.model.reload(columns)
        self._syncing = False
        self.sync_selection()

    def sync_selection(self):
        """Select and scroll to the row of the session's selected event."""
        self._syncing = True
        row = self.model.row_of(self.session.selected)
        if row < 0:
            self.table.clearSelection()
        else:
            self.table.selectRow(row)
            self.table.scrollTo(self.model.index(row, 0), QAbstractItemView.ScrollHint.EnsureVisible)
        self._syncing = False

    # ------------------------------------------------------------ user actions
    def _on_table_selection(self, *args):
        if self._syncing:
            return
        rows = self.table.selectionModel().selectedRows()
        self.selection_requested.emit(self.model.event_of(rows[0].row()) if rows else None)

    def _on_label_changed(self, index):
        if self._syncing or self.session.active is None:
            return
        chosen = self.label_combo.itemData(index) if index > 0 else None
        self.session.set_label_filter(None)
        self.session.set_status_filter(None)
        self.session.set_compare_filter(None)
        if isinstance(chosen, tuple) and chosen[0] == "compare":
            self.session.set_compare_filter(chosen[1], chosen[2])
        elif isinstance(chosen, tuple):
            self.session.set_status_filter(chosen[1])
        else:
            self.session.set_label_filter(chosen)
        self.reload_rows()
        self.order_changed.emit()

    def _on_header_clicked(self, column):
        if self.session.active is None:
            return
        key = self.model.sort_key(column)
        descending = self.session.sort_column == key and not self.session.sort_descending and key is not None
        if key is None:
            descending = not self.session.sort_descending if self.session.sort_column is None else False
        self.session.set_sort(key, descending)
        self.table.horizontalHeader().setSortIndicator(
            column, Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder)
        self.reload_rows()
        self.order_changed.emit()

    def _choose_columns(self):
        layer = self.session.active
        if layer is None:
            return
        menu = QMenu(self)
        for name in layer.feature_names:
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(name in self.model.columns)
        if not layer.feature_names:
            menu.addAction("This layer has no features").setEnabled(False)
        chosen = menu.exec(self.columns_btn.mapToGlobal(self.columns_btn.rect().bottomLeft()))
        if chosen is None or not chosen.isCheckable():
            return
        columns = [n for n in layer.feature_names
                   if (n in self.model.columns) != (n == chosen.text())]         # 切换被点的那一项
        self.set_columns(columns)

    def set_columns(self, columns):
        layer = self.session.active
        if layer is None:
            return
        self._column_choice[layer.kind] = list(columns)
        self.reload_rows(columns)

    def _export(self):
        layer = self.session.active
        if layer is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export events", f"{layer.run_title}_{layer.name}.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            count = self.session.export_csv(path)
        except OSError as error:
            QMessageBox.warning(self, "Export events", f"Could not write the file.\n{error}")
            return
        QMessageBox.information(self, "Export events", f"{count:,} events saved to\n{path}")
