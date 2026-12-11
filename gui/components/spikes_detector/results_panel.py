"""Left panel: runs and their layers. Tick a layer to show it; click an event layer to make it active."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QIcon, QPixmap
from PyQt6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton, QStackedWidget, QStyle,
                             QStyleOptionViewItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from gui.styles import UI, button_css

LAYER_ROLE = Qt.ItemDataRole.UserRole
RUN_ROLE = Qt.ItemDataRole.UserRole + 1
ARCHIVED_TEXT = "Every run of this recording is archived.\n\nMore ▾ → Show archived runs brings them back into view."
RUN_ACTIONS = {"confirm": "Save version…", "unconfirm": "Remove confirmation", "archive": "Archive run",
               "unarchive": "Bring back from archive"}
EMPTY_TEXT = ("No results yet.\n\nImport a run package below, or turn on AI link "
              "and let your AI push one.")


def swatch(color, size=10):
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)


class LayerTree(QTreeWidget):
    """The tree of runs and layers. A click on a check box only ticks or unticks.

    Qt reports a click on the check box as a click on the row as well, and a quick second click as
    a double-click. Without this, unticking an event layer made it the active layer (which ticks it
    again), and two quick clicks on a box ran "show only this layer".
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.press_on_check_box = False

    def on_check_box(self, position):
        index = self.indexAt(position)
        if not index.isValid() or index.column() != 0 or not (index.flags() & Qt.ItemFlag.ItemIsUserCheckable):
            return False
        option = QStyleOptionViewItem()
        self.initViewItemOption(option)
        option.rect = self.visualRect(index)
        option.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        box = self.style().subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, self)
        return box.contains(position)

    def mousePressEvent(self, event):
        self.press_on_check_box = self.on_check_box(event.position().toPoint())
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.on_check_box(event.position().toPoint()):
            self.mousePressEvent(event)               # 连点勾选框：当作又点了一次
            return
        self.press_on_check_box = False
        super().mouseDoubleClickEvent(event)


