"""Left panel: runs and their layers. Tick a layer to show it; click an event layer to make it active."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QIcon, QPixmap
from PyQt6.QtWidgets import (QHeaderView, QLabel, QPushButton, QStackedWidget, QStyle, QStyleOptionViewItem,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from gui.styles import UI, button_css

LAYER_ROLE = Qt.ItemDataRole.UserRole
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

    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self._building = False
        self._items = {}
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

        self.import_btn = QPushButton("Import run…")
        self.import_btn.setStyleSheet(button_css("normal"))
        self.import_btn.setToolTip("Choose a run package folder (manifest.json + layer files) to add to the library")
        layout.addWidget(self.import_btn)

        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.import_btn.clicked.connect(self.import_requested)
        self.reload()

    def reload(self):
        """Rebuild the tree from the session (newest run first)."""
        self._building = True
        self.tree.clear()
        self._items = {}
        for run in reversed(self.session.runs):
            head = QTreeWidgetItem(self.tree)
            head.setFirstColumnSpanned(True)
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            head.setText(0, run.title)
            head.setToolTip(0, run.tooltip())
            font = QFont(self.tree.font())
            font.setBold(True)
            head.setFont(0, font)
            sub = QTreeWidgetItem(head)
            sub.setFirstColumnSpanned(True)
            sub.setFlags(Qt.ItemFlag.ItemIsEnabled)
            sub.setText(0, run.subtitle)
            sub.setToolTip(0, run.tooltip())
            sub.setForeground(0, QBrush(QColor(UI["muted"])))
            small = QFont(self.tree.font())
            small.setPointSizeF(max(small.pointSizeF() - 1.0, 8.0))
            sub.setFont(0, small)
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
        self.stack.setCurrentIndex(1 if self.session.runs else 0)
        self._building = False
        self.sync()

    def sync(self):
        """Update check marks and the active-layer highlight without rebuilding."""
        self._building = True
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
