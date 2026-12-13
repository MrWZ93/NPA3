#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""持有当前记录，调度加载和处理，保存处理结果。"""

import logging
import os
from contextlib import nullcontext
from dataclasses import replace
from itertools import islice

import numpy as np
import pandas as pd
from scipy import signal

from core.data_context import H5Signals
from core.h5_save import save_error_reason, save_verified_h5
from core.lda_recording import H5_SCHEMA, SCHEMA, LdaRecording, read_lda_tdms
from core import provenance, result_events
from core.processing_ops import ProcessingOp
from core.processing.base import DataProcessorBase
from core.processing.baseline import BaselineCorrectionProcessor
from core.processing.conductance import ConductanceProcessor
from core.processing.filters import (
    ComboFilterProcessor, FilterProcessor, HarmonicFitProcessor, NotchFilterProcessor,
)
from core.processing.trim import TrimProcessor
from core.loaders.common import _is_time_channel, _limit_loaded_channels, _LoadError
from core.loaders import csv as _csv, tdms as _tdms, h5 as _h5, abf as _abf
from core.loaders.csv import OSCILLOSCOPE_CSV_SUPPORT
from core.loaders.tdms import TDMS_SUPPORT
from core.loaders.abf import ABF_SUPPORT

# 兼容原模块的可选导出：只为让 `from core.data_processor import X` 继续可用。
# 注意 patch 位置：读取器实际使用的是 core.loaders.* 里的绑定
# （load_oscilloscope_csv、OSCILLOSCOPE_CSV_SUPPORT、nptdms、pyabf），
# 测试要替换它们时必须 patch core.loaders.csv / tdms / abf；patch 本模块的同名属性不会生效。
# 反过来，load_file 判断格式是否可用读的是本模块的 TDMS_SUPPORT、ABF_SUPPORT。
if OSCILLOSCOPE_CSV_SUPPORT:
    from core.loaders.csv import load_oscilloscope_csv
if TDMS_SUPPORT:
    from core.loaders.tdms import nptdms
if ABF_SUPPORT:
    from core.loaders.abf import pyabf

logger = logging.getLogger(__name__)

# 设置CSV格式支持
CSV_SUPPORT = True
logger.debug("CSV format support enabled")

_UNSET = object()


