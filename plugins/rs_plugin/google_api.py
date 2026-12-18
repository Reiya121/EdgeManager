"""Google OAuth 2.0 と Google Sheets REST API の最小クライアント。

外部パッケージに依存せず、デスクトップアプリ向けのループバック認証と PKCE を使う。
更新トークンは Windows では DPAPI で現在の Windows ユーザーに結び付けて保護する。
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import hashlib
import http.server
import json
import logging
from pathlib import Path
import secrets
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen
import webbrowser

logger = logging.getLogger(__name__)

_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
_USERINFO_ENDPOINT = "https://www.googleapis.com/oauth2/v3/userinfo"
_SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
_SHEETS_CONSENT_ERROR = (
    "Google アカウントからスプレッドシートの編集権限が付与されていません。"
    "OAuth クライアント JSON を指定して接続し直し、ブラウザの同意画面でスプレッドシートへのアクセスを許可してください。"
)
_SCOPES = (
    "openid",
    "email",
    _SHEETS_SCOPE,
)
_HTTP_TIMEOUT_SECONDS = 30
_LOGIN_TIMEOUT_SECONDS = 300
_DPAPI_PREFIX = "dpapi:"
_PLAIN_PREFIX = "plain:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class GoogleApiError(Exception):
    """Google の認証または API を利用できなかったことを表す。"""


@dataclass(frozen=True)
class GoogleClientCredentials:
    """Google Cloud のデスクトップアプリ用 OAuth クライアント情報。"""

    client_id: str
    client_secret: str


@dataclass(frozen=True)
class GoogleAuthorization:
    """Google アカウントの認証結果。"""

    credentials: GoogleClientCredentials
    refresh_token: str
    access_token: str
    expires_at: float
    account_email: str


@dataclass(frozen=True)
class GoogleIdentity:
    """Googleログインで確認したアカウント。"""

    subject: str
    """Googleがアカウントへ割り当てた、メール変更後も変わらない固有ID。"""
    email: str


class GoogleApiSession:
    """更新トークンを使い、認証付きの JSON リクエストを送る。"""

    def __init__(
        self,
        credentials: GoogleClientCredentials,
        refresh_token: str,
        access_token: str = "",
        expires_at: float = 0.0,
    ) -> None:
        """初期化。"""
        self._credentials = credentials
        self._refresh_token = refresh_token
        self._access_token = access_token
        self._expires_at = expires_at

    def request_json(
        self,
        method: str,
        url: str,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Google API へ認証付きリクエストを送り、JSON オブジェクトを返す。"""
        self._ensure_access_token()
        try:
            return _request_json(method, url, body, access_token=self._access_token)
        except _UnauthorizedError:
            # 期限情報と実際の失効がずれた場合に一度だけ更新してやり直す。
            self._refresh_access_token()
            return _request_json(method, url, body, access_token=self._access_token)

    def _ensure_access_token(self) -> None:
        """有効なアクセストークンを用意する。"""
        if not self._access_token or time.time() >= self._expires_at - 60:
            self._refresh_access_token()

    def _refresh_access_token(self) -> None:
        """更新トークンからアクセストークンを取得する。"""
        form = {
            "client_id": self._credentials.client_id,
            "client_secret": self._credentials.client_secret,
            "refresh_token": self._refresh_token,
            "grant_type": "refresh_token",
        }
        data = _request_form(_TOKEN_ENDPOINT, form)
        _check_sheets_scope(data)
        token = data.get("access_token")
        if not isinstance(token, str) or not token:
            raise GoogleApiError("Google の認証を更新できませんでした。もう一度 Google アカウントに接続してください。")
        self._access_token = token
        self._expires_at = time.time() + _positive_number(data.get("expires_in"), 3600)


class _UnauthorizedError(GoogleApiError):
    """アクセストークンが無効で、更新後に再試行できることを表す。"""


