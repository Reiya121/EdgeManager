"""R.S.プラグインの Google 共有と現行 EdgeManager 互換性のテスト。"""

from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from main.core import PluginLoader, write_json_object
from main.utility.pack_rs_plugin import pack_connected_plugin
from plugins.rs_plugin import google_api
from plugins.rs_plugin.google_api import (
    GoogleApiError,
    GoogleClientCredentials,
    authorize_identity,
    protect_secret,
    unprotect_secret,
)
from plugins.rs_plugin.sync import SyncRow
from plugins.rs_plugin.sync_store import (
    GOOGLE_SETUP_FILE_NAME,
    RsGoogleSheetsStore,
    parse_spreadsheet_id,
    store_from_config,
)


_SPREADSHEET_ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"


class GooglePermissionTest(unittest.TestCase):
    """Google の権限エラーに対応する復旧手順を表示する。"""

    def test_sheets_403_reports_the_matching_action(self) -> None:
        """API 無効・OAuth 不足・ファイル共有不足を区別する。"""
        url = f"https://sheets.googleapis.com/v4/spreadsheets/{_SPREADSHEET_ID}"
        for reason, guidance in (
            ("SERVICE_DISABLED", "Google Cloud プロジェクト"),
            ("ACCESS_TOKEN_SCOPE_INSUFFICIENT", "同意画面"),
            ("forbidden", "編集者"),
        ):
            with self.subTest(reason=reason):
                payload = {"error": {"message": "Google detail", "details": [{"reason": reason}]}}
                error = HTTPError(url, 403, "Forbidden", {}, BytesIO(json.dumps(payload).encode("utf-8")))
                with patch.object(google_api, "urlopen", side_effect=error), self.assertLogs(google_api.__name__):
                    with self.assertRaisesRegex(google_api.GoogleApiError, guidance) as caught:
                        google_api._request_json("GET", url)
                self.assertIn("Google detail", str(caught.exception))

    def test_refresh_rejects_a_token_without_sheets_access(self) -> None:
        """権限が付与されていないトークンで Sheets API を呼ばない。"""
        session = google_api.GoogleApiSession(GoogleClientCredentials("client-id", "secret"), "refresh-token")
        token = {"access_token": "token", "scope": "openid email"}
        with patch.object(google_api, "_request_form", return_value=token):
            with patch.object(google_api, "_request_json") as request:
                with self.assertRaisesRegex(google_api.GoogleApiError, "同意画面"):
                    session.request_json("GET", "https://sheets.googleapis.com/v4/spreadsheets/example")
                request.assert_not_called()

    def test_identity_login_uses_verified_google_subject_and_email(self) -> None:
        """表示メールではなくGoogle固有IDも取得し、未確認メールを拒否する。"""
        credentials = GoogleClientCredentials("client-id", "secret")
        profile = {"sub": "google-subject", "email": "User@Example.com", "email_verified": True}
        with patch.object(google_api, "_authorize_account", return_value=({"access_token": "token"}, profile)):
            identity = authorize_identity(credentials)
        self.assertEqual(identity.subject, "google-subject")
        self.assertEqual(identity.email, "user@example.com")

        profile["email_verified"] = False
        with patch.object(google_api, "_authorize_account", return_value=({"access_token": "token"}, profile)):
            with self.assertRaises(GoogleApiError):
                authorize_identity(credentials)


class _FakeGoogleSession:
    """Google Sheets API の応答をメモリ上で返すテスト用セッション。"""

    def __init__(self) -> None:
        """初期化。"""
        self.titles = ["情報", "PC_11111111"]
        self.pc_rows = [
            ["001765843200123-11111111111111111111111111111111", "users", "a" * 32, '{"name":"A"}'],
            ["001765843200124-11111111111111111111111111111111", "users", "b" * 32, '{"name":"B"}'],
        ]
        self.calls: list[tuple[str, str, dict[str, object] | None]] = []

    def request_json(
        self, method: str, url: str, body: dict[str, object] | None = None
    ) -> dict[str, object]:
        """URL に応じた固定応答を返す。"""
        self.calls.append((method, url, body))
        if url.endswith(":batchUpdate"):
            title = body["requests"][0]["addSheet"]["properties"]["title"]  # type: ignore[index]
            self.titles.append(str(title))
            return {}
        if "/values:batchGet?" in url:
            ranges = parse_qs(urlsplit(url).query).get("ranges", [])
            value_ranges: list[dict[str, object]] = []
            for range_text in ranges:
                if "情報" in range_text:
                    value_ranges.append({"values": [["format_version", "1"], ["note", "test"]]})
                elif "PC_11111111" not in range_text:
                    value_ranges.append({})
                else:
                    first_row = int(range_text.split("!A", 1)[1].split(":", 1)[0])
                    value_ranges.append({"values": self.pc_rows[first_row - 1 :]})
            return {"valueRanges": value_ranges}
        if "/values/" in url:
            return {}
        return {
            "spreadsheetId": _SPREADSHEET_ID,
            "properties": {"title": "R.S. test"},
            "sheets": [{"properties": {"title": title}} for title in self.titles],
        }


