"""LDA-Studio/1 electrical waveforms and independently timed XE observations."""
import json

import numpy as np


SCHEMA = "LDA-Studio/1"
H5_SCHEMA = "NPA/LDA-1"
STAGE_NAMES = {"Z": "Motor Z (µm)", "Piezo Z": "Piezo Z (µm)"}


def channel_unit(name):
    """Physical unit from the label created by the LDA reader."""
    _, separator, suffix = str(name).rpartition(" (")
    if separator and suffix.endswith(")"):
        return suffix[:-1].replace("µ", "μ")
    return ""


class LdaRecording(dict):
    """Only DAQ waveforms and their Time axis participate in signal processing."""

    def __init__(self, signals, elapsed=(), positions=None):
        super().__init__(signals)
        self.display_names = {}
        self.elapsed = np.asarray(elapsed, dtype=float)
        self.positions = positions if positions is not None else {}

    def with_signals(self, signals):
        result = LdaRecording(signals, self.elapsed, self.positions)
        result.display_names = self.display_names.copy()
        return result

    def currents_in_na(self):
        factors = {"pA": 0.001, "nA": 1.0, "μA": 1e3, "mA": 1e6, "A": 1e9}
        return {name.rpartition(" (")[0] + " (nA)": values * factors[channel_unit(name)]
                for name, values in self.items() if channel_unit(name) in factors}

    def trim(self, params, rate):
        """Apply one time interval to both clocks without resampling either."""
        time = self["Time"]
        start, end = params["start_time"], params["end_time"]
        first, last = time.searchsorted(start), time.searchsorted(end, side="right")
        if first == last:
            raise ValueError("No electrical samples in the selected interval")
        if params.get("trim_mode", "positive") == "positive":
            rows = (self.elapsed >= start) & (self.elapsed <= end)
            return LdaRecording({k: v[first:last] for k, v in self.items()}, self.elapsed[rows],
                                {k: v[rows] for k, v in self.positions.items()})

        # Delete & Shift removes complete sample periods from both clocks.
        stop = time[last] if last < len(time) else time[-1] + 1 / rate
        duration = stop - time[first]
        keep = (self.elapsed < time[first]) | (self.elapsed >= stop)
        elapsed = self.elapsed[keep].copy()
        elapsed[elapsed >= stop] -= duration
        signals = {k: np.concatenate((v[:first], v[last:])) for k, v in self.items()}
        if not len(signals["Time"]):
            raise ValueError("The selection removes the entire recording")
        signals["Time"][first:] -= duration
        return LdaRecording(signals, elapsed, {k: v[keep] for k, v in self.positions.items()})

    def h5_root_attrs(self):
        return {"npa_schema": H5_SCHEMA, "signal_order": json.dumps(list(self), ensure_ascii=False)}

    def h5_datasets(self):
        datasets = {name: (values, {"unit_string": "s" if name == "Time" else channel_unit(name)})
                    for name, values in self.items()}
        if self.positions:
            datasets["XE Stage/Elapsed"] = (self.elapsed, {"unit_string": "s"})
            for source, name in STAGE_NAMES.items():
                if name in self.positions:
                    datasets[f"XE Stage/{source}"] = (self.positions[name], {"unit_string": "µm"})
        return datasets

    def write_h5(self, h5):
        h5.attrs.update(self.h5_root_attrs())
        datasets = self.h5_datasets()
        for name, (values, attrs) in datasets.items():
            h5.create_dataset(name, data=values).attrs.update(attrs)
        return datasets

    @classmethod
    def from_h5(cls, h5, limit, *, unloaded=None):
        order = json.loads(h5.attrs["signal_order"])
        names = [name for name in order if name != "Time"]
        selected = names[:limit]
        if unloaded is not None:
            unloaded.extend(names[len(selected):])
        signals = {name: h5[name][:] for name in [*selected, "Time"]}
        stage = h5.get("XE Stage")
        elapsed, positions = _read_stage(stage)
        return cls(signals, elapsed, positions), len(names)


