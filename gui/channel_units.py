"""Edit annotations keyed by raw channel name. File units are read-only."""
from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                             QLabel, QScrollArea, QVBoxLayout, QWidget)

from core.units import UNIT_SCALES


class UnitChoice:
    """Session choices for one selector role. Auto-detected units never set defaults."""

    def __init__(self, fallback):
        self.fallback = fallback
        self._manual = {}
        self._unknown = ""  # Before data loads, edits set the fallback only.

    def bind(self, selector):
        def remember():
            if self._unknown is not None:
                self.fallback = selector.currentText()
                if self._unknown:
                    self._manual[self._unknown] = self.fallback

        selector.currentIndexChanged.connect(remember)
        # Re-selecting the displayed default is also an explicit user choice.
        selector.activated.connect(remember)

    def show(self, selector, name, known):
        self._unknown = None if known else name
        with QSignalBlocker(selector):
            selector.setCurrentText(known or self._manual.get(name, self.fallback))


class ChannelUnitsDialog(QDialog):
    def __init__(self, channels, parent):
        super().__init__(parent)
        self.setWindowTitle("Channel Units")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Remember units by channel name. Values stay unchanged."))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        self.choices = {}
        units = [unit for scales in UNIT_SCALES.values() for unit in scales]
        for name, info in channels.items():
            label = QLabel()
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setText(name)
            if info.file_unit:
                field = QLabel()
                field.setTextFormat(Qt.TextFormat.PlainText)
                field.setText(info.unit)
            else:
                field = self.choices[name] = QComboBox()
                field.addItems(["(none)", *units])
                if info.unit and info.unit not in units:
                    field.addItem(info.unit)
                field.setCurrentText(info.unit or "(none)")
                if info.conflict:
                    label.setText(f"{name} · Conflict with H5 ({info.conflict})\nThis file only")
                elif info.generic:
                    label.setText(f"{name}\nGeneric name · This file only")
            hint = info.unit_hint
            if info.generic:
                hint = (hint + "\nGeneric channel name: unit applies to this file only.").strip()
            field.setToolTip(hint)
            form.addRow(label, field)
        scroll.setWidget(body)
        layout.addWidget(scroll)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(430, min(440, 150 + 38 * len(channels)))

    def values(self):
        return {name: combo.currentText() if combo.currentIndex() else ""
                for name, combo in self.choices.items()}
