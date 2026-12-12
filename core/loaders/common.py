"""加载时共享的通道筛选与错误类型。"""


def reference_time_key(data):
    """Only an ungrouped Time channel supplies the plot and processing clock."""
    return next((name for name in data if name.lower() == "time"), None)


def _is_time_channel(name):
    """判断通道名是否为时间轴（兼容带分组前缀如 'G/Time'）。"""
    text = str(name).strip().lower()
    return text == "time" or text.split("/")[-1].strip() == "time"


def _limit_loaded_channels(data_dict, max_data_channels, time_keys=None):
    """保留全部时间通道及前 max_data_channels 个非时间通道。返回 (filtered, kept_data, total_data)。"""
    time_set = {str(k) for k in (time_keys or ())}
    total_data = sum(1 for k in data_dict if str(k) not in time_set and not _is_time_channel(k))
    if max_data_channels is None:
        return data_dict, total_data, total_data

    limited = {}
    kept_data = 0
    for key, values in data_dict.items():
        if str(key) in time_set or _is_time_channel(key):
            limited[key] = values
        elif kept_data < max_data_channels:
            limited[key] = values
            kept_data += 1
    return limited, kept_data, total_data


class _LoadError(ValueError):
    """A user-facing reason without raw file paths or third-party diagnostics."""
