import logging

import numpy as np
from scipy import signal

from .base import DataProcessorBase

logger = logging.getLogger(__name__)


class FilterProcessor(DataProcessorBase):
    """滤波处理器 - 支持零相位 SOS (sosfiltfilt) 和标准 IIR 滤波"""
    
    def design_filter(self, filter_type, cutoff_hz, sampling_rate, order=4):
        """设计传统滤波器 (b, a)"""
        nyquist = sampling_rate / 2
        
        # 安全检查：确保截止频率小于奈奎斯特频率
        if cutoff_hz >= nyquist:
            cutoff_hz = 0.99 * nyquist
        
        # 转换为归一化频率
        cutoff_norm = cutoff_hz / nyquist
        
        try:
            b, a = signal.butter(order, cutoff_norm, filter_type)
            return b, a
        except Exception as e:
            raise ValueError(f"Filter design failed: {str(e)}")

    def design_sos_filter(self, filter_type, cutoff_hz, sampling_rate, order=4):
        """设计零相位SOS滤波器 (Second-Order Sections，数值稳定性更高)"""
        nyquist = sampling_rate / 2.0
        if cutoff_hz >= nyquist:
            cutoff_hz = 0.99 * nyquist
        try:
            sos = signal.butter(order, cutoff_hz, btype=filter_type, output='sos', fs=sampling_rate)
            return sos
        except Exception as e:
            raise ValueError(f"SOS filter design failed: {str(e)}")
    
    def apply_filter(self, data, b, a):
        """应用滤波器 (filtfilt)"""
        if data.ndim == 1:
            return signal.filtfilt(b, a, data)
        else:
            # 多通道数据
            filtered_data = np.zeros_like(data)
            for i in range(data.shape[1]):
                filtered_data[:, i] = signal.filtfilt(b, a, data[:, i])
            return filtered_data

    def apply_sos_filter(self, data, sos):
        """应用零相位SOS滤波器 (sosfiltfilt)"""
        if data.ndim == 1:
            return signal.sosfiltfilt(sos, data)
        else:
            filtered_data = np.zeros_like(data)
            for i in range(data.shape[1]):
                filtered_data[:, i] = signal.sosfiltfilt(sos, data[:, i])
            return filtered_data
    
    def process_lowpass(self, data, params, current_time_axis=None):
        """低通滤波处理 (默认采用零相位 sosfiltfilt)"""
        cutoff_hz = params.get("cutoff_hz", 1000)
        sampling_rate = params.get("sampling_rate", self.sampling_rate)
        selected_channel = params.get("channel", None)
        order = int(params.get("order", 4))
        use_sos = params.get("use_sos", True)
        
        if use_sos:
            sos = self.design_sos_filter('low', cutoff_hz, sampling_rate, order=order)
            return self._apply_sos_to_data(data, sos, selected_channel)
        else:
            b, a = self.design_filter('low', cutoff_hz, sampling_rate, order=order)
            return self._apply_filter_to_data(data, b, a, selected_channel)
    
    def process_highpass(self, data, params, current_time_axis=None):
        """高通滤波处理 (默认采用零相位 sosfiltfilt)"""
        cutoff_hz = params.get("cutoff_hz", 1000)
        sampling_rate = params.get("sampling_rate", self.sampling_rate)
        selected_channel = params.get("channel", None)
        order = int(params.get("order", 4))
        use_sos = params.get("use_sos", True)
        
        if use_sos:
            sos = self.design_sos_filter('high', cutoff_hz, sampling_rate, order=order)
            return self._apply_sos_to_data(data, sos, selected_channel)
        else:
            b, a = self.design_filter('high', cutoff_hz, sampling_rate, order=order)
            return self._apply_filter_to_data(data, b, a, selected_channel)
    
    def _apply_filter_to_data(self, data, b, a, selected_channel=None):
        """将传统滤波器应用到数据"""
        processed_data = {}
        
        if isinstance(data, dict):
            channels_to_process = [selected_channel] if selected_channel else data.keys()
            
            for channel in data.keys():
                channel_data = data[channel]
                
                if channel in channels_to_process or channel == "Time":
                    if isinstance(channel_data, np.ndarray):
                        if channel == "Time":
                            # 时间通道不进行滤波
                            processed_data[channel] = channel_data.copy()
                        else:
                            # 应用滤波
                            processed_data[channel] = signal.filtfilt(b, a, channel_data)
                    else:
                        processed_data[channel] = channel_data
                else:
                    processed_data[channel] = channel_data
        
        elif isinstance(data, np.ndarray):
            processed_data = self.apply_filter(data, b, a)
        
        return processed_data

    def _apply_sos_to_data(self, data, sos, selected_channel=None):
        """将SOS零相位滤波器应用到数据"""
        processed_data = {}
        
        if isinstance(data, dict):
            channels_to_process = [selected_channel] if selected_channel else data.keys()
            
            for channel in data.keys():
                channel_data = data[channel]
                
                if channel in channels_to_process or channel == "Time":
                    if isinstance(channel_data, np.ndarray):
                        if channel == "Time":
                            # 时间通道不进行滤波
                            processed_data[channel] = channel_data.copy()
                        else:
                            # 应用零相位滤波
                            processed_data[channel] = signal.sosfiltfilt(sos, channel_data)
                    else:
                        processed_data[channel] = channel_data
                else:
                    processed_data[channel] = channel_data
        
        elif isinstance(data, np.ndarray):
            processed_data = self.apply_sos_filter(data, sos)
        
        return processed_data


