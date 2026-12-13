import numpy as np

from core.loaders.common import _is_time_channel
from core.processing_ops import ProcessingOp


class DataProcessorBase:
    """数据处理基类，包含通用方法和工具函数"""
    
    def __init__(self):
        self.sampling_rate = 1000.0  # Default sampling rate
    
    @staticmethod
    def map_signals(data, selected, transform):
        """Apply a per-signal operation without treating clocks as waveforms."""
        result = {}
        for name, values in data.items():
            if isinstance(values, np.ndarray):
                if _is_time_channel(name):
                    values = values.copy()
                elif not selected or name == selected:
                    values = transform(values)
            result[name] = values
        return result

    @staticmethod
    def validate_time_axis(axis, key):
        label = f"Time axis {key!r}" if key else "Time axis"
        if axis.ndim != 1 or not np.isfinite(axis).all() or not (axis[1:] >= axis[:-1]).all():
            raise ValueError(f"{label} must be finite and non-decreasing")
        if len(axis) > 1 and axis[-1] == axis[0]:
            raise ValueError(f"{label} must have a positive time span")

    def validate_parameters(self, operation, params):
        """验证处理参数"""
        if not params:
            return False, "No parameters provided"
        
        # 获取采样率
        sampling_rate = params.get("sampling_rate", self.sampling_rate)
        if sampling_rate <= 0:
            return False, "Invalid sampling rate"
        
        try:
            operation = ProcessingOp(operation)
        except ValueError:
            return False, f"Unknown operation: {operation}"

        # 验证具体操作的参数
        if operation == ProcessingOp.TRIM:
            start_time = params.get("start_time", 0)
            end_time = params.get("end_time", 10)
            if start_time >= end_time:
                return False, "Start time must be less than end time"
            if start_time < 0 or end_time < 0:
                return False, "Time values must be non-negative"
        
        elif operation in (ProcessingOp.LOW_PASS, ProcessingOp.HIGH_PASS):
            cutoff_hz = params.get("cutoff_hz", 1000)
            nyquist = sampling_rate / 2
            if cutoff_hz <= 0:
                return False, "Cutoff frequency must be positive"
            if cutoff_hz >= nyquist:
                return False, f"Cutoff frequency must be less than Nyquist frequency ({nyquist} Hz)"
        
        elif operation == ProcessingOp.COMBO:
            if params.get("apply_lowpass", True):
                cutoff_hz = params.get("cutoff_hz", 10000)
                nyquist = sampling_rate / 2
                if cutoff_hz <= 0:
                    return False, "Cutoff frequency must be positive"
                if cutoff_hz >= nyquist:
                    return False, f"Cutoff frequency must be less than Nyquist frequency ({nyquist} Hz)"
        
        elif operation == ProcessingOp.HARMONIC_FIT:
            base_freq = params.get("power_frequency", 60)
            if base_freq <= 0:
                return False, "Power frequency must be positive"
        
        elif operation == ProcessingOp.BASELINE:
            fit_start = params.get("fit_start_time", 0)
            fit_end = params.get("fit_end_time", 6)
            if fit_start >= fit_end:
                return False, "Fit start time must be less than fit end time"
        
        return True, "Parameters valid"
    
    def get_time_axis(self, data_length, current_time_axis=None):
        """获取或生成时间轴"""
        if current_time_axis is not None and len(current_time_axis) == data_length:
            return current_time_axis
        else:
            return np.arange(data_length) / self.sampling_rate
    
    def ensure_channel_consistency(self, processed_data, original_data):
        """确保处理后的数据通道一致性"""
        if isinstance(processed_data, dict) and isinstance(original_data, dict):
            # 确保所有通道长度一致
            lengths = [len(data) for data in processed_data.values() if isinstance(data, np.ndarray)]
            if lengths and len(set(lengths)) > 1:
                # 如果长度不一致，以最短的为准
                min_length = min(lengths)
                for channel in processed_data:
                    if isinstance(processed_data[channel], np.ndarray):
                        processed_data[channel] = processed_data[channel][:min_length]
        
        return processed_data
