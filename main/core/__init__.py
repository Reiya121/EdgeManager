"""本体のUIに依存しないコア機能（設定・永続化・プラグイン管理）をまとめたパッケージ。

プラグインは`main.core.plugin`のような個別モジュールではなく、`main.core`から
importすること（本体側のフォルダ構成を変えても、プラグイン側を直さずに済むようにするため）。
"""

from __future__ import annotations

from main.core.app_id import set_application_id
from main.core.foreground_window import is_foreground_fullscreen
from main.core.json_store import read_json_list, read_json_object, write_json_list, write_json_object
from main.core.models import EdgeModeSettings
from main.core.paths import APP_ICON_PATH, get_app_data_dir, get_user_plugins_dir
from main.core.plugin import EdgeManagerPlugin
from main.core.plugin_loader import DiscoveredPlugin, PLUGIN_ARCHIVE_SUFFIX, PluginLoader
from main.core.plugin_manager import PluginManager
from main.core.plugin_updater import GitHubPluginUpdater, PluginUpdateResult, PluginUpdateStatus
from main.core.repository import EdgeModeSettingsRepository, PluginSettingsRepository

__all__ = [
    "APP_ICON_PATH",
    "DiscoveredPlugin",
    "EdgeManagerPlugin",
    "EdgeModeSettings",
    "EdgeModeSettingsRepository",
    "PluginLoader",
    "PLUGIN_ARCHIVE_SUFFIX",
    "PluginManager",
    "GitHubPluginUpdater",
    "PluginUpdateResult",
    "PluginUpdateStatus",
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
