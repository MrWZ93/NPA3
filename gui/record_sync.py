"""Serialize record changes, leaving only blocking replica I/O disposable."""
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, wait
from copy import copy
from dataclasses import dataclass
from functools import partial
from threading import Event, Thread

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from core.file_channels import FileChannelRecords


@dataclass
class RecordEdit:
    session: object
    filename: str
    names: dict
    changes: dict
    forget: set


def _replica_io(stop, operation, *args):
    """A blocked mount must not keep the process or the local queue alive."""
    if stop.is_set():
        raise OSError("Sync stopped")
    result = Future()

    def run():
        try:
            result.set_result(operation(*args))
        except Exception as exc:
            result.set_exception(exc)

    # This thread only owns a remote filesystem call, never the mutable store.
    Thread(target=run, daemon=True).start()
    while not stop.is_set():
        if wait([result], timeout=.05).done:
            return result.result()
    raise OSError("Sync stopped")


class ChannelRecords(QObject):
    finished = pyqtSignal(object)

    def __init__(self, parent, folder):
        super().__init__(parent)
        self._stop_sync = Event()
        self._store = FileChannelRecords(sync_io=partial(_replica_io, self._stop_sync))
        # _refresh replaces the entire files mapping on every operation.
        # Retain the last completed view for edits to another file mid-sync.
        self._snapshot = copy(self._store)
        self.warning = self._store.warning
        self.failed = False
        self.name_error = ""
        self._worker = ThreadPoolExecutor(max_workers=1)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._future = None
        self._queue = deque()
        self._folder = ""
        if folder:
            self.set_folder(folder)

    @property
    def busy(self):
        return bool(self._queue)

    @property
    def pending_files(self):
        return sorted({edit.filename for edit, *_ in self._queue if edit})

    def finish_locally(self):
        self._stop_sync.set()

    def _submit(self, edit, operation, *args, **kwargs):
        self._queue.append((edit, operation, args, kwargs))
        self._start_next()

    def _start_next(self):
        if self._queue and self._future is None:
            _, operation, args, kwargs = self._queue[0]
            self._future = self._worker.submit(operation, *args, **kwargs)
            self._timer.start(25)

    def _poll(self):
        if not self._future.done():
            return
        self._timer.stop()
        try:
            self.failed = self._future.result() is False
            self._snapshot = copy(self._store)
            self.warning = self._store.warning
            self.name_error = self._store.name_error
        except Exception:
            self.failed = True
            self.name_error = ""
            self.warning = "Could not update channel records."
        self._future = None
        edit, *_ = self._queue.popleft()
        # Deliver the result and read its snapshot before another request can
        # mutate the store or clear the error.
        self.finished.emit(edit)
        self._start_next()

    def set_folder(self, folder):
        self._folder = folder
        self._submit(None, self._store.set_folder, folder)

    def get(self, key):
        return self._snapshot.get(key)

    def update(self, key, names, changes, *, edit=None, **options):
        if self._folder or self.busy:
            self._submit(edit, self._store.update, key, names, changes, **options)
            return None
        ok = self._store.update(key, names, changes, **options)
        self._snapshot = copy(self._store)
        self.warning = self._store.warning
        self.name_error = self._store.name_error
        return ok
