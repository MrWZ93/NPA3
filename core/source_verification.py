"""Verify a displayed recording without touching Qt or live processing state."""
import os
from threading import Event

from core import provenance
from core.array_verification import same_array_bytes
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


def _same_recording(source, reread, cancelled):
    if type(source) is not type(reread) or list(source) != list(reread):
        return False
    if getattr(source, "display_names", None) != getattr(reread, "display_names", None):
        return False
    if getattr(source, "units", None) != getattr(reread, "units", None):
        return False
    if getattr(source, "provenance", None) != getattr(reread, "provenance", None):
        return False
    if isinstance(source, LdaRecording):
        if not same_array_bytes(source.elapsed, reread.elapsed, cancelled):
            return False
        if not _same_recording(source.positions, reread.positions, cancelled):
            return False
    return all(same_array_bytes(source[k], reread[k], cancelled) for k in source)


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
        self.byte_count = None
        self.verified_stamp = None

    def _verify(self):
        self.byte_count = os.path.getsize(self.path)
        before = provenance.fingerprint(self.path, None, self.cancelled)
        if before[1] or self.cancelled.is_set():
            return before
        reader = FileDataProcessor()
        # The initial open already reported a bad manifest. Still validate it on reread.
        reader.warn_invalid_h5_order = False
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
        # Capture the reread identity, not a later stat when the GUI receives the digest.
        self.verified_stamp = reader.event_input.stamp
        # Release the extra waveform arrays before the second full file pass.
        del reader, reread
        result = provenance.confirmed_fingerprint(self.path, None, before, self.cancelled)
        if not result[1] and os.path.getsize(self.path) != self.byte_count:
            return "", provenance.SOURCE_CHANGED
        return result

    def run(self):
        try:
            if not self.cancelled.is_set():
                self.result = self._verify()
        except Exception as exc:
            # Source verification is optional. Never surface paths from a reader.
            self.result = ("", type(exc).__name__)
        finally:
            self.finished.set()
