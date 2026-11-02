"""備忘録（メモ辞書）画面本体。
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .dialogs import ExportNotesDialog
from .export_import import (
    ImportFileError,
    default_export_file_name,
    export_notes,
    merge_imported_notes,
    read_import_file,
)
from .flow_layout import FlowLayout
from .models import DictionaryNote
from .repository import DictionaryNoteRepository
from .widgets import NoteTextEdit, TagEditor, TagToggleButton

logger = logging.getLogger(__name__)

_AUTOSAVE_DELAY_MS = 600
_EXPORT_FILE_FILTER = "JSON (*.json)"


class _NoteDetailPanel(QWidget):
    """選択中メモを直接編集できる詳細パネル（名前・タグ・本文 + 削除）。"""

    changed = Signal()
    delete_requested = Signal()
    tag_delete_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self._populating = False

        self._name_edit = QLineEdit()
        self._name_edit.setStyleSheet("font-weight: 700; font-size: 15px;")
        self._name_edit.textChanged.connect(self._emit_changed)

        delete_button = QPushButton("削除")
        delete_button.setProperty("danger", True)
        delete_button.setFixedHeight(26)
        delete_button.clicked.connect(lambda: self.delete_requested.emit())

        header = QHBoxLayout()
        header.addWidget(self._name_edit, 1)
        header.addWidget(delete_button)

        self._tag_editor = TagEditor()
        self._tag_editor.changed.connect(self._emit_changed)
        self._tag_editor.tag_delete_requested.connect(self.tag_delete_requested)

        self._body_edit = NoteTextEdit()
        self._body_edit.textChanged.connect(self._emit_changed)

        self._content_widget = QWidget()
        content_layout = QVBoxLayout(self._content_widget)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(10)
        content_layout.addLayout(header)
        content_layout.addWidget(self._tag_editor)
        content_layout.addWidget(self._body_edit, 1)

        self._placeholder_label = QLabel("メモを選択してください")
        self._placeholder_label.setProperty("dim", True)
        self._placeholder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._placeholder_label)
        layout.addWidget(self._content_widget)

        self.clear()

    # ====================
    # Public
    # ====================
    def show_note(self, note: DictionaryNote, existing_tags: list[str]) -> None:
        """指定メモの内容を編集可能な状態で表示する。"""
        self._populating = True
        self._name_edit.setText(note.name)
        self._body_edit.setPlainText(note.body)
        self._tag_editor.set_tags(existing_tags, note.tags)
        self._populating = False

        self._placeholder_label.setVisible(False)
        self._content_widget.setVisible(True)

    def clear(self) -> None:
        """選択なし状態にする。"""
        self._populating = True
        self._name_edit.clear()
        self._body_edit.clear()
        self._tag_editor.set_tags([], [])
        self._populating = False

        self._placeholder_label.setVisible(True)
        self._content_widget.setVisible(False)

    def focus_name_for_rename(self) -> None:
        """メモ名入力欄にフォーカスし、全選択する（新規作成直後の改名用）。"""
        self._name_edit.setFocus()
        self._name_edit.selectAll()

    def current_name(self) -> str:
        """現在入力されているメモ名を返す。"""
        return self._name_edit.text()

    def current_body(self) -> str:
        """現在入力されている本文を返す。"""
        return self._body_edit.toPlainText()

    def current_tags(self) -> list[str]:
        """現在選択されているタグ一覧を返す。"""
        return self._tag_editor.selected_tags()

    # ====================
    # Private
    # ====================
    def _emit_changed(self) -> None:
        if not self._populating:
            self.changed.emit()


class DictionaryTab(QWidget):
    """メモ辞書画面（タイトル一覧 + 直接編集可能な詳細パネル。タグ絞り込みはボタンで開閉）。"""

    def __init__(self, repository: DictionaryNoteRepository, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            repository: メモ辞書の永続化に使うリポジトリ。
        """
        super().__init__(parent)
        self._repository = repository
        self._notes: list[DictionaryNote] = []
        self._tag_buttons: dict[str, TagToggleButton] = {}
        self._active_note_id: str | None = None

        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(_AUTOSAVE_DELAY_MS)
        self._autosave_timer.timeout.connect(self._save_active_note)

        toolbar = self._make_toolbar()
        self._tag_filter_panel = self._make_tag_filter_panel()
        self._tag_filter_panel.setVisible(False)
        splitter = self._make_splitter()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(toolbar)
        layout.addWidget(self._tag_filter_panel)
        layout.addWidget(splitter, 1)

        self.reload()

    # ====================
    # Public
    # ====================
    def reload(self) -> None:
        """リポジトリから読み直し、ツールバー・タグ一覧・タイトル一覧を更新する。"""
        self._notes = self._repository.load_all()
        self._status_label.setText(f"ENTRIES: {len(self._notes)}")
        self._update_tag_list()
        self._refresh_list()

    def flush_pending_changes(self) -> None:
        """自動保存の待機中の編集内容があれば、待たずに即座に保存する（プラグインの破棄前に呼ばれる）。"""
        self._flush_pending_save()

    # ====================
    # Private
    # ====================
    def _make_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("toolBar")
        bar.setFixedHeight(44)

        add_button = QPushButton("+  新規登録")
        add_button.setProperty("primary", True)
        add_button.setFixedHeight(28)
        add_button.clicked.connect(self._on_add_clicked)

        self._tag_filter_button = QPushButton("タグで絞り込み ▾")
        self._tag_filter_button.setCheckable(True)
        self._tag_filter_button.setFixedHeight(28)
        self._tag_filter_button.toggled.connect(self._on_tag_filter_toggled)

        # 使用頻度の低いエクスポート・インポートは、ツールバーが窮屈にならないようメニューにまとめる
        self._more_button = QPushButton("☰")
        self._more_button.setFixedHeight(28)
        self._more_button.setToolTip("エクスポート・インポート")
        self._more_button.clicked.connect(self._show_more_menu)

        self._status_label = QLabel()
        self._status_label.setProperty("dim", True)
        self._status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)
        layout.addWidget(add_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._tag_filter_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        layout.addWidget(self._status_label, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._more_button, 0, Qt.AlignmentFlag.AlignVCenter)
        return bar

    def _show_more_menu(self) -> None:
        """エクスポート・インポートをまとめたメニューを、右端を揃えてボタンの直下に表示する。"""
        menu = self._make_more_menu()
        button = self._more_button
        menu.exec(button.mapToGlobal(QPoint(button.width() - menu.sizeHint().width(), button.height())))

    def _make_more_menu(self) -> QMenu:
        """ツールバー右端のボタンから開く、エクスポート・インポートのメニューを作る。"""
        menu = QMenu(self)
        menu.addAction("エクスポート...", self._on_export_clicked)
        menu.addAction("インポート...", self._on_import_clicked)
        return menu

    def _make_tag_filter_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("toolBar")

        self._tag_container = QWidget()
        self._tag_flow = FlowLayout(self._tag_container, spacing=6)

        tag_scroll = QScrollArea()
        tag_scroll.setWidgetResizable(True)
        tag_scroll.setFrameShape(QFrame.Shape.NoFrame)
        tag_scroll.setFixedHeight(48)
        tag_scroll.setWidget(self._tag_container)

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.addWidget(tag_scroll)
        return panel

    def _on_tag_filter_toggled(self, checked: bool) -> None:
        self._tag_filter_panel.setVisible(checked)
        self._tag_filter_button.setText(f"タグで絞り込み {'▴' if checked else '▾'}")

    def _make_splitter(self) -> QSplitter:
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("メモ名・タグで検索")
        self._search_edit.textChanged.connect(self._refresh_list)

        self._title_list = QListWidget()
        self._title_list.itemSelectionChanged.connect(self._on_selection_changed)

        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(12, 12, 8, 12)
        left_layout.setSpacing(8)
        left_layout.addWidget(self._search_edit)
        left_layout.addWidget(self._title_list, 1)

        self._detail_panel = _NoteDetailPanel()
        self._detail_panel.changed.connect(self._on_detail_changed)
        self._detail_panel.delete_requested.connect(self._on_delete_clicked)
        self._detail_panel.tag_delete_requested.connect(self._on_tag_delete_requested)

        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(8, 12, 12, 12)
        right_layout.addWidget(self._detail_panel)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(4)
        splitter.addWidget(left_panel)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([260, 640])
        return splitter

    def _update_tag_list(self) -> None:
        checked_tags = self._selected_filter_tags()
        while self._tag_flow.count():
            item = self._tag_flow.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        self._tag_buttons = {}

        for tag in self._existing_tags():
            button = TagToggleButton(tag)
            button.setChecked(tag in checked_tags)
            button.toggled.connect(self._refresh_list)
            self._tag_flow.addWidget(button)
            self._tag_buttons[tag] = button

    def _selected_filter_tags(self) -> set[str]:
        return {tag for tag, button in self._tag_buttons.items() if button.isChecked()}

    def _refresh_list(self) -> None:
        keyword = self._search_edit.text().strip().lower()
        selected_tags = self._selected_filter_tags()

        matching_notes = sorted(
            (note for note in self._notes if self._matches(note, keyword, selected_tags)),
            key=lambda note: note.name,
        )

        self._title_list.blockSignals(True)
        self._title_list.clear()
        selected_row = None
        for note in matching_notes:
            item = QListWidgetItem(note.name or "(無題)")
            item.setData(Qt.ItemDataRole.UserRole, note.id)
            self._title_list.addItem(item)
            if note.id == self._active_note_id:
                selected_row = self._title_list.count() - 1
        self._title_list.blockSignals(False)

        if selected_row is not None:
            self._title_list.setCurrentRow(selected_row)
        else:
            self._active_note_id = None
            self._detail_panel.clear()

    def _matches(self, note: DictionaryNote, keyword: str, selected_tags: set[str]) -> bool:
        if selected_tags and not selected_tags.issubset(set(note.tags)):
            return False
        return note.matches_keyword(keyword)

    def _existing_tags(self) -> list[str]:
        return sorted({tag for note in self._notes for tag in note.tags})

    def _find_note(self, note_id: str) -> DictionaryNote | None:
        return next((note for note in self._notes if note.id == note_id), None)

    def _on_add_clicked(self) -> None:
        self._flush_pending_save()
        note = DictionaryNote(name="新規メモ")
        self._repository.add(note)
        self.reload()
        self._select_note(note.id)
        self._detail_panel.focus_name_for_rename()

    def _select_note(self, note_id: str) -> None:
        for row in range(self._title_list.count()):
            item = self._title_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == note_id:
                self._title_list.setCurrentRow(row)
                return

    def _on_selection_changed(self) -> None:
        items = self._title_list.selectedItems()
        if not items:
            self._flush_pending_save()
            self._active_note_id = None
            self._detail_panel.clear()
            return

        note_id = items[0].data(Qt.ItemDataRole.UserRole)
        if note_id == self._active_note_id:
            # 自動保存後の並べ替えによる再選択。詳細パネルは触らずカーソル位置を保つ。
            return

        self._flush_pending_save()
        note = self._find_note(note_id)
        if note is None:
            return
        self._active_note_id = note_id
        self._detail_panel.show_note(note, self._existing_tags())

    def _on_detail_changed(self) -> None:
        self._autosave_timer.start()

    def _flush_pending_save(self) -> None:
        """保留中の自動保存タイマーがあれば、待たずに即座に保存する。"""
        if not self._autosave_timer.isActive():
            return
        self._autosave_timer.stop()
        self._save_active_note()

    def _save_active_note(self) -> None:
        if self._active_note_id is None:
            return
        note = self._find_note(self._active_note_id)
        if note is None:
            return

        tags_before = self._existing_tags()
        note.name = self._detail_panel.current_name()
        note.body = self._detail_panel.current_body()
        note.tags = self._detail_panel.current_tags()
        self._repository.update(note)

        if self._existing_tags() != tags_before:
            self._update_tag_list()
        self._refresh_list()

    def _on_delete_clicked(self) -> None:
        if self._active_note_id is None:
            return
        note = self._find_note(self._active_note_id)
        if note is None:
            note_name = "このメモ"
        else:
            note_name = note.name or "(無題)"
        answer = QMessageBox.question(
            self,
            "メモの削除",
            f"「{note_name}」を削除しますか？\nこの操作は取り消せません。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self._autosave_timer.stop()
        self._repository.delete(self._active_note_id)
        self._active_note_id = None
        self.reload()

    def _on_tag_delete_requested(self, tag: str) -> None:
        """指定タグを全メモから完全に削除する（付与しているメモがない場合は何もしない）。"""
        affected_ids = {note.id for note in self._notes if tag in note.tags}
        if not affected_ids:
            return
        for existing_note in self._notes:
            if tag in existing_note.tags:
                existing_note.tags = [t for t in existing_note.tags if t != tag]
                self._repository.update(existing_note)

        self.reload()
        if self._active_note_id in affected_ids:
            self._redisplay_active_note()

    def _redisplay_active_note(self) -> None:
        """選択中メモの内容を詳細パネルに表示し直す（再読み込みで選択中メモの内容が変わった場合用）。

        再読み込み後の再選択では詳細パネルを更新しない（`_on_selection_changed`参照）ため、明示的に呼ぶ。
        """
        if self._active_note_id is None:
            return
        note = self._find_note(self._active_note_id)
        if note is not None:
            self._detail_panel.show_note(note, self._existing_tags())

    def _on_export_clicked(self) -> None:
        """選択ダイアログでチェックを付けたメモを、JSONファイルにエクスポートする。

        ダイアログでは、開いているメモに最初からチェックを付けておく。
        """
        self._flush_pending_save()
        if not self._notes:
            QMessageBox.information(self, "メモのエクスポート", "エクスポートするメモがありません。")
            return

        checked_note_ids = {self._active_note_id} if self._active_note_id is not None else set()
        dialog = ExportNotesDialog(self._notes, checked_note_ids, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        selected_ids = set(dialog.checked_note_ids())
        notes = [note for note in self._notes if note.id in selected_ids]

        path, _ = QFileDialog.getSaveFileName(
            self, "メモのエクスポート", default_export_file_name(notes), _EXPORT_FILE_FILTER
        )
        if not path:
            return
        try:
            export_notes(Path(path), notes)
        except OSError as e:
            logger.warning(f"メモのエクスポートに失敗しました: {path}", exc_info=True)
            QMessageBox.warning(self, "エクスポートエラー", f"エクスポートに失敗しました。\n{e}")
            return
        QMessageBox.information(self, "メモのエクスポート", f"{len(notes)}件のメモをエクスポートしました。")

    def _on_import_clicked(self) -> None:
        """JSONファイルからメモをインポートする。同名のメモがある場合は、確認のうえで上書きする。"""
        self._flush_pending_save()
        path, _ = QFileDialog.getOpenFileName(self, "メモのインポート", "", _EXPORT_FILE_FILTER)
        if not path:
            return
        try:
            entries = read_import_file(Path(path))
        except ImportFileError as e:
            logger.warning(f"メモのインポートに失敗しました: {path}", exc_info=True)
            QMessageBox.warning(self, "インポートエラー", str(e))
            return

        result = merge_imported_notes(self._repository.load_all(), entries)
        if result.added_count == 0 and result.overwritten_count == 0:
            QMessageBox.warning(self, "インポートエラー", "インポートできるメモがありません。")
            return

        summary = f"新規追加: {result.added_count}件\n上書き: {result.overwritten_count}件"
        if result.skipped_count:
            summary += f"\nスキップ（形式が不正）: {result.skipped_count}件"
        if result.overwritten_count:
            summary += "\n\n同名のメモは本文・タグが上書きされます。この操作は取り消せません。"
        answer = QMessageBox.question(
            self,
            "メモのインポート",
            f"{summary}\n\nインポートしますか？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self._repository.save_all(result.notes)
        self.reload()
        self._redisplay_active_note()
