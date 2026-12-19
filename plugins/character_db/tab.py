"""キャラクターDBの画面本体（ツールバー・キャラクター一覧・編集フォームと、ファイルの読み書き）。

編集内容はファイルへは自動で書き込まず、「保存」で書き込む。保存していない編集内容は、下書きとして
プラグインのデータフォルダへ自動で残し、アプリを終了・プラグインを無効化しても次回に復元する。
"""

from __future__ import annotations

from collections.abc import Callable
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QMimeData, QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QDesktopServices,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QGuiApplication,
    QKeySequence,
    QResizeEvent,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .characters import (
    Character,
    duplicate_character,
    entry_label,
    find_warnings,
    matches_keyword,
    new_character,
)
from .constants import (
    DEFAULT_FILE_NAME,
    DRAFT_SAVE_DELAY_MS,
    LIST_PANEL_WIDTH,
    MESSAGE_DURATION_MS,
    SOURCE_FILE_FILTER,
    VERTICAL_LAYOUT_MAX_WIDTH,
)
from .document import CharacterDocument, DocumentError, decode_document, parse_document
from .editor import CharacterDbEditor
from .models import CharacterDbDraft
from .repository import CharacterDbRepository
from .source_file import content_hash, write_atomically
from .widgets import CharacterDbElidedLabel, CharacterDbSearchEdit

logger = logging.getLogger(__name__)

_PAGE_NO_DOCUMENT = 0
_PAGE_NO_SELECTION = 1
_PAGE_EDITOR = 2


def _accept_as_copy(event: QDropEvent) -> bool:
    """ドロップを「コピー」として受け付ける。コピーできないドラッグなら受け付けない。

    エクスプローラーからのドラッグを「移動」として受け付けると、ドロップ後にエクスプローラーが元の
    ファイルを削除することがあるため、ドラッグ元が何を提案していても必ずコピーにする。
    """
    if not event.possibleActions() & Qt.DropAction.CopyAction:
        event.ignore()
        return False
    event.setDropAction(Qt.DropAction.CopyAction)
    event.accept()
    return True


def _dropped_file(mime: QMimeData) -> Path | None:
    """ドラッグ中のデータがローカルのファイル1つなら、そのパスを返す。"""
    if not mime.hasUrls():
        return None
    paths = [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]
    if len(paths) != 1 or not paths[0].is_file():
        return None
    return paths[0]


