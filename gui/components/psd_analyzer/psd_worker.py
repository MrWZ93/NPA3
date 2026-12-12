#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PSD计算工作线程模块
"""

import logging
from gui.export_tools import open_csv, csv_writer
import os
import numpy as np
from datetime import datetime
from scipy import signal
import csv
import json
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import QMessageBox

from .psd_core import compute_psd, PSDCancelled

logger = logging.getLogger(__name__)


class PSDWorker(QThread):
    """PSD 计算工作线程，避免 UI 阻塞。计算本身在 psd_core.compute_psd 中。"""
    finished_ok = pyqtSignal(object)   # (frequencies, psd, n_segments, job)
    progress = pyqtSignal(int)
    error = pyqtSignal(str)
    
    def __init__(self, data, fs, nperseg, window, overlap, detrend, job=None):
        super().__init__()
        self.data = data
        self.fs = fs
        self.nperseg = nperseg
        self.window = window
        self.overlap = overlap
        self.detrend = detrend
        self.job = job          # 调用方附带的信息，原样随结果返回
        self._cancel = False
    
    def cancel(self):
        self._cancel = True
    
    def run(self):
        try:
            frequencies, psd, n_segments = compute_psd(
                self.data, self.fs, self.nperseg, window=self.window,
                overlap=self.overlap, detrend=self.detrend,
                progress=self.progress.emit, cancelled=lambda: self._cancel)
            if not self._cancel:
                self.finished_ok.emit((frequencies, psd, n_segments, self.job))
        except PSDCancelled:
            pass
        except Exception as e:
            logger.warning("PSD calculation failed (%s)", type(e).__name__)
            self.error.emit(str(e))


def export_psd_to_csv(file_path, frequencies, psd, is_db_scale, normalized, plot_params, parent=None):
    """导出PSD数据到CSV文件"""
    try:
        # 使用UTF-8编码打开文件，并添加BOM头以支持Excel
        with open_csv(file_path, encoding='utf-8-sig') as csvfile:
            writer = csv_writer(csvfile)
            
            # 写入元数据头 (注释行)
            metadata = [f"# PSD Analysis - Exported on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"]
            if 'window_type' in plot_params and plot_params['window_type']:
                metadata.append(f"# Window: {plot_params['window_type']}")
            if 'nperseg' in plot_params and plot_params['nperseg']:
                metadata.append(f"# Segment length (= FFT length): {plot_params['nperseg']}")
            if 'sampling_rate' in plot_params and plot_params['sampling_rate']:
                metadata.append(f"# Sampling Rate: {plot_params['sampling_rate']} Hz")
            
            # 写入其他计算参数
            params_to_include = ['overlap', 'detrend', 'n_segments', 'frequency_resolution', 'time_range', 'channel', 'source']
            for param in params_to_include:
                if param in plot_params and plot_params[param]:
                    metadata.append(f"# {param}: {plot_params[param]}")
            
            # 写入元数据
            for meta in metadata:
                writer.writerow([meta])
            
            # 写入头部
            unit = plot_params.get("unit") or "unit"
            header = ["Frequency (Hz)", f"PSD ({unit}²/Hz)"]
            
            # 根据显示模式添加适当的列
            if is_db_scale:
                header.append("Power (dB)")
            
            if normalized:
                header.append("Normalized Power")
                if is_db_scale:
                    header.append("Normalized Power (dB)")
            
            writer.writerow(header)
            
            # 处理对数值
            psd_safe = np.maximum(psd, 1e-20)  # 避免log(0)
            psd_db = 10 * np.log10(psd_safe) if is_db_scale else None
            
            # 归一化处理
            max_psd = np.max(psd_safe)
            norm_psd = psd / max_psd if normalized else None
            norm_psd_db = 10 * np.log10(norm_psd) if norm_psd is not None and is_db_scale else None
            
            # 写入数据
            for i in range(len(frequencies)):
                row = [frequencies[i], psd_safe[i]]
                
                if is_db_scale:
                    row.append(psd_db[i])
                
                if normalized:
                    row.append(norm_psd[i])
                    if is_db_scale:
                        row.append(norm_psd_db[i])
                
                writer.writerow(row)
        
        if parent:
            QMessageBox.information(parent, "Success", f"PSD data exported to {file_path}")
        
        return True
        
    except Exception as e:
        if parent:
            QMessageBox.warning(parent, "Error", f"Error exporting PSD data: {str(e)}")
        logger.warning("PSD CSV export failed (%s)", type(e).__name__)
        return False


def export_psd_to_json(file_path, frequencies, psd, is_db_scale, normalized, plot_params, peak_indices=None, parent=None):
    """导出PSD数据到JSON文件"""
    try:
        # 处理对数值和归一化
        psd_safe = np.maximum(psd, 1e-20)  # 避免log(0)
        
        data_dict = {
            "metadata": {
                "export_time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                "parameters": plot_params
            },
            "frequencies": frequencies.tolist(),
            "psd": psd_safe.tolist()
        }
        
        # 添加dB缩放
        if is_db_scale:
            data_dict["psd_db"] = (10 * np.log10(psd_safe)).tolist()
        
        # 添加归一化值
        if normalized:
            max_psd = np.max(psd_safe)
            norm_psd = psd_safe / max_psd
            data_dict["psd_normalized"] = norm_psd.tolist()
            
            if is_db_scale:
                data_dict["psd_normalized_db"] = (10 * np.log10(norm_psd)).tolist()
        
        # 如果有峰值检测结果，也导出
        if peak_indices is not None:
            data_dict["peaks"] = {
                "indices": peak_indices.tolist(),
                "frequencies": frequencies[peak_indices].tolist(),
                "powers": psd_safe[peak_indices].tolist()
            }
        
        # 写入JSON文件
        with open(file_path, 'w') as f:
            json.dump(data_dict, f, indent=2)
        
        if parent:
            QMessageBox.information(parent, "Success", f"PSD data exported to {file_path}")
        
        return True
        
    except Exception as e:
        if parent:
            QMessageBox.warning(parent, "Error", f"Error exporting PSD data: {str(e)}")
        logger.warning("PSD JSON export failed (%s)", type(e).__name__)
        return False


def export_psd_to_npy(file_path, frequencies, psd, plot_params, parent=None):
    """导出PSD数据到NPY二进制文件"""
    try:
        # 创建一个包含频率和功率谱密度的结构化数组
        dtype = [('frequency', 'f8'), ('psd', 'f8')]
        data = np.zeros(len(frequencies), dtype=dtype)
        data['frequency'] = frequencies
        data['psd'] = psd
        
        # 保存为NPY文件
        np.save(file_path, data)
        
        # 同时生成一个元数据JSON文件
        meta_file = os.path.splitext(file_path)[0] + '_metadata.json'
        with open(meta_file, 'w') as f:
            json.dump({
                "export_time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                "parameters": plot_params,
                "structure": {
                    "fields": ["frequency", "psd"],
                    "types": ["float64", "float64"],
                    "units": ["Hz", f"{plot_params.get('unit') or 'unit'}²/Hz"]
                }
            }, f, indent=2)
        
        if parent:
            QMessageBox.information(parent, "Success", 
                                 f"PSD data exported to {file_path}\n"+
                                 f"Metadata saved to {meta_file}")
        
        return True
        
    except Exception as e:
        if parent:
            QMessageBox.warning(parent, "Error", f"Error exporting PSD data: {str(e)}")
        logger.warning("PSD NPY export failed (%s)", type(e).__name__)
        return False