class HarmonicFitProcessor(DataProcessorBase):
    """
    工频谐波拟合消除处理器 (非 Notch 陷波器)
    对信号每段拟合 60 Hz (或 50 Hz) 及其前 10 次谐波的 sin/cos 并直接相减。
    彻底避免传统 Notch 滤波器的边沿振铃 (Ringing) 效应，完美保留快沿事件幅度和上升时间。
    """
    
    def remove_harmonics_1d(self, data, sampling_rate, base_freq=60.0, num_harmonics=10, segment_duration=1.0):
        """
        对单通道一维数据按段拟合 base_freq 及其前 num_harmonics 次谐波的 sin/cos，并直接相减。
        """
        if not isinstance(data, np.ndarray) or data.size == 0:
            return data
            
        data_clean = data.copy().astype(np.float64)
        n_samples = len(data_clean)
        nyquist = sampling_rate / 2.0
        
        # 筛选低于奈奎斯特频率的有效谐波
        valid_harmonics = [k for k in range(1, num_harmonics + 1) if k * base_freq < nyquist * 0.95]
        if not valid_harmonics:
            return data_clean
            
        # 计算每段的周期数与点数（确保每段包含整数个 base_freq 周期，消除频谱泄漏）
        n_cycles = max(1, int(round(segment_duration * base_freq)))
        L = int(round(n_cycles * sampling_rate / base_freq))
        if L > n_samples:
            L = n_samples
            
        t_seg = np.arange(L) / sampling_rate
        t_centered = t_seg - np.mean(t_seg)
        cols = [np.ones(L), t_centered]
        for k in valid_harmonics:
            cols.append(np.cos(2 * np.pi * k * base_freq * t_seg))
            cols.append(np.sin(2 * np.pi * k * base_freq * t_seg))
        X = np.column_stack(cols)
        
        with np.errstate(all='ignore'):
            try:
                XtX_inv_Xt = np.linalg.pinv(X)
            except Exception:
                XtX_inv_Xt = np.linalg.lstsq(X, np.eye(L), rcond=None)[0]
                
            num_full_segs = n_samples // L
            for i in range(num_full_segs):
                s = i * L
                e = s + L
                seg = data_clean[s:e]
                coeffs = XtX_inv_Xt @ seg
                # 只减去谐波分量 (索引 2:)，保留常数基线与慢趋势项
                hum_fit = X[:, 2:] @ coeffs[2:]
                data_clean[s:e] -= hum_fit
                
            # 处理尾部不足一个标准分段的剩余样本
            if num_full_segs * L < n_samples:
                s = num_full_segs * L
                seg_rem = data_clean[s:]
                L_rem = len(seg_rem)
                if L_rem > len(valid_harmonics) * 2 + 2:
                    t_rem = np.arange(L_rem) / sampling_rate
                    t_rem_c = t_rem - np.mean(t_rem)
                    cols_rem = [np.ones(L_rem), t_rem_c]
                    for k in valid_harmonics:
                        cols_rem.append(np.cos(2 * np.pi * k * base_freq * t_rem))
                        cols_rem.append(np.sin(2 * np.pi * k * base_freq * t_rem))
                    X_rem = np.column_stack(cols_rem)
                    coeffs_rem = np.linalg.lstsq(X_rem, seg_rem, rcond=None)[0]
                    hum_rem = X_rem[:, 2:] @ coeffs_rem[2:]
                    data_clean[s:] -= hum_rem
                    
        return data_clean
        
    def process_harmonic_fit(self, data, params, current_time_axis=None):
        """工频谐波拟合处理接口"""
        base_freq = float(params.get("power_frequency", 60.0))
        num_harmonics = int(params.get("harmonics_count", 10))
        segment_duration = float(params.get("segment_duration", 1.0))
        sampling_rate = float(params.get("sampling_rate", self.sampling_rate))
        selected_channel = params.get("channel", None)
        
        processed_data = {}
        if isinstance(data, dict):
            channels_to_process = [selected_channel] if selected_channel else data.keys()
            for channel in data.keys():
                channel_data = data[channel]
                if (channel in channels_to_process or channel == "Time") and isinstance(channel_data, np.ndarray):
                    if channel == "Time":
                        processed_data[channel] = channel_data.copy()
                    else:
                        processed_data[channel] = self.remove_harmonics_1d(
                            channel_data, sampling_rate, base_freq, num_harmonics, segment_duration
                        )
                else:
                    processed_data[channel] = channel_data
        elif isinstance(data, np.ndarray):
            if data.ndim == 1:
                processed_data = self.remove_harmonics_1d(
                    data, sampling_rate, base_freq, num_harmonics, segment_duration
                )
            else:
                processed_data = np.zeros_like(data, dtype=np.float64)
                for i in range(data.shape[1]):
                    processed_data[:, i] = self.remove_harmonics_1d(
                        data[:, i], sampling_rate, base_freq, num_harmonics, segment_duration
                    )
        else:
            processed_data = data
            
        return processed_data


