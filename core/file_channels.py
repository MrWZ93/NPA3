"""Content-addressed channel preferences. No source paths or host metadata."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from core import APP_VERSION
from core.calibration import calibration

_FILENAME = "file_channels.json"
_DEFAULT = Path(__file__).resolve().parents[1] / "records"
_EMPTY = dict(display_name=None, gain=None, unit=None)
_KEY = re.compile(r"[0-9]+:[0-9a-f]{64}")


def validate_names(names, reserved=()):
    """Validate the final mapping, including original names of unloaded channels."""
    originals = set(names) | set(reserved)
    used = {}
    for original, alias in names.items():
        label = alias or original
        other = label if label != original and label in originals else used.get(label)
        if other is not None:
            raise ValueError(f'Name conflict: "{label}" for {original} and {other}.')
        used[label] = original


def record_names(channels):
    return {k: row["display_name"] for k, row in channels.items()
            if row["display_name"] is not None}


def file_id(size, sha256):
    """Combine byte count and a confirmed full-file digest supplied by the reader."""
    key = f"{size}:{sha256}"
    if not _KEY.fullmatch(key):
        raise ValueError("Invalid file identity")
    return key


def _stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _time(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError
    return stamp


def _decode(raw):
    doc = json.loads(raw)
    version = doc["schema_version"]
    if type(version) is not int or version < 1:
        raise ValueError
    files = {}
    if version > 1:
        # Never interpret or rewrite a newer history format. Import readable
        # channels independently so an extension cannot hide unrelated data.
        if not isinstance(doc.get("files"), dict):
            return version, files
        for key, channels in doc["files"].items():
            if not _KEY.fullmatch(key) or not isinstance(channels, dict):
                continue
            for name, row in channels.items():
                if not isinstance(row, dict):
                    continue
                values = _EMPTY.copy()
                if isinstance(row.get("display_name"), str):
                    values["display_name"] = row["display_name"]
                try:
                    checked = calibration(row.get("gain"), row.get("unit"))
                    values.update(gain=checked["gain"], unit=checked["unit"])
                except ValueError:
                    pass
                try:
                    updated = _time(row.get("updated")).isoformat()
                except (AttributeError, TypeError, ValueError):
                    updated = "1970-01-01T00:00:00+00:00"
                revision = row.get("revision", 0)
                if type(revision) is not int or revision < 0:
                    revision = 0
                files.setdefault(key, {})[name] = dict(values, updated=updated, history=[], revision=revision)
        return version, files
    for key, channels in doc["files"].items():
        if not _KEY.fullmatch(key):
            raise ValueError
        files[key] = {}
        for name, row in channels.items():
            _time(row["updated"])
            values = {k: row.get(k) for k in _EMPTY}
            if values["display_name"] is not None and not isinstance(values["display_name"], str):
                raise ValueError
            if values["gain"] is not None or values["unit"] is not None:
                calibration(values["gain"], values["unit"])
            history = row.get("history", [])
            if not isinstance(history, list):
                raise ValueError
            for event in history:
                _time(event["time"])
                if event.keys() != {"time", "field", "old", "new", "app_version"} or event["field"] not in _EMPTY:
                    raise ValueError
            revision = row.get("revision", 0)
            if type(revision) is not int or revision < 0:
                raise ValueError
            files[key][name] = dict(values, updated=row["updated"], history=history, revision=revision)
    return version, files


def compose_record(rows, names, calibrations, forget=()):
    """Return new channel values without mutating the merged rows or their history.

    The caller has already retained only the latest field per group and
    removed any fields older than a Forget. Keep tombstones for the writer.
    """
    result = {name: {k: row[k] for k in _EMPTY} for name, row in rows.items()}
    for name in forget:
        result[name] = _EMPTY.copy()
    for name, alias in names.items():
        result.setdefault(name, _EMPTY.copy())["display_name"] = alias
    for name, item in calibrations.items():
        record = calibration(item["gain"], item["unit"]) if item is not None else {}
        result.setdefault(name, _EMPTY.copy()).update(gain=record.get("gain"), unit=record.get("unit"))
    return result


def _merge(files, other):
    for key, channels in other.items():
        dest = files.setdefault(key, {})
        for name, row in channels.items():
            old = dest.get(name)
            if old is None:
                dest[name] = row
                continue
            # A deterministic tie break also converges for equal timestamps.
            winner = max((old, row), key=lambda r: (r["revision"], _time(r["updated"]), json.dumps(
                {k: r[k] for k in _EMPTY}, sort_keys=True)))
            events = {json.dumps(e, sort_keys=True): e for e in old["history"] + row["history"]}
            order = sorted(events, key=lambda k: (_time(events[k]["time"]), k))
            dest[name] = dict(winner, history=[events[k] for k in order])


def _write(path, raw, output):
    if raw == output:
        return
    if raw is not None:
        backups = path.parent / "backups"
        backups.mkdir(exist_ok=True)
        (backups / f"file_channels-{_stamp()}.json").write_bytes(raw)
        for old in sorted(backups.glob("file_channels-*.json"))[:-10]:
            old.unlink()
    handle = tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False)
    temp = Path(handle.name)
    try:
        with handle:
            handle.write(output)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class FileChannelRecords:
    """Read both copies at startup and before each edit. Never create a missing mount."""

    def __init__(self, sync_folder="", *, sync_io=None):
        self._sync_io = sync_io
        self.path = Path(os.environ.get("NPA_RECORDS_DIR") or _DEFAULT) / _FILENAME
        self._corrupt = set()
        self._seen = {}
        self.set_folder(sync_folder)

    def set_folder(self, sync_folder):
        self.sync = Path(sync_folder) / _FILENAME if isinstance(sync_folder, str) and sync_folder else None
        self._refresh()

    def _io(self, operation, path, *args):
        # Only replica I/O can be abandoned. Validation, merging and the
        # atomic local replace stay in the serial record worker.
        if path != self.path and self._sync_io:
            return self._sync_io(operation, path, *args)
        return operation(path, *args)

    @staticmethod
    def _read(path, local):
        if local:
            path.parent.mkdir(parents=True, exist_ok=True)
        elif not path.parent.is_dir():
            raise OSError("Sync directory unavailable")
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None

    def _refresh(self, edit=None, edited_key=None, originals=(), embedded=None, offline_names=None):
        self.files = {}
        copies = {}
        readonly = False
        self.warning = ""
        self.name_error = ""
        for path in dict.fromkeys((self.path, self.sync)):
            if not path:
                continue
            try:
                raw = self._io(self._read, path, path == self.path)
                if raw is None:
                    copies[path] = None
                    continue
                try:
                    version, files = _decode(raw)
                except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                    if path not in self._corrupt:
                        self._io(shutil.copyfile, path, f"{path}.corrupt-{_stamp()}.bak")
                        self._corrupt.add(path)
                    self.warning = "Corrupt channel records. Backup created, original left untouched."
                    continue
                _merge(self.files, files)
                if version > 1:
                    readonly = True
                copies[path] = raw
            except OSError:
                self._unavailable(path)
        self.sync_available = self.sync in copies
        for key, channels in self.files.items():
            for name, row in channels.items():
                pair = key, name
                self._seen[pair] = max(self._seen.get(pair, 0), row["revision"])
        if readonly:
            self.warning = "Newer channel record format. Records are read-only."
            return False
        if self.path not in copies:
            return False
        previous = self.files
        if edit:
            # Only the edited file and its changed rows need new objects.
            self.files = previous.copy()
            self.files[edited_key] = previous.get(edited_key, {}).copy()
            edit(self.files)

        # Keep the union available for conflict resolution, but never publish
        # a conflicting file to either replica. Other file keys can converge.
        conflicts = {}
        for key, channels in self.files.items():
            try:
                labels = record_names(channels)
                reserved = set(channels)
                if key == edited_key:
                    labels = {**(embedded or {}), **labels}
                    reserved.update(originals)
                    # Quitting can interrupt replica I/O between a rejection
                    # and its retry. Still check the last known conflict.
                    if offline_names and self.sync and not self.sync_available:
                        validate_names({**(embedded or {}), **offline_names}, reserved)
                validate_names(labels, reserved)
            except ValueError as exc:
                conflicts[key] = str(exc)
        if edited_key in conflicts:
            self.files = previous
            self.name_error = conflicts[edited_key]
        if conflicts:
            self.warning = self.name_error or next(iter(conflicts.values()))
        if not edit and len(copies) < 2:
            return True
        for path, raw in copies.items():
            output = self.files
            if conflicts:
                original = json.loads(raw)["files"] if raw is not None else {}
                output = self.files.copy()
                for key in conflicts:
                    if key in original:
                        output[key] = original[key]
                    else:
                        output.pop(key, None)
                if output == original:
                    continue
            encoded = (json.dumps(dict(schema_version=1, files=output), ensure_ascii=False,
                                  indent=2, sort_keys=True) + "\n").encode()
            try:
                self._io(_write, path, raw, encoded)
            except OSError:
                self._unavailable(path)
                if path == self.path:
                    self.files = previous
                    return False
        if edit and not self.name_error:
            for name, row in self.files[edited_key].items():
                pair = edited_key, name
                self._seen[pair] = max(self._seen.get(pair, 0), row["revision"])
        return not self.name_error

    def _unavailable(self, path):
        self.warning = ("Channel records unavailable. Changes cannot be saved." if path == self.path
                        else "Records sync folder unavailable. Using local records only.")

    def get(self, key):
        # Nulls are a tombstone. An explicit empty string hides an embedded H5 alias.
        return {name: row for name, row in self.files.get(key, {}).items()
                if any(row[k] is not None for k in _EMPTY)}

    def update(self, key, names, calibrations, *, forget=(), originals=(), embedded=None,
               restore=False, offline_names=None):
        if not _KEY.fullmatch(key):
            raise ValueError("Invalid file identity")

        def edit(files):
            channels = files.setdefault(key, {})
            now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            composed = compose_record(channels, names, calibrations, forget)
            for name in set(names) | set(calibrations) | set(forget):
                old = channels.get(name, _EMPTY)
                values = composed[name]
                events = [dict(time=now, field=k, old=old[k], new=v, app_version=APP_VERSION)
                          for k, v in values.items() if old[k] != v]
                if events or restore or (name in forget and (key, name) in self._seen):
                    revision = self._seen.get((key, name), 0) + 1
                    history = sorted(old.get("history", []) + events, key=lambda e: _time(e["time"]))
                    channels[name] = dict(values, updated=now, history=history, revision=revision)

        return self._refresh(edit, key, originals, embedded, offline_names)
