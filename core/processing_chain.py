"""Replay enum steps or legacy v1 definitions with the same DSP dispatcher."""
from copy import copy

import numpy as np

from core.processing_ops import ProcessingOp
from core.data_processor import FileDataProcessor


def _time_axis(data, rate):
    """Match the plot clock, including the absolute Time retained by a crop."""
    if isinstance(data, dict):
        for name, values in data.items():
            if name.lower() == "time":
                return values
        data = next((v for v in data.values() if isinstance(v, np.ndarray)), None)
    return np.arange(len(data)) / rate if data is not None else None


def _check_channel(data, name):
    if isinstance(data, dict):
        if isinstance(data.get(name), np.ndarray):
            return
    elif isinstance(data, np.ndarray) and data.ndim == 2:
        if name in (f"Channel {i+1}" for i in range(data.shape[1])):
            return
    raise ValueError(f"Channel not found: {name}")


def run_chain(source, steps, sampling_rate):
    """Return only the final result. Never publish intermediate or failed steps."""
    processor = FileDataProcessor()
    # Combo with both stages off returns its input mapping. Postprocessing writes
    # keys into that mapping. Isolate it while sharing read-only waveform arrays.
    data = copy(source) if steps and isinstance(source, dict) else source
    message = "Source restored"
    for index, step in enumerate(steps, 1):
        try:
            operation = ProcessingOp(step["operation"])
            params = dict(step["params"])
            rate = params.setdefault("sampling_rate", sampling_rate)
            if "channel" in params:
                _check_channel(data, params["channel"])
            # Conductance validates its own current and active voltage inputs.
            processor.replace_data(data)
            processor.sampling_rate = rate
            processor._update_processors_sampling_rate()
            axis = _time_axis(data, rate) if operation in (ProcessingOp.TRIM, ProcessingOp.BASELINE) else None
            ok, data, message = processor.process_data(operation, params, axis)
            if not ok:
                raise ValueError(message)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Step {index}: {exc}") from exc
    return data, message