def _read_stage(group):
    if group is None or "Elapsed" not in group:
        return (), {}
    elapsed = group["Elapsed"][:]
    rows = np.flatnonzero(np.isfinite(elapsed))
    rows = rows[np.argsort(elapsed[rows], kind="stable")]
    positions = {}
    for source, name in STAGE_NAMES.items():
        if source in group:
            values = group[source][:]
            if len(values) != len(elapsed):
                raise ValueError(f"XE Stage/{source} and Elapsed have different lengths")
            positions[name] = values[rows]
    return elapsed[rows], positions


def _recorded_samples(props, count):
    start = int(props.get("start_sample", 0))
    samples = np.arange(start, start + count, dtype=np.int64)
    for gap, length in sorted(json.loads(props.get("gaps_json", "[]"))):
        stop = gap + length
        if stop > start:
            samples[samples.searchsorted(max(gap, start)):] += stop - max(gap, start)
    return samples


def _physical_values(channel, samples, history):
    p = channel.properties
    data = np.asarray(channel[:], dtype=float)
    scale, offset = p["scale"], p["offset"]
    cursor = 0
    for sample, changes in history:
        if p["channel_id"] not in changes:
            continue
        end = 0 if sample is None else int(samples.searchsorted(sample))
        data[cursor:end] *= scale
        data[cursor:end] += offset
        scale, offset = changes[p["channel_id"]]
        cursor = end
    data[cursor:] *= scale
    data[cursor:] += offset
    return data


def read_lda_tdms(tdms, limit, *, unloaded=None):
    props = tdms.properties
    groups = {group.name: group for group in tdms.groups()}
    if "Raw" not in groups or not groups["Raw"].channels():
        raise ValueError("LDA recording contains no input waveforms")
    inputs = groups["Raw"].channels()
    roles = ("Voltage", "Current")
    primary = [next((c for c in inputs if c.properties.get("role") == role), None) for role in roles]
    channels = [c for c in primary if c is not None] + [c for c in inputs if c not in primary]
    commands = groups["Command"].channels() if "Command" in groups else []
    count = len(inputs[0])
    if not count:
        raise ValueError("LDA recording contains no samples")
    rate = float(props["sample_rate"] if "sample_rate" in props else 1 / inputs[0].properties["wf_increment"])
    if not np.isfinite(rate) or rate <= 0:
        raise ValueError("Invalid LDA sample rate")
    samples = _recorded_samples(props, count)
    history = json.loads(props.get("calibration_json", "[]"))
    calibrated = groups.get("Calibrated")
    signals = {}
    for channel in (channels + commands)[:limit]:
        if len(channel) != count:
            raise ValueError(f"{channel.path} has a different number of DAQ samples")
        label = f"{channel.name} ({channel.properties['physical_unit']})"
        if label in signals:
            label = f"{channel.properties['channel_id']}/{label}"
        if channel in inputs and calibrated is not None and channel.name in calibrated:
            values = calibrated[channel.name][:]
            if len(values) != count:
                raise ValueError(f"Incomplete calibrated waveform for {channel.name}")
        else:
            values = _physical_values(channel, samples, history)
        signals[label] = values
    if unloaded is not None and limit is not None:
        for channel in (channels + commands)[limit:]:
            label = f"{channel.name} ({channel.properties.get('physical_unit', '')})"
            if label in signals or label in unloaded:
                label = f"{channel.properties.get('channel_id', '')}/{label}"
            unloaded.append(label)
    signals["Time"] = (samples - int(props.get("start_sample", 0))) / rate
    elapsed, positions = _read_stage(groups.get("XE Stage"))
    info = {"Schema": SCHEMA, "Sample Points": count, "Groups": len(groups),
            "Channels": len(channels) + len(commands), "XE observations": len(elapsed)}
    if limit is not None and limit < info["Channels"]:
        info["Loaded Channels"] = f"{limit} of {info['Channels']} electrical channels"
    for key, label in (("app_version", "LDA Version"), ("file_status", "Recording Status"),
                       ("integrity", "Integrity"), ("issues", "Issues")):
        if props.get(key):
            info[label] = props[key]
    return LdaRecording(signals, elapsed, positions), rate, info
