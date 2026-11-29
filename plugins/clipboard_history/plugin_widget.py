"""コピーしたテキストの履歴をタブとして表示するプラグイン。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QVBoxLayout, QWidget

from main.core import EdgeManagerPlugin

from .constants import PINNED_FILE_NAME
from .repository import PinnedClipRepository
from .tab import ClipboardHistoryTab
from .watcher import ClipboardWatcher
from .widgets import STYLESHEET as WIDGETS_STYLESHEET


class ClipboardHistoryPlugin(EdgeManagerPlugin):
    """「クリップボード履歴」タブとして、コピーしたテキストを後から取り出せるようにするプラグイン。

    プラグインが有効な間（パネルが隠れている間も含む）はクリップボードを監視し続ける。
    無効化・再読み込みでこのウィジェットが破棄されると、子として持つ監視も一緒に破棄される。
    """

    DISPLAY_NAME = "クリップボード履歴"
    VERSION = "1.0.0"
    ORDER_PRIORITY = 50
    STYLESHEET = WIDGETS_STYLESHEET

    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(data_dir, parent)
        watcher = ClipboardWatcher(QGuiApplication.clipboard(), self)
        repository = PinnedClipRepository(data_dir / PINNED_FILE_NAME)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(ClipboardHistoryTab(repository, watcher))
