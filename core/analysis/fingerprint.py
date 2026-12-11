"""Content fingerprint of a raw data file (design doc 4.2): SHA-256 of all file bytes."""
import hashlib

SCHEME = "file-sha256"


def file_sha256(path, chunk_bytes=8 << 20):
    """-> "file-sha256:<64 hex>"; the hex part equals `shasum -a 256 <path>`."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(chunk_bytes)
            if not block:
                break
            digest.update(block)
    return f"{SCHEME}:{digest.hexdigest()}"


def bytes_sha256(data):
    return hashlib.sha256(data).hexdigest()
