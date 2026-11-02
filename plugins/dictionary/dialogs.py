"""備忘録画面から開くダイアログ。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from main.ui import ACCENT, BORDER, BORDER_HOVER, INPUT_BG

from .models import DictionaryNote

STYLESHEET = f"""
/* --- エクスポートするメモの選択一覧: 未チェックでもチェックボックスの枠が見えるようにする --- */
QListWidget#exportNoteList::item {{
    padding: 4px 2px;
}}
QListWidget#exportNoteList::indicator {{
    width: 10px;
    height: 10px;
    border: 2px solid {BORDER};
    background-color: {INPUT_BG};
}}
QListWidget#exportNoteList::indicator:hover {{
    border-color: {BORDER_HOVER};
}}
QListWidget#exportNoteList::indicator:checked {{
    border-color: {ACCENT};
    background-color: {ACCENT};
}}
"""
"""このファイルのダイアログ向けに、アプリケーション全体のスタイルシートへ追加する指定。"""


class ExportNotesDialog(QDialog):
    """エクスポートするメモを選ぶダイアログ（チェックを付けたメモがエクスポート対象）。"""

    def __init__(self, notes: list[DictionaryNote], checked_note_ids: set[str], parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            notes: 一覧に並べるメモ（メモ名順に表示する）。
            checked_note_ids: 最初からチェックを付けておくメモのid。
        """
        super().__init__(parent)
        self.setWindowTitle("メモのエクスポート")
        self.resize(360, 420)
        self._notes_by_id = {note.id: note for note in notes}

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("メモ名・タグで絞り込み")
        self._search_edit.textChanged.connect(self._apply_filter)

        self._note_list = QListWidget()
        self._note_list.setObjectName("exportNoteList")
        for note in sorted(notes, key=lambda note: note.name):
            item = QListWidgetItem(note.name or "(無題)")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if note.id in checked_note_ids else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, note.id)
            self._note_list.addItem(item)
        self._note_list.itemChanged.connect(self._update_checked_count)

        select_all_button = QPushButton("すべて選択")
        select_all_button.clicked.connect(lambda: self._set_visible_check_state(Qt.CheckState.Checked))
        clear_button = QPushButton("すべて解除")
        clear_button.clicked.connect(lambda: self._set_visible_check_state(Qt.CheckState.Unchecked))

        self._count_label = QLabel()
        self._count_label.setProperty("dim", True)

        selection_row = QHBoxLayout()
        selection_row.addWidget(select_all_button)
        selection_row.addWidget(clear_button)
        selection_row.addStretch(1)
        selection_row.addWidget(self._count_label)

        self._button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._button_box.button(QDialogButtonBox.StandardButton.Ok).setText("エクスポート")
        self._button_box.button(QDialogButtonBox.StandardButton.Cancel).setText("キャンセル")
        self._button_box.accepted.connect(self.accept)
        self._button_box.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(QLabel("エクスポートするメモにチェックを付けてください。"))
        layout.addWidget(self._search_edit)
        layout.addWidget(self._note_list, 1)
        layout.addLayout(selection_row)
        layout.addWidget(self._button_box)

        self._update_checked_count()

    # ====================
    # Public
    # ====================
    def checked_note_ids(self) -> list[str]:
        """チェックが付いているメモのidを、一覧の表示順で返す（絞り込みで隠れているものも含む）。"""
        return [
            item.data(Qt.ItemDataRole.UserRole) for item in self._items() if item.checkState() == Qt.CheckState.Checked
        ]

    # ====================
    # Private
    # ====================
    def _items(self) -> list[QListWidgetItem]:
        """一覧の全項目を返す。"""
        return [self._note_list.item(row) for row in range(self._note_list.count())]

    def _apply_filter(self, keyword: str) -> None:
        """キーワードに一致しないメモを一覧から隠す（チェック状態はそのまま保つ）。"""
        for item in self._items():
            note = self._notes_by_id[item.data(Qt.ItemDataRole.UserRole)]
            item.setHidden(not note.matches_keyword(keyword))

    def _set_visible_check_state(self, state: Qt.CheckState) -> None:
        """絞り込みで表示中のメモすべてのチェック状態を変える。"""
        for item in self._items():
            if not item.isHidden():
                item.setCheckState(state)

    def _update_checked_count(self) -> None:
        """選択件数の表示を更新し、1件も選ばれていなければエクスポートできないようにする。"""
        count = len(self.checked_note_ids())
        self._count_label.setText(f"{count}件選択中")
        self._button_box.button(QDialogButtonBox.StandardButton.Ok).setEnabled(count > 0)
