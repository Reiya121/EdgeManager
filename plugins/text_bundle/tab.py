"""テキスト圧縮の画面本体（「圧縮」「解凍」の切り替えと、ツールバー）。
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from .compress_page import TextBundleCompressPage
from .constants import MESSAGE_DURATION_MS
from .extract_page import TextBundleExtractPage
from .repository import TextBundleSettingsRepository
from .widgets import TextBundleElidedLabel

logger = logging.getLogger(__name__)

_COMPRESS_INDEX = 0
_EXTRACT_INDEX = 1


class TextBundleTab(QWidget):
    """ツールバーで「圧縮」「解凍」の画面を切り替える画面本体。

    ツールバーの右端には、表示中の画面のファイル数・大きさを表示する。操作結果のメッセージは
    そこに一定時間だけ表示し、過ぎたらファイル数・大きさの表示に戻す。
    """

    def __init__(self, repository: TextBundleSettingsRepository, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            repository: 設定の永続化に使うリポジトリ。
        """
        super().__init__(parent)
        self._repository = repository
        self._settings = repository.load()

        self._compress_page = TextBundleCompressPage(self._settings)
        self._extract_page = TextBundleExtractPage(self._settings)
        self._pages = (self._compress_page, self._extract_page)
        self._stack = QStackedWidget()
        for page in self._pages:
            self._stack.addWidget(page)
            page.summary_changed.connect(self._on_summary_changed)
            page.message_posted.connect(self._show_message)
            page.settings_changed.connect(self._save_settings)
        self._compress_page.bundle_file_dropped.connect(self._extract_bundle_file)

        self._message_timer = QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.setInterval(MESSAGE_DURATION_MS)
        self._message_timer.timeout.connect(self._show_summary)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._make_toolbar())
        layout.addWidget(self._stack, 1)

        self._show_summary()

    # ====================
    # Private
    # ====================
    def _make_toolbar(self) -> QWidget:
        """「圧縮」「解凍」の切り替えを左端に、状態表示を右端に並べたツールバーを作る（他のプラグインと同じ配置）。"""
        bar = QWidget()
        bar.setObjectName("toolBar")
        bar.setFixedHeight(44)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)
        for index, (label, tooltip) in enumerate(
            (
                ("圧縮", "複数のテキストファイルを、1つのテキストにまとめる"),
                ("解凍", "まとめたテキストを、元のファイルに戻す"),
            )
        ):
            button = QPushButton(label)
            button.setProperty("textBundleMode", True)
            button.setCheckable(True)
            button.setFixedHeight(28)
            button.setToolTip(tooltip)
            button.setChecked(index == _COMPRESS_INDEX)
            self._mode_group.addButton(button, index)
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        self._mode_group.idClicked.connect(self._switch_page)

        self._status_label = TextBundleElidedLabel()
        self._status_label.setProperty("dim", True)
        self._status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._status_label, 1)
        return bar

    def _switch_page(self, index: int) -> None:
        """「圧縮」「解凍」の画面を切り替え、その画面のファイル数・大きさを表示する。"""
        self._stack.setCurrentIndex(index)
        self._mode_group.button(index).setChecked(True)
        self._show_summary()

    def _on_summary_changed(self) -> None:
        """表示中の画面のファイル数・大きさが変わったら、メッセージの表示中でなければ表示し直す。"""
        if not self._message_timer.isActive():
            self._show_summary()

    def _show_summary(self) -> None:
        """表示中の画面のファイル数・大きさを表示する。"""
        self._message_timer.stop()
        self._set_status(self._pages[self._stack.currentIndex()].summary())

    def _show_message(self, message: str) -> None:
        """操作結果のメッセージを、一定時間だけ表示する。"""
        self._set_status(message)
        self._message_timer.start()

    def _set_status(self, text: str) -> None:
        """状態表示を変える。省略して表示されることがあるため、全文はツールチップで見られるようにする。"""
        self._status_label.setText(text)
        self._status_label.setToolTip(text)

    def _save_settings(self) -> None:
        """設定を保存する。失敗してもこの場の操作は続けられるため、知らせるだけにする。"""
        try:
            self._repository.save(self._settings)
        except OSError:
            logger.exception("テキスト圧縮の設定を保存できませんでした")
            self._show_message("設定を保存できませんでした（詳細はログ）")

    def _extract_bundle_file(self, path: Path) -> None:
        """「圧縮」画面にドロップされた、圧縮したテキストのファイルを「解凍」画面で読み込む。"""
        self._switch_page(_EXTRACT_INDEX)
        self._extract_page.load_bundle_file(path)