class ComboFilterProcessor(DataProcessorBase):
    """
    组合滤波处理器：
    1. 工频谐波正余弦分段拟合消除 (60 Hz 及前 10 次谐波，无边沿振铃)
    2. 零相位低通滤波 (sosfiltfilt，默认 10 kHz，σ 显著降低且上升时间不变)
    """
    def __init__(self, harmonic_processor=None, filter_processor=None):
        super().__init__()
        self.harmonic_processor = harmonic_processor or HarmonicFitProcessor()
        self.filter_processor = filter_processor or FilterProcessor()
        
    def process(self, data, params, current_time_axis=None):
        sampling_rate = float(params.get("sampling_rate", self.sampling_rate))
        apply_harmonic = params.get("apply_hum_removal", True)
        apply_lowpass = params.get("apply_lowpass", True)
        
        current = data
        # 第一步：拟合消除工频谐波
        if apply_harmonic:
            current = self.harmonic_processor.process_harmonic_fit(current, params, current_time_axis)
            
        # 第二步：零相位低通滤波
        if apply_lowpass:
            lowpass_params = dict(params)
            lowpass_params["cutoff_hz"] = float(params.get("cutoff_hz", 10000.0))
            lowpass_params["order"] = int(params.get("filter_order", 4))
            lowpass_params["use_sos"] = True
            lowpass_params["sampling_rate"] = sampling_rate
            current = self.filter_processor.process_lowpass(current, lowpass_params, current_time_axis)
            
        return current


