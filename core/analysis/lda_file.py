"""Read-only access to LDA-Studio/1 TDMS recordings by file sample (design doc 4.1).

"Sample" always means the 0-based index into the stored waveform, never the DAQ counter in
the file property `start_sample`. Values are returned in physical units (pA, mV) with the same
calibration rules as core/lda_recording.py.
"""
import json
import os

import numpy as np

SCHEMA = "LDA-Studio/1"
FILE_TYPE = "tdms-lda1"
_METADATA_KEYS = ("created", "app", "app_version", "protocol_name", "trial_label", "trial_type",
                  "file_status", "integrity", "issues", "finalized", "recording_mode")


def _tdms():
    import nptdms
    return nptdms


def _json(text, default):
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default


def is_lda_tdms(path):
    if os.path.splitext(str(path))[1].lower() != ".tdms" or not os.path.isfile(path):
        return False
    try:
        return _tdms().TdmsFile.read_metadata(path).properties.get("schema") == SCHEMA
    except Exception:
        return False


class TimeBase:
    """File sample <-> recorded DAQ sample, reproducing lda_recording._recorded_samples without
    building the full array. `segments` is a list of (first file sample, cumulative gap shift)."""

    def __init__(self, daq_start_sample=0, gaps=(), n_samples=None):
        self.daq_start = int(daq_start_sample)
        self.gaps = sorted([int(g), int(length)] for g, length in gaps)
        self.n_samples = None if n_samples is None else int(n_samples)
        starts, shifts = [0], [0]
        for gap, length in self.gaps:
            stop = gap + length
            if stop <= self.daq_start:
                continue
            first = max(gap, self.daq_start)
            starts.append(self._search(starts, shifts, first))
            shifts.append(shifts[-1] + stop - first)
        self._starts = np.asarray(starts, dtype=np.int64)
        self._shifts = np.asarray(shifts, dtype=np.int64)

    def _search(self, starts, shifts, daq_sample):
        """Smallest file sample whose recorded DAQ sample is >= daq_sample (searchsorted, left)."""
        index = 0
        for k in range(len(starts)):
            index = max(int(starts[k]), int(daq_sample) - self.daq_start - int(shifts[k]))
            if k + 1 == len(starts) or index < int(starts[k + 1]):
                break
            index = int(starts[k + 1])
        index = max(index, 0)
        return index if self.n_samples is None else min(index, self.n_samples)

    @classmethod
    def from_dict(cls, data, n_samples=None):
        data = data or {}
        return cls(data.get("daq_start_sample", 0), data.get("gaps", ()), n_samples)

    def to_dict(self):
        return {"daq_start_sample": self.daq_start, "gaps": [list(g) for g in self.gaps]}

    def shift(self, samples):
        samples = np.asarray(samples, dtype=np.int64)
        return self._shifts[np.searchsorted(self._starts, samples, side="right") - 1]

    def recorded(self, samples):
        """DAQ sample number of each file sample."""
        samples = np.asarray(samples, dtype=np.int64)
        return self.daq_start + samples + self.shift(samples)

    def index_of(self, daq_sample):
        """Number of file samples recorded before `daq_sample` (searchsorted on recorded samples)."""
        return self._search(self._starts, self._shifts, daq_sample)

    def time(self, samples, sample_rate_hz):
        samples = np.asarray(samples, dtype=np.int64)
        return (samples + self.shift(samples)) / float(sample_rate_hz)


def sample_to_time(samples, sample_rate_hz, time_base=None):
    """Display time in seconds of file samples; equals sample / rate when the file has no gaps."""
    return TimeBase.from_dict(time_base).time(samples, sample_rate_hz)


def _electrical_channels(tdms):
    groups = {group.name: group for group in tdms.groups()}
    if "Raw" not in groups or not groups["Raw"].channels():
        raise ValueError("LDA recording contains no input waveforms")
    out = []
    for group_name in ("Raw", "Command"):
        if group_name in groups:
            out += [(group_name, channel) for channel in groups[group_name].channels()]
    return groups, out


def _sample_rate(props, first_channel):
    rate = float(props["sample_rate"] if "sample_rate" in props
                 else 1 / first_channel.properties["wf_increment"])
    if not np.isfinite(rate) or rate <= 0:
        raise ValueError("Invalid LDA sample rate")
    return rate


