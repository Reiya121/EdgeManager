"""R.S.プラグインの管理者メニューのウィンドウ"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from .admin_attendance import RsAttendancePage, RsAttendanceSummaryPage
from .admin_common import RsAdminPage
from .admin_master import RsItemPage, RsSettingsPage, RsUserPage
from .admin_sales import RsSalesHistoryPage, RsSalesSummaryPage
from .constants import PLUGIN_NAME
from .repository import RsRepository
from .settings import RsSettingsRepository
from .sync_service import RsSyncService


class RsAdminWindow(QWidget):
    """売上・勤怠・給料の確認と修正、品目・ユーザー・設定の変更をする、パネルとは別のウィンドウ。

    `QDialog`にすると、入力欄でのEnterが無関係なボタンを押したことになるため、`QWidget`で作る。
    """

    master_changed = Signal()
    """ユーザー画面に反映が必要な変更（ユーザー・品目タブ・品目）を保存したときに発火する。"""
    sales_changed = Signal()
    """取引を取り消したとき、または取り消しを解除したときに発火する。"""
    attendance_changed = Signal()
    """勤務を追加・編集・削除したときに発火する。"""
    settings_changed = Signal()
    """画面表示に関わる設定を変更したときに発火する。"""

    def __init__(
        self,
        repository: RsRepository,
        settings_repository: RsSettingsRepository,
        sync_service: RsSyncService,
        now: Callable[[], datetime],
        parent: QWidget,
    ) -> None:
        """初期化。

        Args:
            now: 現在の日時を返す関数。
            parent: 親ウィジェット。常に最前面のパネルの裏に隠れないよう、必ず渡す。
        """
        super().__init__(parent, Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle(f"{PLUGIN_NAME} 管理")
        self.resize(820, 520)

        history_page = RsSalesHistoryPage(repository, now)
        history_page.changed.connect(self.sales_changed)
        attendance_page = RsAttendancePage(repository, now)
        attendance_page.changed.connect(self.attendance_changed)
        item_page = RsItemPage(repository)
        item_page.changed.connect(self.master_changed)
        user_page = RsUserPage(repository)
        user_page.changed.connect(self.master_changed)

        self._tabs = QTabWidget()
        self._tabs.addTab(RsSalesSummaryPage(repository, now), "売上集計")
        self._tabs.addTab(history_page, "売上履歴")
        self._tabs.addTab(attendance_page, "勤怠記録")
        self._tabs.addTab(RsAttendanceSummaryPage(repository, now), "勤怠まとめ")
        self._tabs.addTab(item_page, "品目・タブ")
        self._tabs.addTab(user_page, "ユーザー")
        self._settings_page = RsSettingsPage(settings_repository, sync_service)
        self._settings_page.settings_changed.connect(self.settings_changed)
        self._tabs.addTab(self._settings_page, "設定")
        self._tabs.currentChanged.connect(self.reload_current_page)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addWidget(self._tabs)

    # ====================
    # Public
    # ====================
    def connect_google(self) -> None:
        """設定タブを出し、Google ログインを始める。"""
        self._tabs.setCurrentWidget(self._settings_page)
        self._settings_page.connect_google()

    def reload_current_page(self) -> None:
        """表示中の画面を最新の内容にする。他の画面は、切り替えて表示したときに読み直す。"""
        page = self._tabs.currentWidget()
        if isinstance(page, RsAdminPage):
            page.reload()

    # ====================
    # Override
    # ====================
    def showEvent(self, event: QShowEvent) -> None:
        """閉じている間の記録を反映するため、開くたびに読み直す。"""
        super().showEvent(event)
        self.reload_current_page()
