"""Verify a displayed recording without touching Qt or live processing state."""
import os
from threading import Event

import numpy as np

from core import provenance
from core.data_processor import FileDataProcessor
from core.lda_recording import LdaRecording


# Re-parsing temporarily duplicates every loaded array. Leave headroom for
# plotting and processing by skipping verification above 20% of physical RAM.
MAX_LOADED_MEMORY_FRACTION = 0.20
FALLBACK_MEMORY_BYTES = 8 << 30


def physical_memory_bytes():
    try:
        if os.name == "nt":
            import ctypes

            class MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_uint32),
                    ("dwMemoryLoad", ctypes.c_uint32),
                    ("ullTotalPhys", ctypes.c_uint64),
                    ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64),
                    ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64),
                    ("ullAvailExtendedVirtual", ctypes.c_uint64),
                ]

            status = MemoryStatusEx()
            status.dwLength = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) and status.ullTotalPhys:
                return status.ullTotalPhys
        else:
            size = os.sysconf("SC_PAGE_SIZE")
            pages = os.sysconf("SC_PHYS_PAGES")
            if size > 0 and pages > 0:
                return size * pages
    except (AttributeError, OSError, TypeError, ValueError):
        pass
    return FALLBACK_MEMORY_BYTES


def loaded_data_too_large(source):
    total = sum(values.nbytes for values in source.values())
    if isinstance(source, LdaRecording):
        total += source.elapsed.nbytes + sum(values.nbytes for values in source.positions.values())
    return total > physical_memory_bytes() * MAX_LOADED_MEMORY_FRACTION


def _same_array(left, right, cancelled):
    if left.shape != right.shape or left.dtype != right.dtype:
        return False
    # Bound temporary memory for strided input. Compare bytes, including signed
    # zero and NaN payloads, rather than floating-point equality.
    rows = max(1, (4 << 20) // max(1, left.nbytes // max(1, len(left))))
    for start in range(0, len(left), rows):
        if cancelled.is_set():
            return False
        block = slice(start, start + rows)
        a = np.ascontiguousarray(left[block]).view(np.uint8)
        b = np.ascontiguousarray(right[block]).view(np.uint8)
        if not np.array_equal(a, b):
            return False
    return True


def _same_recording(source, reread, cancelled):
    if type(source) is not type(reread) or list(source) != list(reread):
        return False
    if getattr(source, "units", None) != getattr(reread, "units", None):
        return False
    if getattr(source, "provenance", None) != getattr(reread, "provenance", None):
        return False
    if isinstance(source, LdaRecording):
        if not _same_array(source.elapsed, reread.elapsed, cancelled):
            return False
        if not _same_recording(source.positions, reread.positions, cancelled):
            return False
    return all(_same_array(source[k], reread[k], cancelled) for k in source)


class SourceVerification:
    """One immutable input snapshot. Only the GUI thread publishes the result."""

    def __init__(self, processor, source):
        self.owner = processor
        self.source = source
        self.path = processor.file_path
        self.limit = processor.max_data_channels
        self.rate = processor.sampling_rate
        self.unloaded = processor.unloaded_channels
        self.cancelled = Event()
        self.finished = Event()
        self.result = ("", "verification_failed")

    def _verify(self):
        before = provenance.fingerprint(self.path, None, self.cancelled)
        if before[1] or self.cancelled.is_set():
            return before
        reader = FileDataProcessor()
        reader.max_data_channels = self.limit
        reader.sampling_rate = self.rate
        reader._update_processors_sampling_rate()
        ok, reread, _ = reader.load_file(self.path)
        if not ok:
            return "", "source_reparse_failed"
        if (reader.sampling_rate != self.rate or reader.unloaded_channels != self.unloaded
                or not _same_recording(self.source, reread, self.cancelled)):
            return "", provenance.SOURCE_CHANGED
        if self.cancelled.is_set():
            return "", "discarded"
        # Release the extra waveform arrays before the second full file pass.
        del reader, reread
        return provenance.confirmed_fingerprint(self.path, None, before, self.cancelled)

    def run(self):
        try:
            if not self.cancelled.is_set():
                self.result = self._verify()
        except Exception as exc:
            # Source verification is optional. Never surface paths from a reader.
            self.result = ("", type(exc).__name__)
        finally:
            self.finished.set()
