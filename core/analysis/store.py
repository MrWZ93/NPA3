"""SQLite analysis library (design doc 4.3-4.5): one file for all datasets, append-only runs."""
import base64
import json
import os
import secrets
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

import numpy as np

from . import lda_file
from .fingerprint import file_sha256
from .model import Dataset, Event, Layer, Run

SCHEMA_VERSION = 3
DEFAULT_DIRECTORY = os.path.join("~", ".npa", "analysis")
REVIEW_SELECTIONS = ("exploratory", "systematic", "complete")     # 挑可疑处 / 按规则抽 / 全部（设计规则 7）
REVIEW_SCOPES = ("events_only", "including_gaps")                 # 只看已识别的事件 / 连空白处一起看
RUN_STATUSES = ("draft", "confirmed", "archived")

_SCHEMA_V1 = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE dataset (
    id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, file_type TEXT NOT NULL,
    byte_size INTEGER, n_samples INTEGER NOT NULL, sample_rate_hz REAL NOT NULL,
    channels_json TEXT NOT NULL, time_base_json TEXT NOT NULL, source_fingerprint TEXT,
    source_offset_samples INTEGER, metadata_json TEXT NOT NULL, first_seen_at TEXT);
CREATE TABLE dataset_location (
    id INTEGER PRIMARY KEY, dataset_id INTEGER NOT NULL REFERENCES dataset(id),
    path TEXT NOT NULL UNIQUE, byte_size INTEGER, mtime_ns INTEGER, last_seen_at TEXT);
CREATE TABLE code_snapshot (sha256 TEXT PRIMARY KEY, entry TEXT, files_json TEXT NOT NULL, created_at TEXT);
CREATE TABLE code_file (sha256 TEXT PRIMARY KEY, content BLOB NOT NULL);
CREATE TABLE run (
    id TEXT PRIMARY KEY, dataset_id INTEGER NOT NULL REFERENCES dataset(id), title TEXT NOT NULL,
    input_start_sample INTEGER NOT NULL, input_end_sample INTEGER NOT NULL, channels_json TEXT NOT NULL,
    code_sha256 TEXT REFERENCES code_snapshot(sha256), params_json TEXT NOT NULL, overrides_json TEXT,
    env_json TEXT, execution_mode TEXT NOT NULL, actor_kind TEXT NOT NULL, actor_name TEXT NOT NULL,
    ingest_channel TEXT NOT NULL, executed_at TEXT, created_at TEXT NOT NULL,
    based_on_run_id TEXT REFERENCES run(id), reproducible INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft', confirmed_by TEXT, confirmed_at TEXT, note_json TEXT,
    manifest_sha256 TEXT NOT NULL, UNIQUE (dataset_id, manifest_sha256));
CREATE TABLE layer (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES run(id), name TEXT NOT NULL,
    storage TEXT NOT NULL, kind TEXT NOT NULL, channel TEXT, unit TEXT,
    event_parent_layer_id TEXT REFERENCES layer(id), stale INTEGER NOT NULL DEFAULT 0,
    array_file TEXT, array_sha256 TEXT, summary_json TEXT NOT NULL, UNIQUE (run_id, name));
CREATE TABLE layer_dependency (
    layer_id TEXT NOT NULL REFERENCES layer(id), depends_on_layer_id TEXT NOT NULL REFERENCES layer(id),
    PRIMARY KEY (layer_id, depends_on_layer_id));
CREATE TABLE event (
    id INTEGER PRIMARY KEY, layer_id TEXT NOT NULL REFERENCES layer(id), ordinal INTEGER NOT NULL,
    start_sample INTEGER NOT NULL, end_sample INTEGER NOT NULL, label TEXT,
    features_json TEXT NOT NULL, rationale_json TEXT, parent_event_id INTEGER REFERENCES event(id),
    source_key TEXT, UNIQUE (layer_id, ordinal));
CREATE INDEX event_layer_start ON event (layer_id, start_sample);
CREATE INDEX event_layer_end ON event (layer_id, end_sample);
CREATE INDEX event_parent ON event (parent_event_id);
"""


# 第 2 版（第 2 期设计文档第 5 节）：修正和审核区间。只加表，不动已有数据。
_SCHEMA_V2 = """
CREATE TABLE correction (
    id INTEGER PRIMARY KEY, dataset_id INTEGER NOT NULL REFERENCES dataset(id), layer_kind TEXT NOT NULL,
    start_sample INTEGER NOT NULL, end_sample INTEGER NOT NULL, asserted_events_json TEXT,
    action TEXT NOT NULL, before_json TEXT, target_run_id TEXT REFERENCES run(id), reason TEXT,
    actor_name TEXT NOT NULL, created_at TEXT NOT NULL, superseded_by INTEGER REFERENCES correction(id),
    status TEXT NOT NULL DEFAULT 'active');
