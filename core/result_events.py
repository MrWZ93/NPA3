"""npa-results/1 writer. Only the application entry point starts a session."""
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
import json
import logging
import math
import os
from pathlib import Path
import threading
from uuid import uuid4

from core import APP_STAGE
from core.version_info import current_version

logger = logging.getLogger(__name__)

MODULES = {
    "session": ["session.started", "session.ended"],
    "main": ["data.loaded", "data.processed", "data.reverted", "result.h5_saved"],
    "histogram": ["result.histogram_exported"],
    "state_label": ["result.state_label_exported"],
    "psd": ["result.psd_exported"],
    "fit": ["result.fit_exported"],
    "figure": ["result.figure_exported"],
    "spikes_workbench": ["result.workbench_events_exported", "result.workbench_records_exported",
                         "result.workbench_version_saved"],
    "spikes_classic": [],
}
_MODULE = {kind: module for module, kinds in MODULES.items() for kind in kinds}
_session = None
_start_dir = None


def _npa_identity():
    info = current_version()
    return dict(version=info.display, stage=APP_STAGE, commit=info.commit)


def capabilities():
    identity = _npa_identity()
    return dict(interface="npa-results", interface_version=1, npa_version=identity["version"],
                npa_stage=identity["stage"], commit=identity["commit"],
                launch_options=["--start-dir", "--title", "--event-dir"], modules=MODULES)


def _relative(path):
    if path and _start_dir:
        try:
            return str(Path(path).relative_to(_start_dir))
        except ValueError:
            pass
    return None


@dataclass(frozen=True)
class Source:
    """Small snapshot retained by analysis tools even after switching recordings."""
    path: str | None = None
    size: int | None = None
    sha256: str | None = None
    input_save_id: str | None = None
    inherited: dict | None = None
    previous_event: str | None = None
    saved: bool = False
    mtime_ns: int | None = None

    @property
    def stamp(self):
        if self.path and self.size is not None and self.mtime_ns is not None:
            return self.path, self.size, self.mtime_ns
        return None

    @classmethod
    def capture(cls, path, digest=None):
        if not path:
            return cls()
        path = os.path.realpath(path)
        try:
            stat = os.stat(path)
        except OSError:
            return cls(path, sha256=digest or None)
        return cls(path, stat.st_size, digest or None, mtime_ns=stat.st_mtime_ns)

    def origin(self):
        if self.saved:
            return self.inherited
        if not self.path or self.size is None:
            return None
        return dict(name=os.path.basename(self.path), size=self.size, sha256=self.sha256,
                    rel=_relative(self.path), path=self.path if _session else None)

    def fields(self):
        return dict(source=self.path, source_rel=_relative(self.path), source_sha256=self.sha256,
                    origin=self.origin(), input_save_id=self.input_save_id, previous_event=self.previous_event)


