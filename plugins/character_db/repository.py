"""キャラクターDB編集プラグインの設定と下書きを、プラグイン専用のデータフォルダに永続化するリポジトリ。
"""

from __future__ import annotations

import logging
from pathlib import Path

from main.core import read_json_object, write_json_object

from .constants import DRAFT_FILE_NAME, SETTINGS_FILE_NAME
from .models import CharacterDbDraft, CharacterDbSettings

logger = logging.getLogger(__name__)


class CharacterDbRepository:
    """設定（最後に開いたファイル）と下書き（保存していない編集内容）を永続化するリポジトリ。"""

    def __init__(self, data_dir: Path) -> None:
        """初期化。

        Args:
            data_dir: このプラグイン専用のデータ保存先フォルダ。
        """
        self._settings_path = data_dir / SETTINGS_FILE_NAME
        self._draft_path = data_dir / DRAFT_FILE_NAME

    # ====================
    # Public
    # ====================
    def load_settings(self) -> CharacterDbSettings:
        """設定を読み込む。ファイルが無い・壊れている場合は既定値を返す。"""
        return CharacterDbSettings.from_dict(read_json_object(self._settings_path))

    def save_settings(self, settings: CharacterDbSettings) -> None:
        """設定を書き込む（保存先のフォルダが無ければ作られる）。

        Raises:
            OSError: 書き込めなかった場合。
        """
        write_json_object(self._settings_path, settings.to_dict())

    def load_draft(self) -> CharacterDbDraft | None:
        """下書きを読み込む。無い・壊れている場合はNone。"""
        data = read_json_object(self._draft_path)
        if not data:
            return None
        try:
            return CharacterDbDraft.from_dict(data)
        except (KeyError, TypeError, ValueError):
            logger.warning("壊れた下書きを読み飛ばしました", exc_info=True)
            return None

    def save_draft(self, draft: CharacterDbDraft) -> None:
        """下書きを書き込む。

        Raises:
            OSError: 書き込めなかった場合。
        """
        write_json_object(self._draft_path, draft.to_dict())

    def clear_draft(self) -> None:
        """下書きを消す（保存した・編集内容を破棄した後に呼ぶ）。

        Raises:
            OSError: 消せなかった場合。
        """
        self._draft_path.unlink(missing_ok=True)