class GoogleStoreTest(unittest.TestCase):
    """Google Sheets 保存先のテスト。"""

    def make_store(self) -> tuple[RsGoogleSheetsStore, _FakeGoogleSession]:
        """外部通信しない保存先を作る。"""
        store = RsGoogleSheetsStore(
            _SPREADSHEET_ID,
            "R.S. test",
            "user@example.com",
            GoogleClientCredentials("client-id", "client-secret"),
            "refresh-token",
            protected_client_secret="plain:Y2xpZW50LXNlY3JldA==",
            protected_refresh_token="plain:cmVmcmVzaC10b2tlbg==",
        )
        session = _FakeGoogleSession()
        store._session = session  # type: ignore[attr-defined]  テスト用通信へ差し替える
        return store, session

    def test_parse_spreadsheet_url_and_id(self) -> None:
        """URL と ID のどちらでも同じ ID を取り出す。"""
        self.assertEqual(parse_spreadsheet_id(_SPREADSHEET_ID), _SPREADSHEET_ID)
        self.assertEqual(
            parse_spreadsheet_id(f"https://docs.google.com/spreadsheets/d/{_SPREADSHEET_ID}/edit#gid=0"),
            _SPREADSHEET_ID,
        )
        self.assertEqual(parse_spreadsheet_id("not-a-spreadsheet"), "")

    def test_prepare_read_and_append(self) -> None:
        """形式確認、PC シート作成、続きの読み取り、追記が REST 要求へ変換される。"""
        store, session = self.make_store()
        store.prepare("PC_22222222")
        self.assertIn("PC_22222222", session.titles)

        result = store.read({"PC_11111111": 1}, 100)
        self.assertEqual(len(result.batches), 1)
        self.assertEqual(result.batches[0].end_position, 2)
        self.assertEqual(result.batches[0].rows[0][2], "b" * 32)

        row = SyncRow(
            "001765843200125-22222222222222222222222222222222",
            "users",
            "c" * 32,
            '{"name":"C"}',
        )
        store.append("PC_22222222", [row])
        append_calls = [call for call in session.calls if ":append?" in call[1]]
        self.assertEqual(append_calls[0][2]["values"], [row.to_values()])  # type: ignore[index]

    def test_config_round_trip_keeps_google_target(self) -> None:
        """DPAPI で保護した接続設定から同じ Google 保存先を復元できる。"""
        store = RsGoogleSheetsStore(
            _SPREADSHEET_ID,
            "R.S. test",
            "user@example.com",
            GoogleClientCredentials("client-id", "client-secret"),
            "refresh-token",
        )
        restored = store_from_config(store.to_config())
        self.assertIsInstance(restored, RsGoogleSheetsStore)
        self.assertEqual(restored.identity, store.identity)  # type: ignore[union-attr]
        self.assertEqual(restored.account_email, "user@example.com")  # type: ignore[union-attr]

    def test_secret_protection_round_trip(self) -> None:
        """保存用に保護した秘密情報を同じ Windows ユーザーで復号できる。"""
        value = "refresh-token-日本語"
        self.assertEqual(unprotect_secret(protect_secret(value)), value)


class CurrentEdgeManagerCompatibilityTest(unittest.TestCase):
    """現在の EdgeManager プラグイン API との互換性テスト。"""

    def test_plugin_loader_discovers_rs_plugin(self) -> None:
        """旧 `edge_manager` パッケージに依存せずプラグインを読み込める。"""
        repository = Path(__file__).resolve().parents[1]
        loader = PluginLoader([repository / "plugins"])
        discovered = loader.discover()
        self.assertIn("rs_plugin", discovered)
        self.assertFalse([failure for failure in loader.failures if failure.plugin_id == "rs_plugin"])
        self.assertEqual(discovered["rs_plugin"].plugin_class.VERSION, "1.4.1")

    def test_private_package_includes_setup_without_creators_token(self) -> None:
        """配布用アーカイブから、別PCで使うOAuth設定と共有先だけを読み込める。"""
        source = Path(__file__).resolve().parents[1] / "plugins" / "rs_plugin"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "sync.json"
            store = RsGoogleSheetsStore(
                _SPREADSHEET_ID, "R.S. test", "owner@example.com",
                GoogleClientCredentials("client-id", "client-secret"), "owner-token",
            )
            write_json_object(config, {**store.to_config(), "connected": True})
            output = pack_connected_plugin(source, root / "rs_plugin.emplugin", config)
            with ZipFile(output) as archive:
                setup = json.loads(archive.read(GOOGLE_SETUP_FILE_NAME))
            self.assertEqual(setup, {
                "google_spreadsheet_id": _SPREADSHEET_ID,
                "installed": {"client_id": "client-id", "client_secret": "client-secret"},
            })
            loader = PluginLoader([root])
            self.assertIn("rs_plugin", loader.discover())
            self.assertFalse(loader.failures)


if __name__ == "__main__":
    unittest.main()
