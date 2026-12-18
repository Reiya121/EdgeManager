"""R.S.プラグインの品目・表示・権限拡張のテスト。"""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QWidget

from plugins.rs_plugin.admin_master import RsItemDialog
from plugins.rs_plugin.calculation import format_copy_text, format_yen
from plugins.rs_plugin.database import RsDatabase
from plugins.rs_plugin.models import (
    AmountDisplay,
    CopyFormat,
    InputType,
    Item,
    ItemDraft,
    ItemPrice,
    ItemTab,
    SaleLine,
)
from plugins.rs_plugin.repository import RsRepository
from plugins.rs_plugin.settings import RsSettingsRepository
from plugins.rs_plugin.widgets import RsItemCell, RsUserCombo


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
                    INSERT INTO tabs VALUES ('tab', '旧タブ', 0, NULL, 0);
                    INSERT INTO items VALUES ('item', 'tab', '旧品目', 1000, 'quantity', 0, 1, 0);
                    PRAGMA user_version = 5;
                    """
                )

            database = RsDatabase(path)
            database.prepare()
            with database.connect() as connection:
                tab = connection.execute("SELECT min_rank FROM tabs").fetchone()
                item = connection.execute("SELECT price_options, max_quantity FROM items").fetchone()
                version = connection.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(version, 6)
            self.assertEqual(tab[0], 0)
            self.assertEqual(tuple(item), ("[]", 999))


class SettingsExtensionTest(unittest.TestCase):
    def test_amount_display_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            settings = RsSettingsRepository(path)
            settings.save_amount_display(AmountDisplay.COMPACT)
            self.assertEqual(RsSettingsRepository(path).settings.amount_display, AmountDisplay.COMPACT)


class WidgetExtensionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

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

    def test_user_combo_is_searchable_and_shows_many_choices(self) -> None:
        combo = RsUserCombo()
        self.assertTrue(combo.isEditable())
        self.assertEqual(combo.insertPolicy(), QComboBox.InsertPolicy.NoInsert)
        self.assertGreaterEqual(combo.maxVisibleItems(), 20)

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