def h5_input(attrs):
    """A legacy NPA result without an origin is not itself a raw recording."""
    event_id = attrs.get("npa_event_id")
    saved = "npa_version" in attrs or "npa_origin" in attrs or event_id is not None
    try:
        origin = json.loads(attrs.get("npa_origin", "null"))
        if not isinstance(origin, dict) or not {"name", "size", "sha256"} <= origin.keys():
            origin = None
        json.dumps(origin, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        origin = None
    return dict(input_save_id=event_id if isinstance(event_id, str) else None,
                saved=saved, inherited=origin)


def h5_attributes(source):
    return {"npa_event_id": uuid4().hex, "npa_origin": json.dumps(source.origin(), allow_nan=False)}


def snapshot(context):
    source = getattr(context, "event_source", None)
    if source and source.path:
        return source
    return Source.capture(getattr(context, "source_path", None))


def channels(context, key=None):
    return [dict(key=str(k), name=info.display_name or str(k), unit=info.unit or None)
            for k, info in context.channels.items() if key is None or k == key]


_SKIP = object()


def parameters(value, depth=0):
    """Drop non-finite numbers, arrays and unsupported values, including nested ones."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else _SKIP
    if depth < 16:
        if isinstance(value, dict):
            return {k: item for k, v in value.items() if isinstance(k, str)
                    and (item := parameters(v, depth + 1)) is not _SKIP}
        if isinstance(value, (list, tuple)) and len(value) <= 128:
            return [item for v in value if (item := parameters(v, depth + 1)) is not _SKIP]
    return _SKIP


def chain(steps):
    return [dict(operation=getattr(s["operation"], "value", s["operation"]),
                 params=parameters(s["params"])) for s in steps]


def output(path, role=None, *, existed=None, directory=False):
    """Call before opening a target, or supply its pre-operation existence."""
    item = dict(path=os.fspath(path), kind="dir" if directory else "file",
                format="dir" if directory else Path(path).suffix[1:].lower(),
                overwrote=os.path.exists(path) if existed is None else existed)
    if role:
        item["role"] = role
    return item


def _finished_output(item):
    path = os.path.realpath(item["path"])
    if item["kind"] == "file" and item["format"] != "h5":
        # Exporters have already closed their streams. Flush before registration.
        with open(path, "r+b" if os.name == "nt" else "rb") as stream:
            os.fsync(stream.fileno())
    return dict(item, path=path, rel=_relative(path))


class _Session:
    def __init__(self, directory, title, notify):
        self.id = uuid4().hex
        self.path = Path(directory).absolute() / f"npa-{self.id}.jsonl"
        self.title = title
        self.notify = notify
        self.identity = _npa_identity()
        self.lock = threading.Lock()
        self.seq = 0
        self.started = False
        self.ended = False
        self.partial_line = False
        self.verified = {}  # Latest verified (stamp, digest) per resolved source path.

    def _backfill(self, source):
        if source.sha256 is not None or source.stamp is None:
            return source
        entry = self.verified.get(source.path)
        if entry and entry[0] == source.stamp == Source.capture(source.path).stamp:
            return replace(source, sha256=entry[1])
        return source

    def append(self, kind, label, event_id, source, fields):
        self.seq += 1
        row = dict(schema="npa-results/1", id=event_id, session_id=self.id, seq=self.seq,
                   time=datetime.now().astimezone().isoformat(timespec="microseconds"),
                   type=kind, module=_MODULE[kind], label=label, npa=self.identity)
        if source is not None:
            if callable(source):
                source = source()
            # Main uses the processor directly. Analysis tools retain earlier snapshots.
            if kind.startswith("result.") and kind != "result.h5_saved":
                source = self._backfill(source)
            row.update(source.fields())
        # Collect optional metadata inside the same failure boundary as disk I/O.
        row.update({k: value() if callable(value) else value for k, value in fields.items()})
        if "parameters" in row:
            row["parameters"] = parameters(row["parameters"])
        if kind.startswith("result."):
            row.setdefault("complete", True)
            row["outputs"] = [_finished_output(item) for item in row["outputs"]]
        data = (json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
        try:
            # Never truncate a short write. Separate the next valid row from its fragment.
            if self.partial_line:
                data = b"\n" + data
            written = os.write(fd, data)
            if written:
                self.partial_line = written < len(data)
            if written != len(data):
                raise OSError("Incomplete result event")
            # A failed sync cannot undo an append. Avoid duplicating session.started.
            if kind == "session.started":
                self.started = True
            os.fsync(fd)
        finally:
            os.close(fd)
        return event_id

    def write(self, kind, label, source, event_id, fields):
        with self.lock:
            if self.ended:
                return None
            try:
                if not self.started:
                    first = self.append("session.started", "Session started", uuid4().hex, None,
                                        dict(start_dir=_start_dir, title=self.title))
                    if kind == "session.started":
                        return first
                self.ended = kind == "session.ended"
                return self.append(kind, label, event_id or uuid4().hex, source, fields)
            except Exception as exc:
                if not self.started and kind != "session.started":
                    self.seq += 1  # The requested event also failed.
                logger.warning("Cannot register %s (%s)", kind, type(exc).__name__)
                notify, self.notify = self.notify, None
        if notify:
            try:
                notify("Result saved, but registering it for external tools failed")
            except Exception:
                logger.warning("Cannot display result registration warning")
        return None


def start(directory=None, start_dir=None, title="", notify=None):
    global _session, _start_dir
    _start_dir = os.path.realpath(start_dir) if start_dir else None
    _session = _Session(directory, title, notify) if directory else None
    return emit("session.started", "Session started")


def register_verified(stamp, digest):
    """Publish only successful main-window checks, scoped to the active session."""
    session = _session
    if session and stamp and digest:
        with session.lock:
            session.verified[stamp[0]] = (stamp, digest)


def enabled():
    return _session is not None


def stop():
    global _session, _start_dir
    emit("session.ended", "Session ended")
    _session = _start_dir = None


def emit(kind, label, source=None, *, event_id=None, **fields):
    """Return the registered ID or None. Source and fields can be zero-argument callbacks."""
    session = _session
    if session:
        return session.write(kind, label, source, event_id, fields)
    return None


def run_source(library, run_id):
    dataset = library.run_dataset(run_id)
    return Source.capture(library.last_known_path(dataset.fingerprint), dataset.fingerprint)


def records_source(path, counts):
    # A folder-wide bundle need not identify a single recording.
    if counts["datasets"] != 1:
        return Source()
    with open(path, encoding="utf-8") as stream:
        bundle = json.load(stream)
    entry, = bundle["datasets"]
    return Source.capture(os.path.join(bundle["folder"], entry["path"]), entry["fingerprint"])


@contextmanager
def workbench_csv(session, layer, path):
    target = output(path)
    yield
    if _session:
        emit("result.workbench_events_exported", "Export",
             lambda: Source.capture(session.path, session.dataset.fingerprint), outputs=[target],
             parameters=lambda: dict(run_id=layer.run_id, layer=layer.name, channel=session.channel_key))