class ResultsPanel(QWidget):
    visibility_changed = pyqtSignal(str, bool)
    active_requested = pyqtSignal(str)
    show_only_requested = pyqtSignal(str)
    import_requested = pyqtSignal()
    run_action_requested = pyqtSignal(str, str)      # run id, one of RUN_ACTIONS
    show_archived_toggled = pyqtSignal(bool)
    export_records_requested = pyqtSignal()
    import_records_requested = pyqtSignal()
    save_requested = pyqtSignal()

    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self._building = False
        self._items, self._subs = {}, {}
        self.setMinimumWidth(210)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 6, 8)
        layout.setSpacing(6)
        title = QLabel("Results")
        title.setStyleSheet(f"font-weight: 600; font-size: 12px; color: {UI['text']};")
        layout.addWidget(title)

        self.tree = LayerTree()
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(10)
        self.tree.setUniformRowHeights(False)
        self.tree.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setStyleSheet(
            f"QTreeWidget {{ border: 1px solid {UI['border']}; border-radius: 6px; background: {UI['surface']}; }}"
            f"QTreeWidget::item {{ padding: 3px 2px; }}")
        self.empty = QLabel(EMPTY_TEXT)
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet(f"color: {UI['muted']}; font-size: 12px; border: 1px dashed {UI['border_strong']};"
                                 f" border-radius: 6px; padding: 12px; background: {UI['surface']};")
        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.tree)
        layout.addWidget(self.stack, 1)

        self.correction_status = QLabel("")
        self.correction_status.setWordWrap(True)
        self.correction_status.setStyleSheet(f"color: {UI['muted']}; font-size: 11px;")
        layout.addWidget(self.correction_status)
        self.save_btn = QPushButton("Save version…")
        self.save_btn.setStyleSheet(button_css("primary"))
        self.save_btn.clicked.connect(self.save_requested)
        layout.addWidget(self.save_btn)

        bottom = QHBoxLayout()
        bottom.setSpacing(4)
        self.import_btn = QPushButton("Import run…")
        self.import_btn.setStyleSheet(button_css("normal"))
        self.import_btn.setToolTip("Choose a run package folder (manifest.json + layer files) to add to the library")
        bottom.addWidget(self.import_btn, 1)
        self.more_btn = QPushButton("More")
        self.more_btn.setStyleSheet(button_css("normal"))
        self.more_btn.setToolTip("Archived runs; export or import your corrections and reviews")
        self.more_menu = QMenu(self.more_btn)
        self.archived_action = self.more_menu.addAction("Show archived runs")
        self.archived_action.setCheckable(True)
        self.saved_action = self.more_menu.addAction("Saved versions only")
        self.saved_action.setCheckable(True)
        self.saved_action.toggled.connect(lambda *_: self.reload())
        self.more_menu.addSeparator()
        self.export_action = self.more_menu.addAction("Export records…")
        self.export_action.setToolTip("Corrections, reviews and run confirmations of the recordings in a folder → one file")
        self.import_action = self.more_menu.addAction("Import records…")
        self.more_menu.setToolTipsVisible(True)
        self.more_btn.setMenu(self.more_menu)
        bottom.addWidget(self.more_btn)
        layout.addLayout(bottom)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        self.archived_action.toggled.connect(self.show_archived_toggled)
        self.export_action.triggered.connect(lambda *_: self.export_records_requested.emit())
        self.import_action.triggered.connect(lambda *_: self.import_records_requested.emit())

        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.import_btn.clicked.connect(self.import_requested)
        self.reload()

    def reload(self):
        """Rebuild the tree from the session (newest run first)."""
        self._building = True
        self.tree.clear()
        self._items, self._subs = {}, {}
        for run in reversed(self.session.runs):
            if self.saved_action.isChecked() and not run.confirmed_by:
                continue
            head = QTreeWidgetItem(self.tree)
            head.setFirstColumnSpanned(True)
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            head.setText(0, run.display_title + (" · latest" if run is self.session.latest_run else ""))
            head.setData(0, RUN_ROLE, run.id)
            head.setToolTip(0, run.tooltip() + "\nRight-click: confirm or archive this run")
            font = QFont(self.tree.font())
            font.setBold(True)
            head.setFont(0, font)
            if run.archived:
                head.setForeground(0, QBrush(QColor(UI["muted"])))
            sub = QTreeWidgetItem(head)
            sub.setData(0, RUN_ROLE, run.id)
            sub.setFirstColumnSpanned(True)
            sub.setFlags(Qt.ItemFlag.ItemIsEnabled)
            sub.setText(0, run.subtitle)
            self._subs[run.id] = sub
            sub.setToolTip(0, run.tooltip())
            sub.setForeground(0, QBrush(QColor(UI["muted"])))
            small = QFont(self.tree.font())
            small.setPointSizeF(max(small.pointSizeF() - 1.0, 8.0))
            sub.setFont(0, small)
            if run.note and run.note.get("what"):
                note = QTreeWidgetItem(head)
                note.setFirstColumnSpanned(True)
                note.setText(0, str(run.note["what"]).replace("\n", " "))
                note.setToolTip(0, str(run.note["what"]))
                note.setForeground(0, QBrush(QColor(UI["muted"])))
            for layer in run.layers:
                item = QTreeWidgetItem(head)
                item.setData(0, LAYER_ROLE, layer.id)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(0, Qt.CheckState.Checked if layer.visible else Qt.CheckState.Unchecked)
                item.setIcon(0, swatch(layer.color))
                item.setText(0, layer.name)
                if layer.storage == "interval":
                    item.setText(1, f"{layer.n_events:,}" if layer.n_events is not None else "")
                    item.setToolTip(0, f"{layer.kind} · {layer.n_events:,} events\nTick to show it. "
                                       "Click the name to list its events; "
                                       "double-click to show only this layer.")
                else:
                    item.setText(1, layer.unit or "")
                    item.setToolTip(0, f"{layer.kind} (curve)" + ("" if layer.channel == self.session.channel_key
                                                                   else f"\nDrawn on channel {layer.channel}"))
                item.setTextAlignment(1, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
                item.setForeground(1, QBrush(QColor(UI["muted"])))
                self._items[layer.id] = item
            head.setExpanded(True)
        self.empty.setText(ARCHIVED_TEXT if self.session.archived_count and not self.session.runs else EMPTY_TEXT)
        if self.saved_action.isChecked() and not self.tree.topLevelItemCount():
            self.empty.setText("No saved versions yet.\n\nClear Saved versions only in More to see all runs.")
        self.stack.setCurrentIndex(1 if self.tree.topLevelItemCount() else 0)
        count = self.session.archived_count
        self.archived_action.blockSignals(True)
        self.archived_action.setChecked(self.session.show_archived)
        self.archived_action.setText(f"Show archived runs ({count})" if count else "Show archived runs")
        self.archived_action.setEnabled(bool(count) or self.session.show_archived)
        self.archived_action.blockSignals(False)
        self._building = False
        self.sync()

    # ------------------------------------------------------------ run menu (confirm, archive)
    def run_actions(self, run_id):
        """The actions the right-click menu offers for a run, in order."""
        run = next((run for run in self.session.runs if run.id == run_id), None)
        if run is None:
            return []
        if run.archived:
            return ["unarchive"]
        return ["unconfirm" if run.confirmed_by else "confirm", "archive"]

    def run_menu(self, run_id):
        menu = QMenu(self)
        for action in self.run_actions(run_id):
            menu.addAction(RUN_ACTIONS[action]).triggered.connect(
                lambda *_, action=action: self.run_action_requested.emit(run_id, action))
        return menu

    def _on_context_menu(self, position):
        item = self.tree.itemAt(position)
        while item is not None and item.data(0, RUN_ROLE) is None:
            item = item.parent()
        if item is not None:
            menu = self.run_menu(item.data(0, RUN_ROLE))
            if menu.actions():
                menu.exec(self.tree.viewport().mapToGlobal(position))

    def sync(self):
        """Update check marks and the active-layer highlight without rebuilding."""
        self._building = True
        active = self.session.active
        self.save_btn.setEnabled(active is not None and any(r.id == active.run_id and not r.archived for r in self.session.runs))
        for run in self.session.runs:                    # 与修正比对的小结跟在副标题后面
            sub = self._subs.get(run.id)
            if sub is not None:
                check = (f"your corrections here: {run.own_corrections} · vs others: {run.other_check_text}"
                         if run.own_corrections and run.other_check_text else
                         f"your corrections on this version: {run.own_corrections}" if run.own_corrections else
                         "vs your corrections: " + run.check_text if run.check_text else "")
                short = (self.tree.fontMetrics().elidedText(check, Qt.TextElideMode.ElideRight,
                         max(100, self.tree.viewport().width() - 28))
                         if run.own_corrections and run.other_check_text else check)
                sub.setText(0, run.subtitle + (f"\n{short}" if check else ""))
                sub.setToolTip(0, run.tooltip() + ("\n" + check if check else ""))
        for layer_id, item in self._items.items():
            layer = self.session.layer(layer_id)
            if layer is None:
                continue
            item.setCheckState(0, Qt.CheckState.Checked if layer.visible else Qt.CheckState.Unchecked)
            active = layer_id == self.session.active_id
            font = QFont(self.tree.font())
            font.setBold(active)
            item.setFont(0, font)
            background = QBrush(QColor(UI["accent_soft"])) if active else QBrush()
            item.setBackground(0, background)
            item.setBackground(1, background)
        self._building = False

    def _layer_id(self, item):
        return item.data(0, LAYER_ROLE) if item is not None else None

    def _on_item_changed(self, item, column):
        layer_id = self._layer_id(item)
        if self._building or layer_id is None or column != 0:
            return
        self.visibility_changed.emit(layer_id, item.checkState(0) == Qt.CheckState.Checked)

    def _on_item_clicked(self, item, column):
        on_check_box, self.tree.press_on_check_box = self.tree.press_on_check_box, False
        if on_check_box:
            return                                    # 勾选框只管显示与否
        layer = self.session.layer(self._layer_id(item)) if self._layer_id(item) else None
        if layer is not None and layer.storage == "interval" and layer.id != self.session.active_id:
            self.active_requested.emit(layer.id)

    def _on_item_double_clicked(self, item, column):
        layer = self.session.layer(self._layer_id(item)) if self._layer_id(item) else None
        if layer is not None and layer.storage == "interval":
            self.show_only_requested.emit(layer.id)
