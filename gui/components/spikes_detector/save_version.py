"""The user's named confirmation of a run, without changing algorithm provenance."""
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QPlainTextEdit, QVBoxLayout
from gui.styles import dialog_style


class SaveVersionDialog(QDialog):
    def __init__(self, run, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Save version")
        self.setStyleSheet(dialog_style())
        self.resize(460, 330)
        layout = QVBoxLayout(self)
        heading = QLabel("Save version")
        heading.setStyleSheet("font-size: 16px; font-weight: 600;")
        layout.addWidget(heading)
        layout.addWidget(QLabel("Name"))
        self.name = QLineEdit(run.saved_name or run.title)
        self.name.setMaxLength(80)
        layout.addWidget(self.name)
        layout.addWidget(QLabel("Note (optional)"))
        self.note = QPlainTextEdit(run.saved_note or "")
        layout.addWidget(self.note, 1)
        summary = QLabel("vs your corrections: " + run.check_text if run.check_text else "No corrections to compare yet.")
        summary.setWordWrap(True)
        layout.addWidget(summary)
        hint = QLabel("Confirms this result with your name and the time. The original run and its provenance are kept.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.name.textChanged.connect(lambda text: buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(bool(text.strip())))
        layout.addWidget(buttons)