class CharacterDbTab(QWidget):
    """左（狭いときは上）にキャラクター一覧、右（狭いときは下）に編集フォームを並べた画面。"""

    def __init__(self, repository: CharacterDbRepository, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            repository: 設定と下書きの永続化に使うリポジトリ。
        """
        super().__init__(parent)
        self._repository = repository
        self._settings = repository.load_settings()
        self._document: CharacterDocument | None = None
        self._path: Path | None = None
        """保存先のファイル。クリップボードから読み込んだ・新規作成した場合はNone。"""
        self._base_hash = ""
        """読み込んだ（保存した）ときのファイルの内容のハッシュ値。保存時に、他で変更されていないかを調べる。"""
        self._dirty = False
        """ファイルに保存していない編集があるか。"""
        self._current: Character | None = None
        """編集フォームに表示中のキャラクター。"""
        self._loaded = False
        """前回のファイル・下書きを読み込んだか（タブを初めて開いたときに読み込む）。"""
        self._pending_drop: Path | None = None

        self._draft_timer = QTimer(self)
        self._draft_timer.setSingleShot(True)
        self._draft_timer.setInterval(DRAFT_SAVE_DELAY_MS)
        self._draft_timer.timeout.connect(self._save_draft)

        self._message_timer = QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.setInterval(MESSAGE_DURATION_MS)
        self._message_timer.timeout.connect(self._update_status)

        # ドロップの処理中にダイアログ（保存の確認等）を出さないよう、開くのはドロップが終わってからにする
        self._drop_timer = QTimer(self)
        self._drop_timer.setSingleShot(True)
        self._drop_timer.setInterval(0)
        self._drop_timer.timeout.connect(self._open_pending_drop)

        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.setChildrenCollapsible(False)
        self._splitter.setHandleWidth(4)
        self._splitter.addWidget(self._make_list_panel())
        self._splitter.addWidget(self._make_right_panel())
        self._splitter.setStretchFactor(0, 0)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([LIST_PANEL_WIDTH, 900])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._make_toolbar())
        layout.addWidget(self._splitter, 1)

        self.setAcceptDrops(True)
        shortcuts: tuple[tuple[QKeySequence.StandardKey, Callable[[], Any]], ...] = (
            (QKeySequence.StandardKey.Save, self._save),
            (QKeySequence.StandardKey.Find, self._focus_search),
        )
        for key, slot in shortcuts:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)

        self._update_status()
        self._update_actions()

    # ====================
    # Public
    # ====================
    def flush_pending_changes(self) -> None:
        """下書きの保存を待っている編集内容があれば、待たずに即座に下書きへ保存する。"""
        if not self._draft_timer.isActive():
            return
        self._draft_timer.stop()
        self._save_draft()

    # ====================
    # Override
    # ====================
    def showEvent(self, event: QShowEvent) -> None:
        """タブを初めて開いたときに、前回の下書きか、前回のファイルを読み込む（起動を軽くするため後回しにする）。"""
        super().showEvent(event)
        if self._loaded:
            return
        self._loaded = True
        self._restore_last_session()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """幅が狭いときは一覧を上・フォームを下に、広いときは左右に並べる。"""
        super().resizeEvent(event)
        vertical = event.size().width() < VERTICAL_LAYOUT_MAX_WIDTH
        orientation = Qt.Orientation.Vertical if vertical else Qt.Orientation.Horizontal
        if self._splitter.orientation() == orientation:
            return
        self._splitter.setOrientation(orientation)
        if vertical:
            total = max(1, event.size().height())
            first = total * 2 // 5
        else:
            total = max(1, event.size().width())
            first = min(LIST_PANEL_WIDTH, total // 3)
        self._splitter.setSizes([first, total - first])

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """ファイル1つのドラッグなら受け付ける。"""
        if _dropped_file(event.mimeData()) is None:
            event.ignore()
            return
        _accept_as_copy(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """タブの中を動いている間も、コピーとして受け付け続ける。"""
        if _dropped_file(event.mimeData()) is None:
            event.ignore()
            return
        _accept_as_copy(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """ドロップされたファイルを開く。"""
        path = _dropped_file(event.mimeData())
        if path is None or not _accept_as_copy(event):
            event.ignore()
            return
        self._pending_drop = path
        self._drop_timer.start()

    # ====================
    # Private（画面の組み立て）
    # ====================
    def _make_toolbar(self) -> QWidget:
        """「開く」「保存」を左端に、状態表示とメニューを右端に並べたツールバーを作る（他のプラグインと同じ配置）。"""
        bar = QWidget()
        bar.setObjectName("toolBar")
        bar.setFixedHeight(44)

        open_button = QPushButton("開く")
        open_button.setFixedHeight(28)
        open_button.setToolTip("キャラクターDBのファイル（.js）を開く。タブにファイルをドロップしても開ける")
        open_button.clicked.connect(self._open_with_dialog)

        self._save_button = QPushButton("保存")
        self._save_button.setProperty("primary", True)
        self._save_button.setProperty("characterDbToolButton", True)
        self._save_button.setFixedHeight(28)
        self._save_button.setToolTip("ファイルに保存する（Ctrl+S）")
        self._save_button.clicked.connect(self._save)

        self._status_label = CharacterDbElidedLabel()
        self._status_label.setProperty("dim", True)
        self._status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        # 使用頻度の低い操作は、ツールバーが窮屈にならないようメニューにまとめる
        self._more_button = QPushButton("☰")
        self._more_button.setFixedHeight(28)
        self._more_button.setToolTip("その他の操作")
        self._more_button.clicked.connect(self._show_more_menu)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)
        layout.addWidget(open_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._save_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._status_label, 1)
        layout.addWidget(self._more_button, 0, Qt.AlignmentFlag.AlignVCenter)
        return bar

    def _make_list_panel(self) -> QWidget:
        """検索欄・キャラクター一覧・一覧の操作ボタンを縦に並べたパネルを作る。"""
        self._search_edit = CharacterDbSearchEdit()
        self._search_edit.setPlaceholderText("検索（名前・所属・能力・武器など）")
        self._search_edit.setToolTip("すべての項目から探す（Ctrl+F）。Escで消す")
        self._search_edit.textChanged.connect(self._on_search_changed)

        self._list = QListWidget()
        self._list.currentRowChanged.connect(self._on_current_row_changed)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._show_list_menu)

        self._add_button = self._make_list_button("＋ 追加", "新しいキャラクターを末尾に追加する", self._add_character)
        self._add_button.setProperty("primary", True)
        self._duplicate_button = self._make_list_button(
            "複製", "選択中のキャラクターを複製して、すぐ後ろに入れる", self._duplicate_current
        )
        self._up_button = self._make_list_button("▲", "上へ移動（検索中は使えません）", lambda: self._move_current(-1))
        self._down_button = self._make_list_button("▼", "下へ移動（検索中は使えません）", lambda: self._move_current(1))
        self._delete_button = self._make_list_button("削除", "選択中のキャラクターを削除する", self._delete_current)
        self._delete_button.setProperty("danger", True)

        buttons = QHBoxLayout()
        buttons.setSpacing(4)
        buttons.addWidget(self._add_button)
        buttons.addWidget(self._duplicate_button)
        buttons.addStretch(1)
        buttons.addWidget(self._up_button)
        buttons.addWidget(self._down_button)
        buttons.addWidget(self._delete_button)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 8, 12)
        layout.setSpacing(8)
        layout.addWidget(self._search_edit)
        layout.addWidget(self._list, 1)
        layout.addLayout(buttons)
        return panel

    def _make_list_button(self, text: str, tooltip: str, slot: Callable[[], Any]) -> QPushButton:
        """一覧の操作ボタンを作る。"""
        button = QPushButton(text)
        button.setProperty("characterDbCompact", True)
        button.setToolTip(tooltip)
        button.clicked.connect(slot)
        return button

    def _make_right_panel(self) -> QWidget:
        """ファイル未選択の案内・キャラクター未選択の案内・編集フォームを切り替えるパネルを作る。"""
        open_button = QPushButton("ファイルを開く...")
        open_button.setProperty("primary", True)
        open_button.clicked.connect(self._open_with_dialog)
        paste_button = QPushButton("クリップボードから読み込む")
        paste_button.clicked.connect(self._load_from_clipboard)
        new_button = QPushButton("新規作成")
        new_button.clicked.connect(self._new_document)

        no_document_label = QLabel(
            "キャラクターDBのファイル（const characters = [ ... ]; の形の .js）を開くか、\n"
            "このタブにファイルをドロップしてください。"
        )
        no_document_label.setProperty("dim", True)
        no_document_label.setWordWrap(True)
        no_document_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # 横に並べるとタブの最小幅が広がり、縦長のパネル（画面の左右端）に収まらなくなるため、縦に並べる
        no_document_buttons = QVBoxLayout()
        no_document_buttons.setSpacing(8)
        for button in (open_button, paste_button, new_button):
            no_document_buttons.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)

        no_document_page = QWidget()
        no_document_layout = QVBoxLayout(no_document_page)
        no_document_layout.setContentsMargins(12, 12, 12, 12)
        no_document_layout.setSpacing(12)
        no_document_layout.addStretch(1)
        no_document_layout.addWidget(no_document_label)
        no_document_layout.addLayout(no_document_buttons)
        no_document_layout.addStretch(1)

        no_selection_label = QLabel("左の一覧からキャラクターを選んでください。\n「＋ 追加」で新しく作れます。")
        no_selection_label.setProperty("dim", True)
        no_selection_label.setWordWrap(True)
        no_selection_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._editor = CharacterDbEditor()
        self._editor.changed.connect(self._on_entry_edited)

        self._stack = QStackedWidget()
        self._stack.insertWidget(_PAGE_NO_DOCUMENT, no_document_page)
        self._stack.insertWidget(_PAGE_NO_SELECTION, no_selection_label)
        self._stack.insertWidget(_PAGE_EDITOR, self._editor)
        return self._stack

    def _show_more_menu(self) -> None:
        """その他の操作のメニューを、右端を揃えてボタンの直下に表示する。"""
        has_document = self._document is not None
        has_path = self._path is not None
        menu = QMenu(self)
        menu.addAction("新規作成", self._new_document)
        menu.addAction("開く...", self._open_with_dialog)
        menu.addAction("名前を付けて保存...", self._save_as).setEnabled(has_document)
        menu.addAction("ファイルから読み直す（編集を破棄）", self._reload_from_file).setEnabled(has_path)
        menu.addAction("ファイルの場所をエクスプローラーで開く", self._show_in_explorer).setEnabled(has_path)
        menu.addSeparator()
        menu.addAction("クリップボードから読み込む", self._load_from_clipboard)
        menu.addAction("クリップボードへコピー（ファイル全体）", self._copy_to_clipboard).setEnabled(has_document)
        button = self._more_button
        menu.exec(button.mapToGlobal(QPoint(button.width() - menu.sizeHint().width(), button.height())))

    def _show_list_menu(self, pos: QPoint) -> None:
        """一覧の右クリックメニュー（一覧の下のボタンと同じ操作）を表示する。"""
        if self._document is None:
            return
        item = self._list.itemAt(pos)
        if item is not None:
            self._list.setCurrentItem(item)
        menu = QMenu(self)
        for button, text, slot in (
            (self._add_button, "追加", self._add_character),
            (self._duplicate_button, "複製", self._duplicate_current),
            (self._up_button, "上へ移動", lambda: self._move_current(-1)),
            (self._down_button, "下へ移動", lambda: self._move_current(1)),
            (self._delete_button, "削除", self._delete_current),
        ):
            menu.addAction(text, slot).setEnabled(button.isEnabled())
        menu.exec(self._list.viewport().mapToGlobal(pos))

    # ====================
    # Private（一覧と選択）
    # ====================
    def _entries(self) -> list[Character]:
        """編集中の全キャラクター。ファイルを開いていなければ空。"""
        return self._document.entries if self._document is not None else []

    def _index_of(self, entry: Character | None) -> int:
        """キャラクターの、ファイルでの並び順の位置。見つからなければ-1。"""
        return next((index for index, other in enumerate(self._entries()) if other is entry), -1)

    def _refresh_list(self, select: Character | None) -> None:
        """一覧を作り直し、`select`を選択する（検索で隠れている場合は選択しない）。"""
        entries = self._entries()
        warnings = find_warnings(entries)
        keyword = self._search_edit.text()
        self._list.blockSignals(True)
        self._list.clear()
        for index, entry in enumerate(entries):
            if not matches_keyword(entry, keyword):
                continue
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, index)
            self._decorate_item(item, entry, warnings[index])
            self._list.addItem(item)
            if entry is select:
                self._list.setCurrentItem(item)
        self._list.blockSignals(False)
        self._on_current_row_changed(self._list.currentRow())

    def _refresh_list_labels(self) -> None:
        """一覧の表示（ID・名前・警告の印）とフォームの警告を、今の内容に合わせる。

        入力のたびに呼ぶため、一覧は作り直さない（選択やスクロール位置を保つ）。
        """
        entries = self._entries()
        warnings = find_warnings(entries)
        for row in range(self._list.count()):
            item = self._list.item(row)
            index = item.data(Qt.ItemDataRole.UserRole)
            self._decorate_item(item, entries[index], warnings[index])
        current_index = self._index_of(self._current)
        self._editor.set_warnings(warnings[current_index] if current_index >= 0 else [])

    def _decorate_item(self, item: QListWidgetItem, entry: Character, warnings: list[str]) -> None:
        """一覧の1行の表示を作る。見直した方がよさそうな箇所があれば、印を付けてツールチップで説明する。"""
        label = entry_label(entry)
        item.setText(f"⚠ {label}" if warnings else label)
        item.setToolTip("\n".join(warnings))

    def _on_current_row_changed(self, row: int) -> None:
        """選択したキャラクターをフォームに表示する。"""
        item = self._list.item(row) if row >= 0 else None
        entries = self._entries()
        entry = entries[item.data(Qt.ItemDataRole.UserRole)] if item is not None else None
        if entry is not self._current:
            self._current = entry
            if entry is not None:
                self._editor.set_entry(entry, entries)
        if entry is not None:
            warnings = find_warnings(entries)
            self._editor.set_warnings(warnings[self._index_of(entry)])
        self._update_actions()

    def _on_search_changed(self) -> None:
        """検索語に合うキャラクターだけを一覧に出す。選択中のキャラクターが残っていれば選択したままにする。"""
        self._refresh_list(select=self._current)

    def _focus_search(self) -> None:
        """検索欄にフォーカスを移す。"""
        self._search_edit.setFocus()
        self._search_edit.selectAll()

    def _update_actions(self) -> None:
        """ファイル・選択・検索の状態に合わせて、ボタンの押せる・押せないと右側の表示を切り替える。"""
        has_document = self._document is not None
        index = self._index_of(self._current)
        has_current = index >= 0
        searching = bool(self._search_edit.text().strip())
        self._save_button.setEnabled(has_document)
        self._search_edit.setEnabled(has_document)
        self._add_button.setEnabled(has_document)
        self._duplicate_button.setEnabled(has_current)
        self._delete_button.setEnabled(has_current)
        self._up_button.setEnabled(has_current and not searching and index > 0)
        self._down_button.setEnabled(has_current and not searching and index < len(self._entries()) - 1)
        if not has_document:
            self._stack.setCurrentIndex(_PAGE_NO_DOCUMENT)
        elif has_current:
            self._stack.setCurrentIndex(_PAGE_EDITOR)
        else:
            self._stack.setCurrentIndex(_PAGE_NO_SELECTION)

    # ====================
    # Private（キャラクターの操作）
    # ====================
    def _on_entry_edited(self, _key: str) -> None:
        """フォームでの編集を、一覧の表示と下書きに反映する。"""
        self._mark_dirty()
        self._refresh_list_labels()

    def _add_character(self) -> None:
        """新しいキャラクターを末尾に追加し、名前の入力を始める。"""
        if self._document is None:
            return
        entry = new_character(self._document.entries)
        self._document.entries.append(entry)
        self._insert_done(entry)

    def _duplicate_current(self) -> None:
        """選択中のキャラクターを複製し、すぐ後ろに入れる。"""
        index = self._index_of(self._current)
        if self._document is None or self._current is None or index < 0:
            return
        entry = duplicate_character(self._current, self._document.entries)
        self._document.entries.insert(index + 1, entry)
        self._insert_done(entry)

    def _insert_done(self, entry: Character) -> None:
        """追加・複製したキャラクターを選択して、名前の欄にフォーカスを移す（検索中なら検索を解除する）。"""
        self._search_edit.blockSignals(True)
        self._search_edit.clear()
        self._search_edit.blockSignals(False)
        self._refresh_list(select=entry)
        self._mark_dirty()
        self._editor.focus_name()

    def _move_current(self, delta: int) -> None:
        """選択中のキャラクターを、ファイルでの並び順で`delta`の向きへ1つ動かす。"""
        entries = self._entries()
        index = self._index_of(self._current)
        target = index + delta
        if index < 0 or not 0 <= target < len(entries) or self._search_edit.text().strip():
            return
        entries[index], entries[target] = entries[target], entries[index]
        self._refresh_list(select=self._current)
        self._mark_dirty()

    def _delete_current(self) -> None:
        """選択中のキャラクターを、確認のうえ削除する。"""
        entries = self._entries()
        index = self._index_of(self._current)
        if self._current is None or index < 0:
            return
        answer = QMessageBox.question(
            self,
            "キャラクターの削除",
            f"「{entry_label(self._current)}」を削除しますか？\n（ファイルには「保存」するまで反映されません）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        del entries[index]
        next_entry = entries[min(index, len(entries) - 1)] if entries else None
        self._refresh_list(select=next_entry)
        self._mark_dirty()

    # ====================
    # Private（ファイル）
    # ====================
    def _restore_last_session(self) -> None:
        """前回の下書きがあれば復元し、無ければ前回のファイルを開く。

        タブを開いたときに自動で行うため、失敗してもダイアログは出さず、状態表示で知らせる。
        """
        draft = self._repository.load_draft()
        if draft is not None and self._restore_draft(draft):
            return
        if not self._settings.last_path:
            return
        path = Path(self._settings.last_path)
        if path.is_file():
            self._open_file(path, interactive=False)

    def _restore_draft(self, draft: CharacterDbDraft) -> bool:
        """下書きを、保存していない編集内容として復元する。復元できなければFalse。"""
        try:
            document = parse_document(draft.text)
        except DocumentError:
            logger.warning("キャラクターDBの下書きを読み込めませんでした", exc_info=True)
            return False
        document.newline = draft.newline
        document.bom = draft.bom
        path = Path(draft.path) if draft.path else None
        self._set_document(document, path=path, base_hash=draft.base_hash, dirty=True)
        self._show_message("前回の保存していない編集内容を復元しました")
        return True

    def _open_with_dialog(self) -> None:
        """ファイルを選んで開く。"""
        if not self._confirm_discard():
            return
        path_text, _ = QFileDialog.getOpenFileName(self, "キャラクターDBを開く", self._dialog_dir(), SOURCE_FILE_FILTER)
        if path_text:
            self._open_file(Path(path_text))

    def _open_pending_drop(self) -> None:
        """ドロップされたファイルを開く。"""
        path, self._pending_drop = self._pending_drop, None
        if path is None or not self._confirm_discard():
            return
        self._open_file(path)

    def _open_file(self, path: Path, *, interactive: bool = True, select_id: str | None = None) -> bool:
        """ファイルを開く。

        Args:
            interactive: 失敗やお知らせをダイアログで伝えるか。Falseなら状態表示だけで伝える。
            select_id: 開いた後に選択するキャラクターのID。見つからなければ先頭を選択する。

        Returns:
            開けたか。
        """
        try:
            data = path.read_bytes()
            document = decode_document(data)
        except OSError as e:
            logger.warning(f"キャラクターDBのファイルを読み込めませんでした: {path}", exc_info=True)
            self._report_error(interactive, "ファイルを読み込めませんでした", f"{path}\n{e}")
            return False
        except DocumentError as e:
            logger.warning(f"キャラクターDBとして読み込めませんでした: {path}", exc_info=True)
            self._report_error(interactive, "キャラクターDBとして読み込めませんでした", f"{path}\n\n{e}")
            return False

        select = next((entry for entry in document.entries if entry.get("id") == select_id), None)
        self._set_document(document, path=path, base_hash=content_hash(data), dirty=False, select=select)
        self._remember_path(path)
        if document.has_inner_comments:
            notice = "配列の中にコメントがあります。保存すると、配列の中のコメントは消えます。"
            if interactive:
                QMessageBox.information(self, "キャラクターDBを開く", notice)
            else:
                self._show_message(notice)
                return True
        self._show_message(f"{path.name} を開きました（{len(document.entries)}件）")
        return True

    def _reload_from_file(self) -> None:
        """編集内容を破棄して、ファイルから読み直す（選択中のキャラクターは選択したままにする）。"""
        if self._path is None:
            return
        if self._dirty:
            answer = QMessageBox.question(
                self,
                "ファイルから読み直す",
                "保存していない編集内容を破棄して、ファイルから読み直しますか？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        current_id = self._current.get("id") if self._current is not None else None
        self._open_file(self._path, select_id=current_id if isinstance(current_id, str) else None)

    def _new_document(self) -> None:
        """空のキャラクターDBを新しく作る（保存先は最初の保存時に選ぶ）。"""
        if not self._confirm_discard():
            return
        self._set_document(CharacterDocument(), path=None, base_hash="", dirty=True)
        self._show_message("新しいキャラクターDBを作りました。「＋ 追加」でキャラクターを追加できます")

    def _load_from_clipboard(self) -> None:
        """クリップボードのテキストを、キャラクターDBとして読み込む（保存先は最初の保存時に選ぶ）。"""
        if not self._confirm_discard():
            return
        text = QGuiApplication.clipboard().text()
        if not text.strip():
            QMessageBox.information(self, "クリップボードから読み込む", "クリップボードにテキストがありません。")
            return
        try:
            document = parse_document(text)
        except DocumentError as e:
            logger.info(f"クリップボードの内容をキャラクターDBとして読み込めませんでした: {e}")
            QMessageBox.warning(self, "クリップボードから読み込む", str(e))
            return
        self._set_document(document, path=None, base_hash="", dirty=True)
        self._show_message(f"クリップボードから読み込みました（{len(document.entries)}件）")

    def _copy_to_clipboard(self) -> None:
        """編集中のファイル全体のテキストを、クリップボードへコピーする。"""
        if self._document is None:
            return
        QGuiApplication.clipboard().setText(self._document.render_text())
        self._show_message("ファイル全体をクリップボードへコピーしました")

    def _show_in_explorer(self) -> None:
        """保存先のファイルがあるフォルダを、エクスプローラーで開く。"""
        if self._path is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._path.parent)))

    def _save(self) -> bool:
        """ファイルに保存する。保存先が決まっていなければ選ばせる。

        Returns:
            保存できたか。
        """
        if self._document is None:
            return False
        if self._path is None:
            return self._save_as()
        return self._write_to(self._path)

    def _save_as(self) -> bool:
        """保存先を選んで保存する。"""
        if self._document is None:
            return False
        default = str(self._path) if self._path is not None else str(Path(self._dialog_dir()) / DEFAULT_FILE_NAME)
        path_text, _ = QFileDialog.getSaveFileName(self, "名前を付けて保存", default, SOURCE_FILE_FILTER)
        if not path_text:
            return False
        return self._write_to(Path(path_text))

    def _write_to(self, path: Path) -> bool:
        """編集中の内容を`path`に書き込む。開いた後に他で変更されていた場合は、上書きしてよいか確認する。"""
        if self._document is None:
            return False
        try:
            data = self._document.encode()
        except DocumentError as e:
            QMessageBox.warning(self, "保存できませんでした", str(e))
            return False
        if path == self._path and not self._confirm_overwrite_external_change(path):
            return False
        try:
            write_atomically(path, data)
        except OSError as e:
            logger.warning(f"キャラクターDBを保存できませんでした: {path}", exc_info=True)
            QMessageBox.warning(
                self,
                "保存できませんでした",
                f"{path}\n{e}\n\n読み取り専用のファイルや、他のアプリが使用中のファイルには保存できません。",
            )
            return False

        self._path = path
        self._base_hash = content_hash(data)
        self._dirty = False
        self._draft_timer.stop()
        self._discard_draft()
        self._remember_path(path)
        self._show_message(f"{path.name} に保存しました")
        return True

    def _confirm_overwrite_external_change(self, path: Path) -> bool:
        """開いた後にファイルが他で変更されていれば、上書きしてよいか確認する。変更が無ければ確認せずTrue。"""
        if not self._base_hash:
            return True
        try:
            current = path.read_bytes()
        except FileNotFoundError:
            return True
        except OSError:
            # 読めない場合は書き込みも失敗する可能性が高く、その失敗を知らせれば足りる
            logger.warning(f"保存前の確認でファイルを読めませんでした: {path}", exc_info=True)
            return True
        if content_hash(current) == self._base_hash:
            return True
        answer = QMessageBox.question(
            self,
            "ファイルが変更されています",
            f"{path.name} は、開いた後に他のアプリなどで変更されています。\n"
            "上書きすると、その変更は失われます。上書きしますか？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _confirm_discard(self) -> bool:
        """保存していない編集があれば、保存するか破棄するかを確認する。

        Returns:
            続けてよいか（保存した・破棄してよい場合True、キャンセルした・保存できなかった場合False）。
        """
        if self._document is None or not self._dirty:
            return True
        answer = QMessageBox.question(
            self,
            "保存していない変更",
            "保存していない変更があります。保存しますか？",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Save:
            return self._save()
        return answer == QMessageBox.StandardButton.Discard

    def _set_document(
        self,
        document: CharacterDocument,
        *,
        path: Path | None,
        base_hash: str,
        dirty: bool,
        select: Character | None = None,
    ) -> None:
        """編集するキャラクターDBを差し替える。

        Args:
            select: 選択するキャラクター。Noneなら先頭を選択する。
        """
        self._draft_timer.stop()
        self._document = document
        self._path = path
        self._base_hash = base_hash
        self._dirty = dirty
        self._current = None
        self._search_edit.blockSignals(True)
        self._search_edit.clear()
        self._search_edit.blockSignals(False)
        if select is None and document.entries:
            select = document.entries[0]
        self._refresh_list(select=select)
        # 前の下書きが残らないよう、すぐに今の内容へ置き換える（保存済みの内容なら下書きは要らない）
        if dirty:
            self._save_draft()
        else:
            self._discard_draft()
        self._update_status()

    def _dialog_dir(self) -> str:
        """ファイルを選ぶダイアログで最初に開くフォルダ。"""
        if self._path is not None:
            return str(self._path.parent)
        if self._settings.last_path:
            return str(Path(self._settings.last_path).parent)
        return ""

    def _remember_path(self, path: Path) -> None:
        """次にタブを開いたときに読み込むファイルとして覚える。"""
        if self._settings.last_path == str(path):
            return
        self._settings.last_path = str(path)
        try:
            self._repository.save_settings(self._settings)
        except OSError:
            logger.exception("キャラクターDBの設定を保存できませんでした")

    # ====================
    # Private（下書き・状態表示）
    # ====================
    def _mark_dirty(self) -> None:
        """保存していない編集があることにし、少し後に下書きへ保存する。"""
        self._dirty = True
        self._draft_timer.start()
        self._update_status()

    def _save_draft(self) -> None:
        """保存していない編集内容を、下書きとして保存する。"""
        if self._document is None or not self._dirty:
            return
        draft = CharacterDbDraft(
            text=self._document.render_text(),
            path=str(self._path) if self._path is not None else "",
            base_hash=self._base_hash,
            newline=self._document.newline,
            bom=self._document.bom,
        )
        try:
            self._repository.save_draft(draft)
        except OSError:
            logger.exception("キャラクターDBの下書きを保存できませんでした")
            self._show_message("下書きを保存できませんでした（詳細はログ）")

    def _discard_draft(self) -> None:
        """下書きを消す。"""
        try:
            self._repository.clear_draft()
        except OSError:
            logger.exception("キャラクターDBの下書きを消せませんでした")

    def _report_error(self, interactive: bool, title: str, message: str) -> None:
        """失敗を知らせる。`interactive`ならダイアログで、そうでなければ状態表示で知らせる。"""
        if interactive:
            QMessageBox.warning(self, title, message)
        else:
            self._show_message(f"{title}（詳細はログ）")

    def _show_message(self, message: str) -> None:
        """操作結果のメッセージを、一定時間だけ状態表示に出す。"""
        self._status_label.setText(message)
        self._status_label.setToolTip(message)
        self._message_timer.start()

    def _update_status(self) -> None:
        """状態表示を、ファイル名・件数・保存していない編集の有無に戻す。"""
        if self._message_timer.isActive():
            # メッセージの表示中は上書きしない（表示時間が過ぎたらここが呼ばれて戻る）
            return
        if self._document is None:
            text = "ファイル未選択"
            tooltip = ""
        else:
            name = self._path.name if self._path is not None else "保存先未設定"
            dirty_mark = "● 未保存  " if self._dirty else ""
            text = f"{dirty_mark}{len(self._document.entries)}件  |  {name}"
            tooltip = str(self._path) if self._path is not None else "保存するときに保存先を選びます"
        self._status_label.setText(text)
        self._status_label.setToolTip(tooltip)
