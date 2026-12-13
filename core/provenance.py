"""Processing metadata for verified NPA H5 saves. Loading never executes a recipe."""
from contextlib import nullcontext
import hashlib
import json
import logging
import math
import ntpath
import os
import re

import numpy as np

from core import APP_STAGE
from core.version_info import current_version
from core.calibration import calibration, uses_legacy_voltage_gain
from core.loaders.common import _is_time_channel
from core.processing_ops import ProcessingOp


logger = logging.getLogger(__name__)
SOURCE_CHANGED = "source changed during load"
CANCELLED_WAIT = "fingerprint pending (save cancelled wait)"
LOADED_TOO_LARGE = "not verified (loaded data too large)"
HASH_CHUNK_BYTES = 4 << 20


def fingerprint(path, stream=None, cancelled=None):
    """One full pass. The caller rewinds before using a shared reader."""
    try:
        with (nullcontext(stream) if stream is not None else open(path, "rb")) as handle:
            if not os.path.samestat(os.stat(path), os.fstat(handle.fileno())):
                return "", SOURCE_CHANGED
            handle.seek(0)
            digest = hashlib.sha256()
            while cancelled is None or not cancelled.is_set():
                block = handle.read(HASH_CHUNK_BYTES)
                if not block:
                    return digest.hexdigest(), ""
                digest.update(block)
            return "", "discarded"
    except (OSError, TypeError, ValueError) as exc:
        return "", type(exc).__name__


def confirmed_fingerprint(path, stream, before, cancelled=None):
    """Timestamps can be identical across same-size in-place writes on exFAT."""
    after = fingerprint(path, stream, cancelled)
    if before[1]:
        return before
    if after[1]:
        return after
    return after if before == after else ("", SOURCE_CHANGED)


# Only DSP inputs belong in the recipe. A channel identifier is opaque, even
# when it resembles a drive letter, a relative path, or a special float.
_TEXT_PARAMS = {
    "channel", "current_channel", "voltage_channel", "voltage_source", "output_unit",
    "trim_mode", "negative_strategy", "baseline_method", "correction_method",
}
_NUMERIC_PARAMS = {
    "sampling_rate", "start_time", "end_time", "fill_seed", "cutoff_hz", "order",
    "use_sos", "power_frequency", "quality_factor", "remove_harmonics", "max_harmonic",
    "notch_freq", "harmonics_count", "segment_duration", "apply_hum_removal",
    "apply_lowpass", "filter_order", "first_n_seconds", "fit_start_time", "fit_end_time",
    "preserve_mean", "current_scale", "voltage_value", "voltage_scale", "voltage_gain",
    "output_scale", "keep_current",
}
_SPECIAL = {"Infinity": math.inf, "-Infinity": -math.inf, "NaN": math.nan}


def restored_params(params):
    return {key: _SPECIAL.get(value, value)
            if key in _NUMERIC_PARAMS and isinstance(value, str) else value
            for key, value in params.items()}


def _wire_value(value):
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        if math.isnan(value):
            return "NaN"
        return "Infinity" if value > 0 else "-Infinity"
    # Check each parameter separately so one unsupported value cannot lose
    # the rest of a step, or abort waveform publication.
    json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return value


def _step(step, errors=None):
    op = ProcessingOp(step["operation"])
    # Standalone operations without a preset key still have stable enum values.
    key = op.value if op in (ProcessingOp.HARMONIC_FIT, ProcessingOp.NOTCH) else op.v1_key
    params = {}
    for name, value in step["params"].items():
        try:
            value = _wire_value(value)
            if name in _TEXT_PARAMS or name in _NUMERIC_PARAMS:
                params[name] = value
        except (TypeError, ValueError, OverflowError, RecursionError) as exc:
            if errors is None:
                raise
            errors.append(type(exc).__name__)
    return {"operation": key, "params": params}


def _processing(steps, parent):
    if steps is None:
        return dict(version=1, steps=None, steps_unknown=True, parent=parent)
    processing = dict(version=1, steps=[], parent=parent)
    errors = []
    for step in steps:
        try:
            encoded = _step(step, errors)
            params = encoded["params"]
            # Drop inert legacy defaults on write only. A historical operation
            # that actually divided by gain must remain exactly replayable.
            if "voltage_gain" in params and not uses_legacy_voltage_gain(params):
                del params["voltage_gain"]
            processing["steps"].append(encoded)
        except (TypeError, ValueError, KeyError, AttributeError, RecursionError) as exc:
            errors.append(type(exc).__name__)
    if errors:
        processing["serialization_error"] = errors[0]
        logger.warning("Incomplete H5 processing_json serialization_error=%s", errors[0])
    return processing


def _record(name, digest, version, processing):
    if not isinstance(name, str) or not re.fullmatch(r"(?:[0-9a-f]{64})?", digest):
        raise ValueError
    if not isinstance(version, str) or "/" in version or "\\" in version:
        raise ValueError
    return dict(source_file=ntpath.basename(name), source_sha256=digest,
                npa_version=version, processing=processing)


def _invalid_constant(_):
    raise ValueError


def read_provenance(attrs):
    """Validate each generation, rebuilding only known fields from untrusted H5."""
    try:
        if "processing_json" not in attrs:
            return None
        processing = json.loads(attrs["processing_json"], parse_constant=_invalid_constant)
        root = _record(attrs["source_file"], attrs["source_sha256"], attrs["npa_version"], processing)
        while True:
            if type(processing["version"]) is not int or processing["version"] != 1:
                raise ValueError
            steps = processing["steps"]
            if isinstance(steps, list):
                steps = [_step(step) for step in steps]
            elif steps is not None or processing.get("steps_unknown") is not True:
                raise ValueError
            parent = processing["parent"]
            flags = {}
            if "calibration" in processing:
                flags["calibration"] = {
                    name: calibration(entry["gain"], entry["unit"], entry["raw_unit"])
                    for name, entry in processing["calibration"].items()
                }
            for field in ("source_sha256_error", "serialization_error"):
                error = processing.get(field)
                if error and (error in (SOURCE_CHANGED, CANCELLED_WAIT, LOADED_TOO_LARGE)
                              or re.fullmatch(r"[a-zA-Z_]+", error)):
                    flags[field] = error
            processing.clear()
            processing.update(version=1, steps=steps, parent=None, **flags)
            if steps is None:
                processing["steps_unknown"] = True
            if parent is None:
                json.dumps(root, ensure_ascii=False, allow_nan=False).encode("utf-8")
                return root
            processing["parent"] = _record(parent["source_file"], parent["source_sha256"],
                                           parent["npa_version"], parent["processing"])
            processing = parent["processing"]
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OSError, RuntimeError):
        logger.warning("Ignoring invalid or unsupported H5 processing_json")
        return None


def provenance_attrs(source, fingerprint_result, data, steps, parent, records=None):
    version = current_version()
    digest, error = fingerprint_result
    processing = _processing(steps, parent)
    if records:
        processing["calibration"] = records
    if error:
        processing["source_sha256_error"] = error
    if isinstance(data, dict):
        channels = [k for k, v in data.items() if isinstance(v, np.ndarray) and not _is_time_channel(k)]
    else:
        channels = ["data"]
    return {
        "source_file": ntpath.basename(os.fsdecode(source)),
        "source_sha256": digest,
        "npa_version": version.display,
        "npa_commit": version.commit or "",
        "npa_stage": APP_STAGE,
        "processing_json": json.dumps(processing, ensure_ascii=False, allow_nan=False),
        "channels": json.dumps(channels, ensure_ascii=False),
    }
