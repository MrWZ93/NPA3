"""内容指纹：整个文件的 SHA-256（总设计文档 4.2）。"""
import hashlib
import shutil

from core.analysis.fingerprint import file_sha256


def test_matches_plain_sha256(tmp_path):
    path = tmp_path / "a.bin"
    data = bytes(range(256)) * 5000
    path.write_bytes(data)
    assert file_sha256(str(path), chunk_bytes=4096) == "file-sha256:" + hashlib.sha256(data).hexdigest()


def test_independent_of_path_and_sensitive_to_any_byte(tmp_path):
    a, b = tmp_path / "a.bin", tmp_path / "sub" / "renamed.bin"
    a.write_bytes(b"x" * 100_000)
    b.parent.mkdir()
    shutil.copyfile(a, b)
    assert file_sha256(str(a)) == file_sha256(str(b))
    data = bytearray(a.read_bytes())
    data[50_000] ^= 1                     # 改动文件中段的一个字节
    b.write_bytes(bytes(data))
    assert file_sha256(str(a)) != file_sha256(str(b))
