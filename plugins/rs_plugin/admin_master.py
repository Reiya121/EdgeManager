"""管理者メニューの「品目・タブ」「ユーザー」「設定」の画面。共有の欄は`admin_sync`にある"""

from __future__ import annotations

from collections.abc import Sequence
import logging

from PySide6.QtCore import Qt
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
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .admin_common import PANEL_GAP, RsAdminPage, RsFormDialog, make_button_row
from .admin_sync import RsSyncSection
from .calculation import format_yen
from .constants import ADMIN_MIN_RANK, MAX_AMOUNT_DIGITS, MAX_ITEM_COLUMNS, MAX_RANK
from .models import CopyFormat, InputType, Item, ItemDraft, ItemTab, User, UserDraft
from .repository import RsRepository
from .settings import RsSettingsRepository
from .sync_service import RsSyncService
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
        self._price_edit = RsNumberEdit(MAX_AMOUNT_DIGITS)
        self._price_edit.set_value(item.price if item else 0)

        self._input_type_combo = QComboBox()
        for input_type, label in _INPUT_TYPE_LABELS.items():
            self._input_type_combo.addItem(label, input_type.value)
        if item is not None:
            self._input_type_combo.setCurrentIndex(self._input_type_combo.findData(item.input_type.value))

        self._tab_combo = QComboBox()
        for tab in tabs:
            self._tab_combo.addItem(tab.name, tab.tab_id)
        self._tab_combo.setCurrentIndex(self._tab_combo.findData(tab_id))

        self._active_check.setChecked(item.is_active if item else True)

        self._form.addRow("単価（円）", self._price_edit)
        self._form.addRow("入力形式", self._input_type_combo)
        self._form.addRow("品目タブ", self._tab_combo)
        self._form.addRow("", self._active_check)

    # ====================
    # Public
    # ====================
    def draft(self) -> ItemDraft:
        """入力された内容を返す。"""
        return ItemDraft(
            tab_id=self._tab_combo.currentData(),
            name=self._name(),
            price=self._price_edit.value(),
            input_type=InputType(self._input_type_combo.currentData()),
            is_active=self._active_check.isChecked(),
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
            row = QListWidgetItem(tab.name)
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

        columns_row = QHBoxLayout()
        columns_row.setSpacing(8)
        columns_row.addWidget(QLabel("品目の列数"))
        columns_row.addWidget(self._columns_combo, 1)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, PANEL_GAP, 0)
        layout.addLayout(make_button_row([("＋ 追加", self._add_tab), ("名称変更", self._rename_tab)]))
        layout.addWidget(self._tab_list, 1)
        layout.addLayout(columns_row)
        layout.addLayout(
            make_button_row(
                [("↑", lambda: self._move_tab(-1)), ("↓", lambda: self._move_tab(1))], on_delete=self._delete_tab
            )
        )
        return panel

    def _make_item_panel(self) -> QWidget:
        """選択したタブの品目の表と、その操作ボタンを作る。"""
        # ↑↓で決める並び順がユーザー画面の並びになるため、見た目だけの並べ替えはできないようにする
        self._item_table = RsTable(["品目名", "単価", "入力形式", "状態"], is_sortable=False)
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
        self._item_table.set_rows(
            [
                (
                    item.item_id,
                    [
                        item.name,
                        format_yen(item.price),
                        _INPUT_TYPE_LABELS[item.input_type],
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
        self._table = RsTable(["名前", "Rank", "状態"])
        self._table.cellDoubleClicked.connect(self._edit_user)

        layout = QVBoxLayout(self)
        layout.addLayout(
            make_button_row([("＋ 追加", self._add_user), ("編集", self._edit_user)], on_delete=self._delete_user)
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
                (user.user_id, [user.name, str(user.rank), _active_label(user.is_active)], user.is_active)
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
    """プラグインの設定と、複数のPCでの共有を変更する画面。変更はその場で保存する。"""

    def __init__(
        self, settings_repository: RsSettingsRepository, sync_service: RsSyncService, parent: QWidget | None = None
    ) -> None:
        """初期化。"""
        super().__init__(parent)
        self._settings_repository = settings_repository

        self._format_combo = QComboBox()
        for copy_format, label in _COPY_FORMAT_LABELS.items():
            self._format_combo.addItem(label, copy_format.value)
        self._format_combo.setCurrentIndex(self._format_combo.findData(settings_repository.settings.copy_format.value))
        self._format_combo.currentIndexChanged.connect(self._save_copy_format)

        form = QFormLayout()
        form.setSpacing(10)
        form.addRow("合計額のコピーの形式", self._format_combo)

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.addLayout(form)
        self._sync_section = RsSyncSection(sync_service)
        layout.addWidget(self._sync_section)
        layout.addStretch(1)

    def connect_google(self) -> None:
        """共有欄で Google ログインを始める。"""
        self._sync_section.connect_google()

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


def _duplicated_message(draft: UserDraft) -> str:
    """同じ名前のユーザーが既にいる場合に表示する文を返す。"""
    return f"「{draft.name}」は既に登録されています。"
