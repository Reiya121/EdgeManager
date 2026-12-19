"""R.S.プラグインのGoogleログイン・利用申請・初回管理者設定画面。"""

from __future__ import annotations

from dataclasses import dataclass
import sqlite3

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .admin_sync import RsSyncSection
from .background import BackgroundRunner
from .google_api import (
    GoogleApiError,
    GoogleClientCredentials,
    GoogleIdentity,
    authorize_identity,
    load_client_credentials,
)
from .models import AuthState
from .repository import RsRepository
from .sync_service import RsSyncService
from .sync_store import RsGoogleSheetsStore, packaged_google_setup


@dataclass(frozen=True)
class _IdentityResult:
    """作業スレッドから受け取るGoogleログイン結果。"""

    identity: GoogleIdentity | None = None
    error: str = ""


class RsAuthWidget(QWidget):
    """Googleアカウントの確認が終わるまでプラグイン本体の代わりに表示する。"""

    logged_in = Signal(str)
    """ログインしたユーザーIDを通知する。"""

    def __init__(
        self, repository: RsRepository, sync_service: RsSyncService, parent: QWidget | None = None
    ) -> None:
        """ログイン・申請・初回設定の各画面を作る。"""
        super().__init__(parent)
        self._repository = repository
        self._sync_service = sync_service
        self._runner = BackgroundRunner(self)
        self._credentials: GoogleClientCredentials | None = None
        self._credentials_error = ""
        self._is_working = False
        self._google_purpose = "login"
        self._request_identity: GoogleIdentity | None = None
        self._packaged_setup = packaged_google_setup()

        self._pages = QStackedWidget()
        self._login_page = self._make_login_page()
        self._request_page = self._make_request_page()
        self._setup_page = self._make_setup_page()
        for page in (self._login_page, self._request_page, self._setup_page):
            self._pages.addWidget(page)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addStretch(1)
        layout.addWidget(self._pages)
        layout.addStretch(1)
        sync_service.status_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        """同期後の承認状態を読み直し、初回設定が必要ならその画面を表示する。"""
        self._reload_credentials()
        if self._repository.has_manager_login():
            if self._pages.currentWidget() is self._setup_page:
                self.show_login()
            return
        if not self._packaged_setup:
            self._reload_setup_choices()
            if not self._repository.can_bootstrap_manager():
                self._setup_availability.setText("登録済みの管理者でログインできません。配布元へ確認してください。")
            elif not self._sync_service.is_ready_for_manager_setup():
                self._setup_availability.setText("共有先に接続し、同期が完了するまでお待ちください。")
            else:
                self._setup_availability.clear()
        self._pages.setCurrentWidget(self._setup_page)

    def show_login(self) -> None:
        """Googleログイン画面へ戻る。"""
        self._clear_statuses()
        self._request_identity = None
        self._pages.setCurrentWidget(self._login_page)
        self._refresh_buttons()

    def _make_login_page(self) -> QWidget:
        page, content = _make_centered_page(
            "ログイン",
            "Googleアカウントで本人確認します。初回は確認後にユーザー名を入力し、管理者へ利用申請します。",
        )
        self._google_login_button = QPushButton("Googleアカウントでログイン")
        self._google_login_button.setProperty("primary", True)
        self._google_login_button.clicked.connect(lambda: self._begin_google("login"))
        self._login_status = _make_status_label()
        content.addWidget(self._google_login_button)
        content.addWidget(self._login_status)
        return page

    def _make_request_page(self) -> QWidget:
        page, content = _make_centered_page(
            "利用申請",
            "このGoogleアカウントへ紐づけるユーザー名を入力してください。管理者が承認するまで利用できません。",
        )
        self._request_email = QLabel()
        self._request_name = QLineEdit()
        self._request_name.setPlaceholderText("表示するユーザー名")
        self._request_name.returnPressed.connect(self._request_access)
        form = QFormLayout()
        form.setSpacing(10)
        form.addRow("Google", self._request_email)
        form.addRow("ユーザー名", self._request_name)

        submit = QPushButton("管理者へ申請")
        submit.setProperty("primary", True)
        submit.clicked.connect(self._request_access)
        back = QPushButton("戻る")
        back.clicked.connect(self.show_login)
        buttons = QHBoxLayout()
        buttons.addWidget(submit)
        buttons.addWidget(back)
        self._request_status = _make_status_label()
        content.addLayout(form)
        content.addLayout(buttons)
        content.addWidget(self._request_status)
        return page

    def _make_setup_page(self) -> QWidget:
        shared_client = self._packaged_setup is not None
        page, content = _make_centered_page(
            "共有先への接続" if shared_client else "初回管理者設定",
            "配布時に設定された共有先へ接続してください。管理者情報を同期するとログインできます。"
            if shared_client else "最初の管理者へGoogleアカウントを紐づけてください。",
        )
        self._setup_manager_combo = QComboBox()
        self._setup_name = QLineEdit()
        self._setup_name.setPlaceholderText("管理者名")
        self._setup_form = QFormLayout()
        self._setup_form.setSpacing(10)
        self._setup_user_label = QLabel("既存の管理者")
        self._setup_form.addRow(self._setup_user_label, self._setup_manager_combo)
        self._setup_name_label = QLabel("管理者名")
        self._setup_form.addRow(self._setup_name_label, self._setup_name)

        self._setup_button = QPushButton("Googleアカウントで管理者設定")
        self._setup_button.setProperty("primary", True)
        self._setup_button.clicked.connect(lambda: self._begin_google("setup"))
        self._setup_status = _make_status_label()
        self._setup_availability = _make_status_label()
        self._setup_sync_section = RsSyncSection(self._sync_service)
        content.addWidget(self._setup_sync_section)
        content.addLayout(self._setup_form)
        content.addWidget(self._setup_button)
        content.addWidget(self._setup_availability)
        content.addWidget(self._setup_status)
        if shared_client:
            for widget in (
                self._setup_user_label, self._setup_manager_combo, self._setup_name_label, self._setup_name,
                self._setup_button, self._setup_status, self._setup_availability,
            ):
                widget.hide()
        return page

    def _reload_credentials(self) -> None:
        """配布設定または保存済み共有設定からOAuthクライアントを読み直す。"""
        self._credentials = None
        self._credentials_error = ""
        setup = self._packaged_setup
        try:
            if setup is not None:
                self._credentials = load_client_credentials(setup[0])
            else:
                store = self._sync_service.saved_store()
                if isinstance(store, RsGoogleSheetsStore):
                    self._credentials = store.oauth_credentials
        except (GoogleApiError, OSError) as error:
            self._credentials_error = str(error)
        self._refresh_buttons()

    def _refresh_buttons(self) -> None:
        """Google設定と処理中状態に合わせて認証ボタンを切り替える。"""
        enabled = self._credentials is not None and not self._is_working
        self._google_login_button.setEnabled(enabled)
        self._setup_button.setEnabled(enabled and self._can_setup_manager())
        if self._credentials is None:
            message = self._credentials_error or "Googleログイン用のOAuth設定がありません。管理者向け配布版を使用してください。"
            if not self._login_status.text():
                self._login_status.setText(message)
            if not self._setup_status.text():
                self._setup_status.setText(message)

    def _begin_google(self, purpose: str) -> None:
        """作業スレッドでGoogleのアカウント選択を開始する。"""
        if self._is_working or self._credentials is None:
            return
        if purpose == "setup" and not self._can_setup_manager():
            return
        self._google_purpose = purpose
        self._is_working = True
        self._clear_statuses()
        self._refresh_buttons()
        status = self._setup_status if purpose == "setup" else self._login_status
        status.setText("ブラウザで使用するGoogleアカウントを選択してください。")
        credentials = self._credentials
        self._runner.run(lambda: _authorize(credentials), self._on_google_authorized)

    def _on_google_authorized(self, result: _IdentityResult) -> None:
        """Googleログイン結果を、通常ログインまたは初回管理者設定へ反映する。"""
        self._is_working = False
        self._refresh_buttons()
        if result.error or result.identity is None:
            status = self._setup_status if self._google_purpose == "setup" else self._login_status
            status.setText(result.error or "Googleアカウントを確認できませんでした。")
            return
        if self._google_purpose == "setup":
            self._finish_setup(result.identity)
            return
        user = self._repository.authenticate_google(result.identity.subject)
        if user is not None:
            self.logged_in.emit(user.user_id)
            return
        state = self._repository.auth_state_for_google(result.identity.subject)
        if state is AuthState.PENDING:
            self._login_status.setText("管理者の承認待ちです。")
            return
        if state is AuthState.APPROVED:
            self._login_status.setText("このGoogleアカウントは現在利用できません。管理者へ確認してください。")
            return
        self._request_identity = result.identity
        self._request_email.setText(result.identity.email)
        self._request_name.clear()
        self._request_status.clear()
        self._pages.setCurrentWidget(self._request_page)
        self._request_name.setFocus()

    def _request_access(self) -> None:
        """確認済みGoogleアカウントとユーザー名の利用申請を保存する。"""
        identity = self._request_identity
        if identity is None:
            self.show_login()
            return
        try:
            self._repository.request_access(self._request_name.text(), identity.subject, identity.email)
        except (sqlite3.IntegrityError, ValueError) as error:
            self._request_status.setText(str(error))
            return
        self.show_login()
        self._login_status.setText("利用申請を送信しました。管理者の承認後にGoogleでログインしてください。")

    def _reload_setup_choices(self) -> None:
        """初回設定で選べる既存管理者を読み直す。"""
        managers = self._repository.list_bootstrap_managers()
        selected_id = self._setup_manager_combo.currentData()
        self._setup_manager_combo.clear()
        for user in managers:
            self._setup_manager_combo.addItem(user.name, user.user_id)
        index = self._setup_manager_combo.findData(selected_id)
        if index >= 0:
            self._setup_manager_combo.setCurrentIndex(index)
        has_existing = bool(managers)
        self._setup_user_label.setVisible(has_existing)
        self._setup_manager_combo.setVisible(has_existing)
        self._setup_name_label.setVisible(not has_existing)
        self._setup_name.setVisible(not has_existing)

    def _finish_setup(self, identity: GoogleIdentity) -> None:
        """確認済みGoogleアカウントを最初の管理者へ紐づけてログインする。"""
        if not self._can_setup_manager():
            self.refresh()
            return
        user_id = self._setup_manager_combo.currentData()
        try:
            manager_id = self._repository.bootstrap_manager(
                identity.subject, identity.email, user_id, self._setup_name.text()
            )
        except (sqlite3.IntegrityError, ValueError) as error:
            self._setup_status.setText(str(error))
            return
        self.logged_in.emit(manager_id)

    def _can_setup_manager(self) -> bool:
        return (
            self._packaged_setup is None
            and self._repository.can_bootstrap_manager()
            and self._sync_service.is_ready_for_manager_setup()
        )

    def _clear_statuses(self) -> None:
        """各画面の状態表示を消す。"""
        for label in (self._login_status, self._request_status, self._setup_status):
            label.clear()


