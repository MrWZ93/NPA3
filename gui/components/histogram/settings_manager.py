"""Compatibility facade for histogram settings stored in ConfigManager."""
from utils.config_manager import ConfigManager


class SettingsManager:
    def __init__(self, app_name="NPA3", *, config_manager=None):
        # Keep the former constructor argument for existing callers.
        self.config_manager = config_manager or ConfigManager()

    def save_settings(self, component_name, settings):
        self.config_manager.update_config(component_name, settings)
        return self.config_manager.last_save_succeeded

    def load_settings(self, component_name):
        value = self.config_manager.load_config().get(component_name, {})
        return value if isinstance(value, dict) else {}
