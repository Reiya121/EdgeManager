"""R.S.プラグインの設定と、その読み書き"""

from __future__ import annotations

from dataclasses import dataclass, replace
import json
import logging
from pathlib import Path
from typing import Any

from main.core import read_json_object, write_json_object

from .google_api import GoogleApiError, protect_secret, unprotect_secret
from .models import AmountDisplay, CopyFormat

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RsSettings:
    """R.S.プラグインの設定。"""

    hide_admin_menu: bool = False
    """管理者メニューを開くボタンを隠すかどうか。切り替える画面は無く、設定ファイルを直接編集して変える。"""
    copy_format: CopyFormat = CopyFormat.AMOUNT
    amount_display: AmountDisplay = AmountDisplay.FULL
    """画面上の金額を全桁で出すか、万円・億円へ自動変換するか。"""
    last_user_id: str | None = None
    """最後に選んだユーザー。次回の起動時に選択しておく。"""
    auth_session: str = ""
    """DPAPIで保護したログインセッション。Googleのアクセストークンではない。"""

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {
            "hide_admin_menu": self.hide_admin_menu,
            "copy_format": self.copy_format.value,
            "amount_display": self.amount_display.value,
            "last_user_id": self.last_user_id,
            "auth_session": self.auth_session,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RsSettings:
        """JSON辞書からインスタンスを復元する。欠けている・不正な項目は既定値にする。"""
        default = cls()
        hide_admin_menu = data.get("hide_admin_menu")
        copy_format = data.get("copy_format")
        amount_display = data.get("amount_display")
        last_user_id = data.get("last_user_id")
        auth_session = data.get("auth_session")
        return cls(
            hide_admin_menu=hide_admin_menu if isinstance(hide_admin_menu, bool) else default.hide_admin_menu,
            copy_format=next((member for member in CopyFormat if member.value == copy_format), default.copy_format),
            amount_display=next(
                (member for member in AmountDisplay if member.value == amount_display), default.amount_display
            ),
            last_user_id=last_user_id if isinstance(last_user_id, str) else default.last_user_id,
            auth_session=auth_session if isinstance(auth_session, str) else default.auth_session,
        )


class RsSettingsRepository:
    """設定を読み込んで保持し、変更をJSONファイルに保存する。

    設定ファイルは手でも編集されるため、保存するときはファイルを読み直し、変更した項目だけを
    書き換える（読み込んだ後に手で編集された項目を、古い値に戻さないため）。
    """

    def __init__(self, file_path: Path) -> None:
        """設定を読み込む。ファイルが無ければ、手で編集できるように既定値で作る。

        Args:
            file_path: 設定ファイルのパス。
        """
        self._file_path = file_path
        self._settings = RsSettings.from_dict(read_json_object(file_path))
        if file_path.exists():
            return
        try:
            write_json_object(file_path, self._settings.to_dict())
        except OSError:
            # 設定ファイルを作れなくても既定値で動作できるため、記録だけして続ける
            logger.warning(f"設定ファイルを作成できませんでした: {file_path}", exc_info=True)

    # ====================
    # Public
    # ====================
    @property
    def settings(self) -> RsSettings:
        """現在の設定。"""
        return self._settings

    def save_copy_format(self, copy_format: CopyFormat) -> None:
        """コピーの形式を変更して保存する。

        Raises:
            OSError: 書き込めなかった場合。変更自体は、このアプリの起動中は有効になる。
        """
        self._settings = replace(self._settings, copy_format=copy_format)
        self._save("copy_format", copy_format.value)

    def save_amount_display(self, amount_display: AmountDisplay) -> None:
        """画面上の金額表示を変更して保存する。"""
        self._settings = replace(self._settings, amount_display=amount_display)
        self._save("amount_display", amount_display.value)

    def save_last_user_id(self, user_id: str | None) -> None:
        """最後に選んだユーザーを保存する。

        Raises:
            OSError: 書き込めなかった場合。
        """
        self._settings = replace(self._settings, last_user_id=user_id)
        self._save("last_user_id", user_id)

    def load_auth_session(self) -> tuple[str, str] | None:
        """保護済みセッションからユーザーIDとGoogle固有IDを復元する。"""
        if not self._settings.auth_session:
            return None
        try:
            data = json.loads(unprotect_secret(self._settings.auth_session))
        except (GoogleApiError, ValueError, TypeError):
            return None
        if not isinstance(data, dict):
            return None
        user_id = data.get("user_id")
        google_subject = data.get("google_subject")
        if not isinstance(user_id, str) or not user_id or not isinstance(google_subject, str) or not google_subject:
            return None
        return user_id, google_subject

    def save_auth_session(self, user_id: str, google_subject: str) -> None:
        """次回起動時に復元するローカルセッションをDPAPIで保護して保存する。"""
        payload = json.dumps(
            {"user_id": user_id, "google_subject": google_subject}, ensure_ascii=False, separators=(",", ":")
        )
        protected = protect_secret(payload)
        self._settings = replace(self._settings, auth_session=protected)
        self._save("auth_session", protected)

    def clear_auth_session(self) -> None:
        """明示的なログアウト後にセッションを復元しないよう消去する。"""
        self._settings = replace(self._settings, auth_session="")
        self._save("auth_session", "")

    # ====================
    # Private
    # ====================
    def _save(self, key: str, value: str | int | None) -> None:
        """ファイルを読み直し、`key`の値だけを書き換えて保存する。"""
        # ファイルを読めず空が返った場合に非表示フラグなどを失わないよう、保持している設定を土台にする
        data = self._settings.to_dict() | read_json_object(self._file_path) | {key: value}
        write_json_object(self._file_path, data)
