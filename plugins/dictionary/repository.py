"""メモ辞書をJSONファイルに永続化するリポジトリ。"""

from __future__ import annotations

from datetime import datetime
import logging
from pathlib import Path

from main.core import read_json_list, write_json_list

from .models import DictionaryNote

logger = logging.getLogger(__name__)


class DictionaryNoteRepository:
    """メモ辞書をJSONファイルに永続化するリポジトリ。"""

    def __init__(self, file_path: Path) -> None:
        """初期化。

        Args:
            file_path: 保存先のJSONファイルパス。
        """
        self._file_path = file_path

    # ====================
    # Public
    # ====================
    def load_all(self) -> list[DictionaryNote]:
        """全メモを読み込む。壊れているエントリはスキップする。"""
        notes: list[DictionaryNote] = []
        for item in read_json_list(self._file_path):
            try:
                notes.append(DictionaryNote.from_dict(item))
            except (KeyError, TypeError, ValueError):
                logger.warning(f"壊れたメモのエントリをスキップしました: {item!r}", exc_info=True)
        return notes

    def save_all(self, notes: list[DictionaryNote]) -> None:
        """全メモを書き込む。"""
        write_json_list(self._file_path, [note.to_dict() for note in notes])

    def add(self, note: DictionaryNote) -> None:
        """メモを1件追加する。"""
        notes = self.load_all()
        notes.append(note)
        self.save_all(notes)

    def update(self, note: DictionaryNote) -> None:
        """既存メモを更新する（idが一致するものを置き換える）。"""
        note.updated_at = datetime.now()
        notes = [note if existing.id == note.id else existing for existing in self.load_all()]
        self.save_all(notes)

    def delete(self, note_id: str) -> None:
        """指定idのメモを削除する。"""
        notes = [note for note in self.load_all() if note.id != note_id]
        self.save_all(notes)
