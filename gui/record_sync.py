"""Serialize record changes, leaving only blocking replica I/O disposable."""
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, wait
from copy import copy
from dataclasses import dataclass, field
from functools import partial
from itertools import count
from threading import Event, Thread

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from core.file_channels import FileChannelRecords, compose_record, record_names


@dataclass(frozen=True)
class _Field:
    sequence: int
    value: object
    restore: bool


_sequence = count()


class PendingFields:
    """GUI-owned. A later edit replaces only its own group, even on ABA."""

    def __init__(self):
        self.fields = {}

    def __bool__(self):
        return bool(self.fields)

    def edit(self, names, changes, forget=(), restore=False):
        for name in forget:
            self.fields.pop((name, "name"), None)
            self.fields.pop((name, "gain/unit"), None)
            self.fields[name, "forget"] = _Field(next(_sequence), None, False)
        for name, alias in names.items():
            self.fields[name, "name"] = _Field(next(_sequence), alias, restore)
        for name, row in changes.items():
            value = (row["gain"], row["unit"]) if row else None
            self.fields[name, "gain/unit"] = _Field(next(_sequence), value, restore)

    def values(self):
        names, units, forget = {}, {}, set()
        for (name, group), field in self.fields.items():
            if group == "forget":
                forget.add(name)
            elif group == "name":
                names[name] = field.value
            else:
                units[name] = dict(gain=field.value[0], unit=field.value[1]) if field.value else None
        return names, units, forget

    def acknowledge(self, snapshot):
        for key, field in snapshot.items():
            current = self.fields.get(key)
            if current and current.sequence == field.sequence:
                del self.fields[key]

    def describe(self):
        groups = {}
        for name, group in sorted(self.fields):
            groups.setdefault(name, []).append(group)
        return ", ".join(f"{name} ({', '.join(parts)})" for name, parts in groups.items())


@dataclass
class FileState:
    filename: str
    pending: PendingFields = field(default_factory=PendingFields)
    originals: set = field(default_factory=set)
    embedded: dict = field(default_factory=dict)
    error: str = ""
    conflict: str = ""
    known_names: dict = field(default_factory=dict)

    def notice(self):
        if not self.error:
            return ""
        message = f"Not remembered for this file: {self.pending.describe()} — {self.error}"
        if self.conflict:
            return message + " Rename in Channel Calibration to keep it."
        return message + " File edits could not be saved."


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
    submitted = pyqtSignal(object)
    finished = pyqtSignal(object)

    def __init__(self, parent, folder):
        super().__init__(parent)
        self._stop_sync = Event()
        self._store = FileChannelRecords(sync_io=partial(_replica_io, self._stop_sync))
        # _refresh replaces the entire files mapping on every operation.
        # Retain the last completed view for edits to another file mid-sync.
        self._snapshot = copy(self._store)
        self.warning = self._store.warning
        self._states = {}
        self._worker = ThreadPoolExecutor(max_workers=1)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._future = None
        self._queue = deque()
        if folder:
            self.set_folder(folder)

    @property
    def busy(self):
        return self._future is not None or bool(self._queue)

    @property
    def pending_files(self):
        return sorted(state.filename for state in self._states.values() if state.pending)

    def pending_descriptions(self):
        return [f"{state.filename} — {state.pending.describe()}" +
                (f" (not remembered: {state.error})" if state.error else "")
                for state in self._states.values() if state.pending]

    def finish_locally(self):
        self._stop_sync.set()

    def state(self, key):
        return self._states.get(key)

    def get(self, key):
        """Effective preferences, excluding history and revision-only changes."""
        state = self.state(key)
        edits = state.pending.values() if state and not state.error else ({}, {}, ())
        rows = compose_record(self._snapshot.get(key), *edits)
        return {k: row for k, row in rows.items() if any(v is not None for v in row.values())}

    def queued(self, key):
        return key in self._queue

    def set_folder(self, folder):
        self._queue.append(partial(self._store.set_folder, folder))
        self._start_next()

    def update(self, key, names, changes, *, filename="", forget=(), restore=False,
               originals=(), embedded=None):
        state = self._states.setdefault(key, FileState(filename))
        state.filename = filename
        state.originals = set(originals)
        state.embedded = dict(embedded or {})
        state.pending.edit(names, changes, forget, restore)
        if not state.pending:
            return True
        self.submitted.emit(key)
        if key not in self._queue:
            self._queue.append(key)
        return self._start_next()

    def _start_next(self):
        if self._future is not None or not self._queue:
            return
        request = self._queue.popleft()
        if callable(request):
            self._active = None, {}
            operation = request
        else:
            # Only the identifier was queued. Freeze the latest values here
            # on the GUI thread, after processing the previous acknowledgement.
            state = self._states[request]
            snapshot = state.pending.fields.copy()
            self._active = request, snapshot
            names, units, forget = state.pending.values()
            offline_names = {k: v for k, v in state.known_names.items() if k not in forget}
            offline_names.update(names)
            operation = partial(self._store.update, request, names, units, forget=forget,
                                offline_names=offline_names if state.known_names else None,
                                originals=state.originals, embedded=state.embedded,
                                restore=any(f.restore for f in snapshot.values()))
            if self._store.sync is None:
                return self._complete(operation)
        self._future = self._worker.submit(operation)
        self._timer.start(25)

    def _poll(self):
        if self._future.done():
            self._timer.stop()
            self._complete(self._future.result)

    def _complete(self, get_result):
        key, snapshot = self._active
        try:
            ok = get_result() is not False
            self._snapshot = copy(self._store)
            self.warning = self._store.warning
            conflict = self._store.name_error
        except Exception:
            ok, conflict = False, ""
            self.warning = "Could not update channel records."
        self._future = self._active = None
        if key is not None:
            state = self._states[key]
            if conflict and self._store.sync_available:
                state.known_names = record_names(self._snapshot.get(key))
            state.conflict = conflict
            state.error = "" if ok else conflict or self.warning or "Record update failed."
            if ok:
                state.pending.acknowledge(snapshot)
                if not state.pending:
                    # An unchanged OK may have requested a retry in flight.
                    if key in self._queue:
                        self._queue.remove(key)
                    del self._states[key]
                elif key not in self._queue:
                    self._queue.append(key)
        # Even a superseded request may have merged another file's rows.
        self.finished.emit(key)
        self._start_next()
        return ok
