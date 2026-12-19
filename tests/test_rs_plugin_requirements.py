"""R.S.プラグインの品目・表示・権限拡張のテスト。"""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton, QSizePolicy, QWidget

from plugins.rs_plugin.admin_master import RsItemDialog, RsSettingsPage
from plugins.rs_plugin.admin_sync import RsSyncSection
from plugins.rs_plugin.auth_widget import RsAuthWidget, _IdentityResult
from plugins.rs_plugin.calculation import format_copy_text, format_yen
from plugins.rs_plugin.database import RsDatabase
from plugins.rs_plugin.flow_layout import RsFlowLayout
from plugins.rs_plugin.google_api import GoogleClientCredentials, GoogleIdentity
from plugins.rs_plugin.models import (
    AuthState,
    AmountDisplay,
    CopyFormat,
    InputType,
    Item,
    ItemDraft,
    ItemPrice,
    ItemTab,
    SaleLine,
    UserDraft,
)
from plugins.rs_plugin.repository import RsRepository
from plugins.rs_plugin.settings import RsSettingsRepository
from plugins.rs_plugin.plugin_widget import RsPlugin
from plugins.rs_plugin.sync import ConnectMode, RsChangeRecorder, RsSyncEngine
from plugins.rs_plugin.sync_service import ConnectResult, RsSyncService, _CycleResult
from plugins.rs_plugin.sync_store import RsFolderStore
from plugins.rs_plugin.tab import RsTab
from plugins.rs_plugin.widgets import RsItemCell


class AmountDisplayTest(unittest.TestCase):
    def test_large_amount_can_be_compact_but_copy_stays_full_precision(self) -> None:
        amount = 123_456_789_012
        line = SaleLine("item", "品目", amount, 1)

        self.assertEqual(format_yen(amount), "123,456,789,012円")
        self.assertEqual(format_yen(amount, AmountDisplay.COMPACT), "1,234.57億円")
        self.assertEqual(format_copy_text([line], CopyFormat.AMOUNT), "123456789012")
        self.assertIn("123,456,789,012円", format_copy_text([line], CopyFormat.DETAIL))


