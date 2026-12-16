"""管理者メニューの「設定」の、複数のPCでデータを共有する欄"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .sync import ConnectMode
from .background import BackgroundRunner
from .sync_service import ConnectCheck, ConnectResult, RsSyncService, SyncStatus
from .sync_store import (
    RsFolderStore,
    RsGoogleSheetsStore,
    RsSyncStore,
    RsSyncStoreError,
    packaged_google_setup,
    parse_spreadsheet_id,
)

logger = logging.getLogger(__name__)

_DATE_TIME_FORMAT = "%Y/%m/%d %H:%M:%S"
_NOTE = (
    "Google アカウントに接続すると、記録・品目・ユーザー・時給を Google スプレッドシート経由で共有できます。"
    "スプレッドシートの URL を空欄にすると新しく作成します。共有データのシートは直接編集しないでください。"
)


@dataclass(frozen=True)
class _GoogleAuthorizationResult:
    """Google の認証処理の結果。"""

    store: RsGoogleSheetsStore | None = None
    error: str = ""


class RsSyncSection(QGroupBox):
    """Google Sheets または共有フォルダへの接続・解除と、同期状態を表示する欄。"""

    def __init__(self, sync_service: RsSyncService, parent: QWidget | None = None) -> None:
        """初期化。前回接続した共有先を入力しておく。"""
        super().__init__("共有", parent)
        self._service = sync_service
        self._google_setup = packaged_google_setup()
        self._is_working = False
        """接続の前の確認か、接続をしている最中かどうか。"""
        self._deferred: list[Callable[[], None]] = []
        """作業スレッドの結果を受け取る処理を抜けてから行う、ダイアログを出す処理。"""
        self._deferred_timer = QTimer(self)
        self._deferred_timer.setSingleShot(True)
        self._deferred_timer.setInterval(0)
        self._deferred_timer.timeout.connect(self._run_deferred)

        self._runner = BackgroundRunner(self)
        self._oauth_json_edit = QLineEdit(self)
        self._oauth_json_edit.setPlaceholderText("Google Cloud の OAuth クライアント JSON")
        oauth_browse_button = QPushButton("参照…", self)
        oauth_browse_button.clicked.connect(self._browse_oauth_json)
        self._spreadsheet_edit = QLineEdit(self)
        self._spreadsheet_edit.setPlaceholderText("スプレッドシートの URL または ID（空欄なら新規作成）")
        self._google_connect_button = QPushButton("Google アカウントで接続")
        self._google_connect_button.setProperty("primary", True)
        self._google_connect_button.clicked.connect(self.connect_google)

        self._folder_edit = QLineEdit()
        self._folder_edit.setPlaceholderText("共有先のフォルダ")
        saved_store = sync_service.saved_store()
        if isinstance(saved_store, RsFolderStore):
            self._folder_edit.setText(str(saved_store.folder))
        elif isinstance(saved_store, RsGoogleSheetsStore):
            self._spreadsheet_edit.setText(
                f"https://docs.google.com/spreadsheets/d/{saved_store.spreadsheet_id}"
            )
        folder_browse_button = QPushButton("参照…")
        folder_browse_button.clicked.connect(self._browse_folder)

        self._folder_connect_button = QPushButton("共有フォルダで接続")
        self._folder_connect_button.clicked.connect(self._connect_folder)
        self._disconnect_button = QPushButton("接続を解除")
        self._disconnect_button.clicked.connect(self._disconnect)
        self._sync_button = QPushButton("今すぐ同期")
        self._sync_button.clicked.connect(sync_service.sync_now)

        self._status_label = QLabel()
        self._status_label.setWordWrap(True)
        self._error_label = QLabel()
        self._error_label.setObjectName("rsSyncError")
        self._error_label.setWordWrap(True)
        note_label = QLabel(
            "配布時に設定された共有先へ、Google アカウントで接続します。" if self._google_setup else _NOTE
        )
        note_label.setProperty("dim", True)
        note_label.setWordWrap(True)

        folder_label = QLabel("共有フォルダ（Google を利用できない環境向け）")
        folder_label.setProperty("heading", True)
        folder_row = QHBoxLayout()
        folder_row.setSpacing(8)
        folder_row.addWidget(self._folder_edit, 1)
        folder_row.addWidget(folder_browse_button)
        folder_row.addWidget(self._folder_connect_button)
        button_row = QHBoxLayout()
        button_row.setSpacing(8)
        for button in (self._disconnect_button, self._sync_button):
            button_row.addWidget(button)
        button_row.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(note_label)
        if self._google_setup:
            for widget in (self._oauth_json_edit, oauth_browse_button, self._spreadsheet_edit):
                widget.hide()
            layout.addWidget(self._google_connect_button)
        else:
            oauth_row = QHBoxLayout()
            oauth_row.setSpacing(8)
            oauth_row.addWidget(self._oauth_json_edit, 1)
            oauth_row.addWidget(oauth_browse_button)
            layout.addLayout(oauth_row)
            spreadsheet_row = QHBoxLayout()
            spreadsheet_row.setSpacing(8)
            spreadsheet_row.addWidget(self._spreadsheet_edit, 1)
            spreadsheet_row.addWidget(self._google_connect_button)
            layout.addLayout(spreadsheet_row)
        layout.addWidget(folder_label)
        layout.addLayout(folder_row)
        layout.addLayout(button_row)
        layout.addWidget(self._status_label)
        layout.addWidget(self._error_label)

        sync_service.status_changed.connect(self._refresh)
        self._refresh()

    # ====================
    # Private
    # ====================
    def _refresh(self) -> None:
        """同期の状態を表示し、押せるボタンを切り替える。"""
        status = self._service.status()
        is_connected = status.store is not None
        self._status_label.setText(_status_text(status))
        self._error_label.setText(f"同期できませんでした: {status.error}" if is_connected and status.error else "")
        self._error_label.setHidden(not self._error_label.text())
        self._google_connect_button.setEnabled(not self._is_working)
        self._folder_connect_button.setEnabled(not self._is_working)
        self._disconnect_button.setEnabled(is_connected and not self._is_working)
        self._sync_button.setEnabled(is_connected and not self._is_working and not status.is_busy)

    def _set_working(self, is_working: bool) -> None:
        """接続の前の確認・接続をしている間は、ほかの操作をできないようにする。"""
        self._is_working = is_working
        self._refresh()

    def _browse_oauth_json(self) -> None:
        """Google Cloud の OAuth クライアント JSON を選んでもらう。"""
        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "OAuth クライアント JSON",
            self._oauth_json_edit.text().strip(),
            "JSON ファイル (*.json);;すべてのファイル (*)",
        )
        if path:
            self._oauth_json_edit.setText(path)

    def _browse_folder(self) -> None:
        """共有先のフォルダを選んでもらう。"""
        folder = QFileDialog.getExistingDirectory(self, "共有先のフォルダ", self._folder_edit.text().strip())
        if folder:
            self._folder_edit.setText(str(Path(folder)))

    def _connect_folder(self) -> None:
        """入力したフォルダを調べてから、接続する。"""
        text = self._folder_edit.text().strip()
        if not text:
            QMessageBox.warning(self, "接続できません", "共有先のフォルダを指定してください。")
            return
        store = RsFolderStore(Path(text))
        self._check_store(store)

    def connect_google(self) -> None:
        """保存済みの認証を再利用するか、ブラウザで Google アカウントに接続する。"""
        if self._is_working:
            return
        if self._google_setup is not None:
            path, spreadsheet_id = self._google_setup
            self._authorize_google(path, spreadsheet_id)
            return
        reference = self._spreadsheet_edit.text().strip()
        spreadsheet_id = parse_spreadsheet_id(reference)
        if reference and not spreadsheet_id:
            QMessageBox.warning(
                self,
                "接続できません",
                "Google スプレッドシートの URL または ID を確認してください。",
            )
            return
        client_path = self._oauth_json_edit.text().strip()
        saved_store = self._service.saved_store()
        if (
            not client_path
            and isinstance(saved_store, RsGoogleSheetsStore)
            and spreadsheet_id == saved_store.spreadsheet_id
        ):
            self._check_store(saved_store)
            return
        if not client_path:
            QMessageBox.warning(
                self,
                "接続できません",
                "初めて Google アカウントへ接続するときは、OAuth クライアント JSON を指定してください。",
            )
            return
        self._authorize_google(Path(client_path), reference)

    def _authorize_google(self, path: Path, spreadsheet_reference: str) -> None:
        """作業スレッドでブラウザ認証を開始する。"""
        self._set_working(True)
        self._runner.run(
            lambda: _authorize_google(path, spreadsheet_reference),
            self._on_google_authorized,
        )

    def _on_google_authorized(self, result: _GoogleAuthorizationResult) -> None:
        """Google の認証結果を受け取り、共有先の確認へ進む。"""
        if result.error or result.store is None:
            message = result.error or "Google アカウントに接続できませんでした。"
            self._later(lambda: self._finish("接続できません", message, is_warning=True))
            return
        self._spreadsheet_edit.setText(
            f"https://docs.google.com/spreadsheets/d/{result.store.spreadsheet_id}"
        )
        self._service.check(result.store, lambda check: self._on_checked(result.store, check))

    def _check_store(self, store: RsSyncStore) -> None:
        """共有先とローカルデータの有無を調べる。"""
        self._set_working(True)
        self._service.check(store, lambda check: self._on_checked(store, check))

    def _later(self, action: Callable[[], None]) -> None:
        """作業スレッドの結果を受け取る処理を抜けてから、`action`を行う。

        結果を受け取る処理の中でダイアログを出すと、閉じるまでほかの結果（同期など）を受け取れなくなるため。
        """
        self._deferred.append(action)
        self._deferred_timer.start()

    def _run_deferred(self) -> None:
        """後回しにした処理を、頼まれた順に行う。"""
        while self._deferred:
            self._deferred.pop(0)()

    def _on_checked(self, store: RsSyncStore, check: ConnectCheck) -> None:
        """調べた結果に応じて、このPCのデータの扱いを決めて接続する。"""
        if check.error:
            self._later(lambda: self._finish("接続できません", check.error, is_warning=True))
            return
        mode = check.default_mode()
        if mode is not None:
            self._service.connect_store(store, mode, self._on_connected)
            return
        self._later(lambda: self._ask_and_connect(store))

    def _ask_and_connect(self, store: RsSyncStore) -> None:
        """このPCのデータの扱いを尋ねてから接続する。"""
        mode = self._ask_mode()
        if mode is None:
            self._set_working(False)
            return
        self._service.connect_store(store, mode, self._on_connected)

    def _ask_mode(self) -> ConnectMode | None:
        """共有先とこのPCのどちらにもデータがある場合に、このPCのデータの扱いを尋ねる。

        Returns:
            選んだ扱い。キャンセルした場合は`None`。
        """
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("共有先への接続")
        box.setText("共有先にも、このPCにもデータがあります。このPCのデータをどうしますか？")
        box.setInformativeText(
            "加える: このPCのデータを共有先に送り、共有先のデータと合わせます。\n"
            "捨てる: このPCのデータを消して、共有先のデータに合わせます（消す前に、写しを残します）。"
        )
        merge_button = box.addButton("このPCのデータも加える", QMessageBox.ButtonRole.AcceptRole)
        discard_button = box.addButton("このPCのデータを捨てる", QMessageBox.ButtonRole.DestructiveRole)
        cancel_button = box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(merge_button)
        box.setEscapeButton(cancel_button)
        box.exec()
        clicked = box.clickedButton()
        box.deleteLater()
        if clicked == merge_button:
            return ConnectMode.MERGE
        if clicked == discard_button:
            return ConnectMode.DISCARD
        return None

    def _on_connected(self, result: ConnectResult) -> None:
        """接続の結果を知らせる。"""
        if result.error:
            self._later(lambda: self._finish("接続できません", result.error, is_warning=True))
        elif result.backup_path is not None:
            message = f"このPCの元のデータは、次のファイルに残しました。\n{result.backup_path}"
            self._later(lambda: self._finish("接続しました", message, is_warning=False))
        else:
            self._set_working(False)

    def _finish(self, title: str, message: str, is_warning: bool) -> None:
        """接続の操作を終え、結果を知らせる。"""
        self._set_working(False)
        if is_warning:
            QMessageBox.warning(self, title, message)
        else:
            QMessageBox.information(self, title, message)

    def _disconnect(self) -> None:
        """確認してから、同期を止める。"""
        reply = QMessageBox.question(
            self,
            "接続の解除",
            "共有先との同期を止めますか？\n"
            "このPCのデータは残ります。解除している間の変更は、もう一度接続したときに送ります。",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._service.disconnect_store()


def _status_text(status: SyncStatus) -> str:
    """同期の状態を、表示する文にする。"""
    if status.store is None:
        return "接続していません。"
    last_success = status.last_success.strftime(_DATE_TIME_FORMAT) if status.last_success else "まだ同期していません"
    lines = [
        f"接続先: {status.store.description}",
        f"最後に同期した日時: {last_success}{'（同期中…）' if status.is_busy else ''}",
        f"未送信の変更: {status.unsent_count}件",
    ]
    return "\n".join(lines)


def _authorize_google(client_json_path: Path, spreadsheet_reference: str) -> _GoogleAuthorizationResult:
    """作業スレッドで Google に認証し、共有先を作る。"""
    try:
        return _GoogleAuthorizationResult(RsGoogleSheetsStore.authorize(client_json_path, spreadsheet_reference))
    except RsSyncStoreError as error:
        return _GoogleAuthorizationResult(error=str(error))
    except Exception as error:
        # 認証待ちの画面が操作不能のまま残らないよう、予期しない失敗も結果として返す。
        logger.exception("Google アカウントへの接続に失敗しました")
        return _GoogleAuthorizationResult(error=f"Google アカウントに接続できませんでした。\n{error}")
