"""分析库：建库、数据集登记、指纹缓存、位置变化（总设计文档 4.2–4.5）。"""
import os
import shutil
import sqlite3

import pytest

from core.analysis import store as store_module
from core.analysis.fingerprint import file_sha256
from core.analysis.store import Library, UnsupportedDataset, decode_cursor, encode_cursor, library_directory


def test_create_and_reopen(tmp_path):
    lib = Library(str(tmp_path / "lib"))
    library_id = lib.library_id
    assert lib.meta("schema_version") == "3" and len(library_id) == 32
    assert os.path.isdir(os.path.join(lib.directory, "arrays"))
    tables = {r[0] for r in sqlite3.connect(lib.path).execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"meta", "dataset", "dataset_location", "code_snapshot", "code_file", "run", "layer",
            "layer_dependency", "event", "correction", "review_region"} <= tables
    assert not os.path.exists(lib.path + ".v1.bak")              # 新建的库不需要备份
    lib.close()
    again = Library(str(tmp_path / "lib"))
    assert again.library_id == library_id
    again.close()


def test_directory_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("NPA_LIBRARY_DIR", str(tmp_path / "env_lib"))
    assert library_directory() == str(tmp_path / "env_lib")
    assert library_directory(str(tmp_path / "explicit")) == str(tmp_path / "explicit")
    monkeypatch.delenv("NPA_LIBRARY_DIR")
    assert library_directory().endswith(os.path.join(".npa", "analysis"))


def test_newer_schema_is_refused(tmp_path):
    lib = Library(str(tmp_path / "lib"))
    lib._conn().execute("UPDATE meta SET value = '99' WHERE key = 'schema_version'")
    lib.close()
    with pytest.raises(RuntimeError):
        Library(str(tmp_path / "lib"))


def test_register_dataset(library, lda):
    dataset = library.register_dataset(lda["path"])
    assert dataset.fingerprint == file_sha256(lda["path"])
    assert dataset.file_type == "tdms-lda1" and dataset.n_samples == lda["n"]
    assert dataset.channel_keys() == ["Raw/Membrane Voltage", "Raw/Membrane Current", "Command/Voltage Command"]
    assert dataset.channel("Raw/Membrane Current")["unit"] == "pA"
    assert library.get_dataset(dataset.fingerprint).id == dataset.id
    assert library.dataset_path(dataset.fingerprint) == os.path.abspath(lda["path"])
    assert library.get_dataset("file-sha256:" + "0" * 64) is None


def test_unchanged_file_is_not_rehashed(library, lda, monkeypatch):
    first = library.register_dataset(lda["path"])

    def fail(*args, **kwargs):
        raise AssertionError("fingerprint recomputed for an unchanged file")

    monkeypatch.setattr(store_module, "file_sha256", fail)
    assert library.register_dataset(lda["path"]).id == first.id
    assert library.cached_fingerprint(lda["path"]) == first.fingerprint


def test_moved_file_keeps_its_identity(library, lda, tmp_path):
    first = library.register_dataset(lda["path"])
    moved = tmp_path / "other disk" / "renamed.tdms"
    moved.parent.mkdir()
    shutil.move(lda["path"], moved)
    assert library.dataset_path(first.fingerprint) is None          # 原位置已不存在
    assert library.last_known_path(first.fingerprint) == os.path.abspath(lda["path"])
    second = library.register_dataset(str(moved))
    assert second.id == first.id
    assert library.dataset_path(first.fingerprint) == str(moved)


def test_changed_content_is_a_new_dataset(library, lda, write_lda):
    first = library.register_dataset(lda["path"])
    write_lda(lda["path"], seed=7)                                   # 同一路径，内容不同
    second = library.register_dataset(lda["path"])
    assert second.id != first.id and second.fingerprint != first.fingerprint
    assert library.dataset_path(first.fingerprint) is None
    assert library.dataset_path(second.fingerprint) == os.path.abspath(lda["path"])


def test_only_lda_tdms_is_supported(library, tmp_path):
    other = tmp_path / "data.csv"
    other.write_text("a,b\n1,2\n")
    with pytest.raises(UnsupportedDataset):
        library.register_dataset(str(other))


def test_cursor_roundtrip():
    assert decode_cursor(encode_cursor(41)) == 41
    with pytest.raises(ValueError):
        decode_cursor("not-a-cursor")
