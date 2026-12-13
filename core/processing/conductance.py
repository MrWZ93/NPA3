import numpy as np

from core.loaders.common import _is_time_channel
from .base import DataProcessorBase


class ConductanceProcessor(DataProcessorBase):
    """
    电流 -> 电导换算：G = I / V

    参数 (params):
        current_channel   电流通道名
        current_scale     电流单位换算到安培的系数 (nA -> 1e-9)
        voltage_source    "constant" | "channel_mean" | "channel"
        voltage_value     恒定电压数值 (voltage_source == "constant")
        voltage_channel   电压通道名 (voltage_source 为 channel_mean / channel)
        voltage_scale     电压单位换算到伏特的系数 (mV -> 1e-3)
        voltage_gain      电压通道的倍数因子：实际电压 = 记录值 ÷ voltage_gain
                          （只用于电压通道；恒定值直接填实际电压）
        output_scale      西门子换算到输出单位的系数 (nS -> 1e9)
        output_unit       输出单位名称，用于通道命名
        keep_current      是否保留原电流通道

    结果作为新通道加入数据，原有通道不被修改。
    """
    
    # 逐点相除时，|V| 小于"电压最大绝对值 × 该比例"的点没有意义，结果记为 NaN
    MIN_VOLTAGE_FRACTION = 1e-3
    
    def process(self, data, params, current_time_axis=None):
        if not isinstance(data, dict):
            raise ValueError("Conductance conversion needs named channels")
        
        current_channel = params.get("current_channel")
        if (_is_time_channel(current_channel) or current_channel not in data
                or not isinstance(data[current_channel], np.ndarray)):
            raise ValueError(f"Current channel not found: {current_channel}")
        
        current_A = np.asarray(data[current_channel], dtype=float) * float(params.get("current_scale", 1e-9))
        v_scale = float(params.get("voltage_scale", 1e-3))
        source = params.get("voltage_source", "constant")
        
        if source == "constant":
            voltage_V = float(params.get("voltage_value", 0.0)) * v_scale
            if voltage_V == 0:
                raise ValueError("Voltage must not be zero")
            conductance_S = current_A / voltage_V
            voltage_note = f"V = {voltage_V:.6g} V (constant)"
        else:
            voltage_channel = params.get("voltage_channel")
            if (_is_time_channel(voltage_channel) or voltage_channel not in data
                    or not isinstance(data[voltage_channel], np.ndarray)):
                raise ValueError(f"Voltage channel not found: {voltage_channel}")
            if voltage_channel == current_channel:
                raise ValueError("Voltage and current must be different channels")
            gain = float(params.get("voltage_gain", 1.0))
            if gain <= 0 or not np.isfinite(gain):
                raise ValueError("Voltage gain must be a positive number")
            voltage_V = np.asarray(data[voltage_channel], dtype=float) * v_scale / gain
            gain_note = f" (recorded ÷ {gain:g})" if gain != 1.0 else ""
            if len(voltage_V) != len(current_A):
                raise ValueError("Voltage and current channels have different lengths")
            
            if source == "channel_mean":
                mean_V = float(np.nanmean(voltage_V))
                if mean_V == 0 or not np.isfinite(mean_V):
                    raise ValueError("Mean of the voltage channel is zero")
                conductance_S = current_A / mean_V
                voltage_note = f"V = mean of {voltage_channel}{gain_note} = {mean_V:.6g} V"
            else:  # 逐点相除
                v_max = float(np.nanmax(np.abs(voltage_V))) if len(voltage_V) else 0.0
                if v_max == 0:
                    raise ValueError("Voltage channel is zero everywhere")
                valid = np.abs(voltage_V) >= v_max * self.MIN_VOLTAGE_FRACTION
                conductance_S = np.full(len(current_A), np.nan)
                conductance_S[valid] = current_A[valid] / voltage_V[valid]
                voltage_note = f"V = {voltage_channel}{gain_note}, point by point"
        
        output_unit = params.get("output_unit", "nS")
        conductance = conductance_S * float(params.get("output_scale", 1e9))
        
        # 通道命名：沿用电流通道的分组前缀，例如 "Dev1/Current (nA)" -> "Dev1/Conductance (nS)"
        prefix = current_channel.rsplit("/", 1)[0] + "/" if "/" in current_channel else ""
        name, n = f"{prefix}Conductance ({output_unit})", 2
        while name in data:
            name = f"{prefix}Conductance {n} ({output_unit})"
            n += 1
        
        keep_current = params.get("keep_current", True)
        processed = {}
        for channel, values in data.items():
            if channel == current_channel:
                if keep_current:
                    processed[channel] = values
                processed[name] = conductance   # 新通道紧跟在电流通道的位置
            else:
                processed[channel] = values
        
        self.last_info = f"{name} = {current_channel} / V, {voltage_note}"
        return processed
