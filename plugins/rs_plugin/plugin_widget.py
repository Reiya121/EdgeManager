"""品目の合計額のコピーと、取引・勤怠の記録をタブとして表示するプラグイン"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from main.core import EdgeManagerPlugin

from .constants import DATABASE_FILE_NAME, PLUGIN_NAME, SETTINGS_FILE_NAME, SYNC_CONFIG_FILE_NAME
from .database import RsDatabase, RsDatabaseError
from .repository import RsRepository
from .settings import RsSettingsRepository
from .sync import RsChangeRecorder, RsSyncEngine
from .sync_service import RsSyncService
from .tab import RsTab
from .widgets import STYLESHEET as WIDGETS_STYLESHEET

logger = logging.getLogger(__name__)


class RsPlugin(EdgeManagerPlugin):
    """「R.S.プラグイン」タブとして、合計額のコピーと取引・勤怠の記録を行うプラグイン。

    記録や設定の変更は操作のたびに即座に保存するため、`flush_pending_changes`で書き出すものは無い。
    共有先へ送れていない変更はデータベースに残り、次に起動したときに送る。
    """

    DISPLAY_NAME = PLUGIN_NAME
    VERSION = "1.4.6"
    ORDER_PRIORITY = 70
    STYLESHEET = WIDGETS_STYLESHEET

    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(data_dir, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._make_content())

    # ====================
    # Private
    # ====================
    def _make_content(self) -> QWidget:
        """ユーザー画面を作る。データベースを使えない場合は、その理由を表示するラベルを作る。"""
        database = RsDatabase(self.data_dir / DATABASE_FILE_NAME)
        try:
            database.prepare()
        except RsDatabaseError as e:
            logger.exception("データベースを使えないため、画面を表示できません")
            label = QLabel(str(e))
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            return label
        recorder = RsChangeRecorder()
        repository = RsRepository(database, recorder)
        # プラグインを再読み込み・無効化したときに同期のタイマーも止まるよう、このウィジェットを親にする
        sync_service = RsSyncService(
            RsSyncEngine(database, recorder), self.data_dir / SYNC_CONFIG_FILE_NAME, parent=self
        )
        repository.set_change_listener(sync_service.notify_local_change)
        return RsTab(repository, RsSettingsRepository(self.data_dir / SETTINGS_FILE_NAME), sync_service)
