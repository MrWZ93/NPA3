#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
配置管理模块 - 保存和加载用户配置
"""

import os
import json
import logging
import shutil
from datetime import datetime
from copy import deepcopy


def config_directory(directory=None):
    """Resolve explicit path, NPA_CONFIG_DIR, then the historical ~/.npa."""
    return os.path.abspath(os.path.expanduser(
        directory or os.environ.get('NPA_CONFIG_DIR') or os.path.join('~', '.npa')))


def _retain_legacy_scales(previous, settings):
    """Daily still uses the on-disk multipliers, including for hidden channels."""
    if not isinstance(previous, dict) or not isinstance(settings, dict):
        return settings
    old = previous.get("channel_overrides")
    new = settings.get("channel_overrides", {})
    if not isinstance(old, dict) or not isinstance(new, dict):
        return settings
    channels = new.copy()
    for name, override in old.items():
        if isinstance(override, dict) and "scale_factor" in override:
            current = channels.get(name)
            if isinstance(current, dict):
                channels[name] = {**current, "scale_factor": override["scale_factor"]}
            else:
                channels[name] = override
    return {**settings, "channel_overrides": channels}


# Match the existing UI defaults (the old unused persisted rate was 1000 Hz).
DEFAULT_CONFIG = {
    'recent_folders': [],
    'sampling_rate': 50000.0,
    'window_size': [1200, 800],
    'channel_visibility': {},
    'process_presets': {},
    'splitter_sizes': [230, 860, 320],
    'right_splitter_sizes': [150, 600],
    'empty_right_splitter_sizes': [96, 654],
}

class ConfigManager:
    """用户配置管理类"""
    def __init__(self, config_file='config.json', *, config_dir=None, legacy_settings_dir=None):
        # 配置文件路径
        self.config_dir = config_directory(config_dir)
        self.config_file = os.path.join(self.config_dir, config_file)
        self._needs_corrupt_backup = False
        self.config = self.load_config()
        self._migrate_histogram_settings(legacy_settings_dir)
        if "visible_channels" in self.config:
            # The old list had no file type. Keep it as a fallback for types
            # without an explicit selection, including files not yet reopened.
            channels = self.config.pop("visible_channels")
            preferences = self.config.get("channel_visibility")
            if not isinstance(preferences, dict):
                preferences = {}
            if isinstance(channels, list) and channels and all(
                    isinstance(name, str) and name for name in channels):
                preferences.setdefault("legacy", list(dict.fromkeys(channels)))
            self.config["channel_visibility"] = preferences
            self.save_config()

    def _migrate_histogram_settings(self, legacy_settings_dir):
        """Import the two former settings files once, without modifying them."""
        if self.config.get('_histogram_settings_migrated') is True:
            return
        directory = legacy_settings_dir or os.path.expanduser('~/.npa3')
        for key in ('histogram_export', 'histogram_copy'):
            if key in self.config:
                continue
            path = os.path.join(directory, f'{key}_settings.json')
            try:
                with open(path, encoding='utf-8') as handle:
                    value = json.load(handle)
                if isinstance(value, dict):
                    self.config[key] = value
            except FileNotFoundError:
                pass
            except (OSError, ValueError) as exc:
                logging.warning('Cannot migrate histogram settings %s: %s', path, exc)
        self.config['_histogram_settings_migrated'] = True
        self.save_config()
    
    def load_config(self):
        """加载配置文件"""
        try:
            if not os.path.exists(self.config_file):
                # 创建默认配置
                self._needs_corrupt_backup = False
                return self.save_config(deepcopy(DEFAULT_CONFIG))
            
            with open(self.config_file, 'r') as f:
                value = json.load(f)
                if not isinstance(value, dict):
                    raise ValueError('Configuration must be a JSON object')
                self._needs_corrupt_backup = False
                return value
                
        except Exception as e:
            logging.warning(f"Error loading config: {str(e)}, using defaults")
            self._needs_corrupt_backup = os.path.isfile(self.config_file)
            return deepcopy(DEFAULT_CONFIG)
    
    def save_config(self, config=None):
        """保存配置到文件"""
        self.last_save_succeeded = False
        if config is not None:
            self.config = config
        
        try:
            # 确保配置目录存在
            os.makedirs(self.config_dir, exist_ok=True)

            if self._needs_corrupt_backup:
                stamp = datetime.now().strftime('%Y%m%dT%H%M%S%f')
                shutil.copy2(self.config_file, f'{self.config_file}.corrupt-{stamp}.bak')
                self._needs_corrupt_backup = False
            
            with open(self.config_file, 'w') as f:
                json.dump(self.config, f, indent=2)
            self.last_save_succeeded = True
            
            return self.config
        except Exception as e:
            logging.error(f"Error saving config: {str(e)}")
            return self.config
    
    def update_config(self, key, value):
        """更新单个配置项"""
        latest_config = self.load_config()
        if key == "figure_export":
            value = _retain_legacy_scales(latest_config.get(key), value)
        latest_config[key] = value
        self.config = latest_config
        return self.save_config()
    
    def add_recent_folder(self, folder_path):
        """添加最近使用的文件夹"""
        self.config = self.load_config()
        self.config['recent_folders'] = self.get_recent_folders()
        
        # 如果已在列表中，则移除旧的条目
        if folder_path in self.config['recent_folders']:
            self.config['recent_folders'].remove(folder_path)
        
        # 添加到列表开头
        self.config['recent_folders'].insert(0, folder_path)
        
        # 保持列表长度不超过10
        self.config['recent_folders'] = self.config['recent_folders'][:10]
        
        self.save_config()
    
    def get_recent_folders(self):
        """获取最近使用的文件夹列表"""
        folders = self.config.get('recent_folders', [])
        if not isinstance(folders, list):
            return []
        return [folder for folder in folders if isinstance(folder, str) and folder]
