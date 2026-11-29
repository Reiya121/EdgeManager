"""備忘録（メモ辞書）をタブとして表示するプラグイン。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QVBoxLayout, QWidget

from main.core import EdgeManagerPlugin

from .dialogs import STYLESHEET as DIALOGS_STYLESHEET
from .repository import DictionaryNoteRepository
from .tab import DictionaryTab
from .widgets import STYLESHEET as WIDGETS_STYLESHEET

_DATA_FILE_NAME = "dictionary_notes.json"


class DictionaryPlugin(EdgeManagerPlugin):
    """「備忘録」タブとして、タグ付きメモ辞書機能を提供するプラグイン。"""

    DISPLAY_NAME = "備忘録"
    VERSION = "1.0.0"
    ORDER_PRIORITY = 20
    STYLESHEET = WIDGETS_STYLESHEET + DIALOGS_STYLESHEET

    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(data_dir, parent)
        repository = DictionaryNoteRepository(data_dir / _DATA_FILE_NAME)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._tab = DictionaryTab(repository)
        layout.addWidget(self._tab)

    # ====================
    # Override
    # ====================
    def flush_pending_changes(self) -> None:
        """自動保存の待機中の編集内容があれば、即座に保存する。"""
        self._tab.flush_pending_changes()
