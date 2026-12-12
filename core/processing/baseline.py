import logging

import numpy as np

from .base import DataProcessorBase

logger = logging.getLogger(__name__)


class BaselineCorrectionProcessor(DataProcessorBase):
    """基线校正处理器 - 基于用户参考代码实现"""
    
    def process(self, data, params, current_time_axis=None):
        """基线校正处理"""
        fit_start_time = params.get("fit_start_time", 0.0)
        fit_end_time = params.get("fit_end_time", 6.0)
        correction_method = params.get("correction_method", "linear")
        preserve_mean = params.get("preserve_mean", True)
        sampling_rate = params.get("sampling_rate", self.sampling_rate)
        selected_channel = params.get("channel", None)
        
        logger.debug("Starting baseline correction")
        
        processed_data = {}
        
        if isinstance(data, dict):
            channels_to_process = [selected_channel] if selected_channel else data.keys()
            
            for channel in data.keys():
                channel_data = data[channel]
                
                if channel in channels_to_process or channel == "Time":
                    if isinstance(channel_data, np.ndarray):
                        if channel == "Time":
                            # 时间通道不进行校正
                            processed_data[channel] = channel_data.copy()
                        else:
                            # 进行基线校正
                            baseline_method = params.get("baseline_method", "first_n_seconds")
                            first_n_seconds = params.get("first_n_seconds", 4.0)
                            processed_data[channel] = self._correct_baseline_reference_style(
                                channel, channel_data, fit_start_time, fit_end_time,
                                correction_method, preserve_mean, sampling_rate, 
                                current_time_axis, data, baseline_method, first_n_seconds
                            )
                    else:
                        processed_data[channel] = channel_data
                else:
                    processed_data[channel] = channel_data
        
        elif isinstance(data, np.ndarray):
            # 对NumPy数组进行基线校正
            time_axis = self.get_time_axis(len(data), current_time_axis)
            baseline_method = params.get("baseline_method", "first_n_seconds")
            first_n_seconds = params.get("first_n_seconds", 4.0)
            processed_data = self._correct_baseline_array_reference_style(
                data, time_axis, fit_start_time, fit_end_time,
                correction_method, preserve_mean, baseline_method, first_n_seconds
            )
        
        return processed_data
    
    def _correct_baseline_reference_style(self, channel, data, fit_start_time, fit_end_time,
                                         correction_method, preserve_mean, sampling_rate, 
                                         current_time_axis, all_data, baseline_method=None, first_n_seconds=None):
        """对单个通道进行基线校正 - 参考用户代码实现"""
        # 获取时间轴数据
        if current_time_axis is not None and len(current_time_axis) == len(data):
            time_data = current_time_axis
            logger.debug("Using visual time axis")
        elif "Time" in all_data:
            time_data = all_data["Time"]
            logger.debug("Using recorded time axis")
        else:
            time_data = np.arange(len(data)) / sampling_rate
            logger.debug("Generating time axis from sampling rate")

        # 计算相对时间（从0开始）- 与用户参考代码一致
        if not len(time_data):
            # Preserve the empty-axis error previously raised by range diagnostics.
            np.min(time_data)
        time_start = time_data[0]
        relative_time = time_data - time_start

        # 根据基线校正方法选择拟合区域
        if baseline_method == "first_n_seconds" and first_n_seconds is not None:
            # 方法1：选择前N秒（与用户参考代码一致）
            logger.debug("Fitting initial interval")
            fit_mask = relative_time <= first_n_seconds  # 与用户参考代码完全一致
        else:
            # 方法2：选择时间范围（高级方式）
            logger.debug("Fitting selected interval")
            fit_mask = (relative_time >= fit_start_time) & (relative_time <= fit_end_time)
        
        if not np.any(fit_mask):
            if baseline_method == "first_n_seconds":
                raise ValueError(f"First N seconds: {first_n_seconds:.3f}s exceeds data range [{np.min(relative_time):.3f}s, {np.max(relative_time):.3f}s]")
            else:
                raise ValueError(f"Fit time range [{fit_start_time:.3f}s, {fit_end_time:.3f}s] exceeds data range [{np.min(relative_time):.3f}s, {np.max(relative_time):.3f}s]")
        
        fit_time = relative_time[fit_mask]
        fit_data = data[fit_mask]

        # 进行线性拟合 - 与用户参考代码一致
        if correction_method == "linear":
            # 使用线性拟合 (y = ax + b)
            coeffs = np.polyfit(fit_time, fit_data, 1)
            slope = coeffs[0]  # 斜率
            intercept = coeffs[1]  # 截距

            # 计算拟合线在所有时间点的值（使用相对时间）- 与用户参考代码一致
            fitted_line = slope * relative_time + intercept
            
        else:
            # 对于非线性拟合，使用通用方法
            fitted_line = self._fit_baseline_reference_style(fit_time, fit_data, relative_time, correction_method)
        
        # 用整体数据减去拟合的斜率趋势（去趋势化处理）- 与用户参考代码一致
        if preserve_mean:
            original_mean = np.mean(data)
            processed_data = data - fitted_line + intercept
        else:
            processed_data = data - fitted_line

        return processed_data
    
    def _correct_baseline_array_reference_style(self, data, time_axis, fit_start_time, fit_end_time,
                                               correction_method, preserve_mean, baseline_method=None, first_n_seconds=None):
        """对NumPy数组进行基线校正 - 参考用户代码实现"""
        # 计算相对时间（从0开始）
        time_start = time_axis[0]
        relative_time = time_axis - time_start
        
        # 根据基线校正方法选择拟合区域
        if baseline_method == "first_n_seconds" and first_n_seconds is not None:
            fit_mask = relative_time <= first_n_seconds
        else:
            fit_mask = (relative_time >= fit_start_time) & (relative_time <= fit_end_time)
        
        if not np.any(fit_mask):
            raise ValueError(f"Fit time range is outside the data range")
        
        if data.ndim == 1:
            fit_time = relative_time[fit_mask]
            fit_data = data[fit_mask]
            
            if correction_method == "linear":
                # 线性拟合
                coeffs = np.polyfit(fit_time, fit_data, 1)
                slope, intercept = coeffs[0], coeffs[1]
                fitted_line = slope * relative_time + intercept
            else:
                fitted_line = self._fit_baseline_reference_style(fit_time, fit_data, relative_time, correction_method)
            
            if preserve_mean:
                return data - fitted_line + np.mean(data)
            else:
                return data - fitted_line
        else:
            # 多通道数据
            corrected_data = np.zeros_like(data)
            for i in range(data.shape[1]):
                fit_time = relative_time[fit_mask]
                fit_data = data[fit_mask, i]
                
                if correction_method == "linear":
                    coeffs = np.polyfit(fit_time, fit_data, 1)
                    slope, intercept = coeffs[0], coeffs[1]
                    fitted_line = slope * relative_time + intercept
                else:
                    fitted_line = self._fit_baseline_reference_style(fit_time, fit_data, relative_time, correction_method)
                
                if preserve_mean:
                    corrected_data[:, i] = data[:, i] - fitted_line + np.mean(data[:, i])
                else:
                    corrected_data[:, i] = data[:, i] - fitted_line
            
            return corrected_data
    
    def _fit_baseline_reference_style(self, fit_time, fit_data, full_time, method):
        """拟合基线 - 参考用户代码实现"""
        if method == "linear":
            coeffs = np.polyfit(fit_time, fit_data, 1)
            slope, intercept = coeffs[0], coeffs[1]
            fitted_baseline = slope * full_time + intercept
        elif method == "poly2":
            coeffs = np.polyfit(fit_time, fit_data, 2)
            fitted_baseline = np.polyval(coeffs, full_time)
        elif method == "poly3":
            coeffs = np.polyfit(fit_time, fit_data, 3)
            fitted_baseline = np.polyval(coeffs, full_time)
        else:
            # 默认使用线性拟合
            coeffs = np.polyfit(fit_time, fit_data, 1)
            slope, intercept = coeffs[0], coeffs[1]
            fitted_baseline = slope * full_time + intercept
        
        return fitted_baseline
    
    def _fit_baseline(self, fit_time, fit_data, full_time, method):
        """拟合基线 - 保留旧版本兼容性"""
        if method == "linear":
            coeffs = np.polyfit(fit_time, fit_data, 1)
        elif method == "poly2":
            coeffs = np.polyfit(fit_time, fit_data, 2)
        elif method == "poly3":
            coeffs = np.polyfit(fit_time, fit_data, 3)
        else:
            # 默认使用线性拟合
            coeffs = np.polyfit(fit_time, fit_data, 1)
        
        fitted_baseline = np.polyval(coeffs, full_time)
        return fitted_baseline
