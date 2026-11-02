"""本体のユーザー設定をJSONファイルに永続化するリポジトリ。
"""

from __future__ import annotations

from pathlib import Path

from main.core.json_store import read_json_object, write_json_object
from main.core.models import EdgeModeSettings


class EdgeModeSettingsRepository:
    """エッジ自動表示の設定をJSONファイルに永続化するリポジトリ。"""

    def __init__(self, file_path: Path) -> None:
        """初期化。

        Args:
            file_path: 保存先のJSONファイルパス。
        """
        self._file_path = file_path

    # ====================
    # Public
    # ====================
    def load(self) -> EdgeModeSettings:
        """設定を読み込む。ファイルがない場合はデフォルト値を返す。"""
        return EdgeModeSettings.from_dict(read_json_object(self._file_path))

    def save(self, settings: EdgeModeSettings) -> None:
        """設定を書き込む。"""
        write_json_object(self._file_path, settings.to_dict())


class PluginSettingsRepository:
    """有効化されたプラグインIDの一覧・タブの並び順・最後に開いていたタブ・追加のプラグインフォルダを
    JSONファイルに永続化するリポジトリ。
    """

    def __init__(self, file_path: Path) -> None:
        """初期化。

        Args:
            file_path: 保存先のJSONファイルパス。
        """
        self._file_path = file_path

    # ====================
    # Public
    # ====================
    def load_enabled(self) -> list[str]:
        """有効化されたプラグインIDの一覧を読み込む。ファイルがない場合は空リストを返す。"""
        return self._read_str_list("enabled_plugin_ids")

    def save_enabled(self, plugin_ids: list[str]) -> None:
        """有効化されたプラグインIDの一覧を書き込む。他の設定は保持したまま更新する。"""
        self._write_value("enabled_plugin_ids", plugin_ids)

    def load_tab_order(self) -> list[str]:
        """タブの並び順として保存されたプラグインIDの一覧を読み込む。ファイルがない場合は空リストを返す。"""
        return self._read_str_list("tab_order")

    def save_tab_order(self, plugin_ids: list[str]) -> None:
        """タブの並び順を書き込む。他の設定は保持したまま更新する。"""
        self._write_value("tab_order", plugin_ids)

    def load_current_plugin_id(self) -> str | None:
        """最後に開いていたタブのプラグインIDを読み込む。保存されていない場合は`None`を返す。"""
        value = read_json_object(self._file_path).get("current_plugin_id")
        return value if isinstance(value, str) else None

    def save_current_plugin_id(self, plugin_id: str | None) -> None:
        """最後に開いていたタブのプラグインIDを書き込む。他の設定は保持したまま更新する。"""
        self._write_value("current_plugin_id", plugin_id)

    def load_extra_plugin_dirs(self) -> list[Path]:
        """ユーザーが追加で登録したプラグインフォルダの一覧を読み込む。ファイルがない場合は空リストを返す。"""
        return [Path(value) for value in self._read_str_list("extra_plugin_dirs") if value]

    def save_extra_plugin_dirs(self, plugin_dirs: list[Path]) -> None:
        """ユーザーが追加で登録したプラグインフォルダの一覧を書き込む。他の設定は保持したまま更新する。"""
        self._write_value("extra_plugin_dirs", [str(plugin_dir) for plugin_dir in plugin_dirs])

    # ====================
    # Private
    # ====================
    def _write_value(self, key: str, value: object) -> None:
        """JSONオブジェクトの指定キーだけを書き換え、他のキーの値は保持したまま保存する。"""
        raw = read_json_object(self._file_path)
        raw[key] = value
        write_json_object(self._file_path, raw)

    def _read_str_list(self, key: str) -> list[str]:
        """JSONオブジェクトの指定キーから文字列リストを読み込む。存在しない・不正な形式の場合は空リストを返す。"""
        raw = read_json_object(self._file_path)
        values = raw.get(key, [])
        if not isinstance(values, list):
            return []
        return [str(value) for value in values]
