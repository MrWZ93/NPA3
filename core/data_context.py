"""Analysis snapshots. Replay replaces arrays, so only the channel map needs copying."""
from dataclasses import InitVar, dataclass, field
import os
import re

import numpy as np

from core.lda_recording import LdaRecording


@dataclass(frozen=True)
class ChannelInfo:
    unit: str
    derived: bool
    visible: bool


def signal_map(data):
    if isinstance(data, np.ndarray):
        if data.ndim == 1:
            return {"Channel 1": data}
        return {f"Channel {i+1}": data[:, i] for i in range(data.shape[1])}
    signals = {k: v for k, v in data.items() if str(k).lower() != "time"}
    return data.with_signals(signals) if isinstance(data, LdaRecording) else signals


@dataclass(frozen=True, eq=False)
class DataContext:
    data: dict
    sampling_rate: float
    source_path: str | None = None
    visible: InitVar[list | None] = None
    source: InitVar[dict | np.ndarray | None] = None
    channels: dict[str, ChannelInfo] = field(init=False)
    array_shape: tuple | None = field(init=False)
    visible_names: tuple[str, ...] = field(init=False)

    def __post_init__(self, visible, source):
        signals = signal_map(self.data)
        shape = self.data.shape if isinstance(self.data, np.ndarray) else None
        # The canvas calls a single vector "Data". Matrix selections preserve View order.
        if shape and len(shape) == 1:
            visible = ["Channel 1"]
        original = signal_map(source) if source is not None else signals
        channels = {
            k: ChannelInfo(unit_from_channel_name(k), k not in original, visible is None or k in visible)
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
        return self.data.with_signals(signals) if isinstance(self.data, LdaRecording) else signals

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


def unit_from_channel_name(name):
    """从 "Dev1/Current (nA)" 这类通道名里取出单位；取不到时返回空字符串"""
    match = re.search(r"[\(\[]\s*([^\)\]]{1,8})\s*[\)\]]\s*$", str(name))
    return match.group(1).strip() if match else ""
