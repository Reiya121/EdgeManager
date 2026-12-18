"""管理者メニューの「品目・タブ」「ユーザー」「設定」の画面。"""

from __future__ import annotations

from collections.abc import Sequence
import logging

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .admin_common import PANEL_GAP, RsAdminPage, RsFormDialog, make_button_row
from .calculation import format_yen
from .constants import (
    ADMIN_MIN_RANK,
    DEFAULT_MAX_QUANTITY,
    MAX_AMOUNT_DIGITS,
    MAX_ITEM_COLUMNS,
    MAX_QUANTITY,
    MAX_RANK,
)
from .models import AuthState, AmountDisplay, CopyFormat, InputType, Item, ItemDraft, ItemPrice, ItemTab, User, UserDraft
from .repository import RsRepository
from .settings import RsSettingsRepository
from .widgets import RsCheckBox, RsList, RsNumberEdit, RsTable

logger = logging.getLogger(__name__)

_INPUT_TYPE_LABELS = {
    InputType.CHECKBOX: "チェックボックス（1点まで）",
    InputType.QUANTITY: "数量入力",
}
_COPY_FORMAT_LABELS = {
    CopyFormat.AMOUNT: "数字だけ（例: 1100）",
    CopyFormat.DETAIL: "内訳付き（品目ごとの金額と合計）",
}
_AMOUNT_DISPLAY_LABELS = {
    AmountDisplay.FULL: "全桁を表示（例: 123,456,789円）",
    AmountDisplay.COMPACT: "万円・億円へ自動変換（例: 1.23億円）",
}


class _RsNamedDialog(RsFormDialog):
    """名前と、有効かどうかを含む項目を入力するダイアログの共通部分。名前が空の間は保存できない。"""

    def __init__(self, title: str, name_label: str, name: str, parent: QWidget) -> None:
        """初期化。"""
        super().__init__(title, parent)
        self._name_edit = QLineEdit(name)
        self._name_edit.textChanged.connect(self._update_save_button)
        self._active_check = RsCheckBox("有効")
        self._form.addRow(name_label, self._name_edit)
        self._update_save_button()

    # ====================
    # Private
    # ====================
    def _name(self) -> str:
        """前後の空白を除いた名前を返す。"""
        return self._name_edit.text().strip()

    def _update_save_button(self) -> None:
        """名前が空の間は保存できなくする。"""
        self._save_button.setEnabled(bool(self._name()))


