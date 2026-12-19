"""複数のテキストファイルを1つのテキストに圧縮・解凍するプラグイン。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QVBoxLayout, QWidget

from main.core import EdgeManagerPlugin

from .constants import SETTINGS_FILE_NAME
from .repository import TextBundleSettingsRepository
from .tab import TextBundleTab
from .widgets import STYLESHEET as WIDGETS_STYLESHEET


class TextBundlePlugin(EdgeManagerPlugin):
    """「テキスト圧縮」タブとして、複数のテキストファイル（py・md・qss等）を1つのテキストにまとめ、元に戻すプラグイン。

    圧縮したテキストは、ファイルへの保存かクリップボードへのコピーを選べる。解凍は、圧縮したテキストの
    ファイルをドロップするか、クリップボードから読み込み、指定したフォルダへ書き出す。
    """

    DISPLAY_NAME = "テキスト圧縮"
    VERSION = "1.0.0"
    ORDER_PRIORITY = 70
    STYLESHEET = WIDGETS_STYLESHEET

    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(data_dir, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(TextBundleTab(TextBundleSettingsRepository(data_dir / SETTINGS_FILE_NAME)))
