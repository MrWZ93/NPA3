"""Edit channel calibration, leaving physical file data read-only."""
from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLineEdit, QMessageBox,
                             QLabel, QScrollArea, QVBoxLayout, QWidget)

from core.calibration import calibration
from core.file_channels import validate_names
from core.loaders.common import _is_time_channel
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
        self.setWindowTitle("Channel Calibration")
        self.channels = channels
        self.names = {}
        self.action = "edit"
        self.retrying = False
        self.pending_form = None
        self.pending_names = {}
        self.pending_units = {}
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
            if _is_time_channel(name):
                field.setReadOnly(True)
                field.setToolTip("Time channels keep their original names in H5.")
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
        self.saved_labels = QLabel()
        self.overwrite = QLabel()
        for label in (self.saved_labels, self.overwrite):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.error)
        role = QDialogButtonBox.ButtonRole.ActionRole
        self.forget_button = buttons.addButton("Forget for this file", role)
        self.forget_button.clicked.connect(lambda: self._choose("forget"))
        self.apply_button = buttons.addButton("Apply saved record", role)
        self.refresh_record()
        self.apply_button.clicked.connect(lambda: self._choose("apply"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(940, min(520, 215 + 48 * len(channels)))

    def show_pending(self, names, units):
        # On an ordinary reopen the plot shows the persisted record. Let
        # users revise the rejected values before they retry or discard them.
        self.pending_names = names
        self.pending_units = units
        for name, alias in names.items():
            if name in self.names:
                self.names[name].setText(alias or "")
        for name, row in units.items():
            if name in self.choices:
                self.choices[name].setCurrentText(row["unit"] if row else "(none)")
                self.gains[name].setText(str(row["gain"]) if row and row["gain"] != 1 else "1")

        self.pending_form = self._form_values()

    def _form_values(self):
        return ({k: field.text() for k, field in self.names.items()},
                {k: field.text() for k, field in self.gains.items()}, self.values())

    def retry_finished(self, ok):
        if self.retrying:
            self.retrying = False
            if ok and self.pending_form == self._form_values():
                self.reject()  # Already written, no second submission.

    def refresh_record(self):
        parent = self.parent()
        snapshot = getattr(parent, "_saved_record", {})
        rows = getattr(parent, "_record_rows", {})
        labels = [f"{name} → {row['display_name']}" for name, row in rows.items() if row["display_name"]]
        original = [f"{k} → {row['display_name'] or k}" for k, row in snapshot.items()
                    if row["display_name"] != rows.get(k, {}).get("display_name")]
        if original:
            labels.append("Apply restores: " + ", ".join(original))
        self.saved_labels.setText("Saved names: " + ", ".join(labels) if labels else "")
        self.saved_labels.setVisible(bool(labels))
        self.apply_button.setVisible(bool(snapshot))
        self.apply_button.setEnabled(not getattr(parent, "_snapshot_conflict", ""))
        overwritten = parent._overwritten_edits(self.channels) if snapshot else []
        self.overwrite.setText("Apply will overwrite edits to: " + ", ".join(overwritten) if overwritten else "")
        self.overwrite.setVisible(bool(overwritten))
        self.error.setText(getattr(parent, "_name_error", ""))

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
                if name not in self.pending_units:
                    continue
                row = self.pending_units[name]
                pending = (row["unit"], row["gain"]) if row else ("", None)
                if pending == (unit, info.gain):
                    continue
            changes[name] = calibration(text, unit) if unit else None
        return changes

    def _choose(self, action):
        if action == "apply":
            parent = self.parent()
            try:
                parent._validate_record_names(parent._snapshot_names(), applying=True)
            except ValueError as exc:
                self.error.setText(str(exc))
                return
            rejected = parent._rejected_fields()
            if rejected:
                buttons = QMessageBox.StandardButton
                answer = QMessageBox.question(self, "Apply saved record",
                                              "Apply the disk record and discard these unremembered edits?\n"
                                              + rejected, buttons.Yes | buttons.No, buttons.No)
                if answer != buttons.Yes:
                    return
        self.action = action
        super().accept()

    def name_changes(self):
        names = {k: v.text().strip() for k, v in self.names.items()}
        validate_names(names, getattr(self.parent(), "_reserved_channels", ()))
        changes = {k: v for k, v in names.items() if v != self.channels[k].display_name
                   or (k in self.pending_names and v != (self.pending_names[k] or ""))}
        check = getattr(self.parent(), "_validate_record_names", None)
        if check:
            try:
                check(changes)
            except ValueError:
                # A previously rejected name remains in the transaction.
                # Allow gain edits in this session but retry the whole file.
                if changes or not self.pending_names or not self.calibrations():
                    raise
        return changes

    def accept(self):
        self.retrying = False
        try:
            self.calibrations()
        except ValueError as exc:
            QMessageBox.warning(self, "Channel Calibration", str(exc))
            return
        try:
            self.name_changes()
        except ValueError as exc:
            self.error.setText(str(exc))
            if self.pending_form == self._form_values():
                # A replica may have removed the conflict since the last
                # attempt. Keep the invalid form open until it is confirmed.
                self.retrying = True
                self.parent().set_channel_calibration({})
            return
        super().accept()