def _authorize(credentials: GoogleClientCredentials) -> _IdentityResult:
    """作業スレッドでGoogle本人確認を行い、例外を画面用の結果へ変換する。"""
    try:
        return _IdentityResult(identity=authorize_identity(credentials))
    except GoogleApiError as error:
        return _IdentityResult(error=str(error))


def _make_centered_page(title: str, description: str) -> tuple[QWidget, QVBoxLayout]:
    """中央寄せの認証フォームを作る。"""
    page = QWidget()
    card = QWidget()
    card.setObjectName("rsAuthCard")
    card.setMaximumWidth(480)
    content = QVBoxLayout(card)
    content.setContentsMargins(20, 20, 20, 20)
    content.setSpacing(12)
    heading = QLabel(title)
    heading.setObjectName("rsAuthHeading")
    description_label = QLabel(description)
    description_label.setProperty("dim", True)
    description_label.setWordWrap(True)
    content.addWidget(heading)
    content.addWidget(description_label)
    page_layout = QHBoxLayout(page)
    page_layout.addStretch(1)
    page_layout.addWidget(card, 1)
    page_layout.addStretch(1)
    return page, content


def _make_status_label() -> QLabel:
    """認証結果を表示するラベルを作る。"""
    label = QLabel()
    label.setObjectName("rsAuthStatus")
    label.setWordWrap(True)
    return label
