"""ピン留めしたクリップボード履歴の永続化。
"""

from __future__ import annotations

import logging
from pathlib import Path

from main.core import read_json_list, write_json_list

from .models import ClipEntry

logger = logging.getLogger(__name__)


class PinnedClipRepository:
    """ピン留めした項目だけをJSONファイルに永続化するリポジトリ。

    パスワード等をうっかりコピーした場合にディスクへ残さないよう、ピン留めしていない通常の履歴は
    保存せず、アプリの終了とともに消える。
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
    def load(self) -> list[ClipEntry]:
        """ピン留めした項目を、保存した順（新しい順）で読み込む。壊れているエントリはスキップする。"""
        entries: list[ClipEntry] = []
        for item in read_json_list(self._file_path):
            try:
                entry = ClipEntry.from_dict(item)
            except (KeyError, TypeError, ValueError):
                logger.warning(f"壊れたクリップボード履歴のエントリをスキップしました: {item!r}", exc_info=True)
                continue
            # このファイルにはピン留めした項目しか保存しないため、手で編集されていてもピン留めとして扱う。
            entry.pinned = True
            entries.append(entry)
        return entries

    def save(self, entries: list[ClipEntry]) -> None:
        """渡された項目のうち、ピン留めしたものだけを書き込む。"""
        write_json_list(self._file_path, [entry.to_dict() for entry in entries if entry.pinned])
