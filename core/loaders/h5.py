import os
from datetime import datetime

import h5py
import numpy as np

from core.lda_recording import H5_SCHEMA, LdaRecording
from .common import _is_time_channel


def _load_h5(self, file_path, max_data_channels=None):
    """加载H5文件（保留 Time 数据集并默认最多读取前 max_data_channels 个数据通道）"""
    with h5py.File(file_path, 'r') as h5file:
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
        if h5file.attrs.get("npa_schema") == H5_SCHEMA:
            recording, total = LdaRecording.from_h5(h5file, max_data_channels)
            self.replace_data(recording)
            self.file_info.update({"Schema": H5_SCHEMA, "Channels": total,
                                   "XE observations": len(self.current_data.elapsed)})
            return
        
        # 加载主要数据集
        self.replace_data({})
        total_data_channels = 0
        loaded_data_channels = 0
        
        def extract_datasets(name, obj):
            nonlocal total_data_channels, loaded_data_channels
            if isinstance(obj, h5py.Dataset):
                # 只加载数值型数据集
                if obj.shape and obj.size and obj.dtype.kind in 'iuf':
                    is_time = _is_time_channel(name)
                    if not is_time:
                        total_data_channels += 1
                        if max_data_channels is not None and loaded_data_channels >= max_data_channels:
                            return
                    # A failed selected dataset invalidates the whole load.
                    self.current_data[name] = obj[:]
                    if not is_time:
                        loaded_data_channels += 1

        h5file.visititems(extract_datasets)
        if loaded_data_channels < total_data_channels:
            self.file_info["Loaded Channels"] = (
                f"{loaded_data_channels} of {total_data_channels} data channels"
            )