CREATE INDEX correction_lookup ON correction (dataset_id, layer_kind, status, start_sample);
CREATE TABLE review_region (
    id INTEGER PRIMARY KEY, dataset_id INTEGER NOT NULL REFERENCES dataset(id), layer_kind TEXT NOT NULL,
    start_sample INTEGER NOT NULL, end_sample INTEGER NOT NULL, selection TEXT NOT NULL, scope TEXT NOT NULL,
    target_run_id TEXT REFERENCES run(id), actor_name TEXT NOT NULL, created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active', retracted_at TEXT);
CREATE INDEX review_lookup ON review_region (dataset_id, layer_kind, status, start_sample);
"""
_SCHEMA_V3 = "ALTER TABLE run ADD COLUMN saved_name TEXT; ALTER TABLE run ADD COLUMN saved_note TEXT;"
_MIGRATIONS = {2: _SCHEMA_V2, 3: _SCHEMA_V3}


class UnsupportedDataset(Exception):
    """The file is not a dataset type this phase can register (only LDA TDMS)."""


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def new_id(prefix):
    return f"{prefix}_{secrets.token_hex(8)}"


def library_directory(directory=None):
    return os.path.abspath(os.path.expanduser(directory or os.environ.get("NPA_LIBRARY_DIR") or DEFAULT_DIRECTORY))


def _dumps(value):
    return json.dumps(value, ensure_ascii=False)


def _loads(text, default=None):
    return default if text is None else json.loads(text)


def encode_cursor(ordinal):
    return base64.urlsafe_b64encode(f"o:{int(ordinal)}".encode()).decode()


def decode_cursor(cursor):
    try:
        kind, _, value = base64.urlsafe_b64decode(str(cursor).encode()).decode().partition(":")
        if kind != "o":
            raise ValueError
        return int(value)
    except Exception:
        raise ValueError("Invalid cursor") from None


class Library:
    def __init__(self, directory=None):
        self.directory = library_directory(directory)
        self.arrays_dir = os.path.join(self.directory, "arrays")
        os.makedirs(self.arrays_dir, exist_ok=True)
        self.path = os.path.join(self.directory, "library.sqlite")
        self._local = threading.local()
        self._write_lock = threading.RLock()
        self._connections = []
        self._migrate()

    # ------------------------------------------------------------ connections
    def _conn(self):
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            self._local.conn = conn
            with self._write_lock:
                self._connections.append(conn)
        return conn

    def close(self):
        with self._write_lock:
            for conn in self._connections:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            self._connections.clear()
        self._local = threading.local()

    def _migrate(self):
        conn = self._conn()
        with self._write_lock:
            has_meta = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
            if not has_meta:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    for statement in _SCHEMA_V1.split(";"):
                        if statement.strip():
                            conn.execute(statement)
                    conn.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", [
                        ("schema_version", "1"), ("library_id", secrets.token_hex(16)),
                        ("created_at", now_iso())])
                    conn.execute("COMMIT")
                except Exception:
                    conn.execute("ROLLBACK")
                    raise
            version = int(self.meta("schema_version"))
            if version > SCHEMA_VERSION:
                raise RuntimeError(f"Library schema {version} is newer than this program supports ({SCHEMA_VERSION})")
            if version < SCHEMA_VERSION and has_meta:
                self._backup(version)                    # 升级已有的库之前留一份
            while version < SCHEMA_VERSION:
                version += 1
                conn.execute("BEGIN IMMEDIATE")
                try:
                    for statement in _MIGRATIONS[version].split(";"):
                        if statement.strip():
                            conn.execute(statement)
                    conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (str(version),))
                    conn.execute("COMMIT")
                except Exception:
                    conn.execute("ROLLBACK")
                    raise

    def _backup(self, version):
        """A consistent copy of the library file next to it, made once before a schema upgrade."""
        target = f"{self.path}.v{version}.bak"
        if not os.path.exists(target):
            self._conn().execute("VACUUM INTO ?", (target,))
        return target

    def meta(self, key):
        row = self._conn().execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    @property
    def library_id(self):
        return self.meta("library_id")

    # ------------------------------------------------------------ datasets
    @staticmethod
    def _dataset(row):
        if row is None:
            return None
        return Dataset(id=row["id"], fingerprint=row["fingerprint"], file_type=row["file_type"],
                       byte_size=row["byte_size"], n_samples=row["n_samples"],
                       sample_rate_hz=row["sample_rate_hz"], channels=_loads(row["channels_json"], []),
                       time_base=_loads(row["time_base_json"], {}), metadata=_loads(row["metadata_json"], {}),
                       source_fingerprint=row["source_fingerprint"],
                       source_offset_samples=row["source_offset_samples"], first_seen_at=row["first_seen_at"])

    def get_dataset(self, fingerprint):
        return self._dataset(self._conn().execute(
            "SELECT * FROM dataset WHERE fingerprint = ?", (fingerprint,)).fetchone())

    def _dataset_by_id(self, dataset_id):
        return self._dataset(self._conn().execute("SELECT * FROM dataset WHERE id = ?", (dataset_id,)).fetchone())

    def cached_fingerprint(self, path):
        """Fingerprint recorded for this path if its size and mtime are unchanged, else None."""
        path = os.path.abspath(path)
        try:
            stat = os.stat(path)
        except OSError:
            return None
        row = self._conn().execute(
            "SELECT d.fingerprint FROM dataset_location l JOIN dataset d ON d.id = l.dataset_id "
            "WHERE l.path = ? AND l.byte_size = ? AND l.mtime_ns = ?",
            (path, stat.st_size, stat.st_mtime_ns)).fetchone()
        return row["fingerprint"] if row else None

    def probe(self, path):
        """(fingerprint, info) of a file without writing anything to the library."""
        path = os.path.abspath(path)
        if not lda_file.is_lda_tdms(path):
            raise UnsupportedDataset(f"Only LDA-Studio/1 TDMS recordings can be registered: {path}")
        return self.cached_fingerprint(path) or file_sha256(path), lda_file.read_info(path)

    def register_dataset(self, path):
        """Register (or re-locate) the dataset stored in `path` and return it."""
        path = os.path.abspath(path)
        cached = self.cached_fingerprint(path)
        if cached:
            self._touch_location(path)
            return self.get_dataset(cached)
        fingerprint, info = self.probe(path)
        stat = os.stat(path)
        conn = self._conn()
        with self._write_lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT id FROM dataset WHERE fingerprint = ?", (fingerprint,)).fetchone()
                if row is None:
                    cursor = conn.execute(
                        "INSERT INTO dataset (fingerprint, file_type, byte_size, n_samples, sample_rate_hz, "
                        "channels_json, time_base_json, metadata_json, first_seen_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (fingerprint, info["file_type"], info["byte_size"], info["n_samples"],
                         info["sample_rate_hz"], _dumps(info["channels"]), _dumps(info["time_base"]),
                         _dumps(info["metadata"]), now_iso()))
                    dataset_id = cursor.lastrowid
                else:
                    dataset_id = row["id"]
                conn.execute(
                    "INSERT INTO dataset_location (dataset_id, path, byte_size, mtime_ns, last_seen_at) "
                    "VALUES (?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET dataset_id = excluded.dataset_id, "
                    "byte_size = excluded.byte_size, mtime_ns = excluded.mtime_ns, last_seen_at = excluded.last_seen_at",
                    (dataset_id, path, stat.st_size, stat.st_mtime_ns, now_iso()))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return self.get_dataset(fingerprint)

    def _touch_location(self, path):
        with self._write_lock:
            self._conn().execute("UPDATE dataset_location SET last_seen_at = ? WHERE path = ?", (now_iso(), path))

    def dataset_path(self, fingerprint):
        """Most recently seen path whose file still exists unchanged, else None."""
        rows = self._conn().execute(
            "SELECT l.path, l.byte_size, l.mtime_ns FROM dataset_location l JOIN dataset d ON d.id = l.dataset_id "
            "WHERE d.fingerprint = ? ORDER BY l.last_seen_at DESC, l.id DESC", (fingerprint,)).fetchall()
        for row in rows:
            try:
                stat = os.stat(row["path"])
            except OSError:
                continue
            if stat.st_size == row["byte_size"] and stat.st_mtime_ns == row["mtime_ns"]:
                return row["path"]
        return None

    def last_known_path(self, fingerprint):
        row = self._conn().execute(
            "SELECT l.path FROM dataset_location l JOIN dataset d ON d.id = l.dataset_id "
            "WHERE d.fingerprint = ? ORDER BY l.last_seen_at DESC, l.id DESC LIMIT 1", (fingerprint,)).fetchone()
        return row["path"] if row else None

    # ------------------------------------------------------------ runs and layers
    def _layer(self, row):
        depends = [r["depends_on_layer_id"] for r in self._conn().execute(
            "SELECT depends_on_layer_id FROM layer_dependency WHERE layer_id = ? ORDER BY rowid", (row["id"],))]
        return Layer(id=row["id"], run_id=row["run_id"], name=row["name"], storage=row["storage"],
                     kind=row["kind"], channel=row["channel"], unit=row["unit"],
                     event_parent_layer_id=row["event_parent_layer_id"], stale=bool(row["stale"]),
                     array_file=row["array_file"], array_sha256=row["array_sha256"],
                     summary=_loads(row["summary_json"], {}), depends_on=depends)

    def _run(self, row):
        layers = [self._layer(r) for r in self._conn().execute(
            "SELECT * FROM layer WHERE run_id = ? ORDER BY rowid", (row["id"],))]
        return Run(id=row["id"], dataset_id=row["dataset_id"], title=row["title"],
                   input_start_sample=row["input_start_sample"], input_end_sample=row["input_end_sample"],
                   channels=_loads(row["channels_json"], []), code_sha256=row["code_sha256"],
                   params=_loads(row["params_json"], {}), overrides=_loads(row["overrides_json"]),
                   env=_loads(row["env_json"]), execution_mode=row["execution_mode"],
                   actor_kind=row["actor_kind"], actor_name=row["actor_name"],
                   ingest_channel=row["ingest_channel"], executed_at=row["executed_at"],
                   created_at=row["created_at"], based_on_run_id=row["based_on_run_id"],
                   reproducible=bool(row["reproducible"]), status=row["status"],
                   confirmed_by=row["confirmed_by"], confirmed_at=row["confirmed_at"],
                   note=_loads(row["note_json"]), manifest_sha256=row["manifest_sha256"], layers=layers,
                   saved_name=row["saved_name"], saved_note=row["saved_note"])

    def get_run(self, run_id):
        row = self._conn().execute("SELECT * FROM run WHERE id = ?", (run_id,)).fetchone()
        return self._run(row) if row else None

    def find_run(self, dataset_id, manifest_sha256):
        row = self._conn().execute("SELECT * FROM run WHERE dataset_id = ? AND manifest_sha256 = ?",
                                   (dataset_id, manifest_sha256)).fetchone()
        return self._run(row) if row else None

    def list_runs(self, fingerprint):
        dataset = self.get_dataset(fingerprint)
        if dataset is None:
            return []
        rows = self._conn().execute(
            "SELECT * FROM run WHERE dataset_id = ? ORDER BY created_at DESC, rowid DESC", (dataset.id,)).fetchall()
        return [self._run(row) for row in rows]

    def get_layer(self, layer_id):
        row = self._conn().execute("SELECT * FROM layer WHERE id = ?", (layer_id,)).fetchone()
        return self._layer(row) if row else None

    def layer_dataset(self, layer_id):
        row = self._conn().execute(
            "SELECT r.dataset_id FROM layer l JOIN run r ON r.id = l.run_id WHERE l.id = ?", (layer_id,)).fetchone()
        return self._dataset_by_id(row["dataset_id"]) if row else None

    def run_dataset(self, run_id):
        row = self._conn().execute("SELECT dataset_id FROM run WHERE id = ?", (run_id,)).fetchone()
        return self._dataset_by_id(row["dataset_id"]) if row else None

    def get_code(self, snapshot_sha256):
        """{"entry": ..., "files": {path: text}} of a code snapshot, or None."""
        row = self._conn().execute("SELECT * FROM code_snapshot WHERE sha256 = ?", (snapshot_sha256,)).fetchone()
        if row is None:
            return None
        files = {}
        for item in _loads(row["files_json"], []):
            blob = self._conn().execute("SELECT content FROM code_file WHERE sha256 = ?", (item["sha256"],)).fetchone()
            files[item["path"]] = bytes(blob["content"]).decode("utf-8")
        return {"entry": row["entry"], "files": files}

    def add_run(self, dataset_id, run, code, layers):
        """Insert one run with its layers and events in a single transaction.

        run: dict of run columns (without id / created_at / status). code: None or
        {"sha256", "entry", "files": [{"path", "sha256", "bytes", "content"}]}.
        layers: list of dicts in dependency order with keys name, storage, kind, channel, unit,
        depends_on (names), depends_on_existing (ids), event_parent (name), summary, and either
        events (list of dicts: start_sample, end_sample, label, features, rationale, key, parent_key)
        or array_source (path) + array_sha256.
        Returns (run_id, {layer name: layer id}).
        """
        conn = self._conn()
        run_id = new_id("R")
        layer_ids = {layer["name"]: new_id("L") for layer in layers}
        copied = []
        with self._write_lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                code_sha = None
                if code:
                    code_sha = code["sha256"]
                    conn.executemany("INSERT OR IGNORE INTO code_file (sha256, content) VALUES (?, ?)",
                                     [(f["sha256"], f["content"]) for f in code["files"]])
                    conn.execute(
                        "INSERT OR IGNORE INTO code_snapshot (sha256, entry, files_json, created_at) VALUES (?,?,?,?)",
                        (code_sha, code.get("entry"),
                         _dumps([{"path": f["path"], "sha256": f["sha256"], "bytes": f["bytes"]} for f in code["files"]]),
                         now_iso()))
                conn.execute(
                    "INSERT INTO run (id, dataset_id, title, input_start_sample, input_end_sample, channels_json, "
                    "code_sha256, params_json, overrides_json, env_json, execution_mode, actor_kind, actor_name, "
                    "ingest_channel, executed_at, created_at, based_on_run_id, reproducible, status, note_json, "
                    "manifest_sha256) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'draft',?,?)",
                    (run_id, dataset_id, run["title"], run["input_start_sample"], run["input_end_sample"],
                     _dumps(run["channels"]), code_sha, _dumps(run.get("params") or {}),
                     None if run.get("overrides") is None else _dumps(run["overrides"]),
                     None if run.get("env") is None else _dumps(run["env"]), run["execution_mode"],
                     run["actor_kind"], run["actor_name"], run["ingest_channel"], run.get("executed_at"),
                     now_iso(), run.get("based_on_run_id"), int(bool(run["reproducible"])),
                     None if run.get("note") is None else _dumps(run["note"]), run["manifest_sha256"]))
                key_to_event = {}
                for layer in layers:
                    layer_id = layer_ids[layer["name"]]
                    array_file = None
                    if layer["storage"] == "array":
                        array_file = os.path.join("arrays", f"{layer_id}.npz")
                        target = os.path.join(self.directory, array_file)
                        shutil.copyfile(layer["array_source"], target)
                        copied.append(target)
                    parent_name = layer.get("event_parent")
                    conn.execute(
                        "INSERT INTO layer (id, run_id, name, storage, kind, channel, unit, event_parent_layer_id, "
                        "array_file, array_sha256, summary_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (layer_id, run_id, layer["name"], layer["storage"], layer["kind"], layer.get("channel"),
                         layer.get("unit"), layer_ids[parent_name] if parent_name else None, array_file,
                         layer.get("array_sha256"), _dumps(layer.get("summary") or {})))
                    for name in layer.get("depends_on") or []:
                        conn.execute("INSERT INTO layer_dependency VALUES (?, ?)", (layer_id, layer_ids[name]))
                    for existing in layer.get("depends_on_existing") or []:
                        conn.execute("INSERT OR IGNORE INTO layer_dependency VALUES (?, ?)", (layer_id, existing))
                    if layer["storage"] != "interval":
                        continue
                    parents = key_to_event.get(parent_name, {}) if parent_name else {}
                    keys = {}
                    for ordinal, event in enumerate(layer["events"]):
                        parent_key = event.get("parent_key")
                        cursor = conn.execute(
                            "INSERT INTO event (layer_id, ordinal, start_sample, end_sample, label, features_json, "
                            "rationale_json, parent_event_id, source_key) VALUES (?,?,?,?,?,?,?,?,?)",
                            (layer_id, ordinal, event["start_sample"], event["end_sample"], event.get("label"),
                             _dumps(event.get("features") or {}),
                             None if event.get("rationale") is None else _dumps(event["rationale"]),
                             parents.get(parent_key) if parent_key else None, event.get("key")))
                        if event.get("key"):
                            keys[event["key"]] = cursor.lastrowid
                    key_to_event[layer["name"]] = keys
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                for target in copied:
                    try:
                        os.remove(target)
                    except OSError:
                        pass
                raise
        return run_id, layer_ids

    # ------------------------------------------------------------ events
    @staticmethod
    def _event(row, fields=None):
        features = _loads(row["features_json"], {})
        if fields is not None:
            features = {name: features.get(name) for name in fields}
        return Event(id=row["id"], layer_id=row["layer_id"], ordinal=row["ordinal"],
                     start_sample=row["start_sample"], end_sample=row["end_sample"], label=row["label"],
                     features=features, rationale=_loads(row["rationale_json"]),
                     parent_event_id=row["parent_event_id"], source_key=row["source_key"])

    def query_events(self, layer_id, start=None, end=None, labels=None, fields=None, limit=200, cursor=None):
        """-> (total matching, events ordered by ordinal, next cursor or None)."""
        where, args = ["layer_id = ?"], [layer_id]
        if end is not None:
            where.append("start_sample < ?")
            args.append(int(end))
        if start is not None:
            where.append("end_sample > ?")
            args.append(int(start))
        if labels:
            where.append("label IN (%s)" % ",".join("?" * len(labels)))
            args += list(labels)
        clause = " AND ".join(where)
        conn = self._conn()
        total = conn.execute(f"SELECT COUNT(*) AS n FROM event WHERE {clause}", args).fetchone()["n"]
        page_args = list(args)
        if cursor is not None:
            clause += " AND ordinal > ?"
            page_args.append(decode_cursor(cursor))
        rows = conn.execute(f"SELECT * FROM event WHERE {clause} ORDER BY ordinal LIMIT ?",
                            page_args + [int(limit) + 1]).fetchall()
        more = len(rows) > limit
        rows = rows[:limit]
        events = [self._event(row, fields if fields is not None else []) for row in rows]
        return total, events, (encode_cursor(rows[-1]["ordinal"]) if more and rows else None)

    def get_event(self, event_id):
        row = self._conn().execute("SELECT * FROM event WHERE id = ?", (event_id,)).fetchone()
        return self._event(row) if row else None

    def event_children(self, event_id, limit=200):
        rows = self._conn().execute(
            "SELECT * FROM event WHERE parent_event_id = ? ORDER BY layer_id, ordinal LIMIT ?",
            (event_id, int(limit) + 1)).fetchall()
        return [self._event(row, []) for row in rows[:limit]], len(rows) > limit

    def layer_intervals(self, layer_id):
        """(start, end, label code, label table, event id) arrays of an interval layer, by ordinal."""
        rows = self._conn().execute(
            "SELECT id, start_sample, end_sample, label FROM event WHERE layer_id = ? ORDER BY ordinal",
            (layer_id,)).fetchall()
        table, codes = [], {}
        label_code = np.empty(len(rows), dtype=np.int32)
        for i, row in enumerate(rows):
            label = row["label"]
            if label is None:
                label_code[i] = -1
                continue
            if label not in codes:
                codes[label] = len(table)
                table.append(label)
            label_code[i] = codes[label]
        return (np.fromiter((r["start_sample"] for r in rows), dtype=np.int64, count=len(rows)),
                np.fromiter((r["end_sample"] for r in rows), dtype=np.int64, count=len(rows)),
                label_code, table,
                np.fromiter((r["id"] for r in rows), dtype=np.int64, count=len(rows)))

    def layer_features(self, layer_id):
        """(feature dicts, source keys) of every event of an interval layer, by ordinal."""
        rows = self._conn().execute(
            "SELECT features_json, source_key FROM event WHERE layer_id = ? ORDER BY ordinal", (layer_id,)).fetchall()
        return [_loads(row["features_json"], {}) for row in rows], [row["source_key"] for row in rows]

    def layer_array(self, layer_id):
        """[(start_sample, step, values), ...] segments of an array layer."""
        layer = self.get_layer(layer_id)
        if layer is None or layer.storage != "array" or not layer.array_file:
            return []
        with np.load(os.path.join(self.directory, layer.array_file), allow_pickle=False) as data:
            starts, steps = data["start_sample"], data["step"]
            return [(int(starts[k]), int(steps[k]), np.array(data[f"values_{k}"])) for k in range(len(starts))]

    # ------------------------------------------------------------ corrections (phase 2)
    @staticmethod
    def _correction(row):
        events = _loads(row["asserted_events_json"])
        if events is not None:
            events = [(int(e["start_sample"]), int(e["end_sample"]), e.get("label"), bool(e.get("exact", False)))
                      for e in events]
        return {"id": row["id"], "dataset_id": row["dataset_id"], "layer_kind": row["layer_kind"],
                "start_sample": row["start_sample"], "end_sample": row["end_sample"], "events": events,
                "action": row["action"], "before": _loads(row["before_json"], {}),
                "target_run_id": row["target_run_id"], "reason": row["reason"], "actor_name": row["actor_name"],
                "created_at": row["created_at"], "superseded_by": row["superseded_by"], "status": row["status"]}

    def add_correction(self, dataset_id, layer_kind, start, end, action, actor_name, events=None, before=None,
                       target_run_id=None, reason=None, replaces=(), status="active"):
        """Append one correction and mark the active ones it replaces as superseded. Returns its id.

        events: None (a mark or a log entry) or [(start, end, label, exact)]. Nothing is ever deleted.
        """
        if not 0 <= int(start) < int(end):
            raise ValueError("A correction needs start < end")
        before = dict(before or {})
        before["replaces"] = [int(i) for i in replaces]
        asserted = None if events is None else _dumps([
            {"start_sample": int(s), "end_sample": int(e), "label": label, "exact": bool(exact)}
            for s, e, label, exact in events])
        conn = self._conn()
        with self._write_lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cursor = conn.execute(
                    "INSERT INTO correction (dataset_id, layer_kind, start_sample, end_sample, asserted_events_json,"
                    " action, before_json, target_run_id, reason, actor_name, created_at, status)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (dataset_id, layer_kind, int(start), int(end), asserted, action, _dumps(before), target_run_id,
                     reason, actor_name, now_iso(), status))
                new_id = cursor.lastrowid
                for old in before["replaces"]:
                    conn.execute("UPDATE correction SET status = 'superseded', superseded_by = ?"
                                 " WHERE id = ? AND dataset_id = ? AND status = 'active'", (new_id, old, dataset_id))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return new_id

    def get_correction(self, correction_id):
        row = self._conn().execute("SELECT * FROM correction WHERE id = ?", (correction_id,)).fetchone()
        return self._correction(row) if row else None

    def list_corrections(self, dataset_id, layer_kind=None, start=None, end=None, active_only=True):
        """Corrections of a dataset in position order; `start`/`end` keep those overlapping [start, end)."""
        clause, args = "dataset_id = ?", [dataset_id]
        if layer_kind is not None:
            clause += " AND layer_kind = ?"
            args.append(layer_kind)
        if active_only:
            clause += " AND status = 'active'"
        if start is not None:
            clause += " AND end_sample > ?"
            args.append(int(start))
        if end is not None:
            clause += " AND start_sample < ?"
            args.append(int(end))
        rows = self._conn().execute(
            f"SELECT * FROM correction WHERE {clause} ORDER BY start_sample, end_sample, id", args).fetchall()
        return [self._correction(row) for row in rows]

    def retire_correction(self, correction_id, action, actor_name, reactivate=False):
        """Supersede an active correction by appending a log entry (`undo` or `restore`). Returns the log id.

        reactivate=True (undo): the corrections it had replaced become active again.
        """
        target = self.get_correction(correction_id)
        if target is None or target["status"] != "active":
            raise ValueError(f"Correction {correction_id} is not active")
        conn = self._conn()
        with self._write_lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cursor = conn.execute(
                    "INSERT INTO correction (dataset_id, layer_kind, start_sample, end_sample, action, before_json,"
                    " target_run_id, actor_name, created_at, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'log')",
                    (target["dataset_id"], target["layer_kind"], target["start_sample"], target["end_sample"], action,
                     _dumps({"retires": correction_id, "replaces": []}), target["target_run_id"], actor_name, now_iso()))
                log_id = cursor.lastrowid
                conn.execute("UPDATE correction SET status = 'superseded', superseded_by = ? WHERE id = ?",
                             (log_id, correction_id))
                if reactivate:
                    for old in target["before"].get("replaces", []):
                        conn.execute("UPDATE correction SET status = 'active', superseded_by = NULL"
                                     " WHERE id = ? AND superseded_by = ?", (old, correction_id))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return log_id

    def revive_correction(self, log_id, actor_name):
        """Undo a retirement: the correction retired by log entry `log_id` is active again. Returns the new log id."""
        log = self.get_correction(log_id)
        target = self.get_correction(log["before"].get("retires")) if log is not None and log["status"] == "log" else None
        if target is None or target["superseded_by"] != log_id:
            raise ValueError(f"Log entry {log_id} cannot be undone")
        if target["events"] is not None:
            for row in self.list_corrections(target["dataset_id"], target["layer_kind"],
                                             target["start_sample"], target["end_sample"]):
                if row["events"] is not None:
                    raise ValueError("Another correction has been made there since")
        conn = self._conn()
        with self._write_lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cursor = conn.execute(
                    "INSERT INTO correction (dataset_id, layer_kind, start_sample, end_sample, action, before_json,"
                    " target_run_id, actor_name, created_at, status) VALUES (?, ?, ?, ?, 'undo', ?, ?, ?, ?, 'log')",
                    (target["dataset_id"], target["layer_kind"], target["start_sample"], target["end_sample"],
                     _dumps({"revives": target["id"], "replaces": []}), target["target_run_id"], actor_name, now_iso()))
                conn.execute("UPDATE correction SET status = 'active', superseded_by = NULL WHERE id = ?", (target["id"],))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return cursor.lastrowid

    # ------------------------------------------------------------ review regions (phase 2, 2E)
    @staticmethod
    def _review_region(row):
        return {key: row[key] for key in ("id", "dataset_id", "layer_kind", "start_sample", "end_sample", "selection",
                                          "scope", "target_run_id", "actor_name", "created_at", "status", "retracted_at")}

    def add_review_region(self, dataset_id, layer_kind, start, end, selection, scope, target_run_id, actor_name):
        """Record "I have looked at [start, end) of this run" (design rule 7). Returns the region's id."""
        if not 0 <= int(start) < int(end):
            raise ValueError("A review region needs start < end")
        if selection not in REVIEW_SELECTIONS or scope not in REVIEW_SCOPES:
            raise ValueError("Unknown selection or scope")
        with self._write_lock:
            cursor = self._conn().execute(
                "INSERT INTO review_region (dataset_id, layer_kind, start_sample, end_sample, selection, scope,"
                " target_run_id, actor_name, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (dataset_id, layer_kind, int(start), int(end), selection, scope, target_run_id, actor_name, now_iso()))
        return cursor.lastrowid

    def get_review_region(self, region_id):
        row = self._conn().execute("SELECT * FROM review_region WHERE id = ?", (region_id,)).fetchone()
        return self._review_region(row) if row else None

    def list_review_regions(self, dataset_id, layer_kind=None, start=None, end=None, active_only=True):
        """Review regions of a dataset in position order; `start`/`end` keep those overlapping [start, end)."""
        clause, args = "dataset_id = ?", [dataset_id]
        if layer_kind is not None:
            clause += " AND layer_kind = ?"
            args.append(layer_kind)
        if active_only:
            clause += " AND status = 'active'"
        if start is not None:
            clause += " AND end_sample > ?"
            args.append(int(start))
        if end is not None:
            clause += " AND start_sample < ?"
            args.append(int(end))
        rows = self._conn().execute(
            f"SELECT * FROM review_region WHERE {clause} ORDER BY start_sample, end_sample, id", args).fetchall()
        return [self._review_region(row) for row in rows]

    def set_review_region_status(self, region_id, active):
        """Retract a review region (kept, marked) or, to undo that, make it active again."""
        row = self.get_review_region(region_id)
        if row is None or (row["status"] == "active") == bool(active):
            raise ValueError(f"Review region {region_id} cannot be {'restored' if active else 'retracted'}")
        with self._write_lock:
            self._conn().execute("UPDATE review_region SET status = ?, retracted_at = ? WHERE id = ?",
                                 ("active" if active else "retracted", None if active else now_iso(), region_id))

    # ------------------------------------------------------------ run status (phase 2, 2E)
    def save_version(self, run_id, name, note, actor_name):
        """Name and confirm a retained version atomically; the original algorithm title is unchanged."""
        run = self.get_run(run_id)
        if run is None or run.status == "archived":
            raise ValueError("Choose a non-archived run to save")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise ValueError("Version name must be 1–80 characters")
        if not isinstance(note, str):
            raise ValueError("Version note must be text")
        with self.transaction() as conn:
            self.set_run_confirmed(run_id, actor_name)
            conn.execute("UPDATE run SET saved_name = ?, saved_note = ? WHERE id = ?",
                         (name.strip(), note.strip() or None, run_id))

    def set_run_confirmed(self, run_id, actor_name=None):
        """actor_name: who confirms the run; None takes the confirmation back. Archived runs stay archived."""
        run = self.get_run(run_id)
        if run is None:
            raise ValueError(f"Unknown run: {run_id}")
        status = run.status if run.status == "archived" else ("confirmed" if actor_name else "draft")
        with self._write_lock:
            self._conn().execute("UPDATE run SET status = ?, confirmed_by = ?, confirmed_at = ? WHERE id = ?",
                                 (status, actor_name, now_iso() if actor_name else None, run_id))

    def set_run_archived(self, run_id, archived):
        """Archived: hidden from the run list and left out of comparisons; nothing is deleted."""
        run = self.get_run(run_id)
        if run is None:
            raise ValueError(f"Unknown run: {run_id}")
        status = "archived" if archived else ("confirmed" if run.confirmed_by else "draft")
        with self._write_lock:
            self._conn().execute("UPDATE run SET status = ? WHERE id = ?", (status, run_id))

    # ------------------------------------------------------------ records (export / import, see records.py)
    def datasets_under(self, folder):
        """Datasets whose most recent path lies in `folder` (or below): [(Dataset, path)], by path."""
        root = os.path.join(os.path.abspath(folder), "")
        found = []
        for row in self._conn().execute("SELECT fingerprint FROM dataset ORDER BY id"):
            path = self.last_known_path(row["fingerprint"])
            if path and os.path.abspath(path).startswith(root):
                found.append((self.get_dataset(row["fingerprint"]), path))
        return sorted(found, key=lambda item: item[1])

    def raw_corrections(self, dataset_id):
        """Every correction row of a dataset as stored (all statuses), in id order."""
        rows = self._conn().execute("SELECT * FROM correction WHERE dataset_id = ? ORDER BY id", (dataset_id,))
        return [dict(row) for row in rows]

    @contextmanager
    def transaction(self):
        """One write transaction on this thread's connection: `with library.transaction() as conn: ...`."""
        conn = self._conn()
        with self._write_lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
