import json
import logging
import os
from datetime import datetime

import h5py
import numpy as np

from core.calibration import checked_gain
from core.data_context import FileUnit, H5Signals, normalize_unit, unit_from_channel_name
from core.file_channels import validate_names
from core.lda_recording import H5_SCHEMA, LdaRecording
from core.provenance import read_provenance
from core.result_events import h5_input
from .common import _is_time_channel, _LoadError

logger = logging.getLogger(__name__)


def _text(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return value.strip() if isinstance(value, str) else ""


def _numeric_dataset(obj):
    return obj.shape and obj.size and obj.dtype.kind in "iuf"


def _saved_order(h5, *, warn):
    """Trust the NPA order only if it describes every numeric signal exactly once."""
    try:
        channels = json.loads(h5.attrs["channels"])
    except (KeyError, TypeError, ValueError, RecursionError):
        channels = None
    if not isinstance(channels, list) or not all(isinstance(k, str) for k in channels):
        if warn:
            logger.warning("Invalid NPA channel list: missing or malformed")
        return None
    if len(set(channels)) != len(channels):
        if warn:
            logger.warning("Invalid NPA channel list: duplicate entries")
        return None

    signals, clocks = set(), []

    def collect(name, obj):
        if isinstance(obj, h5py.Dataset) and _numeric_dataset(obj):
            if _is_time_channel(name):
                clocks.append(name)
            else:
                signals.add(name)

    h5.visititems(collect)
    if set(channels) != signals:
        if warn:
            logger.warning("Invalid NPA channel list: dataset mismatch")
        return None
    return channels, clocks


def _read_display_names(h5, data, unloaded, info):
    aliases = {name: alias for name in (*data, *unloaded) if not _is_time_channel(name)
               and (alias := _text(h5[name].attrs.get("display_name")))}
    try:
        validate_names(aliases, set(data) | set(unloaded) | set(getattr(data, "positions", {})))
    except ValueError as exc:
        info["Display names ignored"] = str(exc)
    else:
        data.display_names = {k: v for k, v in aliases.items() if k in data}


def _load_h5(self, file_path, max_data_channels=None, *, stream=None, legacy_prefix=False):
    """Keep the historical prefix limit except for validated ordinary NPA results."""
    with h5py.File(stream if stream is not None else file_path, 'r') as h5file:
        # 获取基本信息
        self.file_info = {
            "File Type": "HDF5",
            "File Path": file_path,
            "File Size": f"{os.path.getsize(file_path) / (1024*1024):.2f} MB",
            "Modified Time": datetime.fromtimestamp(os.path.getmtime(file_path)).strftime('%Y-%m-%d %H:%M:%S'),
            "Dataset Count": len(h5file.keys())
        }
        if "sampling_rate" in h5file.attrs:
            try:
                rate = float(h5file.attrs["sampling_rate"])
            except (TypeError, ValueError):
                rate = 0
            if np.isfinite(rate) and rate > 0:
                self.sampling_rate = rate
                self._update_processors_sampling_rate()
                self.file_info["Sampling Rate"] = f"{rate:.10g} Hz"
        provenance = read_provenance(h5file.attrs)
        unloaded = []
        if h5file.attrs.get("npa_schema") == H5_SCHEMA:
            recording, total = LdaRecording.from_h5(h5file, max_data_channels, unloaded=unloaded)
            _read_display_names(h5file, recording, unloaded, self.file_info)
            recording.provenance = provenance
            recording.event_input = h5_input(h5file.attrs)
            self.replace_data(recording)
            self.file_info.update({"Schema": H5_SCHEMA, "Channels": total,
                                   "XE observations": len(self.current_data.elapsed)})
            return tuple(unloaded)
        
        # 加载主要数据集
        self.replace_data(H5Signals())
        self.current_data.provenance = provenance
        self.current_data.event_input = h5_input(h5file.attrs)
        order = None
        if not legacy_prefix and "npa_version" in h5file.attrs:
            order = _saved_order(h5file, warn=self.warn_invalid_h5_order)
        conflicts = []
        total_data_channels = 0
        loaded_data_channels = 0
        
        def extract_datasets(name, obj):
            nonlocal total_data_channels, loaded_data_channels
            if isinstance(obj, h5py.Dataset):
                # 只加载数值型数据集
                if _numeric_dataset(obj):
                    is_time = _is_time_channel(name)
                    if not is_time:
                        total_data_channels += 1
                        if max_data_channels is not None and loaded_data_channels >= max_data_channels:
                            unloaded.append(name)
                            return
                    # A failed selected dataset invalidates the whole load.
                    self.current_data[name] = obj[:]
                    unit = _text(obj.attrs.get("unit_string"))
                    suffix = unit_from_channel_name(name)
                    origin = "user" if _text(obj.attrs.get("unit_source")) == "user" else "file"
                    # A saved user decision resolves a mismatch without renaming the dataset.
                    if "calibration_gain" in obj.attrs:
                        try:
                            gain = checked_gain(obj.attrs["calibration_gain"])
                        except ValueError:
                            raise _LoadError("Invalid H5 calibration gain.") from None
                        raw = _text(obj.attrs.get("raw_unit")) or "V"
                        self.current_data.units[name] = FileUnit(
                            unit or suffix, origin, gain=None if gain == 1 else gain, raw_unit=raw)
                    elif origin == "file" and unit and suffix and normalize_unit(unit) != normalize_unit(suffix):
                        conflicts.append(f"{name} vs {unit}")
                        self.current_data.units[name] = FileUnit("", conflict=unit, raw_unit=unit)
                    elif unit:
                        self.current_data.units[name] = FileUnit(
                            unit, origin, acquisition="unit_source" not in obj.attrs)
                    if not is_time:
                        loaded_data_channels += 1

        if order is None:
            h5file.visititems(extract_datasets)
        else:
            channels, clocks = order
            max_data_channels = None
            for name in channels + clocks:
                extract_datasets(name, h5file[name])
            _read_display_names(h5file, self.current_data, unloaded, self.file_info)
            self.current_data.saved_channels = channels
            count = len(channels)
            self.file_info["Loaded Channels"] = (
                f"All {count} channels saved by NPA were loaded (channel limit not applied)"
                if count != 1 else "The 1 channel saved by NPA was loaded (channel limit not applied)")
        if conflicts:
            self.file_info["Unit conflicts"] = ", ".join(conflicts)
            logger.warning("Conflicting H5 channel units ignored")
        if loaded_data_channels < total_data_channels:
            self.file_info["Loaded Channels"] = (
                f"{loaded_data_channels} of {total_data_channels} data channels"
            )
        return tuple(unloaded)
