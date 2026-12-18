"""変更を読み書きする共有先（Qtに依存しない）"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote, urlencode

from main.core import read_json_object, write_json_object

from .constants import SYNC_FORMAT_VERSION, SYNC_SHEET_PREFIX
from .google_api import (
    GoogleApiError,
    GoogleApiSession,
    GoogleClientCredentials,
    authorize,
    load_client_credentials,
    protect_secret,
    unprotect_secret,
)
from .sync import SheetBatch, SyncRow

logger = logging.getLogger(__name__)

_FOLDER_KEY = "folder"
_FOLDER_INFO_FILE_NAME = "info.json"
_FOLDER_SHEET_SUFFIX = ".jsonl"
_FORMAT_VERSION_KEY = "format_version"
_INFO_NOTE = "R.S.プラグインの共有データです。このフォルダのファイルを編集・削除しないでください。"
_STORE_TYPE_KEY = "type"
_FOLDER_STORE_TYPE = "folder"
_GOOGLE_STORE_TYPE = "google_sheets"
_GOOGLE_SPREADSHEET_ID_KEY = "google_spreadsheet_id"
_GOOGLE_SPREADSHEET_TITLE_KEY = "google_spreadsheet_title"
_GOOGLE_ACCOUNT_EMAIL_KEY = "google_account_email"
_GOOGLE_CLIENT_ID_KEY = "google_client_id"
_GOOGLE_CLIENT_SECRET_KEY = "google_client_secret"
_GOOGLE_REFRESH_TOKEN_KEY = "google_refresh_token"
_GOOGLE_INFO_SHEET = "情報"
_GOOGLE_DEFAULT_TITLE = "EdgeManager R.S. 共有"
GOOGLE_SETUP_FILE_NAME = "rs_google_setup.json"
_SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"
_SPREADSHEET_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{20,}")


class RsSyncStoreError(Exception):
    """共有先を読み書きできなかったことを表す。メッセージはそのまま画面に表示できる。"""


@dataclass(frozen=True)
class StoreRead:
    """共有先から1回で読んだ変更。"""

    batches: list[SheetBatch]
    has_more: bool
    """読む行数の上限に達したため、まだ続きがあるかどうか。"""


class RsSyncStore(ABC):
    """PCごとに分けた変更を読み書きする共有先。

    各PCは自分のシートにだけ追記し、全員のシートを読む。複数のPCが同じ場所に同時に追記すると、
    書き込みが失われることがあるため。どのメソッドも、作業スレッドから呼ぶ。
    """

    # ====================
    # Public
    # ====================
    @property
    @abstractmethod
    def identity(self) -> str:
        """共有先を表す文字列。前と同じ共有先に接続し直したかどうかの判定に使う。"""

    @property
    @abstractmethod
    def description(self) -> str:
        """画面に表示する、共有先の名前。"""

    @abstractmethod
    def to_config(self) -> dict[str, Any]:
        """次に起動したときに同じ共有先に接続するための、接続設定の項目を返す。"""

    @abstractmethod
    def has_data(self) -> bool:
        """いずれかのPCの変更が書き込まれているかどうかを返す。

        Raises:
            RsSyncStoreError: 読めない場合と、このプラグインより新しい形式の場合。
        """

    @abstractmethod
    def prepare(self, own_title: str) -> None:
        """共有先の情報と、このPCのシートが無ければ作る。

        Raises:
            RsSyncStoreError: 作れない場合と、このプラグインより新しい形式の場合。
        """

    @abstractmethod
    def read(self, positions: Mapping[str, int], limit: int) -> StoreRead:
        """各PCのシートを、読み終えた位置の続きから、合わせて`limit`行まで読む。

        Args:
            positions: シートの名前ごとの、読み終えた位置。無いシートは初めから読む。

        Raises:
            RsSyncStoreError: 読めない場合と、このプラグインより新しい形式の場合。
        """

    @abstractmethod
    def append(self, own_title: str, rows: Sequence[SyncRow]) -> None:
        """このPCのシートの末尾に、変更を追記する。

        Raises:
            RsSyncStoreError: 書き込めない場合。
        """


class RsFolderStore(RsSyncStore):
    """フォルダを共有先にする。PCごとの変更は、1行に1件のJSONのファイルに置く。

    位置は、ファイルの先頭からのバイト数で表す。書き込みの途中の行を読まないよう、改行で終わる行だけを読む。
    """

    def __init__(self, folder: Path) -> None:
        """初期化。

        Args:
            folder: 共有先のフォルダ。全てのPCから読み書きできる場所にする。
        """
        self._folder = folder

    # ====================
    # Public
    # ====================
    @property
    def folder(self) -> Path:
        """共有先のフォルダ。"""
        return self._folder

    @property
    def identity(self) -> str:
        """共有先を表す文字列。"""
        return f"folder:{os.path.normcase(os.path.abspath(self._folder))}"  # noqa: PTH100  正規化した文字列が要る

    @property
    def description(self) -> str:
        """画面に表示する、共有先の名前。"""
        return str(self._folder)

    def to_config(self) -> dict[str, Any]:
        """接続設定の項目を返す。"""
        return {_STORE_TYPE_KEY: _FOLDER_STORE_TYPE, _FOLDER_KEY: str(self._folder)}

    def has_data(self) -> bool:
        """いずれかのPCの変更が書き込まれているかどうかを返す。"""
        self._check_folder()
        try:
            return any(path.stat().st_size > 0 for path in self._sheet_paths())
        except OSError as e:
            raise RsSyncStoreError(f"共有先のフォルダを読めませんでした。\n{e}") from e

    def prepare(self, own_title: str) -> None:
        """共有先の情報と、このPCのファイルが無ければ作る。"""
        self._check_folder()
        try:
            if not self._info_path().exists():
                write_json_object(self._info_path(), {_FORMAT_VERSION_KEY: SYNC_FORMAT_VERSION, "note": _INFO_NOTE})
            self._sheet_path(own_title).touch(exist_ok=True)
        except OSError as e:
            raise RsSyncStoreError(f"共有先のフォルダに書き込めませんでした。\n{e}") from e

    def read(self, positions: Mapping[str, int], limit: int) -> StoreRead:
        """各PCのファイルを、読み終えた位置の続きから読む。"""
        self._check_folder()
        batches: list[SheetBatch] = []
        remaining = limit
        try:
            for path in self._sheet_paths():
                title = path.stem
                start = positions.get(title, 0)
                if path.stat().st_size <= start:
                    continue
                if remaining == 0:
                    return StoreRead(batches, has_more=True)
                lines, end = _read_lines(path, start, remaining)
                if not lines:
                    continue
                remaining -= len(lines)
                batches.append(SheetBatch(title, [_parse_line(line) for line in lines], end))
        except OSError as e:
            raise RsSyncStoreError(f"共有先のフォルダを読めませんでした。\n{e}") from e
        return StoreRead(batches, has_more=remaining == 0)

    def append(self, own_title: str, rows: Sequence[SyncRow]) -> None:
        """このPCのファイルの末尾に、変更を1行ずつ追記する。"""
        self._check_folder()
        payload = "".join(f"{json.dumps(row.to_values(), ensure_ascii=False)}\n" for row in rows).encode("utf-8")
        try:
            with self._sheet_path(own_title).open("a+b") as file:
                size = file.seek(0, os.SEEK_END)
                if size:
                    file.seek(size - 1)
                    # 前回の書き込みが途中で終わっていれば、その行を閉じてから書く（その行は読めない行として飛ばされる）
                    if file.read(1) != b"\n":
                        payload = b"\n" + payload
                file.write(payload)
                file.flush()
                os.fsync(file.fileno())
        except OSError as e:
            raise RsSyncStoreError(f"共有先のフォルダに書き込めませんでした。\n{e}") from e

    # ====================
    # Private
    # ====================
    def _info_path(self) -> Path:
        """共有先の情報のファイルのパスを返す。"""
        return self._folder / _FOLDER_INFO_FILE_NAME

    def _sheet_path(self, title: str) -> Path:
        """PCごとの変更のファイルのパスを返す。"""
        return self._folder / f"{title}{_FOLDER_SHEET_SUFFIX}"

    def _sheet_paths(self) -> list[Path]:
        """PCごとの変更のファイルを、名前の順に返す。"""
        return sorted(self._folder.glob(f"{SYNC_SHEET_PREFIX}*{_FOLDER_SHEET_SUFFIX}"))

    def _check_folder(self) -> None:
        """フォルダが使えることと、このプラグインが読める形式であることを確かめる。"""
        if not self._folder.is_dir():
            raise RsSyncStoreError(f"共有先のフォルダが見つかりません。\n{self._folder}")
        version = read_json_object(self._info_path()).get(_FORMAT_VERSION_KEY)
        if isinstance(version, int) and version > SYNC_FORMAT_VERSION:
            raise RsSyncStoreError(
                f"共有先は、このプラグインより新しい形式です（版: {version}）。プラグインを更新してください。"
            )
        if isinstance(version, int) and version < SYNC_FORMAT_VERSION:
            write_json_object(self._info_path(), {_FORMAT_VERSION_KEY: SYNC_FORMAT_VERSION, "note": _INFO_NOTE})


class RsGoogleSheetsStore(RsSyncStore):
    """Google アカウントで認証し、1つのスプレッドシートを共有先にする。"""

    def __init__(
        self,
        spreadsheet_id: str,
        spreadsheet_title: str,
        account_email: str,
        credentials: GoogleClientCredentials,
        refresh_token: str,
        access_token: str = "",
        expires_at: float = 0.0,
        protected_client_secret: str = "",
        protected_refresh_token: str = "",
    ) -> None:
        """初期化。"""
        self._spreadsheet_id = spreadsheet_id
        self._spreadsheet_title = spreadsheet_title
        self._account_email = account_email
        self._credentials = credentials
        self._refresh_token = refresh_token
        self._protected_client_secret = protected_client_secret or protect_secret(credentials.client_secret)
        self._protected_refresh_token = protected_refresh_token or protect_secret(refresh_token)
        self._session = GoogleApiSession(credentials, refresh_token, access_token, expires_at)

    # ====================
    # Public
    # ====================
    @classmethod
    def authorize(cls, client_json_path: Path, spreadsheet_reference: str) -> RsGoogleSheetsStore:
        """ブラウザで Google アカウントに接続し、利用するシートを開くか新規作成する。"""
        try:
            authorization = authorize(load_client_credentials(client_json_path))
            session = GoogleApiSession(
                authorization.credentials,
                authorization.refresh_token,
                authorization.access_token,
                authorization.expires_at,
            )
            spreadsheet_id = parse_spreadsheet_id(spreadsheet_reference)
            if spreadsheet_reference.strip() and not spreadsheet_id:
                raise GoogleApiError("Google スプレッドシートの URL または ID を確認してください。")
            created = not spreadsheet_id
            if spreadsheet_id:
                metadata = _spreadsheet_metadata(session, spreadsheet_id)
            else:
                metadata = _create_spreadsheet(session, _GOOGLE_DEFAULT_TITLE)
                spreadsheet_id = _required_string(metadata, "spreadsheetId", "作成したスプレッドシートの ID")
            properties = metadata.get("properties")
            title = properties.get("title") if isinstance(properties, dict) else None
            spreadsheet_title = title if isinstance(title, str) and title else spreadsheet_id
            store = cls(
                spreadsheet_id,
                spreadsheet_title,
                authorization.account_email,
                authorization.credentials,
                authorization.refresh_token,
                authorization.access_token,
                authorization.expires_at,
            )
            if created:
                store._write_info()
            return store
        except GoogleApiError as error:
            raise RsSyncStoreError(str(error)) from error

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> RsGoogleSheetsStore:
        """保存済みの接続設定から共有先を作る。"""
        try:
            spreadsheet_id = _config_string(config, _GOOGLE_SPREADSHEET_ID_KEY)
            client_id = _config_string(config, _GOOGLE_CLIENT_ID_KEY)
            protected_secret = _config_string(config, _GOOGLE_CLIENT_SECRET_KEY)
            protected_refresh = _config_string(config, _GOOGLE_REFRESH_TOKEN_KEY)
            credentials = GoogleClientCredentials(client_id, unprotect_secret(protected_secret))
            refresh_token = unprotect_secret(protected_refresh)
        except GoogleApiError as error:
            raise RsSyncStoreError(str(error)) from error
        title = config.get(_GOOGLE_SPREADSHEET_TITLE_KEY)
        email = config.get(_GOOGLE_ACCOUNT_EMAIL_KEY)
        return cls(
            spreadsheet_id,
            title if isinstance(title, str) else spreadsheet_id,
            email if isinstance(email, str) else "",
            credentials,
            refresh_token,
            protected_client_secret=protected_secret,
            protected_refresh_token=protected_refresh,
        )

    @property
    def spreadsheet_id(self) -> str:
        """共有先のスプレッドシート ID。"""
        return self._spreadsheet_id

    @property
    def spreadsheet_title(self) -> str:
        """共有先のスプレッドシート名。"""
        return self._spreadsheet_title

    @property
    def account_email(self) -> str:
        """接続した Google アカウントのメールアドレス。"""
        return self._account_email

    @property
    def oauth_credentials(self) -> GoogleClientCredentials:
        """利用者のGoogleログインにも使うOAuthクライアント情報を返す。"""
        return self._credentials

    @property
    def identity(self) -> str:
        """共有先を表す文字列。アカウントが違っても同じシートなら同じ共有先とみなす。"""
        return f"google_sheets:{self._spreadsheet_id}"

    @property
    def description(self) -> str:
        """画面に表示する共有先の名前。"""
        account = f" / {self._account_email}" if self._account_email else ""
        return f"Google: {self._spreadsheet_title}{account}"

    def to_config(self) -> dict[str, Any]:
        """接続設定の項目を返す。更新トークンとクライアント秘密情報は DPAPI で保護する。"""
        return {
            _STORE_TYPE_KEY: _GOOGLE_STORE_TYPE,
            _GOOGLE_SPREADSHEET_ID_KEY: self._spreadsheet_id,
            _GOOGLE_SPREADSHEET_TITLE_KEY: self._spreadsheet_title,
            _GOOGLE_ACCOUNT_EMAIL_KEY: self._account_email,
            _GOOGLE_CLIENT_ID_KEY: self._credentials.client_id,
            _GOOGLE_CLIENT_SECRET_KEY: self._protected_client_secret,
            _GOOGLE_REFRESH_TOKEN_KEY: self._protected_refresh_token,
        }

    def has_data(self) -> bool:
        """いずれかの PC のシートに変更があるかどうかを返す。"""
        try:
            titles = self._pc_titles()
            if not titles:
                return False
            ranges = [f"{_a1_title(title)}!A1:D1" for title in titles]
            result = self._batch_get(ranges)
            return any(value_range.get("values") for value_range in result.get("valueRanges", []))
        except GoogleApiError as error:
            raise RsSyncStoreError(str(error)) from error

    def prepare(self, own_title: str) -> None:
        """形式情報とこの PC のシートを用意する。"""
        try:
            titles = self._all_titles()
            if _GOOGLE_INFO_SHEET in titles:
                self._check_info()
            else:
                self._add_sheet(_GOOGLE_INFO_SHEET)
                self._write_info()
                titles.add(_GOOGLE_INFO_SHEET)
            if own_title not in titles:
                self._add_sheet(own_title)
        except GoogleApiError as error:
            raise RsSyncStoreError(str(error)) from error

    def read(self, positions: Mapping[str, int], limit: int) -> StoreRead:
        """各 PC のシートを、前回の続きから合計 `limit` 行以内で読む。"""
        try:
            titles = self._pc_titles()
            if not titles or limit <= 0:
                return StoreRead([], has_more=False)
            per_sheet = max(1, limit // len(titles))
            requests: list[tuple[str, int, int]] = []
            ranges: list[str] = []
            for title in titles:
                start = max(0, positions.get(title, 0))
                end = start + per_sheet
                requests.append((title, start, end))
                ranges.append(f"{_a1_title(title)}!A{start + 1}:D{end}")
            value_ranges = self._batch_get(ranges).get("valueRanges", [])
            batches: list[SheetBatch] = []
            has_more = False
            for index, (title, start, _end) in enumerate(requests):
                value_range = value_ranges[index] if index < len(value_ranges) and isinstance(value_ranges[index], dict) else {}
                raw_rows = value_range.get("values", [])
                rows = raw_rows if isinstance(raw_rows, list) else []
                if rows:
                    batches.append(SheetBatch(title, rows, start + len(rows)))
                if len(rows) == per_sheet:
                    has_more = True
            return StoreRead(batches, has_more)
        except GoogleApiError as error:
            raise RsSyncStoreError(str(error)) from error

    def append(self, own_title: str, rows: Sequence[SyncRow]) -> None:
        """この PC のシート末尾に変更を追記する。"""
        if not rows:
            return
        try:
            range_text = quote(f"{_a1_title(own_title)}!A:D", safe="")
            query = urlencode({"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"})
            self._session.request_json(
                "POST",
                f"{_SHEETS_API}/{quote(self._spreadsheet_id, safe='')}/values/{range_text}:append?{query}",
                {"majorDimension": "ROWS", "values": [row.to_values() for row in rows]},
            )
        except GoogleApiError as error:
            raise RsSyncStoreError(str(error)) from error

    # ====================
    # Private
    # ====================
    def _all_titles(self) -> set[str]:
        """スプレッドシート内の全シート名を返す。"""
        metadata = _spreadsheet_metadata(self._session, self._spreadsheet_id)
        return set(_sheet_titles(metadata))

    def _pc_titles(self) -> list[str]:
        """PC ごとのシート名を名前順で返す。"""
        return sorted(title for title in self._all_titles() if title.startswith(SYNC_SHEET_PREFIX))

    def _check_info(self) -> None:
        """共有先の形式の版を確認する。"""
        result = self._batch_get([f"{_a1_title(_GOOGLE_INFO_SHEET)}!A1:B2"])
        value_ranges = result.get("valueRanges", [])
        values = value_ranges[0].get("values", []) if value_ranges and isinstance(value_ranges[0], dict) else []
        version: int | None = None
        for row in values if isinstance(values, list) else []:
            if isinstance(row, list) and len(row) >= 2 and row[0] == _FORMAT_VERSION_KEY:
                try:
                    version = int(row[1])
                except (TypeError, ValueError):
                    version = None
        if version is None:
            raise GoogleApiError("Google スプレッドシートの「情報」シートを読み取れません。直接編集されていないか確認してください。")
        if version > SYNC_FORMAT_VERSION:
            raise GoogleApiError(
                f"共有先は、このプラグインより新しい形式です（版: {version}）。プラグインを更新してください。"
            )
        if version < SYNC_FORMAT_VERSION:
            # 既存の変更行は後方互換で読める。情報シートだけを更新し、旧版PCが以後接続しないようにする。
            self._write_info()

    def _write_info(self) -> None:
        """形式の版と注意書きを「情報」シートへ書く。"""
        range_text = quote(f"{_a1_title(_GOOGLE_INFO_SHEET)}!A1:B2", safe="")
        query = urlencode({"valueInputOption": "RAW"})
        self._session.request_json(
            "PUT",
            f"{_SHEETS_API}/{quote(self._spreadsheet_id, safe='')}/values/{range_text}?{query}",
            {
                "majorDimension": "ROWS",
                "values": [[_FORMAT_VERSION_KEY, str(SYNC_FORMAT_VERSION)], ["note", _INFO_NOTE]],
            },
        )

    def _add_sheet(self, title: str) -> None:
        """シートを1枚追加する。"""
        self._session.request_json(
            "POST",
            f"{_SHEETS_API}/{quote(self._spreadsheet_id, safe='')}:batchUpdate",
            {"requests": [{"addSheet": {"properties": {"title": title}}}]},
        )

    def _batch_get(self, ranges: Sequence[str]) -> dict[str, Any]:
        """複数の範囲を1回で読み取る。"""
        query = urlencode(
            [("ranges", range_text) for range_text in ranges]
            + [("majorDimension", "ROWS"), ("valueRenderOption", "UNFORMATTED_VALUE")]
        )
        return self._session.request_json(
            "GET", f"{_SHEETS_API}/{quote(self._spreadsheet_id, safe='')}/values:batchGet?{query}"
        )


def store_from_config(config: Mapping[str, Any]) -> RsSyncStore | None:
    """接続設定の項目から共有先を作る。共有先の指定が無ければ`None`。"""
    if config.get(_STORE_TYPE_KEY) == _GOOGLE_STORE_TYPE:
        try:
            return RsGoogleSheetsStore.from_config(config)
        except RsSyncStoreError:
            logger.warning("保存した Google の接続設定を読み込めませんでした", exc_info=True)
            return None
    folder = config.get(_FOLDER_KEY)
    return RsFolderStore(Path(folder)) if isinstance(folder, str) and folder else None


def packaged_google_setup() -> tuple[Path, str] | None:
    """配布ファイルから OAuth 設定のパスと既存の共有先 ID を得る。"""
    path = Path(__file__).with_name(GOOGLE_SETUP_FILE_NAME)
    data = read_json_object(path)
    spreadsheet_id = data.get(_GOOGLE_SPREADSHEET_ID_KEY)
    if isinstance(spreadsheet_id, str) and _SPREADSHEET_ID_PATTERN.fullmatch(spreadsheet_id):
        return path, spreadsheet_id
    return None


def export_google_setup(config: Mapping[str, Any]) -> dict[str, Any]:
    """接続済みPCの設定から、利用者が自分で認証するための配布用情報を作る。"""
    if config.get(_STORE_TYPE_KEY) != _GOOGLE_STORE_TYPE or config.get("connected") is not True:
        raise GoogleApiError("このPCで Google スプレッドシートに接続してから配布ファイルを作成してください。")
    spreadsheet_id = _config_string(config, _GOOGLE_SPREADSHEET_ID_KEY)
    if not _SPREADSHEET_ID_PATTERN.fullmatch(spreadsheet_id):
        raise GoogleApiError("保存されている共有先 ID が不正です。")
    return {
        _GOOGLE_SPREADSHEET_ID_KEY: spreadsheet_id,
        "installed": {
            "client_id": _config_string(config, _GOOGLE_CLIENT_ID_KEY),
            "client_secret": unprotect_secret(_config_string(config, _GOOGLE_CLIENT_SECRET_KEY)),
        },
    }


def parse_spreadsheet_id(reference: str) -> str:
    """Google スプレッドシートの URL または ID から ID を取り出す。空欄なら空文字を返す。"""
    text = reference.strip()
    if not text:
        return ""
    marker = "/spreadsheets/d/"
    candidate = text.split(marker, 1)[1].split("/", 1)[0] if marker in text else text
    return candidate if _SPREADSHEET_ID_PATTERN.fullmatch(candidate) else ""


def _spreadsheet_metadata(session: GoogleApiSession, spreadsheet_id: str) -> dict[str, Any]:
    """スプレッドシート名とシート名のメタデータを取得する。"""
    query = urlencode({"fields": "spreadsheetId,properties(title),sheets(properties(sheetId,title))"})
    return session.request_json("GET", f"{_SHEETS_API}/{quote(spreadsheet_id, safe='')}?{query}")


def _create_spreadsheet(session: GoogleApiSession, title: str) -> dict[str, Any]:
    """「情報」シートを持つスプレッドシートを新規作成する。"""
    return session.request_json(
        "POST",
        _SHEETS_API,
        {"properties": {"title": title}, "sheets": [{"properties": {"title": _GOOGLE_INFO_SHEET}}]},
    )


def _sheet_titles(metadata: Mapping[str, Any]) -> list[str]:
    """メタデータから有効なシート名を取り出す。"""
    result: list[str] = []
    sheets = metadata.get("sheets", [])
    for sheet in sheets if isinstance(sheets, list) else []:
        properties = sheet.get("properties") if isinstance(sheet, dict) else None
        title = properties.get("title") if isinstance(properties, dict) else None
        if isinstance(title, str):
            result.append(title)
    return result


def _a1_title(title: str) -> str:
    """シート名を A1 記法で安全に引用する。"""
    return f"'{title.replace(chr(39), chr(39) * 2)}'"


def _required_string(document: Mapping[str, Any], key: str, label: str) -> str:
    """辞書の必須文字列を取り出す。"""
    value = document.get(key)
    if not isinstance(value, str) or not value:
        raise GoogleApiError(f"Google から {label} を受け取れませんでした。")
    return value


def _config_string(config: Mapping[str, Any], key: str) -> str:
    """接続設定の必須文字列を取り出す。"""
    value = config.get(key)
    if not isinstance(value, str) or not value:
        raise GoogleApiError("保存した Google の接続設定が不足しています。もう一度接続してください。")
    return value


def _read_lines(path: Path, start: int, limit: int) -> tuple[list[bytes], int]:
    """ファイルの`start`バイト目から、改行で終わる行を`limit`行まで読む。

    Returns:
        (改行を除いた行の一覧, 読み終えた位置)。改行で終わらない行（書き込みの途中の行）は、まだ読まない。

    Raises:
        OSError: 読めない場合。
    """
    lines: list[bytes] = []
    end = start
    with path.open("rb") as file:
        file.seek(start)
        while len(lines) < limit:
            line = file.readline()
            if not line.endswith(b"\n"):
                break
            lines.append(line[:-1])
            end += len(line)
    return lines, end


def _parse_line(line: bytes) -> list[object]:
    """ファイルの1行を、列の値の一覧にする。読めない行は、ログに残せるよう元の文字だけにする。"""
    text = line.decode("utf-8", errors="replace")
    try:
        values = json.loads(text)
    except ValueError:
        return [text]
    return values if isinstance(values, list) else [text]