class FileDataProcessor:
    """文件数据处理类 - 重构版本"""
    def __init__(self):
        self.replace_data(None)
        self.file_info = {}
        self.file_path = None
        self.source_record = None
        self.event_input = result_events.Source()
        self.previous_event = None
        self.source_channels = None
        self._fingerprint = ("", "source_not_loaded")
        self.unloaded_channels = ()
        self.file_type = None
        self.sampling_rate = 1000.0  # Default sampling rate
        self.max_data_channels = 2
        self.warn_invalid_h5_order = True
        
        # 初始化处理器
        self.trim_processor = TrimProcessor()
        self.filter_processor = FilterProcessor()
        self.notch_processor = NotchFilterProcessor()
        self.baseline_processor = BaselineCorrectionProcessor()
        self.harmonic_processor = HarmonicFitProcessor()
        self.combo_processor = ComboFilterProcessor(self.harmonic_processor, self.filter_processor)
        self.conductance_processor = ConductanceProcessor()
        
        # 设置采样率
        self._update_processors_sampling_rate()
    
    def replace_data(self, data):
        """Publish a recording or a completed replay. None clears the current recording."""
        self._current_data = data

    # Keep direct assignment compatible with standalone processor callers.
    current_data = property(lambda self: self._current_data, replace_data)

    def _update_processors_sampling_rate(self):
        """更新所有处理器的采样率"""
        processors = [self.trim_processor, self.filter_processor, 
                     self.notch_processor, self.baseline_processor,
                     self.harmonic_processor, self.combo_processor]
        for processor in processors:
            processor.sampling_rate = self.sampling_rate
    
    def load_file(self, file_path, max_data_channels=_UNSET, *, compute_fingerprint=False,
                  legacy_h5_prefix=False):
        """Publish only valid recordings. Fingerprinting is synchronous and opt-in.

        Disk replay can request it here. The main window loads normally and
        verifies the original samples separately after display.
        """
        suffix = os.path.splitext(file_path)[1].lower()
        readers = {
            ".tdms": self._load_tdms if TDMS_SUPPORT else None,
            ".h5": self._load_h5,
            ".abf": self._load_abf if ABF_SUPPORT else None,
            ".csv": self._load_csv if CSV_SUPPORT else None,
        }
        reader = readers.get(suffix)
        if reader is None:
            return False, None, {"Error": "Unsupported file type or reader unavailable."}

        limit = self.max_data_channels if max_data_channels is _UNSET else max_data_channels
        if limit is not None and limit <= 0:
            limit = None

        # Readers replace (never mutate) the previous map and metadata. Keep
        # references for rollback, including the rate a header may have set.
        previous, info, rate = self.current_data, self.file_info, self.sampling_rate
        try:
            # Other callers retain the native H5 driver and TDMS index handling.
            binary = compute_fingerprint and suffix in {".h5", ".tdms"}
            with (open(file_path, "rb") if binary else nullcontext()) as stream:
                if compute_fingerprint:
                    before = provenance.fingerprint(file_path, stream)
                    if stream is not None:
                        stream.seek(0)
                options = {"stream": stream} if binary else {}
                if suffix == ".h5" and legacy_h5_prefix:
                    options["legacy_prefix"] = True
                unloaded = reader(file_path, max_data_channels=limit, **options)
                if not any(not _is_time_channel(name) and values.size and values.dtype.kind in "iuf"
                           for name, values in self.current_data.items()):
                    raise _LoadError("No numeric waveform samples found.")
                digest = (provenance.confirmed_fingerprint(file_path, stream, before)
                          if compute_fingerprint else ("", "not_requested"))
        except Exception as exc:
            self.replace_data(previous)
            self.file_info = info
            self.sampling_rate = rate
            self._update_processors_sampling_rate()
            if isinstance(exc, _LoadError):
                reason = str(exc)
            elif isinstance(exc, FileNotFoundError):
                reason = "File not found."
            elif isinstance(exc, PermissionError):
                reason = "Permission denied."
            else:
                reason = "Check the file format and integrity."
            return False, None, {"Error": f"Cannot read {suffix[1:].upper()} file. {reason}"}

        self.event_input = replace(result_events.Source.capture(file_path),
                                   **getattr(self.current_data, "event_input", {}))
        self.previous_event = None
        self.source_record = getattr(self.current_data, "provenance", None)
        self.source_channels = getattr(self.current_data, "saved_channels", None)
        self._fingerprint = digest
        self.file_path = file_path
        self.unloaded_channels = unloaded or ()
        self.file_type = suffix
        return True, self.current_data, self.file_info

    # 绑定为实例方法，保留原读取器的调用方式和覆盖入口。
    _load_tdms = _tdms._load_tdms
    _load_h5 = _h5._load_h5
    _load_abf = _abf._load_abf
    _load_csv = _csv._load_csv

    def process_data(self, operation, params=None, current_time_axis=None):
        """处理数据 - 重构版本，作为调度器"""
        if self.current_data is None:
            return False, None, "No data to process"
        
        try:
            # 更新参数中的采样率
            if params is None:
                params = {}
            params["sampling_rate"] = params.get("sampling_rate", self.sampling_rate)
            
            # 参数验证
            is_valid, error_msg = self.trim_processor.validate_parameters(operation, params)
            if not is_valid:
                return False, None, error_msg
            
            operation = ProcessingOp(operation)
            # 根据操作类型调用相应的处理器
            if operation == ProcessingOp.TRIM:
                if isinstance(self.current_data, LdaRecording):
                    if params.get("trim_mode", "positive") == "positive" or params.get("negative_strategy") == "delete_shift":
                        self.trim_processor.validate_time_axis(self.current_data["Time"], "Time")
                        result = self.current_data.trim(params, params["sampling_rate"])
                        return True, result, self._build_success_message(operation, params, result)
                    current_time_axis = self.current_data["Time"]
                processed_data = self.trim_processor.process(self.current_data, params, current_time_axis)
                # 移除自动添加时间轴的逻辑，保持原有通道结构
            
            elif operation == ProcessingOp.LOW_PASS:
                processed_data = self.filter_processor.process_lowpass(self.current_data, params, current_time_axis)
            
            elif operation == ProcessingOp.HIGH_PASS:
                processed_data = self.filter_processor.process_highpass(self.current_data, params, current_time_axis)
            
            elif operation == ProcessingOp.COMBO:
                processed_data = self.combo_processor.process(self.current_data, params, current_time_axis)

            elif operation == ProcessingOp.HARMONIC_FIT:
                processed_data = self.harmonic_processor.process_harmonic_fit(self.current_data, params, current_time_axis)

            elif operation == ProcessingOp.AC_NOTCH:
                processed_data = self.notch_processor.process_ac_notch(self.current_data, params, current_time_axis)
            
            elif operation == ProcessingOp.NOTCH:
                processed_data = self.notch_processor.process_notch(self.current_data, params, current_time_axis)
            
            elif operation == ProcessingOp.BASELINE:
                processed_data = self.baseline_processor.process(self.current_data, params, current_time_axis)
            
            elif operation == ProcessingOp.CONDUCTANCE:
                processed_data = self.conductance_processor.process(self.current_data, params, current_time_axis)
            
            else:
                return False, None, f"Unknown operation: {operation}"
            
            # 数据后处理
            if isinstance(self.current_data, LdaRecording):
                # Preserve missing readings (NaN) and the two independent clocks.
                processed_data["Time"] = self.current_data["Time"]
                processed_data = self.current_data.with_signals(processed_data)
            else:
                # Trim must preserve retained samples, including NaN and infinity.
                if operation != ProcessingOp.TRIM:
                    processed_data = self._post_process_data(processed_data)
                if isinstance(self.current_data, H5Signals):
                    processed_data = self.current_data.with_signals(processed_data)
            
            # 构建返回信息
            success_msg = self._build_success_message(operation, params, processed_data)
            
            return True, processed_data, success_msg
            
        except Exception as e:
            return False, None, f"Processing error: {str(e)}"
    
    def _post_process_data(self, processed_data):
        """数据后处理"""
        # 将悬浮的NaN值设为0
        if isinstance(processed_data, dict):
            for channel in processed_data:
                if not _is_time_channel(channel) and isinstance(processed_data[channel], np.ndarray):
                    processed_data[channel] = np.nan_to_num(processed_data[channel])
        elif isinstance(processed_data, np.ndarray):
            processed_data = np.nan_to_num(processed_data)
        
        return processed_data
    
    def _build_success_message(self, operation, params, processed_data):
        """构建成功处理的消息"""
        if operation == ProcessingOp.CONDUCTANCE:
            return f"Conductance channel added: {getattr(self.conductance_processor, 'last_info', '')}"
        if operation == ProcessingOp.COMBO:
            return "Combo filter applied successfully (Harmonic fit + Zero-phase low-pass)"
        elif operation == ProcessingOp.HARMONIC_FIT:
            return "Harmonic fit hum removal applied successfully"
        elif operation == ProcessingOp.TRIM:
            trim_mode = params.get("trim_mode", "positive")
            
            # 计算处理后数据长度
            if isinstance(processed_data, dict):
                data_lengths = [len(data) for data in processed_data.values() if isinstance(data, np.ndarray)]
                if data_lengths:
                    avg_length = int(np.mean(data_lengths))
                    
                    if trim_mode == "positive":
                        if "Time" in processed_data:
                            time_data = processed_data["Time"]
                            if len(time_data) > 0:
                                actual_start = np.min(time_data)
                                actual_end = np.max(time_data)
                                return f"Trim complete: kept time range {actual_start:.3f}s - {actual_end:.3f}s (samples: {len(time_data)})"
                        else:
                            start_time = params.get("start_time", 0)
                            end_time = params.get("end_time", 10)
                            return f"Trim complete: kept time range {start_time:.3f}s - {end_time:.3f}s (samples: {avg_length})"
                    else:  # negative
                        strategy = params.get("negative_strategy", "smart_fill")
                        strategy_name = "Smart fill" if strategy == "smart_fill" else "Delete and shift"
                        start_time = params.get("start_time", 0)
                        end_time = params.get("end_time", 10)
                        return f"Negative trim complete ({strategy_name}): processed time range {start_time:.3f}s - {end_time:.3f}s (samples: {avg_length})"
            
            elif isinstance(processed_data, np.ndarray):
                trim_mode_name = "Trim" if trim_mode == "positive" else "Negative trim"
                return f"{trim_mode_name} complete: samples {len(processed_data)}"
        
        return "Processing successful"
    
    @property
    def source_sha256(self):
        return self._fingerprint[0]

    @property
    def event_source(self):
        return replace(self.event_input, sha256=self.source_sha256 or None, previous_event=self.previous_event)

    def save_processed_data(self, data, save_path, *, user_units=None, local_units=None, steps=None,
                            cancelled_wait=False, calibration=None, display_names=None, event_attrs=None):
        """保存处理后的数据为H5格式"""
        try:
            fingerprint = ("", provenance.CANCELLED_WAIT) if cancelled_wait else self._fingerprint
            save_verified_h5(data, save_path, self.file_path, self.file_type, self.sampling_rate,
                             user_units=user_units, local_units=local_units, steps=steps,
                             parent=self.source_record, fingerprint_result=fingerprint, calibration=calibration,
                             source_channels=self.source_channels, display_names=display_names,
                             event_attrs=event_attrs)
            return True, "Data saved successfully"
        except Exception as e:
            return False, f"Save error: {save_error_reason(e)}"
