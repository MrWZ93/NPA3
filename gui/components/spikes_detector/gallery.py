"""Gallery: many events of the active layer at once, as a grid of small traces (design doc 4.12).

A second, non-modal window of the Spikes Detector. It shows the same active layer and the same
selected event as the main window, with its own label filter, sort order and grouping.
"""
from collections import OrderedDict

from PyQt6.QtCore import QAbstractListModel, QItemSelectionModel, QModelIndex, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPen, QPolygon
from PyQt6.QtCore import QPoint
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QListView, QMenu,
                             QPushButton, QScrollArea, QSlider, QStackedWidget, QStyle, QStyledItemDelegate,
                             QVBoxLayout, QWidget)

from gui.styles import UI, button_css, dialog_style, trace_color

from . import thumbnails
from .gallery_state import FIXED_WINDOWS_MS, NO_LABEL, SORT_TIME, GalleryState

ENTRY_ROLE = Qt.ItemDataRole.UserRole + 1
TEXT_HEIGHT = 32               # 每格下面两行小字
HEADER_HEIGHT = 28
CELL_WIDTHS = (84, 220)        # Size 滑块的两端（像素）
DEFAULT_CELL_WIDTH = 136
MAX_CACHED = 4000
HINT = ("Click to select · Shift / ⌘ click for several · drag for a block · double-click or Enter to open in the "
        "main window · Space for a larger view")
EMPTY = "Tick an event layer in the main window to see its events here."
EDIT_HINT = "1–9 relabel · L new label · Delete not an event · U uncertain · ⌘Z / Ctrl+Z undo"
STATUS_TEXT = {"edited": "Edited", "uncertain": "Uncertain", "removed": "Removed", "needs ruling": "Needs ruling",
               "confirmed": "Confirmed"}
CHIP_CSS = f"""
    QPushButton {{ border: 1px solid {UI['border_strong']}; border-radius: 11px; padding: 2px 10px;
                  background: {UI['surface']}; color: {UI['text']}; font-size: 11px; }}
    QPushButton:hover {{ background: {UI['hover']}; }}
    QPushButton:checked {{ background: {UI['accent_soft']}; border-color: #c5d6f7; color: {UI['accent_text']};
                          font-weight: 600; }}
"""


def cell_size(width):
    return QSize(int(width), int(round(width * 0.60)) + TEXT_HEIGHT)


class GalleryModel(QAbstractListModel):
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.entries = []
        self._rows = {}

    def reload(self):
        self.beginResetModel()
        self.entries = self.state.entries()
        self._rows = {entry[1]: row for row, entry in enumerate(self.entries) if entry[0] == "event"}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    def entry(self, row):
        return self.entries[row] if 0 <= row < len(self.entries) else None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        entry = self.entry(index.row()) if index.isValid() else None
        if entry is None:
            return None
        if role == ENTRY_ROLE:
            return entry
        if role == Qt.ItemDataRole.ToolTipRole and entry[0] == "event":
            cell = self.state.cell(entry[1])
            return (f"#{cell['index'] + 1} · {cell['label'] or NO_LABEL}\n"
                    f"{cell['start_s']:.4f} s · {cell['dur_ms']:.3f} ms" + (f"\n{cell['extra']}" if cell["extra"] else ""))
        return None

    def flags(self, index):
        entry = self.entry(index.row()) if index.isValid() else None
        if entry is None or entry[0] != "event":
            return Qt.ItemFlag.NoItemFlags                       # 分节标题：不能选
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def row_of(self, event_index):
        return self._rows.get(event_index, -1) if event_index is not None else -1

    def event_of(self, row):
        entry = self.entry(row)
        return entry[1] if entry is not None and entry[0] == "event" else None


