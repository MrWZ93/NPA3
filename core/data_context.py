"""Analysis snapshots. Replay replaces arrays, so only the channel map needs copying."""
from dataclasses import InitVar, dataclass, field
import os
import re

import numpy as np

from core.lda_recording import LdaRecording
from core.units import normalize_unit, unit_quantity


@dataclass(frozen=True)
class FileUnit:
    unit: str
    source: str = "file"
    conflict: str = ""


@dataclass(frozen=True)
class ChannelInfo:
    unit: str
    derived: bool
    visible: bool
    file_unit: bool = False
    unit_source: str = ""
    conflict: str = ""
    ignored_unit: str = ""
    custom_label: str = ""
    generic: bool = False

    @property
    def file_only(self):
        return bool(self.conflict or self.generic)

    @property
    def unit_hint(self):
        hint = self.unit
        if self.unit_source == "user":
            hint += " · Unit set by you"
        if self.conflict:
            hint = f"Unit conflict · H5 says {self.conflict}" + (f"\n{hint}" if hint else "")
        if self.ignored_unit:
            hint += f"\nYour saved unit for this name ({self.ignored_unit}) is not used: the file says {self.unit}."
        return hint

    def label(self, name):
        suffix = unit_from_channel_name(name)
        if suffix and normalize_unit(suffix) == normalize_unit(self.unit):
            return name
        if suffix:
            name = bare_name(name)
        return f"{name} ({self.unit})" if self.unit else name


class H5Signals(dict):
    """Keep file metadata with the recording across replay and rollback."""

    def __init__(self, signals=(), units=None):
        super().__init__(signals)
        self.units = units if units is not None else {}

    def with_signals(self, signals):
        return H5Signals(signals, {k: v for k, v in self.units.items() if k in signals})


def bare_name(name):
    return re.sub(r"\s*[([][^)\]]+[)\]]\s*$", "", name)


def is_generic_channel_name(name):
    """Ignore group/device paths and match the entire leaf, case-insensitively."""
    # N is digits: Channel N, Data, aiN, Untitled [N], CHN and Unnamed: N.
    leaf = str(name).rsplit("/", 1)[-1]
    return bool(re.fullmatch(r"Channel \d+|Data|ai\d+|Untitled(?: \d+)?|CH\d+|Unnamed: \d+",
                             leaf, re.IGNORECASE))


def channel_info(data, name, user_units=None, local_units=None, *, derived=False, visible=True):
    metadata = data.units.get(name) if isinstance(data, H5Signals) else None
    suffix = _channel_suffix(name)
    physical = suffix if unit_quantity(suffix) else ""
    file = metadata or FileUnit(physical)
    generic = is_generic_channel_name(name)
    saved = user_units if isinstance(user_units, dict) else {}
    if file.unit:
        # The bare name is only for explaining a shadowed preference.
        ignored = saved.get(name) if not generic else ""
        if not ignored and physical and not is_generic_channel_name(bare_name(name)):
            ignored = saved.get(bare_name(name))
        if not isinstance(ignored, str) or normalize_unit(ignored) == normalize_unit(file.unit):
            ignored = ""
        return ChannelInfo(file.unit, derived, visible, True, file.source, ignored_unit=ignored)
    annotations = (local_units or {}) if file.conflict or generic else saved
    annotation = annotations.get(name)
    unit = annotation.strip() if isinstance(annotation, str) else ""
    # A custom suffix is an exact-match PSD label only. Never persist or lock it.
    label = suffix if not unit and not physical else ""
    return ChannelInfo(unit, derived, visible, unit_source="user" if unit else "",
                       conflict=file.conflict, custom_label=label, generic=generic)


def signal_map(data):
    if isinstance(data, np.ndarray):
        if data.ndim == 1:
            return {"Channel 1": data}
        return {f"Channel {i+1}": data[:, i] for i in range(data.shape[1])}
    signals = {k: v for k, v in data.items() if str(k).lower() != "time"}
    return data.with_signals(signals) if isinstance(data, (LdaRecording, H5Signals)) else signals


@dataclass(frozen=True, eq=False)
class DataContext:
    data: dict
    sampling_rate: float
    source_path: str | None = None
    visible: InitVar[list | None] = None
    source: InitVar[dict | np.ndarray | None] = None
    user_units: InitVar[dict | None] = None
    local_units: InitVar[dict | None] = None
    channels: dict[str, ChannelInfo] = field(init=False)
    array_shape: tuple | None = field(init=False)
    visible_names: tuple[str, ...] = field(init=False)

    def __post_init__(self, visible, source, user_units, local_units):
        signals = signal_map(self.data)
        shape = self.data.shape if isinstance(self.data, np.ndarray) else None
        # The canvas calls a single vector "Data". Matrix selections preserve View order.
        if shape and len(shape) == 1:
            visible = ["Channel 1"]
        original = signal_map(source) if source is not None else signals
        channels = {
            k: channel_info(signals, k, user_units, local_units, derived=k not in original,
                            visible=visible is None or k in visible)
            for k in signals
        }
        names = visible if shape and visible else signals
        object.__setattr__(self, "array_shape", shape)
        object.__setattr__(self, "visible_names", tuple(k for k in names if k in channels and channels[k].visible))
        object.__setattr__(self, "data", signals)
        object.__setattr__(self, "channels", channels)

    @property
    def visible_data(self):
        signals = {k: self.data[k] for k in self.visible_names}
        return self.data.with_signals(signals) if isinstance(self.data, (LdaRecording, H5Signals)) else signals

    def defaults(self, candidates):
        """Prefer visible signals, falling back to eligible channels if none are visible."""
        names = list(candidates)
        return [k for k in names if self.channels[k].visible] or names

    @property
    def source_name(self):
        return os.path.basename(self.source_path) if self.source_path else "Current data"

    @property
    def rate_text(self):
        return f"{self.sampling_rate:.12g} Hz (from main window)"


def _channel_suffix(name):
    match = re.search(r"(?:\(([^()]*)\)|\[([^\[\]]*)\])\s*$", str(name))
    return (match[1] or match[2] or "").strip() if match else ""


def unit_from_channel_name(name):
    """Only physical suffixes can lock a unit or conflict with an H5 attribute."""
    unit = _channel_suffix(name)
    return unit if unit_quantity(unit) else ""