class _RsPriceEditor(QWidget):
    """単一価格と、名称付きの複数価格を切り替えて編集する欄。"""

    changed = Signal()

    def __init__(self, prices: Sequence[ItemPrice], parent: QWidget | None = None) -> None:
        """初期化。価格数に合った編集画面を初めに表示する。"""
        super().__init__(parent)
        initial_prices = tuple(prices) or (ItemPrice("", 0),)

        self._mode_combo = QComboBox()
        self._mode_combo.addItem("単一価格", False)
        self._mode_combo.addItem("複数価格（Lv.など）", True)

        self._single_price_edit = RsNumberEdit(MAX_AMOUNT_DIGITS)
        self._single_price_edit.set_value(initial_prices[0].price)
        self._single_price_edit.textChanged.connect(self._on_changed)
        single_page = QWidget()
        single_layout = QHBoxLayout(single_page)
        single_layout.setContentsMargins(0, 0, 0, 0)
        single_layout.setSpacing(8)
        single_layout.addWidget(QLabel("価格"))
        single_layout.addWidget(self._single_price_edit, 1)
        single_layout.addWidget(QLabel("円"))

        self._table = RsTable(["項目名", "価格（円）", ""], is_sortable=False)
        self._add_button = QPushButton("＋ 価格を追加")
        self._add_button.clicked.connect(self._add_price)
        note = QLabel("例: Lv.1、Lv.2。項目名は重複しないように入力してください。")
        note.setProperty("dim", True)
        self._error_label = QLabel()
        self._error_label.setObjectName("rsPriceError")

        multiple_page = QWidget()
        multiple_layout = QVBoxLayout(multiple_page)
        multiple_layout.setContentsMargins(0, 0, 0, 0)
        multiple_layout.setSpacing(6)
        multiple_layout.addWidget(self._table)
        multiple_layout.addWidget(self._add_button, 0, Qt.AlignmentFlag.AlignLeft)
        multiple_layout.addWidget(note)
        multiple_layout.addWidget(self._error_label)

        self._pages = QStackedWidget()
        self._pages.addWidget(single_page)
        self._pages.addWidget(multiple_page)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        mode_row.addWidget(QLabel("種類"))
        mode_row.addWidget(self._mode_combo, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(mode_row)
        layout.addWidget(self._pages)

        if len(initial_prices) > 1:
            for price in initial_prices:
                self._append_row(price)
        self._mode_combo.setCurrentIndex(1 if len(initial_prices) > 1 else 0)
        self._pages.setCurrentIndex(self._mode_combo.currentIndex())
        self._mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self._refresh_state()

    def prices(self) -> tuple[ItemPrice, ...] | None:
        """選択中の形式の価格を返す。複数価格の項目名に問題があれば`None`。"""
        if not self._is_multiple():
            return (ItemPrice("", self._single_price_edit.value()),)

        prices: list[ItemPrice] = []
        for row in range(self._table.rowCount()):
            name_edit = self._table.cellWidget(row, 0)
            price_edit = self._table.cellWidget(row, 1)
            assert isinstance(name_edit, QLineEdit)
            assert isinstance(price_edit, RsNumberEdit)
            prices.append(ItemPrice(name_edit.text().strip(), price_edit.value()))
        names = [price.name for price in prices]
        if len(prices) < 2 or not all(names) or len(set(names)) != len(names):
            return None
        return tuple(prices)

    def _append_row(self, price: ItemPrice) -> None:
        """価格を末尾の行へ追加する。"""
        row = self._table.rowCount()
        self._table.insertRow(row)

        name_edit = QLineEdit(price.name)
        name_edit.setPlaceholderText("例: Lv.1")
        name_edit.textChanged.connect(self._on_changed)
        price_edit = RsNumberEdit(MAX_AMOUNT_DIGITS)
        price_edit.set_value(price.price)
        price_edit.textChanged.connect(self._on_changed)
        delete_button = QPushButton("削除")
        delete_button.setProperty("danger", True)
        delete_button.clicked.connect(lambda _checked=False, button=delete_button: self._delete_row(button))

        self._table.setCellWidget(row, 0, name_edit)
        self._table.setCellWidget(row, 1, price_edit)
        self._table.setCellWidget(row, 2, delete_button)
        self._table.setRowHeight(row, 36)

    def _add_price(self) -> None:
        """価格を1行追加し、項目名へフォーカスする。"""
        existing_names = {
            widget.text().strip()
            for row in range(self._table.rowCount())
            if isinstance((widget := self._table.cellWidget(row, 0)), QLineEdit)
        }
        number = 1
        while f"Lv.{number}" in existing_names:
            number += 1
        self._append_row(ItemPrice(f"Lv.{number}", 0))
        self._refresh_state()
        self._table.scrollToBottom()
        name_edit = self._table.cellWidget(self._table.rowCount() - 1, 0)
        if isinstance(name_edit, QLineEdit):
            name_edit.setFocus()
            name_edit.selectAll()
        self.changed.emit()

    def _delete_row(self, button: QPushButton) -> None:
        """押された行を削除する。残り1行になれば単一価格へ切り替える。"""
        for row in range(self._table.rowCount()):
            if self._table.cellWidget(row, 2) is button:
                self._table.removeRow(row)
                break
        if self._table.rowCount() == 1:
            self._mode_combo.setCurrentIndex(0)
            return
        self._refresh_state()
        self.changed.emit()

    def _on_changed(self) -> None:
        """入力の検証結果を更新して通知する。"""
        self._refresh_state()
        self.changed.emit()

    def _on_mode_changed(self) -> None:
        """価格形式を切り替え、先頭価格を切り替え先へ引き継ぐ。"""
        if self._is_multiple():
            self._ensure_multiple_rows()
            first_price = self._table.cellWidget(0, 1)
            if isinstance(first_price, RsNumberEdit):
                first_price.blockSignals(True)
                first_price.set_value(self._single_price_edit.value())
                first_price.blockSignals(False)
        elif self._table.rowCount():
            first_price = self._table.cellWidget(0, 1)
            if isinstance(first_price, RsNumberEdit):
                self._single_price_edit.blockSignals(True)
                self._single_price_edit.set_value(first_price.value())
                self._single_price_edit.blockSignals(False)
        self._pages.setCurrentIndex(self._mode_combo.currentIndex())
        self._refresh_state()
        self.changed.emit()

    def _is_multiple(self) -> bool:
        """複数価格が選ばれているか返す。"""
        return bool(self._mode_combo.currentData())

    def _ensure_multiple_rows(self) -> None:
        """複数価格の初期行を、単一価格を引き継いで用意する。"""
        if self._table.rowCount() >= 2:
            return
        self._table.setRowCount(0)
        self._append_row(ItemPrice("Lv.1", self._single_price_edit.value()))
        self._append_row(ItemPrice("Lv.2", 0))

    def _refresh_state(self) -> None:
        """削除ボタンと、入力エラーの表示を更新する。"""
        header_height = max(28, self._table.horizontalHeader().sizeHint().height())
        visible_rows = min(4, self._table.rowCount())
        self._table.setFixedHeight(header_height + visible_rows * 36 + 6)
        for row in range(self._table.rowCount()):
            button = self._table.cellWidget(row, 2)
            if isinstance(button, QPushButton):
                button.setEnabled(True)

        prices = self.prices()
        if not self._is_multiple() or prices is not None:
            message = ""
        else:
            message = "複数価格では、重複しない項目名をすべて入力してください。"
        self._error_label.setText(message)
        self._error_label.setVisible(bool(message))
        self._refresh_page_size()

    def _refresh_page_size(self) -> None:
        """非表示ページの大きさで余白ができないよう、現在のページに高さを合わせる。"""
        page = self._pages.currentWidget()
        if page is None:
            return
        height = page.sizeHint().height()
        if self._pages.height() == height:
            return
        self._pages.setFixedHeight(height)
        window = self.window()
        if window is not self and window.isVisible():
            QTimer.singleShot(0, window.adjustSize)


class RsItemDialog(_RsNamedDialog):
    """品目を追加・編集するダイアログ。"""

    def __init__(self, tabs: Sequence[ItemTab], tab_id: str, item: Item | None, parent: QWidget) -> None:
        """初期化。

        Args:
            tabs: 所属先として選べる品目タブ。
            tab_id: 初めに選んでおく品目タブ。
            item: 編集する品目。追加の場合は`None`。
        """
        super().__init__("品目を追加" if item is None else "品目を編集", "品目名", item.name if item else "", parent)
        self.setMinimumWidth(540)
        self._price_editor = _RsPriceEditor(item.prices if item else (ItemPrice("", 0),))
        self._price_editor.changed.connect(self._update_item_save_button)

        self._max_quantity_edit = RsNumberEdit(len(str(MAX_QUANTITY)))
        self._max_quantity_edit.set_value(item.max_quantity if item else DEFAULT_MAX_QUANTITY)
        self._max_quantity_edit.textChanged.connect(self._update_item_save_button)

        self._input_type_combo = QComboBox()
        for input_type, label in _INPUT_TYPE_LABELS.items():
            self._input_type_combo.addItem(label, input_type.value)
        if item is not None:
            self._input_type_combo.setCurrentIndex(self._input_type_combo.findData(item.input_type.value))
        self._input_type_combo.currentIndexChanged.connect(self._update_quantity_state)

        self._tab_combo = QComboBox()
        for tab in tabs:
            self._tab_combo.addItem(tab.name, tab.tab_id)
        self._tab_combo.setCurrentIndex(self._tab_combo.findData(tab_id))

        self._active_check.setChecked(item.is_active if item else True)

        self._max_quantity_label = QLabel("最大個数")
        self._fixed_quantity_label = QLabel("チェックボックスは1個固定")
        self._fixed_quantity_label.setProperty("dim", True)
        quantity_widget = QWidget()
        quantity_layout = QHBoxLayout(quantity_widget)
        quantity_layout.setContentsMargins(0, 0, 0, 0)
        quantity_layout.setSpacing(8)
        quantity_layout.addWidget(self._max_quantity_edit)
        quantity_layout.addWidget(self._fixed_quantity_label)
        quantity_layout.addStretch(1)

        self._form.addRow("価格設定", self._price_editor)
        self._form.addRow("入力形式", self._input_type_combo)
        self._form.addRow(self._max_quantity_label, quantity_widget)
        self._form.addRow("品目タブ", self._tab_combo)
        self._form.addRow("", self._active_check)
        self._name_edit.textChanged.connect(self._update_item_save_button)
        self._update_quantity_state()

    # ====================
    # Public
    # ====================
    def draft(self) -> ItemDraft:
        """入力された内容を返す。"""
        return ItemDraft(
            tab_id=self._tab_combo.currentData(),
            name=self._name(),
            prices=self._price_editor.prices() or (ItemPrice("", 0),),
            input_type=InputType(self._input_type_combo.currentData()),
            max_quantity=(
                1
                if InputType(self._input_type_combo.currentData()) is InputType.CHECKBOX
                else self._max_quantity_edit.value()
            ),
            is_active=self._active_check.isChecked(),
        )

    def _update_quantity_state(self) -> None:
        """チェックボックスでは数量が1固定のため、最大個数欄を無効にする。"""
        is_quantity = InputType(self._input_type_combo.currentData()) is InputType.QUANTITY
        self._max_quantity_edit.setEnabled(is_quantity)
        self._max_quantity_label.setEnabled(is_quantity)
        self._fixed_quantity_label.setVisible(not is_quantity)
        self._update_item_save_button()

    def _update_item_save_button(self) -> None:
        """品目名・価格・最大個数が有効な間だけ保存できるようにする。"""
        is_quantity = InputType(self._input_type_combo.currentData()) is InputType.QUANTITY
        max_quantity = self._max_quantity_edit.value()
        self._save_button.setEnabled(
            bool(self._name())
            and self._price_editor.prices() is not None
            and (not is_quantity or 1 <= max_quantity <= MAX_QUANTITY)
        )


class RsUserDialog(_RsNamedDialog):
    """ユーザーを追加・編集するダイアログ。"""

    def __init__(self, user: User | None, parent: QWidget) -> None:
        """初期化。

        Args:
            user: 編集するユーザー。追加の場合は`None`。
        """
        super().__init__(
            "ユーザーを追加" if user is None else "ユーザーを編集", "名前", user.name if user else "", parent
        )
        self._rank_combo = QComboBox()
        # Rankは0から順に並べるため、選択肢の位置がそのままRankになる
        self._rank_combo.addItems([str(rank) for rank in range(MAX_RANK + 1)])
        self._rank_combo.setCurrentIndex(user.rank if user else 0)
        rank_note = QLabel(f"Rank{ADMIN_MIN_RANK}以上のユーザーは、管理画面を開けます。")
        rank_note.setProperty("dim", True)

        self._active_check.setChecked(user.is_active if user else True)

        self._form.addRow("Rank", self._rank_combo)
        self._form.addRow("", rank_note)
        self._form.addRow("", self._active_check)

    # ====================
    # Public
    # ====================
    def draft(self) -> UserDraft:
        """入力された内容を返す。"""
        return UserDraft(
            name=self._name(), rank=self._rank_combo.currentIndex(), is_active=self._active_check.isChecked()
        )


class RsItemPage(RsAdminPage):
    """左に品目タブの一覧、右に選択したタブの品目を並べて編集する画面。"""

    def __init__(self, repository: RsRepository, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self._repository = repository
        self._tabs: list[ItemTab] = []
        self._items: list[Item] = []

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._make_tab_panel())
        splitter.addWidget(self._make_item_panel())
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([270, 530])

        layout = QVBoxLayout(self)
        layout.addWidget(splitter)
        self.reload()

    # ====================
    # Public
    # ====================
    def reload(self) -> None:
        """品目タブと品目を読み直す。選択中だったものが残っていれば、選択したままにする。"""
        selected_tab = self._current_tab()
        self._tabs = self._repository.list_tabs()
        self._items = self._repository.list_items()

        self._tab_list.blockSignals(True)
        self._tab_list.clear()
        for tab in self._tabs:
            permission = f"（Rank{tab.min_rank}以上）" if tab.min_rank else ""
            row = QListWidgetItem(f"{tab.name}{permission}")
            row.setData(Qt.ItemDataRole.UserRole, tab.tab_id)
            self._tab_list.addItem(row)
        if self._tabs:
            tab_ids = [tab.tab_id for tab in self._tabs]
            is_kept = selected_tab is not None and selected_tab.tab_id in tab_ids
            self._tab_list.setCurrentRow(tab_ids.index(selected_tab.tab_id) if is_kept else 0)
        self._tab_list.blockSignals(False)
        self._show_tab()

    # ====================
    # Private
    # ====================
    def _make_tab_panel(self) -> QWidget:
        """品目タブの一覧と、その操作ボタンを作る。"""
        self._tab_list = RsList()
        self._tab_list.currentRowChanged.connect(self._show_tab)
        self._tab_list.itemDoubleClicked.connect(self._rename_tab)

        self._columns_combo = QComboBox()
        self._columns_combo.setToolTip(
            "選択中の品目タブの列数。「自動」はパネルの幅と品目の数に合わせる。\n"
            "パネルの幅に収まらない列数を選んだ場合は、収まる列数で表示する。"
        )
        self._columns_combo.addItem("自動", None)
        for columns in range(1, MAX_ITEM_COLUMNS + 1):
            self._columns_combo.addItem(f"{columns}列", columns)
        # 別の品目タブを選んで表示が変わっただけでは保存しないよう、利用者が選んだときだけ発火するシグナルを使う
        self._columns_combo.activated.connect(self._save_tab_columns)

        self._tab_rank_combo = QComboBox()
        for rank in range(MAX_RANK + 1):
            self._tab_rank_combo.addItem("全員" if rank == 0 else f"Rank{rank}以上", rank)
        self._tab_rank_combo.activated.connect(self._save_tab_rank)

        columns_row = QHBoxLayout()
        columns_row.setSpacing(8)
        columns_row.addWidget(QLabel("品目の列数"))
        columns_row.addWidget(self._columns_combo, 1)

        rank_row = QHBoxLayout()
        rank_row.setSpacing(8)
        rank_row.addWidget(QLabel("表示権限"))
        rank_row.addWidget(self._tab_rank_combo, 1)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, PANEL_GAP, 0)
        layout.addLayout(make_button_row([("＋ 追加", self._add_tab), ("名称変更", self._rename_tab)]))
        layout.addWidget(self._tab_list, 1)
        layout.addLayout(columns_row)
        layout.addLayout(rank_row)
        layout.addLayout(
            make_button_row(
                [("↑", lambda: self._move_tab(-1)), ("↓", lambda: self._move_tab(1))], on_delete=self._delete_tab
            )
        )
        return panel

    def _make_item_panel(self) -> QWidget:
        """選択したタブの品目の表と、その操作ボタンを作る。"""
        # ↑↓で決める並び順がユーザー画面の並びになるため、見た目だけの並べ替えはできないようにする
        self._item_table = RsTable(["品目名", "価格", "入力形式", "最大個数", "状態"], is_sortable=False)
        self._item_table.cellDoubleClicked.connect(self._edit_item)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(PANEL_GAP, 0, 0, 0)
        layout.addLayout(make_button_row([("＋ 追加", self._add_item), ("編集", self._edit_item)]))
        layout.addWidget(self._item_table, 1)
        layout.addLayout(
            make_button_row(
                [("↑", lambda: self._move_item(-1)), ("↓", lambda: self._move_item(1))], on_delete=self._delete_item
            )
        )
        return panel

    def _current_tab(self) -> ItemTab | None:
        """選択中の品目タブを返す。"""
        row = self._tab_list.currentRow()
        return self._tabs[row] if 0 <= row < len(self._tabs) else None

    def _tab_items(self) -> list[Item]:
        """選択中の品目タブに属する品目を、並び順に返す。"""
        tab = self._current_tab()
        return [item for item in self._items if tab is not None and item.tab_id == tab.tab_id]

    def _current_item(self) -> Item | None:
        """選択中の品目を返す。"""
        item_id = self._item_table.current_id()
        return next((item for item in self._items if item.item_id == item_id), None)

    def _show_tab(self) -> None:
        """選択中の品目タブの列数と品目を表示する。"""
        tab = self._current_tab()
        self._columns_combo.setEnabled(tab is not None)
        self._columns_combo.setCurrentIndex(self._columns_combo.findData(tab.item_columns if tab else None))
        self._tab_rank_combo.setEnabled(tab is not None)
        self._tab_rank_combo.setCurrentIndex(self._tab_rank_combo.findData(tab.min_rank if tab else 0))
        self._item_table.set_rows(
            [
                (
                    item.item_id,
                    [
                        item.name,
                        _format_price_summary(item.prices),
                        _INPUT_TYPE_LABELS[item.input_type],
                        str(item.max_quantity),
                        _active_label(item.is_active),
                    ],
                    item.is_active,
                )
                for item in self._tab_items()
            ]
        )

    def _add_tab(self) -> None:
        """名称を入力させて品目タブを追加し、選択する。"""
        name = self._ask_tab_name("品目タブを追加", "")
        if name and self._apply(lambda: self._repository.add_tab(name)):
            self._tab_list.setCurrentRow(self._tab_list.count() - 1)

    def _rename_tab(self) -> None:
        """選択中の品目タブの名称を変更する。"""
        tab = self._current_tab()
        if tab is None:
            return
        name = self._ask_tab_name("品目タブの名称変更", tab.name)
        if name and name != tab.name:
            self._apply(lambda: self._repository.rename_tab(tab.tab_id, name))

    def _ask_tab_name(self, title: str, name: str) -> str:
        """品目タブの名称を尋ねる。キャンセルされた場合は空文字を返す。"""
        text, ok = QInputDialog.getText(self, title, "名称:", QLineEdit.EchoMode.Normal, name)
        return text.strip() if ok else ""

    def _save_tab_columns(self) -> None:
        """選んだ列数を、選択中の品目タブに保存する。"""
        tab = self._current_tab()
        columns = self._columns_combo.currentData()
        if tab is None or columns == tab.item_columns:
            return
        if not self._apply(lambda: self._repository.set_tab_columns(tab.tab_id, columns)):
            # 保存できなかった列数を表示したままにしない
            self._show_tab()

    def _save_tab_rank(self) -> None:
        """選んだ最低Rankを、選択中の品目タブに保存する。"""
        tab = self._current_tab()
        min_rank = self._tab_rank_combo.currentData()
        if tab is None or min_rank == tab.min_rank:
            return
        if not self._apply(lambda: self._repository.set_tab_min_rank(tab.tab_id, min_rank)):
            self._show_tab()

    def _move_tab(self, offset: int) -> None:
        """選択中の品目タブを、`offset`の分だけ前後に動かす。"""
        tab_ids = _moved([tab.tab_id for tab in self._tabs], self._tab_list.currentRow(), offset)
        if tab_ids is not None:
            self._apply(lambda: self._repository.reorder_tabs(tab_ids))

    def _delete_tab(self) -> None:
        """選択中の品目タブを、確認のうえ削除する。"""
        tab = self._current_tab()
        if tab is None or not self._confirm_delete(tab.name):
            return
        self._apply(
            lambda: self._repository.delete_tab(tab.tab_id),
            "品目が残っている品目タブは削除できません。\n先に品目を削除するか、別の品目タブへ移してください。",
        )

    def _add_item(self) -> None:
        """選択中の品目タブに品目を追加する。"""
        tab = self._current_tab()
        if tab is None:
            QMessageBox.information(self, "品目を追加", "先に、左の一覧で品目タブを追加してください。")
            return
        draft = self._ask_item(tab.tab_id, None)
        if draft is not None:
            self._apply(lambda: self._repository.add_item(draft))

    def _edit_item(self) -> None:
        """選択中の品目を編集する。"""
        item = self._current_item()
        if item is None:
            return
        draft = self._ask_item(item.tab_id, item)
        if draft is not None:
            self._apply(lambda: self._repository.update_item(item.item_id, draft))

    def _ask_item(self, tab_id: str, item: Item | None) -> ItemDraft | None:
        """品目の内容を入力させる。キャンセルされた場合は`None`を返す。"""
        dialog = RsItemDialog(self._tabs, tab_id, item, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        dialog.deleteLater()
        return dialog.draft() if accepted else None

    def _move_item(self, offset: int) -> None:
        """選択中の品目を、`offset`の分だけ前後に動かす。"""
        item = self._current_item()
        if item is None:
            return
        item_ids = [tab_item.item_id for tab_item in self._tab_items()]
        moved_ids = _moved(item_ids, item_ids.index(item.item_id), offset)
        if moved_ids is not None:
            self._apply(lambda: self._repository.reorder_items(moved_ids))

    def _delete_item(self) -> None:
        """選択中の品目を、確認のうえ削除する。"""
        item = self._current_item()
        if item is not None and self._confirm_delete(item.name):
            self._apply(lambda: self._repository.delete_item(item.item_id))


class RsUserPage(RsAdminPage):
    """ユーザーを登録・編集する画面。"""

    def __init__(self, repository: RsRepository, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self._repository = repository
        self._users: list[User] = []
        self._table = RsTable(["名前", "Rank", "認証", "状態"])
        self._table.cellDoubleClicked.connect(self._edit_user)

        layout = QVBoxLayout(self)
        layout.addLayout(
            make_button_row(
                [
                    ("＋ 追加", self._add_user),
                    ("編集", self._edit_user),
                    ("申請を承認", self._approve_user),
                    ("Google再登録", self._reset_google),
                ],
                on_delete=self._delete_user,
            )
        )
        layout.addWidget(self._table, 1)
        self.reload()

    # ====================
    # Public
    # ====================
    def reload(self) -> None:
        """ユーザーを読み直して表に表示する。"""
        self._users = self._repository.list_users()
        self._table.set_rows(
            [
                (
                    user.user_id,
                    [user.name, str(user.rank), _auth_label(user), _active_label(user.is_active)],
                    user.is_active,
                )
                for user in self._users
            ]
        )

    # ====================
    # Private
    # ====================
    def _current_user(self) -> User | None:
        """選択中のユーザーを返す。"""
        user_id = self._table.current_id()
        return next((user for user in self._users if user.user_id == user_id), None)

    def _add_user(self) -> None:
        """ユーザーを追加する。"""
        draft = self._ask_user(None)
        if draft is not None:
            self._apply(lambda: self._repository.add_user(draft), _duplicated_message(draft))

    def _edit_user(self) -> None:
        """選択中のユーザーを編集する。"""
        user = self._current_user()
        if user is None:
            return
        draft = self._ask_user(user)
        if draft is None:
            return
        if not draft.is_active and self._repository.get_open_attendance(user.user_id) is not None:
            # 無効にするとユーザー画面で選べなくなり、退勤を打刻できなくなる
            QMessageBox.warning(
                self, "保存できません", "出勤中のユーザーは無効にできません。先に退勤を打刻してください。"
            )
            return
        if self._is_last_manager(user) and not draft.can_manage:
            self._warn_last_manager()
            return
        self._apply(lambda: self._repository.update_user(user.user_id, draft), _duplicated_message(draft))

    def _ask_user(self, user: User | None) -> UserDraft | None:
        """ユーザーの内容を入力させる。キャンセルされた場合は`None`を返す。"""
        dialog = RsUserDialog(user, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        dialog.deleteLater()
        return dialog.draft() if accepted else None

    def _approve_user(self) -> None:
        """選択中の利用申請を承認する。"""
        user = self._current_user()
        if user is None:
            return
        if user.auth_state is not AuthState.PENDING or not user.google_subject:
            QMessageBox.information(self, "利用申請の承認", "選択したユーザーは承認待ちではありません。")
            return
        if QMessageBox.question(self, "利用申請の承認", f"「{user.name}」の利用申請を承認しますか？") == QMessageBox.StandardButton.Yes:
            self._apply(lambda: self._repository.approve_user(user.user_id))

    def _reset_google(self) -> None:
        """選択中のGoogleアカウントを解除し、本人が再申請できる状態にする。"""
        user = self._current_user()
        if user is None or not user.google_subject:
            QMessageBox.information(self, "Google再登録", "Googleアカウントが登録されていません。")
            return
        if self._is_last_manager(user):
            self._warn_last_manager()
            return
        message = (
            f"「{user.name}」とGoogleアカウントの紐づけを解除しますか？\n"
            "本人が同じユーザー名で利用申請し直す必要があります。"
        )
        if QMessageBox.question(self, "Google再登録", message) == QMessageBox.StandardButton.Yes:
            self._apply(lambda: self._repository.reset_google_account(user.user_id))

    def _delete_user(self) -> None:
        """選択中のユーザーを、確認のうえ削除する。"""
        user = self._current_user()
        if user is None:
            return
        if self._is_last_manager(user):
            self._warn_last_manager()
            return
        if self._confirm_delete(user.name):
            self._apply(
                lambda: self._repository.delete_user(user.user_id),
                "取引か勤怠の記録があるユーザーは削除できません。\n"
                "選択肢から外すには、編集で「有効」を外してください。",
            )

    def _is_last_manager(self, user: User) -> bool:
        """管理者メニューを開ける唯一のユーザーかどうかを返す。"""
        return user.can_manage and not any(other.can_manage for other in self._users if other.user_id != user.user_id)

    def _warn_last_manager(self) -> None:
        """管理者メニューを開けるユーザーがいなくなるため、変更できないことを表示する。"""
        QMessageBox.warning(
            self,
            "保存できません",
            f"管理画面を開けるユーザーがいなくなるため、変更できません。\n"
            f"先に、別のユーザーをRank{ADMIN_MIN_RANK}以上にしてください。",
        )


class RsSettingsPage(QWidget):
    """プラグインの表示・コピー設定を変更する画面。変更はその場で保存する。"""

    settings_changed = Signal()

    def __init__(
        self, settings_repository: RsSettingsRepository, parent: QWidget | None = None
    ) -> None:
        """初期化。"""
        super().__init__(parent)
        self._settings_repository = settings_repository

        self._format_combo = QComboBox()
        for copy_format, label in _COPY_FORMAT_LABELS.items():
            self._format_combo.addItem(label, copy_format.value)
        self._format_combo.setCurrentIndex(self._format_combo.findData(settings_repository.settings.copy_format.value))
        self._format_combo.currentIndexChanged.connect(self._save_copy_format)

        self._amount_display_combo = QComboBox()
        for amount_display, label in _AMOUNT_DISPLAY_LABELS.items():
            self._amount_display_combo.addItem(label, amount_display.value)
        self._amount_display_combo.setCurrentIndex(
            self._amount_display_combo.findData(settings_repository.settings.amount_display.value)
        )
        self._amount_display_combo.currentIndexChanged.connect(self._save_amount_display)

        form = QFormLayout()
        form.setSpacing(10)
        form.addRow("合計額のコピーの形式", self._format_combo)
        form.addRow("金額の表示", self._amount_display_combo)

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.addLayout(form)
        layout.addStretch(1)

    # ====================
    # Private
    # ====================
    def _save_copy_format(self) -> None:
        """選択したコピーの形式を保存する。失敗した場合は理由を表示する（変更は、アプリの起動中は有効なまま）。"""
        try:
            self._settings_repository.save_copy_format(CopyFormat(self._format_combo.currentData()))
        except OSError as e:
            logger.exception("設定を保存できませんでした")
            QMessageBox.warning(self, "保存できません", f"設定を保存できませんでした。\n{e}")

    def _save_amount_display(self) -> None:
        """金額表示を保存し、ユーザー画面へ即時反映する。"""
        try:
            self._settings_repository.save_amount_display(AmountDisplay(self._amount_display_combo.currentData()))
            self.settings_changed.emit()
        except OSError as e:
            logger.exception("設定を保存できませんでした")
            QMessageBox.warning(self, "保存できません", f"設定を保存できませんでした。\n{e}")


def _format_price_summary(prices: Sequence[ItemPrice]) -> str:
    """価格選択肢を品目一覧向けの短い文字列にする。"""
    if len(prices) == 1:
        return format_yen(prices[0].price)
    return " / ".join(
        f"{price.name}: {format_yen(price.price)}" if price.name else format_yen(price.price) for price in prices
    )


def _moved(ids: Sequence[str], index: int, offset: int) -> list[str] | None:
    """`index`番目の要素を`offset`の分だけ動かした並びを返す。動かせない場合は`None`。"""
    target = index + offset
    if not (0 <= index < len(ids) and 0 <= target < len(ids)):
        return None
    moved = list(ids)
    moved.insert(target, moved.pop(index))
    return moved


def _active_label(is_active: bool) -> str:
    """有効・無効の表示用の文字を返す。"""
    return "有効" if is_active else "無効"


def _auth_label(user: User) -> str:
    """ユーザー一覧へ表示する認証状態を返す。"""
    if user.auth_state is AuthState.PENDING:
        return f"承認待ち: {user.google_email}"
    return f"承認済み: {user.google_email}" if user.google_subject else "Google未登録"


def _duplicated_message(draft: UserDraft) -> str:
    """同じ名前のユーザーが既にいる場合に表示する文を返す。"""
    return f"「{draft.name}」は既に登録されています。"
