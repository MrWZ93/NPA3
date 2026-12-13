"""Keep optional cloud folder I/O off the GUI thread, serializing edits in order."""
from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from core.file_channels import FileChannelRecords


class ChannelRecords(QObject):
    finished = pyqtSignal()

    def __init__(self, parent, folder):
        super().__init__(parent)
        self._store = FileChannelRecords()
        self.warning = self._store.warning
        self.failed = False
        self.name_error = ""
        self._worker = ThreadPoolExecutor(max_workers=1)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._future = None
        self._folder = ""
        if folder:
            self.set_folder(folder)

    @property
    def busy(self):
        return self._future is not None

    def _submit(self, operation, *args, **kwargs):
        # Only the last result is needed. The executor finishes all previous
        # writes first, even if this window closes before the next timer tick.
        self._future = self._worker.submit(operation, *args, **kwargs)
        self._timer.start(25)

    def _poll(self):
        if not self._future.done():
            return
        self._timer.stop()
        try:
            self.failed = self._future.result() is False
            self.warning = self._store.warning
            self.name_error = self._store.name_error
        except Exception:
            self.failed = True
            self.warning = "Could not update channel records."
        self._future = None
        self.finished.emit()

    def set_folder(self, folder):
        self._folder = folder
        self._submit(self._store.set_folder, folder)

    def get(self, key):
        # The worker owns the mutable store until all pending edits finish.
        assert not self.busy
        return self._store.get(key)

    def update(self, key, names, changes, **options):
        if self._folder or self.busy:
            self._submit(self._store.update, key, names, changes, **options)
            return None
        ok = self._store.update(key, names, changes, **options)
        self.warning = self._store.warning
        self.name_error = self._store.name_error
        return ok