class CellDelegate(QStyledItemDelegate):
    """Paints one cell: label colour bar, the trace, two lines of text; or a section header."""

    def __init__(self, gallery):
        super().__init__(gallery)
        self.gallery = gallery

    def sizeHint(self, option, index):
        entry = index.data(ENTRY_ROLE)
        if entry is not None and entry[0] == "header":
            return QSize(max(self.gallery.view.viewport().width() - 2 * self.gallery.view.spacing() - 2, 60),
                         HEADER_HEIGHT)
        return cell_size(self.gallery.cell_width)

    def paint(self, painter, option, index):
        entry = index.data(ENTRY_ROLE)
        if entry is None:
            return
        painter.save()
        try:
            if entry[0] == "header":
                self._paint_header(painter, option.rect, entry)
            else:
                self._paint_cell(painter, option, entry[1])
        finally:
            painter.restore()

    def _paint_header(self, painter, rect, entry):
        _, label, count = entry
        layer = self.gallery.state.layer
        code = layer.labels.index(label) if layer is not None and label in layer.labels else -1
        painter.fillRect(QRect(rect.left(), rect.center().y() - 5, 4, 12), QColor(thumbnails.label_color(code)))
        font = QFont(painter.font())
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(UI["text"]))
        text = f"{label or NO_LABEL}   {count:,}"
        painter.drawText(rect.adjusted(12, 0, 0, 0), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
        painter.setPen(QPen(QColor(UI["border"]), 1))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())

    def _paint_cell(self, painter, option, event_index):
        rect = option.rect.adjusted(1, 1, -1, -1)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        cell = self.gallery.state.cell(event_index)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.fillRect(rect, QColor(UI["accent_soft"] if selected else UI["surface"]))
        plot = QRect(rect.left() + 6, rect.top() + 4, rect.width() - 9, rect.height() - TEXT_HEIGHT - 6)
        painter.drawPixmap(plot.topLeft(), self.gallery.thumbnail(cell, plot.width(), plot.height()))
        painter.fillRect(QRect(rect.left(), rect.top(), 3, rect.height()), QColor(thumbnails.label_color(cell["code"])))
        metrics = QFontMetrics(painter.font())
        text_left, text_width = rect.left() + 8, rect.width() - 12
        first = metrics.elidedText(f"#{cell['index'] + 1}  {cell['label'] or ''}".rstrip(),
                                   Qt.TextElideMode.ElideRight, text_width)
        second = f"{cell['dur_ms']:.2f} ms"
        if cell["extra"]:                                        # 按某个特征排序时，把它的值也写出来
            full = f"{second} · {cell['extra']}"
            second = full if metrics.horizontalAdvance(full) <= text_width else f"{second} · {cell['extra'].split(' ', 1)[-1]}"
        second = metrics.elidedText(second, Qt.TextElideMode.ElideRight, text_width)
        top = rect.bottom() - TEXT_HEIGHT + 2
        painter.setPen(QColor(UI["accent_text"] if selected else UI["text"]))
        painter.drawText(QRect(text_left, top, text_width, 14), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), first)
        painter.setPen(QColor(UI["muted"]))
        painter.drawText(QRect(text_left, top + 14, text_width, 14), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), second)
        status = cell.get("status")
        if status == "uncertain":                                # 右上角的小标记：改过 = 三角，不确定 = ?
            painter.setPen(QColor("#a8861c"))
            font = QFont(painter.font())
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(QRect(rect.right() - 16, rect.top() + 1, 14, 14), int(Qt.AlignmentFlag.AlignCenter), "?")
        elif status == "confirmed":                              # 已确认：绿色的勾
            painter.setPen(QColor("#1c7d57"))
            painter.drawText(QRect(rect.right() - 16, rect.top() + 1, 14, 14), int(Qt.AlignmentFlag.AlignCenter), "✓")
        elif status:
            colour = {"edited": UI["accent"], "removed": "#8a929c", "needs ruling": "#c0392b"}.get(status, UI["accent"])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colour))
            corner = QPoint(rect.right(), rect.top())
            painter.drawPolygon(QPolygon([corner, corner + QPoint(-11, 0), corner + QPoint(0, 11)]))
        current = self.gallery.view.currentIndex() == self.gallery.model.index(self.gallery.model.row_of(event_index), 0)
        pen = QPen(QColor(UI["accent"] if selected else UI["border"]), 2 if (selected and current) else 1)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect.adjusted(0, 0, -1, -1))