def load_client_credentials(path: Path) -> GoogleClientCredentials:
    """Google Cloud からダウンロードしたデスクトップアプリ用 JSON を読む。"""
    try:
        with path.open(encoding="utf-8") as file:
            document = json.load(file)
    except (OSError, ValueError) as error:
        raise GoogleApiError(f"OAuth クライアント JSON を読めませんでした。\n{error}") from error
    installed = document.get("installed") if isinstance(document, dict) else None
    if not isinstance(installed, dict):
        raise GoogleApiError("OAuth クライアントは、Google Cloud で種類を「デスクトップ アプリ」にしてください。")
    client_id = installed.get("client_id")
    client_secret = installed.get("client_secret", "")
    if not isinstance(client_id, str) or not client_id or not isinstance(client_secret, str):
        raise GoogleApiError("OAuth クライアント JSON に client_id がありません。")
    return GoogleClientCredentials(client_id, client_secret)


def authorize(credentials: GoogleClientCredentials) -> GoogleAuthorization:
    """ブラウザで Google アカウントの同意を得て、更新トークンを取得する。"""
    token_data, profile = _authorize_account(credentials, _SCOPES, needs_refresh_token=True)
    _check_sheets_scope(token_data)
    access_token = token_data["access_token"]
    refresh_token = token_data["refresh_token"]
    expires_at = time.time() + _positive_number(token_data.get("expires_in"), 3600)
    email = profile.get("email")
    account_email = email if isinstance(email, str) else ""
    return GoogleAuthorization(credentials, refresh_token, access_token, expires_at, account_email)


def authorize_identity(credentials: GoogleClientCredentials) -> GoogleIdentity:
    """ブラウザで選択したGoogleアカウントの固有IDと確認済みメールを返す。"""
    _token_data, profile = _authorize_account(credentials, ("openid", "email"), needs_refresh_token=False)
    subject = profile.get("sub")
    email = profile.get("email")
    if (
        not isinstance(subject, str)
        or not subject
        or not isinstance(email, str)
        or not email
        or profile.get("email_verified") is not True
    ):
        raise GoogleApiError("Googleアカウントの確認済みメールアドレスを取得できませんでした。")
    return GoogleIdentity(subject, email.lower())


