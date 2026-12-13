import logging
import os
from datetime import datetime

logger = logging.getLogger(__name__)

try:
    import pyabf
    ABF_SUPPORT = True
except ImportError:
    ABF_SUPPORT = False
    logger.warning("ABF support unavailable without pyabf")


def _load_abf(self, file_path, max_data_channels=None):
    """加载ABF文件"""
    abf = pyabf.ABF(file_path)
    
    # 获取基本信息
    self.file_info = {
        "File Type": "ABF",
        "File Path": file_path,
        "File Size": f"{os.path.getsize(file_path) / (1024*1024):.2f} MB",
        "Modified Time": datetime.fromtimestamp(os.path.getmtime(file_path)).strftime('%Y-%m-%d %H:%M:%S'),
        "Channels": abf.channelCount,
        "Sampling Rate": f"{abf.dataRate} Hz",
        "Sample Points": abf.sweepPointCount,
        "Protocol": abf.protocol,
        "Creation Time": abf.abfDateTime
    }
    
    # 加载数据
    self.replace_data({})
    count = abf.channelCount if max_data_channels is None else min(abf.channelCount, max_data_channels)
    for i in range(count):
        abf.setSweep(sweepNumber=0, channel=i)
        self.current_data[f"Channel {i+1}"] = abf.sweepY
    if count < abf.channelCount:
        self.file_info["Loaded Channels"] = f"{count} of {abf.channelCount} data channels"
    
    # Store the sampling rate
    self.sampling_rate = abf.dataRate
    self._update_processors_sampling_rate()
    return tuple(f"Channel {i+1}" for i in range(count, abf.channelCount))
