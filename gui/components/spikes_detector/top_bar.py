"""Top bar: which file, whether it is linked to the library, channel, range, AI link, help."""
import os

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy

from gui.styles import UI, button_css

class ElidedLabel(QLabel):
    """A label that shortens its text in the middle to fit its width."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = text
        self._refresh()

    def set_full_text(self, text):
        self._full = text
        self._refresh()

    def full_text(self):
        return self._full

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh()

    def _refresh(self):
        width = max(self.width() - 4, 40)
        super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, width))


STATUS = {
    "none": ("No file", UI["muted"], UI["bg"],
             "Open a recording in the main window, then click Spikes Detector."),
    "loading": ("Fingerprinting…", "#8a5a00", "#fdf3d7",
                "Reading the file and computing its content fingerprint. This happens once per file."),
    "linked": ("Linked", "#1c6b46", "#e3f4ea",
               "This recording is identified by its content fingerprint. Results can be stored in the analysis "
               "library and are found again even if the file is moved or renamed."),
    "error": ("Could not open", "#b3372f", "#fbeceb", ""),
}


class TopBar(QFrame):
    channel_changed = pyqtSignal(str)
    range_changed = pyqtSignal(int)
    range_step = pyqtSignal(int)
    ai_link_toggled = pyqtSignal(bool)
    ai_setup_requested = pyqtSignal()
    review_requested = pyqtSignal()

    def __init__(self, help_button=None, parent=None):
        super().__init__(parent)
        self._filling = False
        self.setObjectName("spikesTopBar")
        self.setStyleSheet(f"#spikesTopBar {{ background: {UI['surface']}; border-bottom: 1px solid {UI['border']}; }}")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        self.file_label = ElidedLabel("No file")
        self.file_label.setStyleSheet(f"font-weight: 600; font-size: 13px; color: {UI['text']};")
        self.file_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.file_label.setMinimumWidth(120)
        self.status = QLabel("")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.file_label, 3)
        layout.addWidget(self.status)
        layout.addSpacing(8)

        def caption(text):
            label = QLabel(text)
            label.setStyleSheet(f"color: {UI['muted']}; font-size: 12px;")
            return label

        layout.addWidget(caption("Channel"))
        self.channel_combo = QComboBox()
        self.channel_combo.setMinimumWidth(190)
        self.channel_combo.setToolTip("Channel that is drawn and analysed")
        layout.addWidget(self.channel_combo)
        layout.addSpacing(4)
        layout.addWidget(caption("Range"))
        self.range_combo = QComboBox()
        self.range_combo.setMinimumWidth(250)
        self.range_combo.setToolTip("Part of the recording that is shown: the whole file, or one voltage epoch "
                                    "(a stretch where the command voltage is constant)")
        layout.addWidget(self.range_combo)
        self.prev_btn = QPushButton("◀")
        self.next_btn = QPushButton("▶")
        for button, tip in ((self.prev_btn, "Previous range"), (self.next_btn, "Next range")):
            button.setFixedWidth(30)
            button.setStyleSheet(button_css("normal"))
            button.setToolTip(tip)
            layout.addWidget(button)
        self.review_btn = QPushButton("Mark reviewed…")
        self.review_btn.setStyleSheet(button_css("normal"))
        self.review_btn.setToolTip("Record that you have gone through this range of the listed result.\n"
                                   "Events in a completely reviewed range that you left as they are count as confirmed.")
        layout.addWidget(self.review_btn)
        layout.addStretch(2)

        self.ai_btn = QPushButton("AI link: Off")
        self.ai_btn.setStyleSheet(button_css("normal"))
        self.ai_btn.setToolTip("Let an AI assistant on this computer read this recording and push detection results.\n"
                               "Off: nothing listens. On: a local-only port protected by a token is opened.")
        layout.addWidget(self.ai_btn)
        if help_button is not None:
            layout.addWidget(help_button)

        self.channel_combo.currentIndexChanged.connect(self._on_channel)
        self.range_combo.currentIndexChanged.connect(self._on_range)
        self.prev_btn.clicked.connect(lambda: self.range_step.emit(-1))
        self.next_btn.clicked.connect(lambda: self.range_step.emit(+1))
        self.ai_btn.clicked.connect(self.ai_setup_requested)
        self.review_btn.clicked.connect(lambda *_: self.review_requested.emit())
        self.set_status("none")
        self.set_enabled_controls(False)

    def set_enabled_controls(self, enabled):
        for widget in (self.channel_combo, self.range_combo, self.prev_btn, self.next_btn, self.review_btn):
            widget.setEnabled(enabled)
        if enabled:
            self._update_arrows()

    def set_file(self, path):
        self.file_label.set_full_text(os.path.basename(path) if path else "No file")
        self.file_label.setToolTip(path or "")

    def set_status(self, key, detail=""):
        self.status.setVisible(key != "none")
        text, color, background, tip = STATUS[key]
        self.status.setText(text)
        self.status.setToolTip(detail or tip)
        self.status.setStyleSheet(f"color: {color}; background: {background}; border-radius: 9px; padding: 2px 10px;"
                                  f" font-size: 11px; font-weight: 600;")

    def set_channels(self, channels, current):
        """channels: [{"key", "unit", "role"}]."""
        self._filling = True
        self.channel_combo.clear()
        for channel in channels:
            name = channel["key"].split("/")[-1]
            self.channel_combo.addItem(f"{name} ({channel['unit']})" if channel.get("unit") else name, channel["key"])
        index = self.channel_combo.findData(current)
        self.channel_combo.setCurrentIndex(max(index, 0))
        self._filling = False

    def set_ranges(self, ranges, current):
        self._filling = True
        self.range_combo.clear()
        for row, item in enumerate(ranges):
            self.range_combo.addItem(item.label)
            self.range_combo.setItemData(row, getattr(item, "note", "") or None, Qt.ItemDataRole.ToolTipRole)
        self.range_combo.setCurrentIndex(current)
        self._filling = False
        self._update_arrows()

    def set_range_index(self, index):
        self._filling = True
        self.range_combo.setCurrentIndex(index)
        self._filling = False
        self._update_arrows()

    def _update_arrows(self):
        index, count = self.range_combo.currentIndex(), self.range_combo.count()
        self.prev_btn.setEnabled(self.range_combo.isEnabled() and index > 0)
        self.next_btn.setEnabled(self.range_combo.isEnabled() and index < count - 1)

    def set_ai_link(self, on, port=None):
        self.ai_btn.blockSignals(True)
        self.ai_btn.setChecked(bool(on))
        self.ai_btn.blockSignals(False)
        self.ai_btn.setText("AI link: waiting" if on else "AI link: Off")
        self.ai_btn.setStyleSheet(button_css("primary" if on else "normal"))

    def _on_channel(self, index):
        if not self._filling and index >= 0:
            self.channel_changed.emit(self.channel_combo.itemData(index))

    def _on_range(self, index):
        if not self._filling and index >= 0:
            self._update_arrows()
            self.range_changed.emit(index)