def _authorize_account(
    credentials: GoogleClientCredentials,
    scopes: tuple[str, ...],
    *,
    needs_refresh_token: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """ループバック認証を行い、トークン応答とアカウント情報を返す。"""
    verifier = _url_token(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    state = _url_token(32)
    result: dict[str, str] = {}

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        """OAuth のリダイレクトを1回だけ受け取る。"""

        def do_GET(self) -> None:  # noqa: N802  BaseHTTPRequestHandler の API 名に合わせる
            query = parse_qs(urlsplit(self.path).query)
            received_state = query.get("state", [""])[0]
            if not secrets.compare_digest(received_state, state):
                result["error"] = "Google から戻った認証情報を確認できませんでした。"
            elif query.get("error"):
                result["error"] = f"Google アカウントへの接続が許可されませんでした（{query['error'][0]}）。"
            else:
                result["code"] = query.get("code", [""])[0]
            message = "認証が完了しました。この画面を閉じて EdgeManager に戻ってください。"
            if "error" in result or not result.get("code"):
                message = "認証を完了できませんでした。EdgeManager に戻って内容を確認してください。"
            payload = (
                "<!doctype html><meta charset='utf-8'><title>EdgeManager</title>"
                f"<p style='font-family:sans-serif'>{message}</p>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            """ブラウザからのアクセスを標準エラーへ出さない。"""

    try:
        server = http.server.HTTPServer(("127.0.0.1", 0), CallbackHandler)
    except OSError as error:
        raise GoogleApiError(f"Google 認証の待受を開始できませんでした。\n{error}") from error
    try:
        server.timeout = _LOGIN_TIMEOUT_SECONDS
        redirect_uri = f"http://127.0.0.1:{server.server_port}"
        parameters = {
            "client_id": credentials.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(scopes),
            "access_type": "offline" if needs_refresh_token else "online",
            "prompt": "select_account consent" if needs_refresh_token else "select_account",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        authorization_url = f"{_AUTH_ENDPOINT}?{urlencode(parameters)}"
        if not webbrowser.open(authorization_url, new=1):
            raise GoogleApiError("ブラウザを開けませんでした。既定のブラウザを設定してからやり直してください。")
        server.handle_request()
    finally:
        server.server_close()
    if result.get("error"):
        raise GoogleApiError(result["error"])
    code = result.get("code")
    if not code:
        raise GoogleApiError("Google アカウントの認証が時間切れになりました。もう一度接続してください。")

    token_data = _request_form(
        _TOKEN_ENDPOINT,
        {
            "client_id": credentials.client_id,
            "client_secret": credentials.client_secret,
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        },
    )
    access_token = token_data.get("access_token")
    refresh_token = token_data.get("refresh_token")
    if not isinstance(access_token, str) or not access_token:
        raise GoogleApiError("Googleから認証結果を受け取れませんでした。もう一度ログインしてください。")
    if needs_refresh_token and (not isinstance(refresh_token, str) or not refresh_token):
        raise GoogleApiError("Google から継続利用に必要な認証情報を受け取れませんでした。もう一度接続してください。")
    profile = _request_json("GET", _USERINFO_ENDPOINT, access_token=access_token)
    return token_data, profile


def _check_sheets_scope(token_data: dict[str, Any]) -> None:
    """Google が返したスコープから、同期に必要な権限の同意を確かめる。"""
    scopes = token_data.get("scope")
    if isinstance(scopes, str) and _SHEETS_SCOPE not in scopes.split():
        raise GoogleApiError(_SHEETS_CONSENT_ERROR)


def protect_secret(secret: str) -> str:
    """秘密情報を、Windows では現在のユーザーだけが復号できる形にする。"""
    if sys.platform != "win32":
        return _PLAIN_PREFIX + base64.urlsafe_b64encode(secret.encode("utf-8")).decode("ascii")
    encrypted = _crypt_protect(secret.encode("utf-8"))
    return _DPAPI_PREFIX + base64.urlsafe_b64encode(encrypted).decode("ascii")


def unprotect_secret(value: str) -> str:
    """`protect_secret`で保護した秘密情報を戻す。"""
    try:
        if value.startswith(_DPAPI_PREFIX):
            if sys.platform != "win32":
                raise GoogleApiError("Windows で保存した Google 認証情報は、この環境では利用できません。")
            raw = base64.urlsafe_b64decode(value[len(_DPAPI_PREFIX) :].encode("ascii"))
            return _crypt_unprotect(raw).decode("utf-8")
        if value.startswith(_PLAIN_PREFIX):
            return base64.urlsafe_b64decode(value[len(_PLAIN_PREFIX) :].encode("ascii")).decode("utf-8")
    except (ValueError, UnicodeError, OSError) as error:
        raise GoogleApiError("保存した Google 認証情報を復号できません。もう一度接続してください。") from error
    raise GoogleApiError("保存した Google 認証情報の形式が不正です。もう一度接続してください。")


def _request_json(
    method: str,
    url: str,
    body: dict[str, Any] | None = None,
    access_token: str = "",
) -> dict[str, Any]:
    """JSON の HTTP リクエストを送る。"""
    headers = {"Accept": "application/json"}
    data = None
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    if body is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=data, headers=headers, method=method)
    return _open_json(request)


def _request_form(url: str, fields: dict[str, str]) -> dict[str, Any]:
    """フォーム形式の POST を送り、JSON オブジェクトを返す。"""
    request = Request(
        url,
        data=urlencode(fields).encode("ascii"),
        headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    return _open_json(request)


def _open_json(request: Request) -> dict[str, Any]:
    """HTTP 応答を JSON オブジェクトとして読む。"""
    try:
        with urlopen(request, timeout=_HTTP_TIMEOUT_SECONDS) as response:  # noqa: S310  接続先は固定の HTTPS
            payload = response.read()
    except HTTPError as error:
        message, reasons = _http_error_details(error)
        if error.code == 401:
            raise _UnauthorizedError(message) from error
        if error.code == 403:
            endpoint = urlsplit(request.full_url)
            logger.warning("Google API の HTTP 403（%s、理由: %s）", endpoint.hostname, ", ".join(sorted(reasons)))
            if endpoint.hostname == "sheets.googleapis.com":
                if reasons & {"SERVICE_DISABLED", "accessNotConfigured"}:
                    guidance = (
                        "Google Sheets API が無効です。"
                        "OAuth クライアント JSON を作成した Google Cloud プロジェクトで Google Sheets API を有効にしてください。"
                    )
                elif reasons & {"ACCESS_TOKEN_SCOPE_INSUFFICIENT", "insufficientPermissions"}:
                    guidance = _SHEETS_CONSENT_ERROR
                elif request.get_method() == "POST" and endpoint.path == "/v4/spreadsheets":
                    guidance = (
                        "Google スプレッドシートを作成できませんでした。"
                        "ログインした Google アカウントで新規作成が許可されているか確認してください。"
                    )
                else:
                    guidance = (
                        "Google スプレッドシートへのアクセスが拒否されました。"
                        "接続時に選んだ Google アカウントに、指定したシートの「編集者」権限があるか確認してください。"
                    )
                message = f"{guidance}\n{message}"
        elif error.code == 404:
            message = f"Google スプレッドシートが見つかりません。URLと共有設定を確認してください。\n{message}"
        elif error.code == 429:
            message = "Google API の利用上限に達しました。しばらく待ってから自動的に再試行します。"
        raise GoogleApiError(message) from error
    except URLError as error:
        raise GoogleApiError(f"Google に接続できませんでした。ネットワーク接続を確認してください。\n{error.reason}") from error
    try:
        document = json.loads(payload.decode("utf-8")) if payload else {}
    except (ValueError, UnicodeError) as error:
        raise GoogleApiError("Google から読み取れない応答が返されました。") from error
    if not isinstance(document, dict):
        raise GoogleApiError("Google から予期しない応答が返されました。")
    return document


def _http_error_details(error: HTTPError) -> tuple[str, set[str]]:
    """Google のエラー応答から、表示用メッセージと理由コードを取り出す。"""
    fallback = f"Google API でエラーが発生しました（HTTP {error.code}）。"
    try:
        with error:
            document = json.loads(error.read().decode("utf-8"))
    except (OSError, ValueError, UnicodeError):
        logger.debug("Google のエラー応答を解析できませんでした", exc_info=True)
        return fallback, set()
    detail = document.get("error") if isinstance(document, dict) else None
    if isinstance(detail, str):
        return detail, set()
    if not isinstance(detail, dict):
        return fallback, set()
    reasons: set[str] = set()
    for key in ("details", "errors"):
        entries = detail.get(key)
        if isinstance(entries, list):
            for entry in entries:
                reason = entry.get("reason") if isinstance(entry, dict) else None
                if isinstance(reason, str):
                    reasons.add(reason)
    message = detail.get("message")
    return (message if isinstance(message, str) and message else fallback), reasons


def _positive_number(value: object, default: float) -> float:
    """正の数であれば float にし、それ以外は既定値を返す。"""
    return float(value) if isinstance(value, (int, float)) and value > 0 else default


def _url_token(byte_count: int) -> str:
    """URL にそのまま入れられるランダム文字列を返す。"""
    return secrets.token_urlsafe(byte_count)[:128]


class _DataBlob(ctypes.Structure):
    """Windows DATA_BLOB。"""

    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _crypt_protect(data: bytes) -> bytes:
    """Windows DPAPI でバイト列を暗号化する。"""
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    source_buffer = ctypes.create_string_buffer(data)
    source = _DataBlob(len(data), ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_ubyte)))
    destination = _DataBlob()
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    if not crypt32.CryptProtectData(
        ctypes.byref(source),
        "EdgeManager R.S.",
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(destination),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(destination.pbData, destination.cbData)
    finally:
        kernel32.LocalFree(destination.pbData)


def _crypt_unprotect(data: bytes) -> bytes:
    """Windows DPAPI で暗号化したバイト列を復号する。"""
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    source_buffer = ctypes.create_string_buffer(data)
    source = _DataBlob(len(data), ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_ubyte)))
    destination = _DataBlob()
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DataBlob),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    if not crypt32.CryptUnprotectData(
        ctypes.byref(source),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(destination),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(destination.pbData, destination.cbData)
    finally:
        kernel32.LocalFree(destination.pbData)
