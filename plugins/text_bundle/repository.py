"""テキスト圧縮プラグインの設定をJSONファイルに永続化するリポジトリ。
"""

from __future__ import annotations

from pathlib import Path

from main.core import read_json_object, write_json_object

from .models import TextBundleSettings


class TextBundleSettingsRepository:
    """設定（圧縮の形式・解凍先のフォルダ等）をJSONファイルに永続化するリポジトリ。"""

    def __init__(self, file_path: Path) -> None:
        """初期化。

        Args:
            file_path: 保存先のJSONファイルパス。
        """
        self._file_path = file_path

    # ====================
    # Public
    # ====================
    def load(self) -> TextBundleSettings:
        """設定を読み込む。ファイルが無い・壊れている場合は既定値を返す。"""
        return TextBundleSettings.from_dict(read_json_object(self._file_path))

    def save(self, settings: TextBundleSettings) -> None:
        """設定を書き込む（保存先のフォルダが無ければ作られる）。

        Raises:
            OSError: 書き込めなかった場合（ディスクの空き不足・アクセス権が無い等）。
        """
        write_json_object(self._file_path, settings.to_dict())