class NotchFilterProcessor(DataProcessorBase):
    """陷波滤波处理器"""
    
    def design_notch_filter(self, freq, quality_factor, sampling_rate):
        """设计陷波滤波器"""
        try:
            b, a = signal.iirnotch(freq, quality_factor, sampling_rate)
            return b, a
        except Exception as e:
            raise ValueError(f"Notch filter design failed: {str(e)}")
    
    def get_frequencies_to_remove(self, base_freq, remove_harmonics, max_harmonic, sampling_rate):
        """获取需要移除的频率列表"""
        frequencies = [base_freq]
        
        if remove_harmonics:
            nyquist = sampling_rate / 2
            for harmonic in range(2, max_harmonic + 1):
                harmonic_freq = base_freq * harmonic
                if harmonic_freq < nyquist * 0.95:  # 留5%余量
                    frequencies.append(harmonic_freq)
        
        return frequencies
    
    def process_ac_notch(self, data, params, current_time_axis=None):
        """AC陷波滤波处理"""
        power_freq = params.get("power_frequency", 60)
        quality_factor = params.get("quality_factor", 30)
        remove_harmonics = params.get("remove_harmonics", True)
        max_harmonic = params.get("max_harmonic", 5)
        sampling_rate = params.get("sampling_rate", self.sampling_rate)
        selected_channel = params.get("channel", None)
        
        frequencies_to_remove = self.get_frequencies_to_remove(
            power_freq, remove_harmonics, max_harmonic, sampling_rate
        )
        
        return self._apply_notch_filters(data, frequencies_to_remove, quality_factor, 
                                       sampling_rate, selected_channel)
    
    def process_notch(self, data, params, current_time_axis=None):
        """通用陷波滤波处理"""
        notch_freq = params.get("notch_freq", 50)
        quality_factor = params.get("quality_factor", 30)
        remove_harmonics = params.get("remove_harmonics", True)
        max_harmonic = params.get("max_harmonic", 5)
        sampling_rate = params.get("sampling_rate", self.sampling_rate)
        selected_channel = params.get("channel", None)
        
        frequencies_to_remove = self.get_frequencies_to_remove(
            notch_freq, remove_harmonics, max_harmonic, sampling_rate
        )
        
        return self._apply_notch_filters(data, frequencies_to_remove, quality_factor, 
                                       sampling_rate, selected_channel)
    
    def _apply_notch_filters(self, data, frequencies_to_remove, quality_factor, 
                           sampling_rate, selected_channel=None):
        """应用陷波滤波器"""
        processed_data = {}
        
        if isinstance(data, dict):
            channels_to_process = [selected_channel] if selected_channel else data.keys()
            
            for channel in data.keys():
                channel_data = data[channel]
                
                if channel in channels_to_process or channel == "Time":
                    if isinstance(channel_data, np.ndarray):
                        if channel == "Time":
                            # 时间通道不进行滤波
                            processed_data[channel] = channel_data.copy()
                        else:
                            # 应用陷波滤波器组
                            filtered_data = channel_data.copy().astype(np.float64)
                            for freq in frequencies_to_remove:
                                b, a = self.design_notch_filter(freq, quality_factor, sampling_rate)
                                filtered_data = signal.filtfilt(b, a, filtered_data)
                            processed_data[channel] = filtered_data
                    else:
                        processed_data[channel] = channel_data
                else:
                    processed_data[channel] = channel_data
        
        elif isinstance(data, np.ndarray):
            if data.ndim == 1:
                filtered_data = data.copy().astype(np.float64)
                for freq in frequencies_to_remove:
                    b, a = self.design_notch_filter(freq, quality_factor, sampling_rate)
                    filtered_data = signal.filtfilt(b, a, filtered_data)
                processed_data = filtered_data
            else:
                processed_data = np.zeros_like(data, dtype=np.float64)
                for i in range(data.shape[1]):
                    filtered_data = data[:, i].copy().astype(np.float64)
                    for freq in frequencies_to_remove:
                        b, a = self.design_notch_filter(freq, quality_factor, sampling_rate)
                        filtered_data = signal.filtfilt(b, a, filtered_data)
                    processed_data[:, i] = filtered_data
        
        logger.debug("Applied notch filter")
        return processed_data
