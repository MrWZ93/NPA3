import logging

import numpy as np

from core.lda_recording import LdaRecording
from core.loaders.common import _is_time_channel, reference_time_key
from .base import DataProcessorBase

logger = logging.getLogger(__name__)


def _fill_copy(data, first, last, channel_name):
    """Promote integer signals without rounding any retained samples."""
    if data.dtype.kind not in "iu":
        return data.copy()
    if data.dtype.itemsize == 8:
        # Casting back from 2**63 or 2**64 can saturate at the original maximum.
        upper_bound = 2.0**(63 if data.dtype.kind == "i" else 64)
        for kept in (data[:first], data[last:]):
            converted = kept.astype(np.float64)
            if (converted >= upper_bound).any() or not np.array_equal(converted.astype(data.dtype), kept):
                raise ValueError(f"Smart Fill cannot convert channel {channel_name!r}: "
                                 "retained samples cannot be represented exactly as float64")
    return data.astype(np.float64)


class TrimProcessor(DataProcessorBase):
    """数据裁切处理器 - 支持正剪切和负剪切"""

    def process(self, data, params, current_time_axis=None):
        """所有通道共用一个闭合时间区间，对应样本切片 [first, last)。"""
        start_time = params.get("start_time", 0)
        end_time = params.get("end_time", 10.0)
        sampling_rate = params.get("sampling_rate", self.sampling_rate)
        selected_channel = params.get("channel")
        positive = params.get("trim_mode", "positive") == "positive"
        negative_strategy = params.get("negative_strategy", "smart_fill")
        delete_shift = not positive and negative_strategy == "delete_shift"

        # Keep the legacy normal sampler, isolating seeded replay from global RNG state.
        self._rng = np.random.RandomState(params["fill_seed"]) if "fill_seed" in params else np.random

        logger.debug("Starting trim")
        if isinstance(data, dict):
            time_key = reference_time_key(data)
            reference = data[time_key] if time_key else next(
                (v for v in data.values() if isinstance(v, np.ndarray)), None)
            if reference is None:
                return data.copy()
            n = len(reference)
            for name, values in data.items():
                if isinstance(values, np.ndarray) and len(values) != n:
                    raise ValueError(f"Channel {name!r} must have the same length as the time axis")
        elif isinstance(data, np.ndarray):
            time_key = None
            n = len(data)
        else:
            return {}

        has_axis = current_time_axis is not None and len(current_time_axis) == n
        if time_key:
            axis = np.asarray(data[time_key])
        elif has_axis:
            axis = np.asarray(current_time_axis)
        else:
            axis = np.arange(n) / sampling_rate

        if time_key or has_axis:
            if axis.ndim != 1 or not np.isfinite(axis).all() or not (axis[1:] >= axis[:-1]).all():
                raise ValueError("Time axis must be finite and non-decreasing")
            if n > 1 and axis[-1] == axis[0]:
                raise ValueError("A recording with multiple samples must have a positive time span")

        first = axis.searchsorted(start_time)
        last = axis.searchsorted(end_time, side="right")
        outside = first == n or last == 0
        if first == last:
            if not outside:
                if isinstance(data, LdaRecording):
                    raise ValueError("No electrical samples in the selected interval")
                raise ValueError("No samples in the selected interval")
            # 原按采样率裁切的路径对完全越界的区间取最近的边界点。
            if n and (isinstance(data, np.ndarray) or not (time_key or has_axis)):
                first = min(first, n - 1)
                last = first + 1
                has_axis = False
            elif positive:
                raise ValueError("Time range is outside the data range")
            else:
                return data.copy()
        if delete_shift and first == 0 and last == n:
            raise ValueError("The selection removes the entire recording")

        if isinstance(data, dict):
            processed_data = {}
            if not time_key and not outside:
                if positive:
                    processed_data["Time"] = axis[first:last].copy()
                elif delete_shift:
                    processed_data["Time"] = self._delete_shift(axis, first, last, is_time=True)

            for channel, values in data.items():
                if not isinstance(values, np.ndarray):
                    processed_data[channel] = values
                elif positive:
                    processed_data[channel] = values[first:last].copy()
                elif delete_shift:
                    processed_data[channel] = self._delete_shift(values, first, last, _is_time_channel(channel))
                elif _is_time_channel(channel) or (selected_channel and channel != selected_channel):
                    processed_data[channel] = values.copy()
                else:
                    processed_data[channel] = self._smart_fill_data(values, first, last, channel)
            return processed_data

        if positive:
            result = data[first:last].copy()
            if has_axis:
                return {"Time": axis[first:last].copy(), "Data": result}
            return result
        return self._negative_trim_array_data(
            data, first, last, axis if has_axis else None, negative_strategy, selected_channel)

    @staticmethod
    def _delete_shift(data, first, last, is_time=False):
        result = np.concatenate((data[:first], data[last:]))
        if is_time and last < len(data):
            # 与 LdaRecording.trim 一致。删至末尾时没有需要平移的样本。
            result[first:] -= data[last] - data[first]
        return result

    def _negative_trim_array_data(self, data, first, last, axis, strategy, selected_channel):
        """负剪切NumPy数组数据"""
        if strategy == "delete_shift":
            result = self._delete_shift(data, first, last)
            if axis is not None:
                return {"Time": self._delete_shift(axis, first, last, is_time=True), "Data": result}
            return result

        if data.ndim == 1:
            return self._smart_fill_data(data, first, last, "Data")
        # A matrix has a single dtype, including columns outside the selection.
        processed_data = np.empty_like(data, dtype=np.float64 if data.dtype.kind in "iu" else data.dtype)
        for i in range(data.shape[1]):
            name = f"Channel {i+1}"
            if not selected_channel or selected_channel == name:
                processed_data[:, i] = self._smart_fill_data(data[:, i], first, last, name)
            else:
                processed_data[:, i] = _fill_copy(data[:, i], 0, 0, name)
        return processed_data

    @np.errstate(invalid="ignore", over="ignore")
    def _smart_fill_data(self, data, start_sample, end_sample, channel_name):
        """智能数据填补：基于前后10个数据点的统计特征生成新数据"""
        logger.debug("Filling removed interval")
        
        # 获取前10个和后10个数据点
        before_start = max(0, start_sample - 10)
        before_data = data[before_start:start_sample]
        
        after_end = min(len(data), end_sample + 10)
        after_data = data[end_sample:after_end]
        
        # 计算统计特征
        if len(before_data) > 0 and len(after_data) > 0:
            # 基准值：前后数据的均值
            before_mean = np.mean(before_data)
            after_mean = np.mean(after_data)
            fill_mean = (before_mean + after_mean) / 2.0
            
            # 标准差：前后数据的标准差
            before_std = np.std(before_data)
            after_std = np.std(after_data)
            fill_std = (before_std + after_std) / 2.0
            
        elif len(before_data) > 0:
            # 只有前面数据
            fill_mean = np.mean(before_data)
            fill_std = np.std(before_data)
        elif len(after_data) > 0:
            # 只有后面数据
            fill_mean = np.mean(after_data)
            fill_std = np.std(after_data)
        else:
            raise ValueError(f"Smart Fill cannot fill channel {channel_name!r}: "
                             "the selection covers the entire recording and leaves no reference samples")

        if not np.isfinite(fill_mean) or not np.isfinite(fill_std):
            cause = ("calculation overflow" if np.isfinite(before_data).all() and np.isfinite(after_data).all()
                     else "NaN or Inf in samples next to the selected interval")
            raise ValueError(f"Smart Fill cannot fill channel {channel_name!r}: "
                             f"neighbouring mean or standard deviation is not finite ({cause})")

        # 防止标准差为0
        if fill_std == 0:
            fill_std = 0.01
        
        # 生成新数据
        processed_data = _fill_copy(data, start_sample, end_sample, channel_name)
        fill_length = end_sample - start_sample
        fill_data = self._rng.normal(fill_mean, fill_std, fill_length)

        # 填补数据
        processed_data[start_sample:end_sample] = fill_data
        if not np.isfinite(processed_data[start_sample:end_sample]).all():
            raise ValueError(f"Smart Fill produced non-finite samples in channel {channel_name!r}")
        
        return processed_data
