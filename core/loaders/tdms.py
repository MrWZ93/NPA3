import logging
import os
from datetime import datetime

import numpy as np

from core.data_context import AcquisitionSignals
from core.units import unit_quantity
from core.lda_recording import SCHEMA, read_lda_tdms
from .common import _is_time_channel

logger = logging.getLogger(__name__)

try:
    import nptdms
    TDMS_SUPPORT = True
except ImportError:
    TDMS_SUPPORT = False
    logger.warning("TDMS support unavailable without nptdms")


def _load_tdms(self, file_path, max_data_channels=None, *, stream=None):
    """加载TDMS文件（默认仅读取 Time 与前 max_data_channels 个数据通道）"""
    self.replace_data(AcquisitionSignals())
    increments = []
    unloaded = []
    total_channels = 0
    total_data_channels = 0
    loaded_data_channels = 0
    group_count = 0

    with nptdms.TdmsFile.open(stream if stream is not None else file_path) as tdms_file:
        if tdms_file.properties.get("schema") == SCHEMA:
            recording, rate, info = read_lda_tdms(tdms_file, max_data_channels, unloaded=unloaded)
            self.replace_data(recording)
            self.sampling_rate = rate
            self._update_processors_sampling_rate()
            self.file_info = {
                "File Type": "TDMS", "File Path": file_path,
                "File Size": f"{os.path.getsize(file_path) / (1024*1024):.2f} MB",
                "Modified Time": datetime.fromtimestamp(os.path.getmtime(file_path)).strftime('%Y-%m-%d %H:%M:%S'),
                "Sampling Rate": f"{rate:.10g} Hz", **info,
            }
            return tuple(unloaded)
        groups = tdms_file.groups()
        group_count = len(groups)
        for group in groups:
            for channel in group.channels():
                total_channels += 1
                channel_name = f"{group.name}/{channel.name}"
                is_time = _is_time_channel(channel.name)
                if not is_time:
                    total_data_channels += 1

                # 波形通道通常带有采样间隔 wf_increment（秒）
                try:
                    increment = float(channel.properties.get("wf_increment", 0) or 0)
                    if increment > 0 and np.isfinite(increment):
                        increments.append(increment)
                except (TypeError, ValueError):
                    pass

                if is_time or max_data_channels is None or loaded_data_channels < max_data_channels:
                    self.current_data[channel_name] = channel[:]
                    unit = channel.properties.get("unit_string")
                    if isinstance(unit, str) and unit_quantity(unit) == "voltage":
                        self.current_data.raw_units[channel_name] = unit.strip()
                    if not is_time:
                        loaded_data_channels += 1
                else:
                    unloaded.append(channel_name)

    self.file_info = {
        "File Type": "TDMS",
        "File Path": file_path,
        "File Size": f"{os.path.getsize(file_path) / (1024*1024):.2f} MB",
        "Modified Time": datetime.fromtimestamp(os.path.getmtime(file_path)).strftime('%Y-%m-%d %H:%M:%S'),
        "Groups": group_count,
        "Channels": total_channels,
    }
    if loaded_data_channels < total_data_channels:
        self.file_info["Loaded Channels"] = (
            f"{loaded_data_channels} of {total_data_channels} data channels"
        )
    
    # 文件里记录了采样间隔、且各通道一致时，自动得到采样率
    if increments and max(increments) - min(increments) <= 1e-9 * max(increments):
        rate = 1.0 / increments[0]
        if abs(rate - round(rate)) < 1e-6 * rate:   # 1/1e-5 这类浮点误差
            rate = float(round(rate))
        self.sampling_rate = rate
        self._update_processors_sampling_rate()
        self.file_info["Sampling Rate"] = f"{self.sampling_rate:.10g} Hz"
    return tuple(unloaded)
