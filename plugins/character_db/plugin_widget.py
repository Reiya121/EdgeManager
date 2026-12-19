"""キャラクターDB（`const characters = [ ... ];`の形のJavaScriptファイル）を編集するプラグイン。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QVBoxLayout, QWidget

from main.core import EdgeManagerPlugin

from .repository import CharacterDbRepository
from .tab import CharacterDbTab
from .widgets import STYLESHEET as WIDGETS_STYLESHEET


class CharacterDbPlugin(EdgeManagerPlugin):
    """「キャラDB」タブとして、キャラクターDBのファイルをフォームで編集できるようにするプラグイン。

    ファイルを開くと、キャラクターを一覧から選んでフォームで編集できる。改行を含む説明や、
    所属・能力・武器の追加・並べ替えも、JavaScriptの書き方を気にせず行える。保存すると、
    キャラクターの配列の部分だけを元のファイルと同じ体裁で書き戻す。
    """

    DISPLAY_NAME = "キャラDB"
    VERSION = "1.0.0"
    ORDER_PRIORITY = 80
    STYLESHEET = WIDGETS_STYLESHEET

    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(data_dir, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._tab = CharacterDbTab(CharacterDbRepository(data_dir))
        layout.addWidget(self._tab)

    # ====================
    # Override
    # ====================
    def flush_pending_changes(self) -> None:
        """下書きの保存を待っている編集内容があれば、即座に下書きへ保存する。"""
        self._tab.flush_pending_changes()
