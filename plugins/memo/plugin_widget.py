"""進捗メモをタブとして表示するプラグイン。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QVBoxLayout, QWidget

from main.core import EdgeManagerPlugin

from .repository import ProgressPageRepository
from .tab import ProgressTab
from .widgets import STYLESHEET as WIDGETS_STYLESHEET

_DATA_FILE_NAME = "progress_pages.json"


class MemoPlugin(EdgeManagerPlugin):
    """「メモ」タブとして、カテゴリ別の進捗メモ機能を提供するプラグイン。"""

    DISPLAY_NAME = "メモ"
    VERSION = "1.0.0"
    ORDER_PRIORITY = 10
    STYLESHEET = WIDGETS_STYLESHEET

    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(data_dir, parent)
        repository = ProgressPageRepository(data_dir / _DATA_FILE_NAME)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._tab = ProgressTab(repository)
        layout.addWidget(self._tab)

    # ====================
    # Override
    # ====================
    def flush_pending_changes(self) -> None:
        """自動保存の待機中の編集内容があれば、即座に保存する。"""
        self._tab.flush_pending_changes()
