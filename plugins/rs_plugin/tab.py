"""R.S.プラグインのユーザー画面（品目の入力・合計額のコピーと記録・打刻）"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum, auto
import logging
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .admin_window import RsAdminWindow
from .auth_widget import RsAuthWidget
from .calculation import format_copy_text, format_yen, total_amount, truncate_to_minute
from .constants import FORGOTTEN_CLOCK_OUT_AFTER
from .flow_layout import RsFlowLayout
from .google_api import GoogleApiError
from .models import Item, ItemTab, OpenAttendance, SaleLine, User
from .repository import RsRepository
from .settings import RsSettingsRepository
from .sync import SyncKind
from .sync_service import RsSyncService
from .widgets import (
    ITEM_CELL_MIN_WIDTH,
    RsClockOutDialog,
    RsElidedLabel,
    RsItemCell,
    set_style_property,
)

logger = logging.getLogger(__name__)

_TOP_BAR_HEIGHT = 44
_BOTTOM_BAR_HEIGHT = 56

_SaleContent = tuple[str, tuple[tuple[str, str, int, int], ...]]
"""取引の内容が同じかどうかの比較に使う値。(ユーザーID, (品目ID, 名称, 単価, 数量)の並び)。"""


class RecordChoice(Enum):
    """記録済みの取引の内容を変えてから、もう一度コピーしたときの扱い。"""

    REPLACE = auto()
    """前の記録を取り消して、今の内容で記録し直す。"""
    ADD = auto()
    """前の記録を残して、別の取引として記録する。"""
    SKIP = auto()
    """記録しない。"""


@dataclass(frozen=True)
class _RecordedSale:
    """クリアするまでの間に、最後に記録した取引。"""

    sale_id: str
    content: _SaleContent
    is_voided: bool = False
    """記録した後に、管理者メニューの売上履歴で取り消されたかどうか。"""


class RsTab(QWidget):
    """品目を選んで合計額をコピーし、その時点の取引を記録する画面。

    1件の取引は「クリア」で区切る。クリアするまでは同じ取引とみなし、貼り直しのために同じ内容を
    何度コピーしても、記録は1件だけにする。
    """

    def __init__(
        self,
        repository: RsRepository,
        settings_repository: RsSettingsRepository,
        sync_service: RsSyncService,
        now: Callable[[], datetime] = datetime.now,
        parent: QWidget | None = None,
    ) -> None:
        """初期化。

        Args:
            sync_service: ほかのPCとの共有。ほかのPCの変更を反映したときに、表示を読み直す。
            now: 現在の日時を返す関数。テストで日時を固定するために差し替える。
        """
        super().__init__(parent)
        self._repository = repository
        self._settings_repository = settings_repository
        self._sync_service = sync_service
        self._now = now
        self._users: list[User] = []
        self._current_user_id: str | None = None
        self._cells: list[RsItemCell] = []
        self._recorded: _RecordedSale | None = None
        self._open_attendance: OpenAttendance | None = None
        self._admin_window: RsAdminWindow | None = None

        self._app_page = QWidget()
        app_layout = QVBoxLayout(self._app_page)
        app_layout.setContentsMargins(0, 0, 0, 0)
        app_layout.setSpacing(0)
        app_layout.addWidget(self._make_top_bar())
        # 上の帯は幅に余裕が無いため、共有先へ送れていないときの警告は、その下に1行で出す
        self._sync_label = QLabel()
        self._sync_label.setObjectName("rsSyncWarning")
        self._sync_label.setWordWrap(True)
        app_layout.addWidget(self._sync_label)
        app_layout.addWidget(self._make_body(), 1)
        app_layout.addWidget(self._make_bottom_bar())

        self._auth_widget = RsAuthWidget(repository, sync_service)
        self._auth_widget.logged_in.connect(self._on_logged_in)
        self._root_pages = QStackedWidget()
        self._root_pages.addWidget(self._auth_widget)
        self._root_pages.addWidget(self._app_page)
        self._root_pages.setCurrentWidget(self._auth_widget)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._root_pages)

        sync_service.data_changed.connect(self._on_remote_changed)
        sync_service.status_changed.connect(self._refresh_sync_label)
        self.reload_master()
        self._restore_session()
        self._refresh_sync_label()

    # ====================
    # Public
    # ====================
    def reload_master(self) -> None:
        """ユーザー・品目タブ・品目を読み直して表示に反映する。残っている品目の入力値は保持する。"""
        self._reload_users()
        self._auth_widget.refresh()
        self._reload_items()
        self._refresh_admin_button()
        if self._admin_window is not None and not self._can_open_admin_window():
            self._admin_window.close()
        self._refresh_attendance()
        self._refresh_total()

    # ====================
    # Private
    # ====================
    def _make_top_bar(self) -> QWidget:
        """ログイン中のユーザー名・打刻・管理者メニューを並べた上の帯を作る。"""
        bar = QWidget()
        bar.setObjectName("toolBar")
        bar.setFixedHeight(_TOP_BAR_HEIGHT)

        self._user_label = QLabel()
        self._user_label.setObjectName("rsLoggedInUser")

        self._clock_in_button = QPushButton("出勤")
        self._clock_in_button.clicked.connect(self._clock_in)
        self._clock_out_button = QPushButton("退勤")
        self._clock_out_button.clicked.connect(self._clock_out)

        self._attendance_label = RsElidedLabel()
        self._attendance_label.setProperty("dim", True)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)
        layout.addWidget(self._user_label)
        layout.addWidget(self._clock_in_button)
        layout.addWidget(self._clock_out_button)
        layout.addWidget(self._attendance_label, 1)
        self._admin_button = QPushButton("管理")
        self._admin_button.clicked.connect(self._open_admin_window)
        if not self._settings_repository.settings.hide_admin_menu:
            layout.addWidget(self._admin_button)
        return bar

    def _make_body(self) -> QWidget:
        """品目タブと、品目が未登録のときの案内を切り替えて表示する領域を作る。"""
        self._item_tabs = QTabWidget()

        guide = "品目が登録されていません。"
        if not self._settings_repository.settings.hide_admin_menu:
            guide += "\n右上の「管理」から、ユーザーと品目を登録してください。"
        self._guide_label = QLabel(guide)
        self._guide_label.setProperty("dim", True)
        self._guide_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._guide_label.setWordWrap(True)

        self._pages = QStackedWidget()
        self._pages.addWidget(self._guide_label)
        self._pages.addWidget(self._item_tabs)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.addWidget(self._pages)
        return body

    def _make_bottom_bar(self) -> QWidget:
        """合計額・クリア・ログアウトを置く下の帯を作る。"""
        bar = QWidget()
        bar.setObjectName("rsBottomBar")
        bar.setFixedHeight(_BOTTOM_BAR_HEIGHT)

        self._total_button = QPushButton()
        self._total_button.setObjectName("rsTotalButton")
        self._total_button.setProperty("primary", True)
        self._total_button.setToolTip("クリックすると、合計額をコピーして取引を記録する")
        self._total_button.clicked.connect(self._copy_and_record)

        clear_button = QPushButton("クリア")
        clear_button.setToolTip("入力をすべて消して、次の取引に移る（記録はしない）")
        clear_button.clicked.connect(self._clear)

        self._status_label = QLabel()
        self._status_label.setObjectName("rsStatusLabel")
        self._status_label.setWordWrap(True)

        self._logout_button = QPushButton("ログアウト")
        self._logout_button.setObjectName("rsLogoutButton")
        self._logout_button.setToolTip("現在の利用を終了してログイン画面へ戻る")
        self._logout_button.clicked.connect(self._logout)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)
        layout.addWidget(self._total_button)
        layout.addWidget(clear_button)
        layout.addWidget(self._status_label, 1)
        layout.addWidget(self._logout_button)
        return bar

    def _reload_users(self) -> None:
        """ユーザーを読み直し、ログイン中のアカウントが無効になっていないか確かめる。"""
        self._users = self._repository.list_users()
        user = self._current_user()
        if self._current_user_id is not None and (user is None or not user.can_login):
            self._logout()
            return
        self._user_label.setText(user.name if user is not None else "")

    def _reload_items(self) -> None:
        """有効な品目を品目タブごとに並べ直す。"""
        states = {cell.item.item_id: (cell.quantity(), cell.price_index()) for cell in self._cells}
        current_index = self._item_tabs.currentIndex()
        while self._item_tabs.count():
            page = self._item_tabs.widget(0)
            self._item_tabs.removeTab(0)
            page.deleteLater()

        self._cells = []
        user = self._current_user()
        if user is None:
            self._pages.setCurrentWidget(self._guide_label)
            return
        items = self._repository.list_items(active_only=True)
        rank = user.rank
        for tab in self._repository.list_tabs():
            if rank < tab.min_rank:
                continue
            page = self._make_item_page(tab, [item for item in items if item.tab_id == tab.tab_id], states)
            # タブの見出しでは「&」がショートカットの指定として扱われるため、文字として表示させる
            self._item_tabs.addTab(page, tab.name.replace("&", "&&"))
        self._item_tabs.setCurrentIndex(max(0, min(current_index, self._item_tabs.count() - 1)))
        self._pages.setCurrentWidget(self._item_tabs if self._cells else self._guide_label)

    def _make_item_page(
        self, tab: ItemTab, items: Sequence[Item], states: dict[str, tuple[int, int]]
    ) -> QWidget:
        """1つの品目タブの中身（品目の入力欄を幅いっぱいに並べたもの）を作る。

        Args:
            states: 品目IDごとの、作り直す前に入力されていた数量と価格選択位置。
        """
        content = QWidget()
        layout = RsFlowLayout(ITEM_CELL_MIN_WIDTH, tab.item_columns, margin=6, parent=content)
        for item in items:
            cell = RsItemCell(item, self._settings_repository.settings.amount_display)
            quantity, price_index = states.get(item.item_id, (0, 0))
            cell.set_price_index(price_index)
            cell.set_quantity(quantity)
            cell.quantity_changed.connect(self._refresh_total)
            layout.addWidget(cell)
            self._cells.append(cell)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_area.setWidget(content)
        return scroll_area

    def _current_user(self) -> User | None:
        """ログイン中のユーザーを返す。"""
        return next((user for user in self._users if user.user_id == self._current_user_id), None)

    def _current_lines(self) -> list[SaleLine]:
        """数量が1以上の品目を、取引の内訳として返す。"""
        return [cell.to_sale_line() for cell in self._cells if cell.quantity() > 0]

    def _set_status(self, text: str, is_warning: bool = False) -> None:
        """下の帯に、操作の結果や記録の状態を表示する。"""
        self._status_label.setText(text)
        set_style_property(self._status_label, "rsWarning", is_warning)

    def _refresh_total(self) -> None:
        """合計額と、記録の状態の表示を更新する。"""
        lines = self._current_lines()
        self._total_button.setText(
            f"合計 {format_yen(total_amount(lines), self._settings_repository.settings.amount_display)}"
        )
        if self._recorded is None:
            self._set_status("")
        elif self._recorded.is_voided:
            self._set_status("記録は取り消されています")
        elif self._recorded.content == _to_content(self._current_user(), lines):
            self._set_status("記録済み")
        else:
            self._set_status("記録した後に内容が変わっています")

    def _copy_and_record(self) -> None:
        """合計額をコピーし、まだ記録していない内容であれば取引を記録する。"""
        user = self._current_user()
        lines = self._current_lines()
        if user is None:
            self._set_status("ユーザーを選択してください", is_warning=True)
            return
        if not lines:
            self._set_status("品目を選択してください", is_warning=True)
            return

        QGuiApplication.clipboard().setText(format_copy_text(lines, self._settings_repository.settings.copy_format))

        content = _to_content(user, lines)
        if self._recorded is None or self._recorded.is_voided:
            self._record(user, lines, None)
            return
        if self._recorded.content == content:
            self._set_status("コピーしました（記録済み）")
            return
        choice = self._ask_record_choice()
        if choice is RecordChoice.SKIP:
            self._set_status("コピーしました（記録はしていません）", is_warning=True)
            return
        self._record(user, lines, self._recorded.sale_id if choice is RecordChoice.REPLACE else None)

    def _record(self, user: User, lines: Sequence[SaleLine], replaced_sale_id: str | None) -> None:
        """取引を記録し、結果を表示する。失敗した場合は、もう一度押せば記録をやり直せる状態のままにする。

        Args:
            replaced_sale_id: 修正する前の取引。新しい取引として記録する場合は`None`。
        """
        try:
            sale_id = self._repository.record_sale(user, lines, self._now(), replaced_sale_id)
        except sqlite3.Error:
            logger.exception("取引を記録できませんでした")
            self._set_status("コピーしましたが、記録できませんでした（詳細はログ）", is_warning=True)
            return
        content = _to_content(user, lines)
        assert content is not None
        self._recorded = _RecordedSale(sale_id, content)
        self._set_status("コピーして記録しました" if replaced_sale_id is None else "コピーして、前の記録を修正しました")
        self._reload_admin_window()

    def _ask_record_choice(self) -> RecordChoice:
        """記録済みの取引から内容が変わっている場合に、どう記録するかを尋ねる。"""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("取引の記録")
        box.setText("記録した後に内容が変わっています。どのように記録しますか？")
        box.setInformativeText("合計額のコピーは済んでいます。")
        replace_button = box.addButton("前の記録を修正", QMessageBox.ButtonRole.AcceptRole)
        add_button = box.addButton("新しい取引として記録", QMessageBox.ButtonRole.AcceptRole)
        cancel_button = box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(replace_button)
        box.setEscapeButton(cancel_button)
        box.exec()
        clicked = box.clickedButton()
        box.deleteLater()
        if clicked == replace_button:
            return RecordChoice.REPLACE
        if clicked == add_button:
            return RecordChoice.ADD
        return RecordChoice.SKIP

    def _clear(self) -> None:
        """入力をすべて消し、次の取引に移る。取引は記録しない。"""
        self._recorded = None
        for cell in self._cells:
            cell.set_quantity(0)
        self._refresh_total()

    def _on_logged_in(self, user_id: str) -> None:
        """認証済みユーザーのセッションを開始し、プラグイン本体を表示する。"""
        user = self._repository.get_user(user_id)
        if user is None or not user.can_login:
            self._auth_widget.show_login()
            return
        try:
            self._settings_repository.save_auth_session(user.user_id, user.google_subject)
        except (GoogleApiError, OSError, ValueError):
            # 今回のログインは続けられる。次回の再認証が必要になることだけをログへ残す。
            logger.warning("ログイン状態を保存できませんでした", exc_info=True)
        self._current_user_id = user_id
        self._recorded = None
        self._root_pages.setCurrentWidget(self._app_page)
        self.reload_master()

    def _logout(self) -> None:
        """現在のセッションと入力内容を破棄し、ログイン画面へ戻る。"""
        try:
            self._settings_repository.clear_auth_session()
        except OSError:
            logger.warning("保存済みのログイン状態を消去できませんでした", exc_info=True)
        if self._admin_window is not None:
            self._admin_window.close()
        self._current_user_id = None
        self._recorded = None
        self._open_attendance = None
        for cell in self._cells:
            cell.set_quantity(0)
        if hasattr(self, "_root_pages"):
            self._root_pages.setCurrentWidget(self._auth_widget)
            self._auth_widget.show_login()
            self._auth_widget.refresh()

    def _restore_session(self) -> None:
        """前回保存したユーザーとGoogleアカウントが現在も有効ならログイン状態を復元する。"""
        session = self._settings_repository.load_auth_session()
        if session is None:
            if self._settings_repository.settings.auth_session:
                try:
                    self._settings_repository.clear_auth_session()
                except OSError:
                    logger.warning("壊れたログイン状態を消去できませんでした", exc_info=True)
            return
        user_id, google_subject = session
        user = self._repository.get_user(user_id)
        if user is None or not user.can_login or user.google_subject != google_subject:
            try:
                self._settings_repository.clear_auth_session()
            except OSError:
                logger.warning("無効になったログイン状態を消去できませんでした", exc_info=True)
            return
        self._on_logged_in(user_id)

    def _can_open_admin_window(self) -> bool:
        """ログイン中のユーザーが管理者メニューを開けるかどうかを返す。"""
        user = self._current_user()
        return user is not None and user.can_manage

    def _refresh_admin_button(self) -> None:
        """管理者メニューのボタンを、選択中のユーザーのRankに応じて押せるようにする。"""
        can_open = self._can_open_admin_window()
        self._admin_button.setEnabled(can_open)
        self._admin_button.setToolTip("" if can_open else "管理者権限のあるアカウントでログインすると開けます")

    def _refresh_attendance(self) -> None:
        """選択中のユーザーの勤怠の状態を読み直し、打刻ボタンと状態表示に反映する。"""
        user = self._current_user()
        self._open_attendance = self._repository.get_open_attendance(user.user_id) if user is not None else None
        self._clock_in_button.setEnabled(user is not None and self._open_attendance is None)
        self._clock_out_button.setEnabled(self._open_attendance is not None)
        if user is None:
            self._attendance_label.setText("")
            return
        if self._open_attendance is None:
            self._attendance_label.setText("未出勤")
            return
        clock_in_at = self._open_attendance.clock_in_at
        time_format = "%H:%M" if clock_in_at.date() == self._now().date() else "%m/%d %H:%M"
        self._attendance_label.setText(f"出勤中 {clock_in_at.strftime(time_format)}〜")

    def _clock_in(self) -> None:
        """選択中のユーザーの出勤を打刻する。"""
        user = self._current_user()
        if user is None:
            return
        try:
            self._repository.clock_in(user.user_id, truncate_to_minute(self._now()))
        except sqlite3.Error:
            logger.exception("出勤を記録できませんでした")
            self._set_status("出勤を記録できませんでした（詳細はログ）", is_warning=True)
        self._refresh_attendance()
        self._reload_admin_window()

    def _clock_out(self) -> None:
        """選択中のユーザーの退勤を打刻する。打刻忘れとみなした場合は、退勤日時を入力してもらう。"""
        attendance = self._open_attendance
        if attendance is None:
            return
        now = truncate_to_minute(self._now())
        clock_out_at: datetime | None = now
        if now - attendance.clock_in_at >= FORGOTTEN_CLOCK_OUT_AFTER:
            clock_out_at = self._ask_clock_out_at(attendance.clock_in_at, now)
        if clock_out_at is None:
            return
        try:
            self._repository.clock_out(attendance.attendance_id, clock_out_at, now)
        except sqlite3.Error:
            logger.exception("退勤を記録できませんでした")
            self._set_status("退勤を記録できませんでした（詳細はログ）", is_warning=True)
        self._refresh_attendance()
        self._reload_admin_window()

    def _ask_clock_out_at(self, clock_in_at: datetime, now: datetime) -> datetime | None:
        """実際の退勤日時を尋ねる。

        Returns:
            入力された日時。キャンセルされた場合は`None`。
        """
        dialog = RsClockOutDialog(clock_in_at, now, self)
        is_accepted = dialog.exec() == QDialog.DialogCode.Accepted
        clock_out_at = dialog.clock_out_at()
        dialog.deleteLater()
        return clock_out_at if is_accepted else None

    def _open_admin_window(self) -> None:
        """管理者メニューを開く。既に開いていれば前面に出す。"""
        if not self._can_open_admin_window():
            return
        if self._admin_window is None:
            self._admin_window = RsAdminWindow(
                self._repository, self._settings_repository, self._now, self
            )
            self._admin_window.master_changed.connect(self.reload_master)
            self._admin_window.sales_changed.connect(self._on_sales_changed)
            self._admin_window.attendance_changed.connect(self._refresh_attendance)
            self._admin_window.settings_changed.connect(self._on_settings_changed)
        if self._admin_window.isMinimized():
            self._admin_window.showNormal()
        else:
            self._admin_window.show()
        self._admin_window.raise_()
        self._admin_window.activateWindow()

    def _reload_admin_window(self) -> None:
        """管理者メニューを開いたまま記録したときに、表示中の画面へ反映する。"""
        if self._admin_window is not None and self._admin_window.isVisible():
            self._admin_window.reload_current_page()

    def _on_sales_changed(self) -> None:
        """最後に記録した取引が履歴で取り消された場合に、もう一度記録できる状態にする（解除された場合は戻す）。"""
        if self._recorded is not None:
            is_voided = self._repository.is_sale_voided(self._recorded.sale_id)
            self._recorded = replace(self._recorded, is_voided=is_voided)
        self._refresh_total()

    def _on_settings_changed(self) -> None:
        """金額表示の設定を品目と合計へ反映する。"""
        self._reload_items()
        self._refresh_total()

    def _on_remote_changed(self, kinds: set[SyncKind]) -> None:
        """ほかのPCの変更を反映したときに、変わった記録の表示を読み直す。"""
        if SyncKind.MASTER in kinds:
            self.reload_master()
        if SyncKind.SALES in kinds:
            self._on_sales_changed()
        if SyncKind.ATTENDANCE in kinds:
            self._refresh_attendance()
        self._reload_admin_window()

    def _refresh_sync_label(self) -> None:
        """しばらく共有先へ送れていない変更があれば、上の帯の下に件数を表示する。"""
        status = self._sync_service.status()
        self._sync_label.setText(f"共有先に送れていない変更が {status.unsent_count}件 あります")
        self._sync_label.setToolTip(status.error or "しばらくの間、共有先と同期できていません。")
        self._sync_label.setVisible(status.is_stale)


def _to_content(user: User | None, lines: Sequence[SaleLine]) -> _SaleContent | None:
    """取引の内容を、同じかどうか比べられる値にする。ユーザーが未選択なら`None`。"""
    if user is None:
        return None
    return user.user_id, tuple((line.item_id, line.name, line.unit_price, line.quantity) for line in lines)
