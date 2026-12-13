"""Edit channel calibration, leaving physical file data read-only."""
from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLineEdit, QMessageBox,
                             QLabel, QScrollArea, QVBoxLayout, QWidget)

from core.calibration import calibration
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


def validate_names(names, reserved=()):
    originals = set(names) | set(reserved)
    used = set()
    for original, alias in names.items():
        if alias and ((alias != original and alias in originals) or alias in used):
            raise ValueError("Names must be unique and cannot match another original channel.")
        used.add(alias or original)


class ChannelUnitsDialog(QDialog):
    def __init__(self, channels, parent):
        super().__init__(parent)
        self.setWindowTitle("Channel Calibration")
        self.channels = channels
        self.names = {}
        self.action = "edit"
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Physical value = raw value × gain. Unknown acquisition units assume V.\n"
                                "Locked files already contain physical values. Recalibrate the original source before saving."))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        grid = QGridLayout(body)
        self.choices, self.gains, self.raw_units, self.previews = {}, {}, {}, {}
        units = [unit for scales in UNIT_SCALES.values() for unit in scales]

        def cell(row, column, text):
            label = QLabel()
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setText(text)
            grid.addWidget(label, row, column)
            return label

        for column, heading in enumerate(("Original channel", "Raw unit", "Gain", "Unit", "Preview", "Name")):
            cell(0, column, heading)
        for row, (name, info) in enumerate(channels.items(), 1):
            label = cell(row, 0, name)
            field = self.names[name] = QLineEdit(info.display_name)
            field.setPlaceholderText(name)
            field.setToolTip("Original channel: " + name)
            grid.addWidget(field, row, 5)
            if info.lock_reason:
                cell(row, 1, info.raw_unit if info.gain else "—")
                cell(row, 2, str(info.gain) if info.gain else "—")
                cell(row, 3, info.unit).setToolTip(info.unit_hint)
                cell(row, 4, "Locked · " + info.lock_reason)
                continue
            if info.conflict:
                label.setText(f"{name} · Conflict with H5 ({info.conflict})\nThis file only")
            elif info.generic:
                label.setText(f"{name}\nGeneric name · This file only")
            raw = info.raw_unit + (" (assumed)" if info.assumed else "")
            self.raw_units[name] = cell(row, 1, raw)
            gain = self.gains[name] = QLineEdit(str(info.gain) if info.gain not in (None, 1) else "1")
            gain.setMaximumWidth(120)
            grid.addWidget(gain, row, 2)
            field = self.choices[name] = QComboBox()
            field.addItems(["(none)", *units])
            if info.unit and info.unit not in units:
                field.addItem(info.unit)
            field.setCurrentText(info.unit or "(none)")
            hint = info.unit_hint
            if info.generic:
                hint += "\nGeneric channel name: calibration applies to this file only."
            field.setToolTip(hint)
            grid.addWidget(field, row, 3)
            self.previews[name] = cell(row, 4, "")
            gain.textChanged.connect(lambda _, n=name: self._preview(n))
            field.currentIndexChanged.connect(lambda _, n=name: self._preview(n))
            self._preview(name)
        grid.setRowStretch(len(channels) + 1, 1)
        scroll.setWidget(body)
        layout.addWidget(scroll)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.error)
        role = QDialogButtonBox.ButtonRole.ActionRole
        self.forget_button = buttons.addButton("Forget for this file", role)
        self.forget_button.clicked.connect(lambda: self._choose("forget"))
        self.apply_button = buttons.addButton("Apply saved record", role)
        self.apply_button.setVisible(bool(getattr(parent, "_saved_record", None)))
        self.apply_button.clicked.connect(lambda: self._choose("apply"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(940, min(520, 215 + 48 * len(channels)))

    def _preview(self, name):
        combo = self.choices[name]
        gain = self.gains[name]
        gain.setEnabled(bool(combo.currentIndex()))
        text = "Not calibrated"
        if combo.currentIndex():
            try:
                record = calibration(gain.text(), combo.currentText())
                text = f"1 {self.channels[name].raw_unit} → {record['gain']:g} {record['unit']}"
            except ValueError as exc:
                text = str(exc)
        self.previews[name].setText(text)

    def values(self):
        return {name: combo.currentText() if combo.currentIndex() else ""
                for name, combo in self.choices.items()}

    def calibrations(self):
        changes = {}
        for name, unit in self.values().items():
            info = self.channels[name]
            text = self.gains[name].text()
            if unit == info.unit and text == ("1" if info.gain in (None, 1) else str(info.gain)):
                continue
            changes[name] = calibration(text, unit) if unit else None
        return changes

    def _choose(self, action):
        self.action = action
        super().accept()

    def name_changes(self):
        names = {k: v.text().strip() for k, v in self.names.items()}
        validate_names(names, getattr(self.parent(), "_reserved_channels", ()))
        return {k: v for k, v in names.items() if v != self.channels[k].display_name}

    def accept(self):
        try:
            self.name_changes()
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        try:
            self.calibrations()
        except ValueError as exc:
            QMessageBox.warning(self, "Channel Calibration", str(exc))
            return
        super().accept()