def read_info(path):
    """File-level description used to register a dataset. Does not read waveform data."""
    tdms = _tdms().TdmsFile.read_metadata(path)
    props = tdms.properties
    if props.get("schema") != SCHEMA:
        raise ValueError("Not an LDA-Studio/1 recording")
    groups, electrical = _electrical_channels(tdms)
    n_samples = len(groups["Raw"].channels()[0])
    if not n_samples:
        raise ValueError("LDA recording contains no samples")
    channels = []
    for group_name, channel in electrical:
        if len(channel) != n_samples:
            raise ValueError(f"{channel.path} has a different number of DAQ samples")
        p = channel.properties
        channels.append({"key": f"{group_name}/{channel.name}", "group": group_name, "name": channel.name,
                         "role": str(p.get("role", "")), "unit": str(p.get("physical_unit", "")),
                         "scale": float(p.get("scale", 1.0)), "offset": float(p.get("offset", 0.0))})
    metadata = {key: str(props[key]) for key in _METADATA_KEYS if key in props}
    metadata["protocols"] = _json(props.get("protocols_json"), [])
    metadata["markers"] = _json(props.get("markers_json"), [])
    metadata["amplifier"] = _json(props.get("hardware_json"), {}).get("amplifier", {})
    metadata["experiment"] = _json(props.get("metadata_json"), {})
    time_base = {"daq_start_sample": int(props.get("start_sample", 0)),
                 "gaps": _json(props.get("gaps_json"), [])}
    return {"file_type": FILE_TYPE, "byte_size": os.path.getsize(path), "n_samples": int(n_samples),
            "sample_rate_hz": _sample_rate(props, groups["Raw"].channels()[0]), "channels": channels,
            "time_base": time_base, "metadata": metadata}


def _physical_slice(channel, start, end, props, time_base):
    """channel[start:end] in physical units, following lda_recording._physical_values."""
    p = channel.properties
    data = np.asarray(channel[start:end], dtype=float)
    scale, offset = float(p["scale"]), float(p["offset"])
    cursor = start
    for sample, changes in _json(props.get("calibration_json"), []):
        if p["channel_id"] not in changes:
            continue
        boundary = 0 if sample is None else time_base.index_of(sample)
        lo, hi = max(cursor, start), min(boundary, end)
        if hi > lo:
            data[lo - start:hi - start] *= scale
            data[lo - start:hi - start] += offset
        scale, offset = (float(v) for v in changes[p["channel_id"]])
        cursor = max(cursor, boundary)
    lo = max(cursor, start)
    if end > lo:
        data[lo - start:] *= scale
        data[lo - start:] += offset
    return data


def read_slice(path, channel_key, start, end):
    """Physical values of one channel for file samples [start, end)."""
    group_name, _, name = str(channel_key).partition("/")
    with _tdms().TdmsFile.open(path) as tdms:
        props = tdms.properties
        groups = {group.name: group for group in tdms.groups()}
        if group_name not in ("Raw", "Command") or group_name not in groups or name not in groups[group_name]:
            raise KeyError(f"Unknown channel: {channel_key}")
        channel = groups[group_name][name]
        count = len(channel)
        if not (0 <= start < end <= count):
            raise IndexError(f"Sample range [{start}, {end}) outside [0, {count}]")
        calibrated = groups.get("Calibrated")
        if group_name == "Raw" and calibrated is not None and name in calibrated:
            return np.asarray(calibrated[name][start:end], dtype=float)
        time_base = TimeBase(props.get("start_sample", 0), _json(props.get("gaps_json"), []), count)
        return _physical_slice(channel, start, end, props, time_base)


def command_epochs(path, channel_key=None):
    """Constant-level stretches of the command channel: [(start_sample, end_sample, level), ...]."""
    info = read_info(path)
    if channel_key is None:
        commands = [c["key"] for c in info["channels"] if c["group"] == "Command"]
        if not commands:
            return []
        channel_key = commands[0]
    values = read_slice(path, channel_key, 0, info["n_samples"])
    edges = np.flatnonzero(np.diff(values) != 0) + 1
    bounds = np.concatenate(([0], edges, [len(values)]))
    return [(int(a), int(b), float(values[a])) for a, b in zip(bounds[:-1], bounds[1:])]
