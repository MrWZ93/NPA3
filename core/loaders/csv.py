import logging
import os
from datetime import datetime
from itertools import islice

import numpy as np
import pandas as pd

from .common import _LoadError, _limit_loaded_channels

logger = logging.getLogger(__name__)

# 导入示波器CSV文件加载模块
try:
    from core.load_oscilloscope_csv import load_oscilloscope_csv
    OSCILLOSCOPE_CSV_SUPPORT = True
except ImportError:
    OSCILLOSCOPE_CSV_SUPPORT = False
    logger.warning("Oscilloscope CSV support unavailable")


def _load_csv(self, file_path, max_data_channels=None):
    """加载CSV文件 - 优化版本，添加示波器CSV支持"""
    # 初始化变量，防止finally块引用未声明的变量
    old_thread_count = None
    
    try:
        logger.info("Loading CSV file")
        
        # 检查文件路径是否存在
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")
        
        # 控制pandas的多线程设置
        try:
            old_thread_count = pd.options.io_thread_count
            pd.options.io_thread_count = 1  # 强制使用单线程模式
        except Exception as thread_exc:
            logger.debug("CSV thread setting unavailable (%s)", type(thread_exc).__name__)
        
        # Once scope metadata identifies the format, do not reinterpret
        # header numbers (e.g. HResolution) as ordinary CSV measurements.
        if OSCILLOSCOPE_CSV_SUPPORT:
            with open(file_path, "r", errors="replace", encoding="utf-8-sig") as f:
                keys = {line.split(",", 1)[0].strip().strip('"') for line in islice(f, 10) if line.strip()}
            # One marker may just be a column name in an ordinary table.
            markers = keys & {"Model", "BlockNumber", "TraceName", "Xviewer", "HResolution", "HUnit"}
            if len(markers) >= 2 or (markers and "" in keys):
                data_dict, file_info, rate = load_oscilloscope_csv(file_path, force_time_from_zero=True)
                if data_dict is None or file_info is None:
                    raise _LoadError("No readable oscilloscope waveforms found.")
                limited_data, kept, total = _limit_loaded_channels(data_dict, max_data_channels)
                self.replace_data(limited_data)
                self.file_info = file_info
                if kept < total:
                    self.file_info["Loaded Channels"] = f"{kept} of {total} data channels"
                if rate is not None and rate > 0:
                    self.sampling_rate = rate
                    self._update_processors_sampling_rate()
                return tuple(k for k in data_dict if k not in limited_data)

        # 如果不是示波器格式或示波器加载器不可用，继续使用标准CSV加载
        # 先读取文件内容来分析文件结构
        with open(file_path, 'r', errors='replace', encoding='utf-8-sig') as f:
            file_content = f.read()
        
        # 统一处理行结尾符，将\r\n和\r都转换为\n
        file_content = file_content.replace('\r\n', '\n').replace('\r', '\n')
        lines = file_content.split('\n')
        
        # 检测可能的分隔符（基于前几行非注释行）
        possible_delimiters = [',', '\t', ';', ' ']
        delimiter = ','
        for line in lines[:10]:
            if not line.startswith('#') and line.strip():
                for d in possible_delimiters:
                    if line.count(d) > 1:
                        delimiter = d
                        break
                break
        
        # 检测文件是否有头部元数据/注释行和采样率信息
        skip_rows = 0
        sampling_rate_found = None
        
        for i, line in enumerate(lines):
            line = line.strip()
            if line == "" or line.startswith("#"):
                skip_rows += 1
                # 尝试提取采样率信息
                if "sampling rate" in line.lower() or "sample rate" in line.lower():
                    import re
                    # 查找数字（可能是整数或浮点数）
                    numbers = re.findall(r'[0-9]+\.?[0-9]*', line)
                    if numbers:
                        try:
                            rate = float(numbers[0])
                            if rate > 0:
                                sampling_rate_found = rate
                                logger.debug("Detected sampling rate in CSV header")
                        except ValueError:
                            pass
            else:
                break
        
        # 如果找到了采样率，更新默认值
        if sampling_rate_found:
            self.sampling_rate = sampling_rate_found
            self._update_processors_sampling_rate()
        
        # 使用不同方法尝试读取CSV数据
        df = None
        
        # 方法1：使用pandas直接读取
        try:
            # 使用StringIO来处理预处理的内容
            from io import StringIO
            processed_content = '\n'.join(lines[skip_rows:])
            
            df = pd.read_csv(StringIO(processed_content),
                            delimiter=delimiter,
                            on_bad_lines='skip',
                            low_memory=True,
                            dtype=None)
        except Exception as e:
            logger.warning("In-memory CSV parsing failed, retrying from file (%s)", type(e).__name__)
        
        # 方法2：如果方法1失败，尝试直接从文件读取
        if df is None:
            try:
                df = pd.read_csv(file_path,
                                delimiter=delimiter,
                                skiprows=skip_rows,
                                on_bad_lines='skip',
                                encoding='utf-8-sig',
                                engine='python')  # 使用python引擎处理特殊情况
            except Exception as e:
                logger.warning("Direct CSV parsing failed, retrying manually (%s)", type(e).__name__)
        
        # 方法3：如果前两种方法都失败，使用手动解析
        if df is None:
            try:
                # 手动解析CSV数据
                import csv
                from io import StringIO
                processed_content = '\n'.join(lines[skip_rows:])
                
                # 使用csv模块解析
                reader = csv.reader(StringIO(processed_content), delimiter=delimiter)
                rows = [row for row in reader if row]  # 过滤空行
                
                if not rows:
                    raise ValueError("Cannot parse CSV file, no valid data rows found")
                
                # 第一行作为列标题
                header = [col.strip() for col in rows[0]]
                data_rows = rows[1:]
                
                # 创建DataFrame
                df = pd.DataFrame(data_rows, columns=header)
                
            except Exception as e:
                logger.error("Manual CSV parsing failed (%s)", type(e).__name__)
                raise _LoadError("Empty file or invalid CSV rows.") from e
        
        # 如果df仍然为空，抛出错误
        if df is None or df.empty:
            raise _LoadError("No data rows found.")
        
        # 尝试将所有可能的列转换为数值
        for col in df.columns:
            try:
                df[col] = pd.to_numeric(df[col], errors='coerce')
            except:
                pass  # 无法转换的列保持原样
        
        # 获取基本信息
        self.file_info = {
            "File Type": "CSV",
            "File Path": file_path,
            "File Size": f"{os.path.getsize(file_path) / (1024*1024):.2f} MB",
            "Modified Time": datetime.fromtimestamp(os.path.getmtime(file_path)).strftime('%Y-%m-%d %H:%M:%S'),
            "Rows": len(df),
            "Columns": len(df.columns),
            "Column Names": ", ".join(df.columns.tolist())
        }
        
        # 检查数据类型
        numeric_columns = df.select_dtypes(include=np.number).columns.tolist()
        if numeric_columns:
            self.file_info["Numeric Columns"] = ", ".join(numeric_columns)
        
        # 如果找到了采样率，添加到文件信息中
        if sampling_rate_found:
            self.file_info["Sampling Rate"] = f"{sampling_rate_found} Hz"
        
        # 清理列名（移除两端空格和特殊字符）
        df.columns = [col.strip() for col in df.columns]
        
        # 检查是否有时间相关的列（更广泛的检测）
        time_cols = []
        for col in df.columns:
            col_lower = str(col).lower()
            if any(keyword in col_lower for keyword in ['time', 'date', '时间', '日期', 'index']):
                time_cols.append(col)
        
        # 构建数据字典
        self.replace_data({})
        
        # 如果有时间相关列，尝试使用第一个作为时间轴
        time_column_used = None
        if time_cols:
            time_col = time_cols[0]
            try:
                # 尝试转换为数值类型（对于time_index类型）
                time_data = pd.to_numeric(df[time_col], errors='coerce')
                if not time_data.isna().all():  # 如果成功转换为数值
                    self.current_data[time_col] = time_data.values
                    time_column_used = time_col
                    self.file_info["Time Column"] = time_col
                    logger.debug("Using CSV time column")
            except Exception as e:
                logger.warning("Could not process CSV time column (%s)", type(e).__name__)
        
        # 将所有数值列加载为数据通道（默认仅加载前 max_data_channels 个非时间通道）
        unloaded = []
        data_channels_count = 0
        total_data_channels = 0
        for col in df.columns:
            if col == time_column_used:
                continue  # 已经处理过的时间列
                
            try:
                # 尝试转换为数值类型
                numeric_data = pd.to_numeric(df[col], errors='coerce')
                if not numeric_data.isna().all():  # 如果有有效的数值数据
                    total_data_channels += 1
                    if max_data_channels is None or data_channels_count < max_data_channels:
                        # 将NaN值替换为0
                        self.current_data[col] = numeric_data.fillna(0).values
                        data_channels_count += 1
                    else:
                        unloaded.append(col)
                else:
                    logger.warning("Skipping nonnumeric CSV column")
            except Exception as e:
                logger.warning("Could not process CSV column (%s)", type(e).__name__)
        
        # 检查是否有有效数据
        if data_channels_count == 0:
            raise _LoadError("No numeric data columns found.")
        
        logger.info("Loaded CSV file")
        
        # 添加加载的通道数到文件信息
        self.file_info["Data Channels Loaded"] = (
            f"{data_channels_count} of {total_data_channels}"
            if data_channels_count < total_data_channels
            else data_channels_count
        )
        return tuple(unloaded)
            
    finally:
        # 恢复原始pandas设置
        if old_thread_count is not None:
            try:
                pd.options.io_thread_count = old_thread_count
            except Exception:
                pass  # 忽略恢复设置时的错误
