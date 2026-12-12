"""Multiplicative calibration in acquisition units, before any DSP."""
from copy import copy, deepcopy
import math

import numpy as np

from core.processing_ops import ProcessingOp
from core.units import UNIT_SCALES, normalize_unit, unit_quantity


def checked_gain(gain):
    error = "Gain must be finite and between 1e-12 and 1e12."
    if isinstance(gain, bool):
        raise ValueError(error)
    try:
        gain = float(gain)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(error) from None
    if not math.isfinite(gain) or not 1e-12 <= gain <= 1e12:
        raise ValueError(error)
    return gain


def calibration(gain, unit, raw_unit="V"):
    gain = checked_gain(gain)
    if not isinstance(unit, str) or not unit_quantity(unit):
        raise ValueError("Choose a physical unit.")
    # An acquisition unit may be a device label such as "counts".
    if not isinstance(raw_unit, str) or not raw_unit.strip():
        raise ValueError("Unknown raw unit.")
    return dict(gain=gain, unit=unit.strip(), raw_unit=raw_unit)


def apply_calibration(source, records, *, skipped=None):
    """Only file loading may collect and skip nonfinite remembered calibrations."""
    # UI edits, cached source creation/reuse and historical replay must all use
    # this conversion to keep dtype and bytes identical for verification.
    # New dataset attributes must also enter the expected attrs in h5_save.
    # Share unchanged arrays and never rescale a previous result in place.
    if not records:
        return source
    if isinstance(source, np.ndarray):
        # Reuse DataContext's "Channel N" mapping for legacy matrix inputs.
        from core.data_context import signal_map
        inputs = signal_map(source)
        result = source.astype(float)
        outputs = signal_map(result)
    else:
        inputs = source
        outputs = result = copy(source)
    for name, record in records.items():
        gain = checked_gain(record["gain"])
        if gain == 1:
            continue
        with np.errstate(over="ignore", invalid="ignore"):
            scaled = np.asarray(inputs[name], dtype=float) * gain
        if not np.isfinite(scaled).all():
            if skipped is not None:
                skipped.append(name)
                continue
            raise ValueError("Calibration must produce finite values. Check the gain and raw samples.")
        if isinstance(source, np.ndarray):
            outputs[name][:] = scaled
        else:
            result[name] = scaled
    return result


def uses_legacy_voltage_gain(params):
    return (params.get("voltage_source", "constant") != "constant"
            and float(params.get("voltage_gain", 1)) != 1)


def validate_conductance(steps, channels):
    """Check active inputs without changing a manual scale or stored preset."""
    for _, role, name in _conductance_inputs(steps):
        info = channels.get(name)
        if info is None or (info.gain is None and not info.lock_reason):
            continue
        quantity = unit_quantity(info.unit)
        if quantity and quantity != role:
            raise ValueError(f"Conductance requires a {role} channel. Please select a different {role} channel.")


def _conductance_inputs(steps):
    for step in steps:
        if ProcessingOp(step["operation"]) == ProcessingOp.CONDUCTANCE:
            params = step["params"]
            yield params, "current", params.get("current_channel")
            if params.get("voltage_source", "constant") != "constant":
                yield params, "voltage", params.get("voltage_channel")


def rebind_conductance(steps, before, after):
    """Update only units changed by a live edit. Never alter stored presets."""
    validate_conductance(steps, after)
    updated = deepcopy(steps)
    for params, role, name in _conductance_inputs(updated):
        if name not in after or before[name].unit == after[name].unit:
            continue
        scale = UNIT_SCALES[role].get(normalize_unit(after[name].unit))
        if scale is not None:
            params[f"{role}_scale"] = scale
    return updated