class GalleryView(QListView):
    """The grid. Space, Enter and Escape are handled by the Gallery, everything else by Qt."""
    key_action = pyqtSignal(str)

    def keyPressEvent(self, event):
        key = event.key()
        plain = event.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier)
        if event.matches(QKeySequence.StandardKey.Undo):
            self.key_action.emit("undo")
        elif plain and Qt.Key.Key_1 <= key <= Qt.Key.Key_9:
            self.key_action.emit(f"label:{key - Qt.Key.Key_0}")
        elif plain and key == Qt.Key.Key_L:
            self.key_action.emit("newlabel")
        elif plain and key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.key_action.emit("delete")
        elif plain and key == Qt.Key.Key_U:
            self.key_action.emit("uncertain")
        elif key == Qt.Key.Key_Space:
            self.key_action.emit("preview")
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.key_action.emit("open")
        elif key == Qt.Key.Key_Escape:
            self.key_action.emit("escape")
        else:
            super().keyPressEvent(event)


class PreviewPopup(QFrame):
    """A larger view of one event with axes (Space). Floats over the grid, inside the Gallery window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure

        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAutoFillBackground(True)
        self.setStyleSheet(f"PreviewPopup {{ background: {UI['surface']}; border: 1px solid {UI['border_strong']};"
                           " border-radius: 6px; }")
        self.figure = Figure(figsize=(4.6, 2.9), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.axes = self.figure.add_subplot(111)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(self.canvas)
        self.resize(480, 310)
        self.event_index = None
        self.canvas.mpl_connect("button_press_event", lambda event: self.hide())      # 点一下收起

    def show_event(self, session, layer, index, line_color):
        import numpy as np

        from .trace_panel import caption_fonts

        start, end = int(layer.starts[index]), int(layer.ends[index])
        margin = max(2 * (end - start), int(0.002 * session.sample_rate), 10)
        lo, hi = max(0, start - margin), min(session.n_samples, end + margin)
        values = session.values[lo:hi]
        t_ms = (np.arange(lo, hi) - start) * 1000.0 / session.sample_rate
        ax = self.axes
        ax.clear()
        ax.axvspan(0.0, (end - start) * 1000.0 / session.sample_rate, color="#eef3fc", zorder=0)
        ax.plot(t_ms, values, color=line_color, linewidth=0.9)
        segments = session.baseline_segments(layer)
        if segments:
            base = thumbnails.array_at(segments, np.arange(lo, hi))
            ax.plot(t_ms, base, color="#1c7d57", linewidth=0.9, linestyle="--")
        code = int(layer.codes[index])
        label = layer.labels[code] if code >= 0 else ""
        ax.set_title(f"#{index + 1} · {label} · {(end - start) * 1000.0 / session.sample_rate:.2f} ms".replace(" ·  ·", " ·"),
                     fontsize=9, loc="left", fontfamily=caption_fonts())
        ax.set_xlabel("Time from event start (ms)", fontsize=8)
        ax.set_ylabel(session.unit or "", fontsize=8)
        ax.tick_params(labelsize=8)
        ax.margins(x=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        self.figure.tight_layout()
        self.canvas.draw_idle()
        self.event_index = int(index)


class GalleryWindow(QWidget):
    """The Gallery window. `workbench` is the Spikes Detector main window (SpikesWorkbench)."""

    def __init__(self, workbench):
        super().__init__(workbench, Qt.WindowType.Window)
        self.workbench = workbench
        self.session = workbench.session
        self.state = GalleryState(self.session)
        self.cell_width = DEFAULT_CELL_WIDTH
        self._syncing = False
        self._pixmaps = OrderedDict()
        self._chips = {}
        self._edit_row = None          # row of the first selected cell when an edit started here
        self._count_before = None      # number of events before the latest edit
        self.setWindowTitle("Gallery")
        self.setStyleSheet(dialog_style())
        self.resize(1180, 760)
        self.setMinimumSize(640, 420)
        self._build()
        self.reload_layer()

    # ------------------------------------------------------------ layout
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 8)
        root.setSpacing(8)

        top = QHBoxLayout()
        self.title = QLabel("Gallery")
        self.title.setStyleSheet(f"font-weight: 600; font-size: 13px; color: {UI['text']};")
        self.counts = QLabel("")
        self.counts.setStyleSheet(f"color: {UI['muted']}; font-size: 12px;")
        top.addWidget(self.title)
        top.addStretch(1)
        top.addWidget(self.counts)
        root.addLayout(top)

        self.chip_row = QWidget()
        self.chip_layout = QHBoxLayout(self.chip_row)
        self.chip_layout.setContentsMargins(0, 0, 0, 0)
        self.chip_layout.setSpacing(6)
        self.chip_scroll = QScrollArea()
        self.chip_scroll.setWidget(self.chip_row)
        self.chip_scroll.setWidgetResizable(True)
        self.chip_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chip_scroll.setFixedHeight(44)
        self.chip_scroll.setStyleSheet("QScrollArea { background: transparent; } QScrollArea > QWidget > QWidget { background: transparent; }")
        root.addWidget(self.chip_scroll)

        controls = QHBoxLayout()
        controls.setSpacing(8)

        def caption(text):
            label = QLabel(text)
            label.setStyleSheet(f"color: {UI['muted']}; font-size: 12px;")
            return label

        self.sort_combo = QComboBox()
        self.sort_combo.setMinimumWidth(130)
        self.sort_combo.setToolTip("Order of the cells")
        self.order_btn = QPushButton("↑")
        self.order_btn.setCheckable(True)
        self.order_btn.setFixedWidth(34)
        self.order_btn.setStyleSheet(button_css("normal"))
        self.order_btn.setToolTip("Ascending / descending")
        self.group_check = QCheckBox("Group by label")
        self.group_check.setToolTip("One section per label")
        self.scale_combo = QComboBox()
        self.scale_combo.addItem("Shared", True)
        self.scale_combo.addItem("Per event", False)
        self.scale_combo.setToolTip("Shared: every cell has the same vertical range, so amplitudes can be compared.\n"
                                    "Per event: each cell is scaled to its own trace.")
        self.window_combo = QComboBox()
        self.window_combo.addItem("Fit event", None)
        for ms in FIXED_WINDOWS_MS:
            self.window_combo.addItem(f"{ms:g} ms", ms)
        self.window_combo.setToolTip("Fit event: each cell shows its whole event.\n"
                                     "A fixed width: every cell covers the same time, so durations can be compared.")
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(*CELL_WIDTHS)
        self.size_slider.setValue(self.cell_width)
        self.size_slider.setFixedWidth(120)
        self.size_slider.setToolTip("Cell size")
        self.follow_check = QCheckBox("Follow in main window")
        self.follow_check.setChecked(True)
        self.follow_check.setToolTip("On: selecting a cell selects the event in the main window and moves the trace to it,\n"
                                     "and selecting there selects it here. Off: the two windows keep their own selection.")
        for widget in (caption("Sort"), self.sort_combo, self.order_btn, self.group_check, caption("Y scale"),
                       self.scale_combo, caption("Window"), self.window_combo, caption("Size"), self.size_slider):
            controls.addWidget(widget)
        controls.addStretch(1)
        controls.addWidget(self.follow_check)
        root.addLayout(controls)

        edit = QHBoxLayout()
        edit.setSpacing(6)
        self.relabel_btn = QPushButton("Relabel ▾")
        self.not_event_btn = QPushButton("Not an event")
        self.uncertain_btn = QPushButton("Uncertain")
        self.undo_btn = QPushButton("Undo")
        for button, tip in ((self.relabel_btn, "Give the selected events another label"),
                            (self.not_event_btn, "The selected events are not events: remove them"),
                            (self.uncertain_btn, "Mark the selected events as uncertain, or take the mark off"),
                            (self.undo_btn, "Take back the latest change")):
            button.setStyleSheet(button_css("normal"))
            button.setToolTip(tip)
            edit.addWidget(button)
        self.edit_hint = QLabel(EDIT_HINT)
        self.edit_hint.setStyleSheet(f"color: {UI['muted']}; font-size: 11px;")
        edit.addSpacing(8)
        edit.addWidget(self.edit_hint)
        edit.addStretch(1)
        root.addLayout(edit)
        self.relabel_btn.clicked.connect(self._show_label_menu)
        self.not_event_btn.clicked.connect(lambda: self._on_key("delete"))
        self.uncertain_btn.clicked.connect(lambda: self._on_key("uncertain"))
        self.undo_btn.clicked.connect(lambda: self._on_key("undo"))

        self.model = GalleryModel(self.state, self)
        self.view = GalleryView()
        self.view.setModel(self.model)
        self.view.setViewMode(QListView.ViewMode.IconMode)
        self.view.setFlow(QListView.Flow.LeftToRight)
        self.view.setWrapping(True)
        self.view.setResizeMode(QListView.ResizeMode.Adjust)
        self.view.setMovement(QListView.Movement.Static)
        self.view.setLayoutMode(QListView.LayoutMode.Batched)
        self.view.setBatchSize(400)
        self.view.setSpacing(5)
        self.view.setUniformItemSizes(False)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setSelectionRectVisible(True)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setMouseTracking(True)
        self.view.setStyleSheet(f"QListView {{ background: {UI['bg']}; border: 1px solid {UI['border']}; border-radius: 6px; }}")
        self.delegate = CellDelegate(self)
        self.view.setItemDelegate(self.delegate)
        self.empty = QLabel(EMPTY)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet(f"color: {UI['muted']}; font-size: 12px;")
        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.view)
        root.addWidget(self.stack, 1)

        self.hint = QLabel(HINT)
        self.hint.setStyleSheet(f"color: {UI['muted']}; font-size: 11px;")
        root.addWidget(self.hint)

        self.preview = PreviewPopup(self)
        self.preview.hide()

        self.sort_combo.currentIndexChanged.connect(self._on_sort)
        self.order_btn.toggled.connect(self._on_order)
        self.group_check.toggled.connect(self._on_group)
        self.scale_combo.currentIndexChanged.connect(self._on_scale)
        self.window_combo.currentIndexChanged.connect(self._on_window)
        self.size_slider.valueChanged.connect(self._on_size)
        self.view.selectionModel().currentChanged.connect(self._on_current)
        self.view.selectionModel().selectionChanged.connect(self._update_counts)
        self.view.selectionModel().selectionChanged.connect(self._on_current)   # 鼠标点击时 Qt 先换焦点再选中
        self.view.doubleClicked.connect(lambda index: self.open_in_main(self.model.event_of(index.row())))
        self.view.key_action.connect(self._on_key)

    # ------------------------------------------------------------ content
    def reload_layer(self):
        """The active layer (or its data) changed: rebuild the label chips, the sort list and the grid."""
        self._syncing = True
        self._pixmaps.clear()
        self.state.invalidate()
        layer = self.state.layer
        has = layer is not None
        self.title.setText(f"Gallery · {layer.title}" if has else "Gallery")
        self.setWindowTitle(f"Gallery · {layer.title}" if has else "Gallery")
        for widget in (self.sort_combo, self.order_btn, self.group_check, self.scale_combo, self.window_combo,
                       self.size_slider, self.follow_check):
            widget.setEnabled(has)
        self.sort_combo.clear()
        for text, key in self.state.sort_choices():
            self.sort_combo.addItem(text, key)
        self.sort_combo.setCurrentIndex(max(self.sort_combo.findData(self.state.sort), 0))
        self.order_btn.setChecked(self.state.descending)
        self.order_btn.setText("↓" if self.state.descending else "↑")
        self._build_chips()
        self._syncing = False
        self._count_before = len(layer.starts) if has else None
        self.stack.setCurrentIndex(1 if has else 0)
        self.hint.setText(HINT if has else "")
        self.preview.hide()
        self._refill()

    def _build_chips(self):
        while self.chip_layout.count():
            item = self.chip_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._chips = {}
        layer = self.state.layer
        if layer is None:
            return
        counts = self.state.label_counts()
        numbers = {label: n for n, label in enumerate(layer.labels, start=1) if n <= 9}     # 数字键 1–9 对应的类别
        entries = [("__all__", f"All  {len(layer.starts):,}")]
        for label, count in counts:
            prefix = f"{numbers[label]} · " if label in numbers else ""
            entries.append((label, f"{prefix}{label or NO_LABEL}  {count:,}"))
        entries += [(("status", name), f"{STATUS_TEXT[name]}  {count:,}")
                    for name, count in self.session.status_counts().items()]
        self.state.statuses &= set(self.session.status_counts())
        for key, text in entries:
            chip = QPushButton(text)
            chip.setCheckable(True)
            chip.setStyleSheet(CHIP_CSS)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda checked, k=key: self._on_chip(k))
            self.chip_layout.addWidget(chip)
            self._chips[key] = chip
        self.chip_layout.addStretch(1)
        self._sync_chips()

    def _sync_chips(self):
        for key, chip in self._chips.items():
            if key == "__all__":
                chip.setChecked(not self.state.labels and not self.state.statuses)
            elif isinstance(key, tuple):
                chip.setChecked(key[1] in self.state.statuses)
            else:
                chip.setChecked(key in self.state.labels)
        self._sync_edit_buttons()

    def _sync_edit_buttons(self):
        can = self.session.can_edit
        chosen = bool(self.selected_events()) if self.state.layer is not None else False
        for button in (self.relabel_btn, self.not_event_btn, self.uncertain_btn):
            button.setEnabled(can and chosen)
        self.undo_btn.setEnabled(bool(self.session.undo_stack))
        self.edit_hint.setText(EDIT_HINT if can else "Switch Show to Corrected in the main window to edit.")

    def _refill(self, keep_selection=True):
        """Recompute the rows; keep the selected events that are still shown."""
        chosen = self.selected_events() if keep_selection else []
        current = self.current_event()
        self._syncing = True
        self._pixmaps.clear()
        self.model.reload()
        selection = self.view.selectionModel()
        for event in chosen:
            row = self.model.row_of(event)
            if row >= 0:
                selection.select(self.model.index(row, 0), QItemSelectionModel.SelectionFlag.Select)
        row = self.model.row_of(current)
        if row >= 0:
            selection.setCurrentIndex(self.model.index(row, 0), QItemSelectionModel.SelectionFlag.NoUpdate)
            self.view.scrollTo(self.model.index(row, 0), QAbstractItemView.ScrollHint.EnsureVisible)
        self._syncing = False
        self._update_counts()
        if self.follow_check.isChecked():
            self.sync_selection()

    def thumbnail(self, cell, width, height):
        key = (cell["index"], width, height)
        pixmap = self._pixmaps.get(key)
        if pixmap is None:
            pixmap = thumbnails.draw_thumbnail(width, height, self.view.devicePixelRatioF(), cell["values"],
                                               cell["event_offsets"], cell["y_range"],
                                               trace_color(self.session.channel_key), cell["baseline"])
            self._pixmaps[key] = pixmap
            if len(self._pixmaps) > MAX_CACHED:
                self._pixmaps.popitem(last=False)
        else:
            self._pixmaps.move_to_end(key)
        return pixmap

    # ------------------------------------------------------------ selection
    def selected_events(self):
        events = [self.model.event_of(index.row()) for index in self.view.selectionModel().selectedIndexes()]
        return sorted(e for e in events if e is not None)

    def current_event(self):
        """The selected cell that has the keyboard focus (or the only selected cell), else None.

        Qt gives the first cell the focus as soon as the grid is clicked into or tabbed to, without
        selecting it; that does not count.
        """
        index = self.view.currentIndex()
        if index.isValid() and self.view.selectionModel().isSelected(index):
            return self.model.event_of(index.row())
        chosen = self.selected_events()
        return chosen[0] if len(chosen) == 1 else None

    def select_events(self, events, current=None):
        """Select these events (those that are shown); `current` gets the keyboard focus."""
        selection = self.view.selectionModel()
        self._syncing = True
        selection.clearSelection()
        for event in events:
            row = self.model.row_of(event)
            if row >= 0:
                selection.select(self.model.index(row, 0), QItemSelectionModel.SelectionFlag.Select)
        self._syncing = False
        row = self.model.row_of(current if current is not None else (events[0] if events else None))
        if row >= 0:
            selection.setCurrentIndex(self.model.index(row, 0), QItemSelectionModel.SelectionFlag.Select)
        self._update_counts()

    def sync_selection(self):
        """The main window's selected event changed: show it here too (when Follow is on)."""
        if self._syncing or not self.follow_check.isChecked() or self.state.layer is None:
            return
        selected = self.session.selected
        if selected == self.current_event() and (selected is None or selected in self.selected_events()):
            return
        self._syncing = True
        selection = self.view.selectionModel()
        row = self.model.row_of(selected)
        if row < 0:
            selection.clearSelection()
            selection.setCurrentIndex(QModelIndex(), QItemSelectionModel.SelectionFlag.NoUpdate)
        else:
            index = self.model.index(row, 0)
            selection.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self.view.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)
        self._syncing = False
        self._update_counts()
        if self.preview.isVisible():
            self._show_preview()

    def _on_current(self, *args):
        """The focused or selected cell changed here: tell the main window (when Follow is on)."""
        if self._syncing:
            return
        event = self.current_event()
        if event is not None and self.follow_check.isChecked() and event != self.session.selected:
            self._syncing = True
            try:
                self.workbench.select_event(event)
            finally:
                self._syncing = False
        if self.preview.isVisible():
            self._show_preview()

    def open_in_main(self, event):
        """Double-click or Enter: select the event in the main window, zoom to it and bring that window forward."""
        if event is None:
            return
        self._syncing = True
        try:
            self.workbench.select_event(event)
            self.workbench.trace.zoom_to_selected()
        finally:
            self._syncing = False
        self.workbench.raise_()
        self.workbench.activateWindow()

    def _update_counts(self, *args):
        self.counts.setText(self.state.summary(len(self.selected_events())))
        self.view.viewport().update()
        self._sync_edit_buttons()

    # ------------------------------------------------------------ editing
    def _show_label_menu(self):
        layer = self.state.layer
        if layer is None:
            return
        menu = QMenu(self)
        for number, label in enumerate(layer.labels, start=1):
            action = menu.addAction(f"{number}  {label}" if number <= 9 else label)
            action.triggered.connect(lambda checked=False, text=label: self._edit(
                lambda targets: self.workbench.edit_relabel(text, targets)))
        if layer.labels:
            menu.addSeparator()
        menu.addAction("New label…").triggered.connect(lambda checked=False: self._on_key("newlabel"))
        menu.exec(self.relabel_btn.mapToGlobal(self.relabel_btn.rect().bottomLeft()))

    def _edit(self, call):
        """Run an edit of the main window on the selected cells."""
        targets = self.selected_events()
        if not targets or self.state.layer is None:
            return None
        self._edit_row = min(self.model.row_of(event) for event in targets)
        try:
            return call(targets)
        finally:
            self._edit_row = None

    def after_edit(self):
        """Corrections changed (here or in the main window): redraw, keeping filters and, where possible, the selection."""
        layer = self.state.layer
        count = len(layer.starts) if layer is not None else None
        same_rows = count is not None and count == self._count_before
        self._count_before = count
        self.state.invalidate()
        self._pixmaps.clear()
        self._syncing = True
        self._build_chips()
        self._syncing = False
        row = self._edit_row
        self._refill(keep_selection=same_rows)
        if not same_rows and row is not None and self.model.rowCount():       # 删掉了：选中同一位置上的下一个
            for candidate in list(range(min(row, self.model.rowCount() - 1), self.model.rowCount())) + \
                    list(range(min(row, self.model.rowCount() - 1), -1, -1)):
                event = self.model.event_of(candidate)
                if event is not None:
                    self.select_events([event], current=event)
                    self.view.scrollTo(self.model.index(candidate, 0), QAbstractItemView.ScrollHint.EnsureVisible)
                    break
        self._sync_edit_buttons()

    # ------------------------------------------------------------ controls
    def _on_chip(self, key):
        if key == "__all__":
            self.state.labels, self.state.statuses = set(), set()
        elif isinstance(key, tuple):
            self.state.statuses ^= {key[1]}
        elif key in self.state.labels:
            self.state.labels.discard(key)
        else:
            self.state.labels.add(key)
        self._sync_chips()
        self._refill()

    def _on_sort(self, index):
        if self._syncing or index < 0:
            return
        self.state.sort = self.sort_combo.itemData(index) or SORT_TIME
        self._refill()

    def _on_order(self, descending):
        self.order_btn.setText("↓" if descending else "↑")
        if self._syncing:
            return
        self.state.descending = bool(descending)
        self._refill()

    def _on_group(self, on):
        self.state.group = bool(on)
        self._refill()

    def _on_scale(self, index):
        self.state.shared_y = bool(self.scale_combo.itemData(index))
        self._pixmaps.clear()
        self.view.viewport().update()

    def _on_window(self, index):
        self.state.fixed_ms = self.window_combo.itemData(index)
        self._pixmaps.clear()
        self.view.viewport().update()

    def _on_size(self, width):
        self.cell_width = int(width)
        self._pixmaps.clear()
        self.view.scheduleDelayedItemsLayout()
        current = self.view.currentIndex()
        if current.isValid():
            self.view.scrollTo(current, QAbstractItemView.ScrollHint.EnsureVisible)

    # ------------------------------------------------------------ preview and keys
    def _on_key(self, action):
        if action.startswith("label:"):
            self._edit(lambda targets: self.workbench.edit_relabel_number(int(action.split(":")[1]), targets))
        elif action == "newlabel":
            if self.selected_events() and self.session.can_edit:
                label = self.workbench.ask_new_label(self)
                if label:
                    self._edit(lambda targets: self.workbench.edit_relabel(label, targets))
        elif action == "delete":
            self._edit(lambda targets: self.workbench.edit_not_event(targets))
        elif action == "uncertain":
            self._edit(lambda targets: self.workbench.edit_uncertain(targets))
        elif action == "undo":
            self.workbench.edit_undo()
        elif action == "preview":
            if self.preview.isVisible():
                self.preview.hide()
            else:
                self._show_preview()
        elif action == "open":
            self.open_in_main(self.current_event())
        elif action == "escape":
            if self.preview.isVisible():
                self.preview.hide()
            else:
                self.view.clearSelection()

    def _show_preview(self):
        event, layer = self.current_event(), self.state.layer
        if event is None or layer is None:
            self.preview.hide()
            return
        self.preview.show_event(self.session, layer, event, trace_color(self.session.channel_key))
        # 放在这一格的右下方；放不下就换到左边 / 上边，始终留在 Gallery 窗口里，并且不盖住这一格
        cell = self.view.visualRect(self.model.index(self.model.row_of(event), 0))
        top_left = self.view.viewport().mapTo(self, cell.topLeft())
        bottom_right = self.view.viewport().mapTo(self, cell.bottomRight())
        width, height = self.preview.width(), self.preview.height()
        x = bottom_right.x() + 8
        if x + width > self.width() - 8:
            x = top_left.x() - width - 8
        y = top_left.y()
        if y + height > self.height() - 8:
            y = bottom_right.y() - height
        self.preview.move(min(max(x, 8), max(self.width() - width - 8, 8)),
                          min(max(y, 8), max(self.height() - height - 8, 8)))
        self.preview.show()
        self.preview.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.state.group:
            self.view.scheduleDelayedItemsLayout()               # 分节标题的宽度跟着窗口变

    def closeEvent(self, event):
        self.preview.hide()
        super().closeEvent(event)
