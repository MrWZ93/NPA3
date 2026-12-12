import numpy as np

from .base import DataProcessorBase


class TrimProcessor(DataProcessorBase):
    """数据裁切处理器 - 支持正剪切和负剪切"""
    
    def process(self, data, params, current_time_axis=None):
        """执行数据裁切"""
        start_time = params.get("start_time", 0)
        end_time = params.get("end_time", 10.0)
        sampling_rate = params.get("sampling_rate", self.sampling_rate)
        selected_channel = params.get("channel", None)
        trim_mode = params.get("trim_mode", "positive")  # 默认正剪切
        negative_strategy = params.get("negative_strategy", "smart_fill")  # 默认智能填补
        
        print(f"TRIM: Operation=trim, mode={trim_mode}, start_time={start_time}, end_time={end_time}")
        if trim_mode == "negative":
            print(f"TRIM: Negative strategy={negative_strategy}")
        
        # Keep the legacy normal sampler, isolating seeded replay from global RNG state.
        self._rng = np.random.RandomState(params["fill_seed"]) if "fill_seed" in params else np.random
        processed_data = {}
        
        if isinstance(data, dict):
            # 处理字典格式数据
            channels_to_process = [selected_channel] if selected_channel else data.keys()
            has_time_channel = "Time" in data
            
            # 改变数据长度的裁切（正剪切、负剪切的"删除平移"）必须作用于所有通道：
            # 各通道共用同一条时间轴，只裁一个通道会导致通道长度不一致，
            # 被裁切的通道在共享的 X 轴上只占一小段。
            changes_length = (trim_mode == "positive" or negative_strategy == "delete_shift")
            if changes_length:
                channels_to_process = list(data.keys())
            
            # 如果没有Time通道但有current_time_axis，且是正剪切，需要创建保持原始时间轴的Time通道
            if not has_time_channel and current_time_axis is not None and trim_mode == "positive":
                # 计算裁切区间的索引
                start_indices = np.where(current_time_axis >= start_time)[0]
                end_indices = np.where(current_time_axis <= end_time)[0]
                
                if len(start_indices) > 0 and len(end_indices) > 0:
                    start_sample = start_indices[0]
                    end_sample = end_indices[-1] + 1
                    
                    # 创建保持原始时间值的Time通道
                    trimmed_time_axis = current_time_axis[start_sample:end_sample]
                    processed_data["Time"] = trimmed_time_axis
                    print(f"TRIM: Created Time channel with original time values: {trimmed_time_axis[0]:.3f}s - {trimmed_time_axis[-1]:.3f}s")
            
            for channel in data.keys():
                channel_data = data[channel]
                
                if channel in channels_to_process or channel == "Time":
                    if isinstance(channel_data, np.ndarray):
                        if trim_mode == "positive":
                            processed_data[channel] = self._positive_trim_channel_data(
                                channel, channel_data, start_time, end_time, 
                                sampling_rate, current_time_axis, has_time_channel, data
                            )
                        else:  # negative trim
                            processed_data[channel] = self._negative_trim_channel_data(
                                channel, channel_data, start_time, end_time,
                                sampling_rate, current_time_axis, has_time_channel, data,
                                negative_strategy
                            )
                    else:
                        processed_data[channel] = channel_data
                else:
                    processed_data[channel] = channel_data
        
        elif isinstance(data, np.ndarray):
            # 处理NumPy数组格式数据
            if trim_mode == "positive":
                processed_data = self._positive_trim_array_data(data, start_time, end_time, sampling_rate)
                
                # 如果有current_time_axis，也需要保持原始时间轴
                if current_time_axis is not None:
                    start_indices = np.where(current_time_axis >= start_time)[0]
                    end_indices = np.where(current_time_axis <= end_time)[0]
                    
                    if len(start_indices) > 0 and len(end_indices) > 0:
                        start_sample = start_indices[0]
                        end_sample = end_indices[-1] + 1
                        trimmed_time_axis = current_time_axis[start_sample:end_sample]
                        
                        # 返回字典格式以包含时间轴
                        processed_data = {
                            "Time": trimmed_time_axis,
                            "Data": processed_data
                        }
                        print(f"TRIM: Added Time channel with original time values: {trimmed_time_axis[0]:.3f}s - {trimmed_time_axis[-1]:.3f}s")
            else:  # negative trim
                processed_data = self._negative_trim_array_data(
                    data, start_time, end_time, sampling_rate, current_time_axis, negative_strategy
                )
        
        return processed_data
    
    def _positive_trim_channel_data(self, channel, data, start_time, end_time, sampling_rate, 
                          current_time_axis, has_time_channel, all_data):
        """正剪切：保留指定区间内的数据，保持原始时间轴"""
        print(f"POSITIVE_TRIM: Processing channel={channel}, data_length={len(data)}")
        
        if current_time_axis is not None and len(current_time_axis) == len(data):
            # 使用可视化组件提供的时间轴
            time_axis = current_time_axis
            start_indices = np.where(time_axis >= start_time)[0]
            end_indices = np.where(time_axis <= end_time)[0]
            
            if len(start_indices) == 0 or len(end_indices) == 0:
                raise ValueError(f"Time range is outside the data range")
            
            start_sample = start_indices[0]
            end_sample = end_indices[-1] + 1
            
        elif channel == "Time" and has_time_channel:
            # 处理Time通道 - 保持原始时间轴值
            start_indices = np.where(data >= start_time)[0]
            end_indices = np.where(data <= end_time)[0]
            
            if len(start_indices) == 0 or len(end_indices) == 0:
                raise ValueError(f"Time range is outside the data range")
            
            start_sample = start_indices[0]
            end_sample = end_indices[-1] + 1
            
            # 直接返回裁切后的原始时间轴数据（不重置为从0开始）
            trimmed_data = data[start_sample:end_sample]
            print(f"POSITIVE_TRIM: Channel {channel} kept samples {start_sample} to {end_sample-1}, time range: {trimmed_data[0]:.3f}s - {trimmed_data[-1]:.3f}s")
            return trimmed_data
        
        else:
            # 使用采样率计算索引
            start_sample = int(start_time * sampling_rate)
            end_sample = int(end_time * sampling_rate)
            
            # 如果没有Time通道但有current_time_axis，需要保持时间对应关系
            if current_time_axis is not None and not has_time_channel:
                # 使用时间轴计算的索引来裁切数据
                time_axis = current_time_axis
                start_indices = np.where(time_axis >= start_time)[0]
                end_indices = np.where(time_axis <= end_time)[0]
                
                if len(start_indices) > 0 and len(end_indices) > 0:
                    start_sample = start_indices[0]
                    end_sample = end_indices[-1] + 1
        
        # 确保索引范围有效
        start_sample = max(0, min(start_sample, len(data) - 1))
        end_sample = max(start_sample + 1, min(end_sample, len(data)))
        
        trimmed_data = data[start_sample:end_sample]
        print(f"POSITIVE_TRIM: Channel {channel} kept samples {start_sample} to {end_sample-1}")
        
        return trimmed_data
    
    def _positive_trim_array_data(self, data, start_time, end_time, sampling_rate):
        """正剪切NumPy数组数据"""
        start_sample = int(start_time * sampling_rate)
        end_sample = int(end_time * sampling_rate)
        
        start_sample = max(0, min(start_sample, data.shape[0] - 1))
        end_sample = max(start_sample + 1, min(end_sample, data.shape[0]))
        
        return data[start_sample:end_sample]
    
    def _negative_trim_channel_data(self, channel, data, start_time, end_time, sampling_rate,
                                  current_time_axis, has_time_channel, all_data, strategy):
        """负剪切：删除指定区间内的数据，保留区间外数据"""
        print(f"NEGATIVE_TRIM: Processing channel={channel}, data_length={len(data)}, strategy={strategy}")
        
        # 计算区间的索引
        if current_time_axis is not None and len(current_time_axis) == len(data):
            time_axis = current_time_axis
            start_indices = np.where(time_axis >= start_time)[0]
            end_indices = np.where(time_axis <= end_time)[0]
            
            if len(start_indices) == 0 or len(end_indices) == 0:
                print(f"NEGATIVE_TRIM: Time range outside data range, returning original data")
                return data.copy()
            
            start_sample = start_indices[0]
            end_sample = end_indices[-1] + 1
            
        elif channel == "Time" and has_time_channel:
            start_indices = np.where(data >= start_time)[0]
            end_indices = np.where(data <= end_time)[0]
            
            if len(start_indices) == 0 or len(end_indices) == 0:
                print(f"NEGATIVE_TRIM: Time range outside data range, returning original data")
                return data.copy()
            
            start_sample = start_indices[0]
            end_sample = end_indices[-1] + 1
        else:
            start_sample = int(start_time * sampling_rate)
            end_sample = int(end_time * sampling_rate)
        
        # 确保索引范围有效
        start_sample = max(0, min(start_sample, len(data) - 1))
        end_sample = max(start_sample + 1, min(end_sample, len(data)))
        
        if strategy == "delete_shift":
            # 策略一：删除区间数据 + 后续数据平移
            before_data = data[:start_sample]
            after_data = data[end_sample:]
            
            # 特殊处理 Time 通道:需要平移时间轴使其连续
            if channel == "Time" or (current_time_axis is not None and len(current_time_axis) == len(data)):
                # 计算被删除的时间长度
                if len(before_data) > 0 and len(after_data) > 0:
                    time_gap = after_data[0] - before_data[-1]  # 删除区间造成的时间间隔
                    # 将后半部分的时间平移,使时间轴连续
                    processed_data = np.concatenate([before_data, after_data - time_gap])
                    print(f"NEGATIVE_TRIM: Channel {channel} time shifted by {time_gap:.6f}s to make continuous")
                    print(f"NEGATIVE_TRIM: Time range after shift: {processed_data[0]:.3f}s - {processed_data[-1]:.3f}s")
                else:
                    processed_data = np.concatenate([before_data, after_data])
            else:
                processed_data = np.concatenate([before_data, after_data])
            
            print(f"NEGATIVE_TRIM: Channel {channel} deleted samples {start_sample}-{end_sample-1}, new length={len(processed_data)}")
            
        else:  # smart_fill
            # 策略二：智能数据填补
            processed_data = self._smart_fill_data(data, start_sample, end_sample, channel)
        
        return processed_data
    
    def _negative_trim_array_data(self, data, start_time, end_time, sampling_rate, current_time_axis, strategy):
        """负剪切NumPy数组数据"""
        start_sample = int(start_time * sampling_rate)
        end_sample = int(end_time * sampling_rate)
        
        start_sample = max(0, min(start_sample, data.shape[0] - 1))
        end_sample = max(start_sample + 1, min(end_sample, data.shape[0]))
        
        if strategy == "delete_shift":
            if data.ndim == 1:
                before_data = data[:start_sample]
                after_data = data[end_sample:]
                result = np.concatenate([before_data, after_data])
                
                # 如果有时间轴,也需要处理时间平移
                if current_time_axis is not None:
                    time_before = current_time_axis[:start_sample]
                    time_after = current_time_axis[end_sample:]
                    if len(time_before) > 0 and len(time_after) > 0:
                        time_gap = time_after[0] - time_before[-1]
                        shifted_time = np.concatenate([time_before, time_after - time_gap])
                        # 返回字典格式,包含时间轴
                        return {"Time": shifted_time, "Data": result}
                return result
            else:
                # 多通道数据
                before_data = data[:start_sample, :]
                after_data = data[end_sample:, :]
                result = np.concatenate([before_data, after_data], axis=0)
                
                # 如果有时间轴,也需要处理时间平移
                if current_time_axis is not None:
                    time_before = current_time_axis[:start_sample]
                    time_after = current_time_axis[end_sample:]
                    if len(time_before) > 0 and len(time_after) > 0:
                        time_gap = time_after[0] - time_before[-1]
                        shifted_time = np.concatenate([time_before, time_after - time_gap])
                        # 返回字典格式,包含时间轴
                        return {"Time": shifted_time, "Data": result}
                return result
        else:  # smart_fill
            if data.ndim == 1:
                return self._smart_fill_data(data, start_sample, end_sample, "array_data")
            else:
                processed_data = data.copy()
                for i in range(data.shape[1]):
                    processed_data[:, i] = self._smart_fill_data(data[:, i], start_sample, end_sample, f"channel_{i}")
                return processed_data
    
    def _smart_fill_data(self, data, start_sample, end_sample, channel_name):
        """智能数据填补：基于前后10个数据点的统计特征生成新数据"""
        print(f"SMART_FILL: Filling interval [{start_sample}, {end_sample}) for {channel_name}")
        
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
            # 没有参考数据，使用默认值
            fill_mean = 0.0
            fill_std = 1.0
        
        # 防止标准差为0
        if fill_std == 0:
            fill_std = 0.01
        
        # 生成新数据
        fill_length = end_sample - start_sample
        fill_data = self._rng.normal(fill_mean, fill_std, fill_length)
        
        print(f"SMART_FILL: Generated {fill_length} points with mean={fill_mean:.6f}, std={fill_std:.6f}")
        
        # 填补数据
        processed_data = data.copy()
        processed_data[start_sample:end_sample] = fill_data
        
        return processed_data
