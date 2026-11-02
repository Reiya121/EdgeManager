"""本体のUIに依存しないコア機能（設定・永続化・プラグイン管理）をまとめたパッケージ。

プラグインは`edge_manager.core.plugin`のような個別モジュールではなく、`edge_manager.core`から
importすること（本体側のフォルダ構成を変えても、プラグイン側を直さずに済むようにするため）。
"""

from __future__ import annotations

from core.app_id import set_application_id
from core.foreground_window import is_foreground_fullscreen
from core.json_store import read_json_list, read_json_object, write_json_list, write_json_object
from core.models import EdgeModeSettings
from core.paths import APP_ICON_PATH, get_app_data_dir, get_user_plugins_dir
from core.plugin import EdgeManagerPlugin
from core.plugin_loader import DiscoveredPlugin, PluginLoader
from core.plugin_manager import PluginManager
from core.repository import EdgeModeSettingsRepository, PluginSettingsRepository

__all__ = [
    "APP_ICON_PATH",
    "DiscoveredPlugin",
    "EdgeManagerPlugin",
    "EdgeModeSettings",
    "EdgeModeSettingsRepository",
    "PluginLoader",
    "PluginManager",
    "PluginSettingsRepository",
    "get_app_data_dir",
    "get_user_plugins_dir",
    "is_foreground_fullscreen",
    "read_json_list",
    "read_json_object",
    "set_application_id",
    "write_json_list",
    "write_json_object",
]
