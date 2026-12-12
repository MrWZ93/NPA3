"""Compact, horizontally scrollable Process step and preset controls."""
from core.processing_ops import ProcessingOp
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                             QSizePolicy, QWidget)


# Short button text, established display name (also used in output filenames), dispatcher key.
OPERATIONS = (
    ("Trim", "Trim", ProcessingOp.TRIM),
    ("Low-pass", "Low-pass Filter", ProcessingOp.LOW_PASS),
    ("High-pass", "High-pass Filter", ProcessingOp.HIGH_PASS),
    ("Notch", "AC Notch Filter", ProcessingOp.AC_NOTCH),
    ("Combo", "Combo Filter (60Hz + 10kHz)", ProcessingOp.COMBO),
    ("Baseline", "Baseline Correction", ProcessingOp.BASELINE),
    ("Conductance", "Conductance", ProcessingOp.CONDUCTANCE),
)


def step_label(step):
    op, p = step["operation"], step["params"]
    name = next((label for label, _, key in OPERATIONS if key == op), op)
    if op == ProcessingOp.TRIM:
        if p.get("trim_mode") == "negative":
            name = "Delete" if p.get("negative_strategy") == "delete_shift" else "Fill"
        return f"{name} {p.get('start_time', 0):g}–{p.get('end_time', 10):g}s"
    if op in (ProcessingOp.LOW_PASS, ProcessingOp.HIGH_PASS):
        cutoff = p.get("cutoff_hz", 1000)
        frequency = f"{cutoff / 1000:g}kHz" if cutoff >= 1000 else f"{cutoff:g}Hz"
        return f"{'LP' if op == ProcessingOp.LOW_PASS else 'HP'} {frequency}"
    if op == ProcessingOp.AC_NOTCH:
        return f"Notch {p.get('power_frequency', 60)}Hz"
    if op == ProcessingOp.COMBO:
        parts = []
        if p.get("apply_hum_removal", True):
            parts.append(f"{p.get('power_frequency', 60)}Hz")
        if p.get("apply_lowpass", True):
            parts.append(f"{p.get('cutoff_hz', 10000):g}Hz")
        return "Combo " + (" + ".join(parts) if parts else "off")
    if op == ProcessingOp.BASELINE:
        return f"Baseline {p.get('correction_method', 'linear')}"
    if op == ProcessingOp.CONDUCTANCE:
        return f"Conductance {p.get('output_unit', 'nS')}"
    return name


class ChipRow(QScrollArea):
    remove_step = pyqtSignal(int)
    apply_preset = pyqtSignal(str)
    delete_preset = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("chipRow")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(32)
        self.viewport().setAutoFillBackground(False)
        scroll = self.horizontalScrollBar()
        scroll.rangeChanged.connect(lambda _, end: scroll.setValue(end))

    def populate(self, steps=(), presets=()):
        # Detach the old row and defer deletion until any click handler returns.
        content = QWidget()
        row = QHBoxLayout(content)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        for index, step in enumerate(steps):
            label = step_label(step)
            text = QLabel(label)
            text.setObjectName("stepLabel")
            chip, remove = self._chip(text, "removeStep", f"Remove {label}")
            chip.setToolTip(f"Step {index + 1} · {label}\n" +
                            "\n".join(f"{k.replace('_', ' ').capitalize()}: {v}"
                                      for k, v in step["params"].items()))
            remove.clicked.connect(lambda _, i=index: self.remove_step.emit(i))
            row.addWidget(chip)
        for name in presets:
            button = QPushButton(name.replace("&", "&&"))
            button.setObjectName("applyPreset")
            button.setToolTip(f"Replace the current steps with {name}")
            button.clicked.connect(lambda _, n=name: self.apply_preset.emit(n))
            chip, remove = self._chip(button, "deletePreset", f"Delete preset {name}")
            remove.clicked.connect(lambda _, n=name: self.delete_preset.emit(n))
            row.addWidget(chip)
        old = self.takeWidget()
        if old is not None:
            old.deleteLater()
        self.setWidget(content)
        content.setAutoFillBackground(False)
        self.setVisible(bool(steps or presets))

    @staticmethod
    def _chip(text, role, hint):
        chip = QFrame()
        chip.setObjectName("processChip")
        layout = QHBoxLayout(chip)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(text)
        remove = QPushButton("×")
        remove.setObjectName(role)
        remove.setAccessibleName(hint)
        remove.setToolTip(hint)
        layout.addWidget(remove)
        return chip, remove
