"""Small one-shot worker, following the PSD worker's QThread pattern.

The callable must only touch data, never widgets. Results are consumed by the
owner's queued finished slot after run has returned.
"""
from PyQt6.QtCore import QThread


class BackgroundJob(QThread):
    def __init__(self, work, parent=None):
        super().__init__(parent)
        self.work = work
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.work()
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
        finally:
            self.work = None