class DatabaseExtensionTest(unittest.TestCase):
    def test_new_database_round_trips_tab_permission_prices_and_max_quantity(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = RsDatabase(Path(directory) / "rs.db")
            database.prepare()
            repository = RsRepository(database)

            tab_id = repository.add_tab("育成")
            repository.set_tab_min_rank(tab_id, 2)
            item_id = repository.add_item(
                ItemDraft(
                    tab_id=tab_id,
                    name="レベル",
                    prices=(ItemPrice("Lv.1", 1000), ItemPrice("Lv.2", 2500)),
                    input_type=InputType.QUANTITY,
                    max_quantity=25,
                    is_active=True,
                )
            )

            tab = repository.list_tabs()[0]
            item = repository.list_items()[0]
            self.assertEqual(tab.min_rank, 2)
            self.assertEqual(item.item_id, item_id)
            self.assertEqual(item.prices, (ItemPrice("Lv.1", 1000), ItemPrice("Lv.2", 2500)))
            self.assertEqual(item.max_quantity, 25)

    def test_version_five_database_gets_safe_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old.db"
            with sqlite3.connect(path) as connection:
                connection.executescript(
                    """
                    CREATE TABLE tabs (tab_id TEXT PRIMARY KEY, name TEXT, sort_order INTEGER,
                                       item_columns INTEGER, is_deleted INTEGER);
                    CREATE TABLE items (item_id TEXT PRIMARY KEY, tab_id TEXT, name TEXT, price INTEGER,
                                        input_type TEXT, sort_order INTEGER, is_active INTEGER, is_deleted INTEGER);
                    CREATE TABLE users (user_id TEXT PRIMARY KEY, name TEXT, is_active INTEGER,
                                        rank INTEGER, sort_order INTEGER, is_deleted INTEGER);
                    INSERT INTO tabs VALUES ('tab', '旧タブ', 0, NULL, 0);
                    INSERT INTO items VALUES ('item', 'tab', '旧品目', 1000, 'quantity', 0, 1, 0);
                    INSERT INTO users VALUES ('user', '旧ユーザー', 1, 3, 0, 0);
                    PRAGMA user_version = 5;
                    """
                )

            database = RsDatabase(path)
            database.prepare()
            with database.connect() as connection:
                tab = connection.execute("SELECT min_rank FROM tabs").fetchone()
                item = connection.execute("SELECT price_options, max_quantity FROM items").fetchone()
                user = connection.execute(
                    "SELECT auth_state, google_subject, google_email, pin_salt, pin_hash FROM users"
                ).fetchone()
                version = connection.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(version, 8)
            self.assertEqual(tab[0], 0)
            self.assertEqual(tuple(item), ("[]", 999))
            self.assertEqual(tuple(user), ("approved", None, None, None, None))


class SettingsExtensionTest(unittest.TestCase):
    def test_amount_display_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            settings = RsSettingsRepository(path)
            settings.save_amount_display(AmountDisplay.COMPACT)
            self.assertEqual(RsSettingsRepository(path).settings.amount_display, AmountDisplay.COMPACT)

    def test_protected_login_session_round_trip_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            settings = RsSettingsRepository(path)
            settings.save_auth_session("user-id", "google-subject")

            saved_text = path.read_text(encoding="utf-8")
            self.assertNotIn("google-subject", saved_text)
            self.assertEqual(RsSettingsRepository(path).load_auth_session(), ("user-id", "google-subject"))

            settings.clear_auth_session()
            self.assertIsNone(RsSettingsRepository(path).load_auth_session())

    def test_admin_settings_does_not_show_the_shared_connection_section(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            app = QApplication.instance() or QApplication([])
            page = RsSettingsPage(RsSettingsRepository(Path(directory) / "settings.json"))
            self.assertIsNone(page.findChild(RsSyncSection))
            page.close()
            self.assertIsNotNone(app)


class AuthenticationTest(unittest.TestCase):
    def test_registration_requires_admin_approval_before_google_login(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = RsDatabase(Path(directory) / "rs.db")
            database.prepare()
            repository = RsRepository(database)

            self.assertFalse(repository.has_manager_login())
            manager_id = repository.bootstrap_manager("google-manager", "manager@example.com", name="管理者")
            self.assertTrue(repository.has_manager_login())
            self.assertEqual(repository.authenticate_google("google-manager").user_id, manager_id)
            self.assertIsNone(repository.authenticate_google("other-account"))

            user_id = repository.request_access("申請者", "google-user", "user@example.com")
            with self.assertRaises(sqlite3.IntegrityError):
                repository.request_access("別ユーザー", "google-user", "user@example.com")
            self.assertEqual(repository.auth_state_for_google("google-user"), AuthState.PENDING)
            self.assertIsNone(repository.authenticate_google("google-user"))
            self.assertNotIn(user_id, [user.user_id for user in repository.list_users(active_only=True)])

            repository.approve_user(user_id)
            self.assertEqual(repository.authenticate_google("google-user").user_id, user_id)
            self.assertIn(user_id, [user.user_id for user in repository.list_users(active_only=True)])
            self.assertEqual(repository.get_user(user_id).google_email, "user@example.com")

    def test_existing_user_can_claim_name_and_manager_can_request_google_reregistration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = RsDatabase(Path(directory) / "rs.db")
            database.prepare()
            repository = RsRepository(database)
            manager_id = repository.add_user(UserDraft("既存管理者", 3, True))
            repository.bootstrap_manager("google-manager", "manager@example.com", manager_id)
            user_id = repository.add_user(UserDraft("既存ユーザー", 0, True))

            self.assertIsNone(repository.authenticate_google("google-user"))
            self.assertEqual(
                repository.request_access("既存ユーザー", "google-user", "user@example.com"), user_id
            )
            repository.approve_user(user_id)
            self.assertIsNotNone(repository.authenticate_google("google-user"))

            repository.reset_google_account(user_id)
            self.assertIsNone(repository.authenticate_google("google-user"))
            self.assertEqual(
                repository.request_access("既存ユーザー", "new-google-user", "new@example.com"), user_id
            )
            self.assertEqual(repository.auth_state_for_google("new-google-user"), AuthState.PENDING)

    def test_authentication_state_is_included_in_sync_rows(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = RsDatabase(Path(directory) / "rs.db")
            database.prepare()
            recorder = RsChangeRecorder()
            repository = RsRepository(database, recorder)
            engine = RsSyncEngine(database, recorder)
            user_id = repository.bootstrap_manager("google-manager", "manager@example.com", name="管理者")

            user_row = next(row for row in engine.outgoing(10) if row.record_id == user_id)
            data = json.loads(user_row.data)
            self.assertEqual(data["auth_state"], "approved")
            self.assertEqual(data["google_subject"], "google-manager")
            self.assertEqual(data["google_email"], "manager@example.com")
            self.assertNotIn("pin", user_row.data)


    def test_inactive_linked_manager_cannot_be_replaced_through_setup(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = RsDatabase(Path(directory) / "rs.db")
            database.prepare()
            repository = RsRepository(database)
            manager_id = repository.bootstrap_manager("manager", "manager@example.com", name="管理者")
            repository.update_user(manager_id, UserDraft("管理者", 4, False))

            self.assertFalse(repository.has_manager_login())
            self.assertFalse(repository.can_bootstrap_manager())
            with self.assertRaises(sqlite3.IntegrityError):
                repository.bootstrap_manager("other", "other@example.com", manager_id)
            self.assertEqual(repository.get_user(manager_id).google_subject, "manager")


class SyncFormatTest(unittest.TestCase):
    def test_old_folder_store_is_upgraded_before_authentication_data_is_shared(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            info_path = folder / "info.json"
            info_path.write_text('{"format_version": 1, "note": "old"}', encoding="utf-8")

            RsFolderStore(folder).prepare("PC_11111111")

            self.assertEqual(json.loads(info_path.read_text(encoding="utf-8"))["format_version"], 3)


class WidgetExtensionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_packaged_client_blocks_setup_before_manager_sync(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            setup = (Path(directory) / "google_setup.json", "shared-spreadsheet")
            credentials = GoogleClientCredentials("id", "secret")
            with (
                patch("plugins.rs_plugin.auth_widget.packaged_google_setup", return_value=setup),
                patch("plugins.rs_plugin.admin_sync.packaged_google_setup", return_value=setup),
                patch("plugins.rs_plugin.auth_widget.load_client_credentials", return_value=credentials),
            ):
                plugin = RsPlugin(Path(directory))
                self.addCleanup(plugin.close)
                auth = plugin.findChild(RsAuthWidget)
                tab = plugin.findChild(RsTab)
                identity = GoogleIdentity("user", "user@example.com")
                auth._setup_name.setText("偽の管理者")

                self.assertTrue(auth._setup_button.isHidden())
                self.assertFalse(auth._setup_button.isEnabled())
                auth._google_purpose = "setup"
                auth._on_google_authorized(_IdentityResult(identity=identity))
                self.assertEqual(auth._repository.list_users(), [])
                self.assertIs(tab._root_pages.currentWidget(), auth)

                # 管理者情報が同期で入った状態から、通常ユーザーの申請へ進む。
                auth._repository.bootstrap_manager("manager", "manager@example.com", name="管理者")
                tab.reload_master()
                self.assertIs(auth._pages.currentWidget(), auth._login_page)
                auth._google_purpose = "login"
                auth._on_google_authorized(_IdentityResult(identity=identity))
                self.assertIs(auth._pages.currentWidget(), auth._request_page)
                auth._request_name.setText("申請者")
                auth._request_access()
                self.assertEqual(auth._repository.auth_state_for_google("user"), AuthState.PENDING)
                self.assertIs(tab._root_pages.currentWidget(), auth)

    def test_manual_shared_setup_waits_for_complete_sync(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = RsDatabase(root / "rs.db")
            database.prepare()
            repository = RsRepository(database)
            engine = RsSyncEngine(database, RsChangeRecorder())
            service = RsSyncService(engine, root / "sync.json")
            auth = RsAuthWidget(repository, service)
            store = RsFolderStore(root / "shared")
            engine.start_sharing(store.identity, ConnectMode.MERGE, datetime.now())
            service._on_connected(store, ConnectMode.MERGE, ConnectResult(), lambda result: None)
            auth._setup_name.setText("管理者")

            identity = GoogleIdentity("manager", "manager@example.com")
            for result in (_CycleResult(error="接続エラー"), _CycleResult(has_more=True)):
                service._on_cycle_done(store, result)
                auth._finish_setup(identity)
                self.assertEqual(repository.list_users(), [])

            service._on_cycle_done(store, _CycleResult())
            auth._finish_setup(identity)
            self.assertTrue(repository.authenticate_google("manager").can_manage)
            service.disconnect_store()

    def test_item_cell_selects_price_clamps_quantity_and_disables_long_press(self) -> None:
        item = Item(
            item_id="item",
            tab_id="tab",
            name="レベル",
            prices=(ItemPrice("Lv.1", 1000), ItemPrice("Lv.2", 2000)),
            input_type=InputType.QUANTITY,
            max_quantity=3,
            is_active=True,
        )
        cell = RsItemCell(item, AmountDisplay.COMPACT)
        cell.set_quantity(10)
        combo = cell.findChild(QComboBox)
        self.assertIsNotNone(combo)
        combo.setCurrentIndex(1)

        self.assertEqual(cell.quantity(), 3)
        self.assertEqual(cell.to_sale_line(), SaleLine("item", "レベル（Lv.2）", 2000, 3))
        self.assertTrue(all(not button.autoRepeat() for button in cell.findChildren(QPushButton)))

        legacy_single_name = Item(
            item_id="single",
            tab_id="tab",
            name="単一価格",
            prices=(ItemPrice("旧項目名", 500),),
            input_type=InputType.CHECKBOX,
            max_quantity=1,
            is_active=True,
        )
        single_cell = RsItemCell(legacy_single_name)
        single_cell.set_quantity(1)
        self.assertEqual(single_cell.to_sale_line().name, "単一価格")

    def test_mixed_price_cells_have_uniform_rows_and_aligned_names(self) -> None:
        parent = QWidget()
        layout = RsFlowLayout(160, columns=2, margin=6, parent=parent)
        cells: list[RsItemCell] = []
        prices = [
            (ItemPrice("", 1000),),
            (ItemPrice("Lv.1", 1000), ItemPrice("Lv.2", 2000)),
            (ItemPrice("", 3000),),
            (ItemPrice("", 4000),),
        ]
        for index, options in enumerate(prices):
            cell = RsItemCell(
                Item(
                    item_id=f"item-{index}",
                    tab_id="tab",
                    name=f"品目{index + 1}",
                    prices=options,
                    input_type=InputType.QUANTITY,
                    max_quantity=99,
                    is_active=True,
                )
            )
            layout.addWidget(cell)
            cells.append(cell)

        height = layout.heightForWidth(600)
        parent.resize(600, height)
        layout.setGeometry(QRect(0, 0, 600, height))
        parent.show()
        self.app.processEvents()
        first_row = [layout.itemAt(index).widget().geometry() for index in (0, 1)]
        second_row = [layout.itemAt(index).widget().geometry() for index in (2, 3)]
        name_labels = [cell.layout().itemAt(0).widget() for cell in cells[:2]]
        name_tops = [label.mapTo(parent, QPoint(0, 0)).y() for label in name_labels]
        multiple_layout = cells[1].layout()
        combo_geometry = cells[1]._price_combo.geometry()
        input_geometry = multiple_layout.itemAt(multiple_layout.count() - 1).geometry()

        self.assertEqual(first_row[0].height(), first_row[1].height())
        self.assertEqual(name_tops[0], name_tops[1])
        self.assertEqual(name_labels[0].height(), name_labels[1].height())
        self.assertTrue(
            all(
                label.sizePolicy().verticalPolicy() is QSizePolicy.Policy.Fixed
                for label in name_labels
            )
        )
        self.assertEqual(second_row[0].height(), first_row[0].height())
        self.assertLessEqual(
            input_geometry.top() - combo_geometry.bottom() - 1, multiple_layout.spacing()
        )
        self.assertEqual(
            second_row[0].top(), max(geometry.bottom() for geometry in first_row) + layout.spacing() + 1
        )

    def test_plugin_is_gated_until_authenticated_and_logout_hides_features(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            plugin = RsPlugin(Path(directory))
            auth = plugin.findChild(RsAuthWidget)
            tab = plugin.findChild(RsTab)
            self.assertIsNotNone(auth)
            self.assertIsNotNone(tab)
            self.assertIs(tab._root_pages.currentWidget(), auth)

            auth._setup_name.setText("管理者")
            manager_identity = GoogleIdentity("google-manager", "manager@example.com")
            auth._finish_setup(manager_identity)
            self.assertIs(tab._root_pages.currentWidget(), tab._app_page)
            self.assertTrue(tab._can_open_admin_window())
            top_bar = tab.findChild(QWidget, "toolBar")
            bottom_bar = tab.findChild(QWidget, "rsBottomBar")
            self.assertNotIn(tab._logout_button, top_bar.findChildren(QPushButton))
            self.assertIn(tab._logout_button, bottom_bar.findChildren(QPushButton))
            self.assertEqual(tab._user_label.text(), "管理者")
            self.assertNotIn("ログイン中:", tab._user_label.text())

            plugin.close()
            restored_plugin = RsPlugin(Path(directory))
            restored_tab = restored_plugin.findChild(RsTab)
            self.assertIs(restored_tab._root_pages.currentWidget(), restored_tab._app_page)
            self.assertEqual(restored_tab._user_label.text(), "管理者")

            restored_tab._logout()
            restored_plugin.close()
            logged_out_plugin = RsPlugin(Path(directory))
            logged_out_auth = logged_out_plugin.findChild(RsAuthWidget)
            logged_out_tab = logged_out_plugin.findChild(RsTab)
            self.assertIs(logged_out_tab._root_pages.currentWidget(), logged_out_auth)

            logged_out_auth._google_purpose = "login"
            logged_out_auth._on_google_authorized(_IdentityResult(identity=manager_identity))
            self.assertIs(logged_out_tab._root_pages.currentWidget(), logged_out_tab._app_page)
            logged_out_plugin.close()

    def test_item_dialog_has_structured_prices_and_clearly_disables_max_for_checkbox(self) -> None:
        parent = QWidget()
        item = Item(
            item_id="item",
            tab_id="tab",
            name="レベル",
            prices=(ItemPrice("", 1000),),
            input_type=InputType.CHECKBOX,
            max_quantity=1,
            is_active=True,
        )
        dialog = RsItemDialog([ItemTab("tab", "タブ", None, 0)], "tab", item, parent)

        self.assertFalse(dialog._max_quantity_edit.isEnabled())
        self.assertFalse(dialog._max_quantity_label.isEnabled())
        self.assertTrue(dialog._fixed_quantity_label.isVisibleTo(dialog))
        self.assertFalse(dialog._price_editor._mode_combo.currentData())
        self.assertEqual(dialog._price_editor._pages.currentIndex(), 0)
        self.assertEqual(dialog._price_editor.prices(), (ItemPrice("", 1000),))

        dialog._price_editor._mode_combo.setCurrentIndex(1)
        self.assertEqual(dialog._price_editor._pages.currentIndex(), 1)
        self.assertEqual(
            dialog._price_editor.prices(),
            (ItemPrice("Lv.1", 1000), ItemPrice("Lv.2", 0)),
        )

        dialog._price_editor._add_price()
        third_delete = dialog._price_editor._table.cellWidget(2, 2)
        dialog._price_editor._delete_row(third_delete)
        self.assertEqual(dialog._price_editor._table.rowCount(), 2)

        second_delete = dialog._price_editor._table.cellWidget(1, 2)
        dialog._price_editor._delete_row(second_delete)
        self.assertFalse(dialog._price_editor._mode_combo.currentData())
        self.assertEqual(dialog._price_editor._pages.currentIndex(), 0)
        self.assertEqual(dialog._price_editor.prices(), (ItemPrice("", 1000),))

        quantity_index = dialog._input_type_combo.findData(InputType.QUANTITY.value)
        dialog._input_type_combo.setCurrentIndex(quantity_index)
        self.assertTrue(dialog._max_quantity_edit.isEnabled())
        self.assertTrue(dialog._max_quantity_label.isEnabled())

        dialog.close()
        parent.close()


if __name__ == "__main__":
    unittest.main()
