"""Replay enum steps or legacy v1 definitions with the same DSP dispatcher."""
from copy import copy
import json

import h5py
import numpy as np

from core.calibration import apply_calibration
from core.h5_save import verify_replay_arrays
from core.provenance import read_provenance, restored_params
from core.loaders.common import _is_time_channel, reference_time_key
from core.processing_ops import ProcessingOp
from core.data_processor import FileDataProcessor


def _time_axis(data, rate):
    """Match the plot clock, including the absolute Time retained by a crop."""
    if isinstance(data, dict):
        key = reference_time_key(data)
        if key is not None:
            return data[key]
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


def replay_saved_steps(source, steps, sampling_rate, *, saved_h5):
    """Return a replay only after comparing its arrays with the open result file."""
    if steps is None:
        raise ValueError("Processing history is incomplete")
    decoded = [dict(step, params=restored_params(step["params"])) for step in steps]
    record = read_provenance(saved_h5.attrs)
    records = record["processing"].get("calibration", {}) if record else {}
    replay = run_chain(apply_calibration(source, records), decoded, sampling_rate)[0]
    verify_replay_arrays(saved_h5, replay)
    return replay


def replay_saved_h5(source_path, result_path):
    """Verify both the source and the replayed samples without GUI preferences."""
    with h5py.File(result_path, "r") as h5:
        record = read_provenance(h5.attrs)
        if not record:
            raise ValueError("Cannot verify the source of this H5 result")
        processing = record["processing"]
        steps = processing["steps"]
        if steps is None or "serialization_error" in processing:
            raise ValueError("Processing history is incomplete")
        if not record["source_sha256"]:
            raise ValueError("Cannot verify the source of this H5 result")
        channels = json.loads(h5.attrs["channels"])
        rate = float(h5.attrs["sampling_rate"])

        # Older H5 generations used a name-sorted prefix, even for NPA inputs.
        # Reordering it would assign seeded draws to different signals.
        legacy_order = "source_channels" not in h5.attrs
        added = sum(ProcessingOp(s["operation"]) == ProcessingOp.CONDUCTANCE
                    and bool(s["params"].get("keep_current", True)) for s in steps)
        limit = len(channels) - added
        if limit < 1:
            raise ValueError("Invalid H5 signal count")
        processor = FileDataProcessor()
        ok, data, _ = processor.load_file(source_path, max_data_channels=limit, compute_fingerprint=True,
                                          legacy_h5_prefix=legacy_order)
        if not ok or processor.source_sha256 != record["source_sha256"]:
            raise ValueError("Source does not match the H5 fingerprint")
        if not legacy_order:
            source_channels = json.loads(h5.attrs["source_channels"])
            if not isinstance(source_channels, list) or source_channels != processor.source_channels:
                raise ValueError("Recorded source channels do not match the H5 input")
        replay = replay_saved_steps(data, steps, rate, saved_h5=h5)
        if [name for name in replay if not _is_time_channel(name)] != channels:
            raise ValueError("Replayed channels do not match the H5 result")
        return replay
