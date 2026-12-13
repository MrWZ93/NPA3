"""Write H5 results beside the destination, then verify before publishing."""
from contextlib import contextmanager
from datetime import datetime
import errno
import json
import logging
import os
from pathlib import Path
import secrets
import shutil
import stat

import h5py
import numpy as np

from core.array_verification import same_array_bytes
from core.data_context import channel_info
from core.lda_recording import LdaRecording
from core.loaders.common import _is_time_channel
from core.provenance import provenance_attrs


logger = logging.getLogger(__name__)


@contextmanager
def _save_stage(stage):
    """Log only diagnostic categories. Exception messages can include private data."""
    try:
        yield
    except Exception as exc:
        code = getattr(exc, "errno", None)
        suffix = f" errno={code:d}" if isinstance(code, int) else ""
        logger.warning("stage=%s exception=%s%s", stage, type(exc).__name__, suffix)
        raise


class _SaveError(Exception):
    """Fixed user-facing reason. Never include a path or an underlying exception."""


def save_error_reason(exc):
    if isinstance(exc, _SaveError):
        return str(exc)
    if isinstance(exc, OSError):
        if exc.errno == errno.ENOSPC:
            return "Not enough disk space."
        if isinstance(exc, PermissionError) or exc.errno == errno.EROFS:
            return "Permission denied."
        if isinstance(exc, FileNotFoundError):
            return "File or folder not found."
    return "Could not save the H5 file."


def _unit_attrs(info, record=None):
    if record:
        attrs = {"unit_string": record["unit"], "unit_source": "user"}
        if record["gain"] != 1:
            attrs.update(calibration_gain=record["gain"], raw_unit=record["raw_unit"])
        return attrs
    if info.lock_reason and info.gain not in (None, 1):
        return {"unit_string": info.unit, "unit_source": info.unit_source,
                "calibration_gain": info.gain, "raw_unit": info.raw_unit}
    if info.unit:
        return {"unit_string": info.unit, "unit_source": info.unit_source}
    if info.conflict:
        # Keep both pieces of evidence until the user chooses a unit.
        return {"unit_string": info.conflict, "unit_source": "file"}
    return {}


def _write_datasets(h5, data, user_units, local_units, calibration, display_names=None):
    """Retain references to the original arrays and expected unit attributes."""
    aliases = getattr(data, "display_names", {}) if display_names is None else display_names
    datasets = {}
    if isinstance(data, LdaRecording):
        h5.attrs.update(data.h5_root_attrs())
        datasets = data.h5_datasets()
    elif isinstance(data, dict):
        for name, values in data.items():
            if isinstance(values, np.ndarray):
                saved = None if name.lower() == "time" else user_units
                info = channel_info(data, name, saved, local_units)
                datasets[name] = (values, _unit_attrs(info, calibration.get(name)))
    elif isinstance(data, np.ndarray):
        attrs = {}
        if data.ndim == 1:
            attrs = _unit_attrs(channel_info(data, "Channel 1", user_units, local_units),
                                calibration.get("Channel 1"))
        datasets["data"] = (data, attrs)
    if not datasets:
        raise _SaveError("No data to save")
    for name, (values, attrs) in datasets.items():
        key = "Channel 1" if isinstance(data, np.ndarray) and data.ndim == 1 else name
        if not _is_time_channel(key) and aliases.get(key):
            attrs["display_name"] = aliases[key]
        h5.create_dataset(name, data=values).attrs.update(attrs)
    return datasets


def _verify_datasets(h5, expected, *, check_units=True):
    names = set()

    def collect(name, obj):
        if isinstance(obj, h5py.Dataset):
            names.add(name)

    h5.visititems(collect)
    if names != set(expected):
        raise _SaveError("H5 dataset names do not match")
    for name, (values, attrs) in expected.items():
        ds = h5[name]
        if ds.shape != values.shape or ds.dtype != values.dtype:
            raise _SaveError("H5 dataset shape or type does not match")
        if check_units and dict(ds.attrs) != attrs:
            raise _SaveError("H5 unit attributes do not match")
        # Waveforms are numeric. Do not compare object pointers or admit
        # string channels that the H5 waveform reader cannot load.
        if values.dtype.hasobject or values.dtype.kind in "SU":
            raise _SaveError("Unsupported H5 sample type")
        if not same_array_bytes(values, ds):
            raise _SaveError("H5 sample values do not match")


def verify_replay_arrays(h5, data):
    """Check every dataset, including independent LDA clocks, in bounded blocks."""
    if isinstance(data, LdaRecording):
        expected = data.h5_datasets()
    elif isinstance(data, dict):
        expected = {k: (v, {}) for k, v in data.items() if isinstance(v, np.ndarray)}
    else:
        expected = {"data": (data, {})}
    try:
        _verify_datasets(h5, expected, check_units=False)
    except _SaveError as exc:
        raise ValueError(f"Replay mismatch: {exc}") from None


def save_verified_h5(data, destination, source, source_type, sampling_rate, *,
                     user_units, local_units, steps, parent, fingerprint_result, calibration=None,
                     source_channels=None, display_names=None, event_attrs=None):
    with _save_stage("permission_check"):
        destination = Path(os.path.realpath(destination))
        existing = destination.exists()
        if existing and not os.access(destination, os.W_OK):
            raise _SaveError("The target file is read-only.")

    # Exclusive creation lets the OS apply the current umask without changing
    # process-wide state. Only the empty file has the default mode during staging.
    try:
        with _save_stage("write"):
            temporary = destination.with_name(f".npa-{secrets.token_hex(16)}.tmp")
            fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
    except PermissionError:
        raise _SaveError("Folder is not writable.") from None
    try:
        with _save_stage("write"):
            os.close(fd)
            default_mode = stat.S_IMODE(temporary.stat().st_mode)
            temporary.chmod(0o600)
            attrs = {
                **(event_attrs or {}),
                **provenance_attrs(source, fingerprint_result, data, steps, parent, calibration),
                "source_type": source_type,
                "processed_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "sampling_rate": sampling_rate,
            }
            if source_channels is not None:
                attrs["source_channels"] = json.dumps(source_channels, ensure_ascii=False)
            with h5py.File(temporary, "w") as h5:
                h5.attrs.update(attrs)
                expected = _write_datasets(h5, data, user_units, local_units, calibration or {}, display_names)
            if isinstance(data, LdaRecording):
                attrs.update(data.h5_root_attrs())
        with _save_stage("readback"):
            with h5py.File(temporary, "r") as h5:
                if dict(h5.attrs) != attrs:
                    raise _SaveError("H5 root attributes do not match")
                _verify_datasets(h5, expected)
        with _save_stage("permission_check"):
            if existing:
                shutil.copymode(destination, temporary)
            else:
                temporary.chmod(default_mode)
        with _save_stage("replace"):
            os.replace(temporary, destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
