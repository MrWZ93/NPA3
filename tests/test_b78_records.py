"""Full-content keys, schema safety, two replicas and deletion across offline edits."""
import hashlib
import json
import os
from pathlib import Path
import socket
import getpass

import pytest

from utils.config_manager import ConfigManager


@pytest.fixture
def records():
    from core.file_channels import FileChannelRecords
    return FileChannelRecords()


def key(path):
    from core.file_channels import file_id
    return file_id(path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "private-experiment.bin"
    path.write_bytes(b"abc")
    return path


def test_history_privacy(records, source):
    fid = key(source)
    assert fid == "3:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert records.update(fid, {"Dev/ai0": "I"}, {"Dev/ai0": dict(gain=10, unit="nA")})
    assert records.update(fid, {"Dev/ai0": "Current"}, {})
    raw = records.path.read_text()
    assert records.path == Path(os.environ["NPA_RECORDS_DIR"]) / "file_channels.json"
    for private in (source.name, str(source.parent), socket.gethostname(), getpass.getuser()):
        assert private not in raw
    data = json.loads(raw)
    assert data["schema_version"] == 1
    assert raw == json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    row = type(records)().get(fid)["Dev/ai0"]
    assert (row["gain"], row["unit"], row["display_name"]) == (10, "nA", "Current")
    event = row["history"][-1]
    assert event["old"] == "I" and event["new"] == "Current"
    assert event["field"] == "display_name" and event["app_version"]
    assert row["updated"] == event["time"]
    with pytest.raises(ValueError):
        records.update(fid, {}, {"Dev/ai0": dict(gain=-1, unit="nA")})


def test_atomic_backups(records, source, monkeypatch):
    for i in range(14):
        assert records.update(key(source), {"X": str(i)}, {})
    backups = sorted((records.path.parent / "backups").glob("*"))
    assert len(backups) == 10
    assert json.loads(backups[-1].read_text())["files"][key(source)]["X"]["display_name"] == "12"
    before = records.path.read_bytes()

    def fail(*args):
        raise OSError

    monkeypatch.setattr(os, "replace", fail)
    assert not records.update(key(source), {"X": "oops"}, {})
    assert before == records.path.read_bytes()
    assert records.get(key(source))["X"]["display_name"] == "13"
    assert not list(records.path.parent.glob("*.tmp"))


@pytest.mark.parametrize("bad", ["{", '{"schema_version":1,"files":[]}', '{"schema_version":1,"files":{"bad":0}}'])
def test_corrupt(records, source, bad):
    records.path.parent.mkdir(exist_ok=True)
    records.path.write_text(bad)
    store = type(records)()
    assert not store.get(key(source)) and store.warning
    assert not store.update(key(source), {"X": "new"}, {})
    assert records.path.read_text() == bad
    backup, = records.path.parent.glob("*.corrupt-*.bak")
    assert backup.read_text() == bad


def test_future(records, source):
    records.update(key(source), {"X": "I"}, {})
    data = json.loads(records.path.read_text())
    data.update(schema_version=9, future=True)
    records.path.write_text(json.dumps(data))
    store = type(records)()
    assert store.get(key(source))["X"]["display_name"] == "I"
    assert not store.update(key(source), {"X": "new"}, {})
    assert store.warning and json.loads(records.path.read_text()) == data


def test_sync_offline_forget(records, source, tmp_path, monkeypatch):
    fid = key(source)
    records.update(fid, {"X": "first", "Y": "unchanged"}, {})
    sync = tmp_path / "cloud"
    sync.mkdir()
    Store = type(records)
    Store(str(sync))
    with monkeypatch.context() as patch:
        patch.setenv("NPA_RECORDS_DIR", str(sync))
        Store().update(fid, {"X": "remote", "B": "b"}, {})
    records.update(fid, {"X": "newest", "A": "a"}, {})
    merged = Store(str(sync))
    row = merged.get(fid)["X"]
    assert row["display_name"] == "newest"
    assert [e["new"] for e in row["history"]] == ["first", "remote", "newest"]
    assert merged.path.read_bytes() == (sync / merged.path.name).read_bytes()
    offline = sync.rename(tmp_path / "offline")
    assert merged.update(fid, {}, {}, forget=["X"])
    assert merged.warning and not sync.exists()
    offline.rename(sync)
    assert set(Store(str(sync)).get(fid)) == {"A", "B", "Y"}
    assert set(Store().get(fid)) == {"A", "B", "Y"}
    assert merged.update(fid, {"X": "restored"}, {})
    assert Store(str(sync)).get(fid)["X"]["display_name"] == "restored"


def test_shared_config(tmp_path):
    config = ConfigManager()
    config.update_config("daily_unknown", 321)
    ConfigManager().update_config("records_sync_folder", str(tmp_path))
    config.update_config("channel_units", {"I": "V"})
    new = ConfigManager().config
    assert new["daily_unknown"] == 321 and new["records_sync_folder"] == str(tmp_path)


def test_future_history_extension(records, source):
    records.update(key(source), {"X": "I"}, {})
    data = json.loads(records.path.read_text())
    row = data["files"][key(source)]["X"]
    row["history"] = {"v2": []}
    data["schema_version"] = 2
    records.path.write_text(json.dumps(data))
    store = type(records)()
    assert store.get(key(source))["X"]["display_name"] == "I"
    assert not store.update(key(source), {"X": "new"}, {})
    assert not list(records.path.parent.glob("*.corrupt-*.bak"))
