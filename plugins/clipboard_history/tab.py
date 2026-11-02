"""クリップボード履歴の画面本体。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .history import ClipHistory
from .repository import PinnedClipRepository
from .watcher import ClipboardWatcher
from .widgets import ClipRow

_ENTRY_ID_ROLE = Qt.ItemDataRole.UserRole
_STATUS_CLEAR_DELAY_MS = 2000
_PAUSE_BUTTON_TEXT = "記録を一時停止"
_RESUME_BUTTON_TEXT = "記録を再開"
_PLACEHOLDER_TEXT = "コピーしたテキストが、ここに新しい順に表示されます。\nクリックすると、もう一度コピーできます。"
_NO_MATCH_TEXT = "検索に一致する履歴はありません。"


class ClipboardHistoryTab(QWidget):
    """コピーしたテキストの履歴を一覧表示し、クリックで再びコピーできるようにする画面。

    ピン留めした項目は一覧の先頭に表示し、アプリを終了しても残す（ピン留めに関わる操作のたびに
    即座に保存する）。ピン留めしていない履歴はメモリ上だけに持ち、終了とともに消える。
    """

    def __init__(
        self, repository: PinnedClipRepository, watcher: ClipboardWatcher, parent: QWidget | None = None
    ) -> None:
        """初期化。

        Args:
            repository: ピン留めした項目の保存先。
            watcher: クリップボードの監視と、履歴の項目の再コピーを担う。
        """
        super().__init__(parent)
        self._repository = repository
        self._watcher = watcher
        self._history = ClipHistory(repository.load())

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("履歴を検索")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(lambda _text: self._refresh_list())

        self._list = QListWidget()
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.itemClicked.connect(self._on_item_clicked)
        self._list.customContextMenuRequested.connect(self._show_context_menu)

        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            copy_shortcut = QShortcut(QKeySequence(key), self._list)
            copy_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            copy_shortcut.activated.connect(self._copy_current)
        delete_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Delete), self._list)
        delete_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete_shortcut.activated.connect(self._remove_current)

        self._placeholder_label = QLabel()
        self._placeholder_label.setProperty("dim", True)
        self._placeholder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder_label.setWordWrap(True)

        self._count_label = QLabel()
        self._count_label.setProperty("dim", True)
        self._status_label = QLabel()
        self._status_label.setProperty("dim", True)

        footer = QHBoxLayout()
        footer.addWidget(self._count_label, 1)
        footer.addWidget(self._status_label)

        # 他のプラグインと同じく、上部のツールバー帯の下に、余白を取った本体を置く。
        content_layout = QVBoxLayout()
        content_layout.setContentsMargins(12, 12, 12, 12)
        content_layout.setSpacing(8)
        content_layout.addWidget(self._search_edit)
        content_layout.addWidget(self._list, 1)
        content_layout.addWidget(self._placeholder_label, 1)
        content_layout.addLayout(footer)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._make_toolbar())
        layout.addLayout(content_layout, 1)

        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.setInterval(_STATUS_CLEAR_DELAY_MS)
        self._status_timer.timeout.connect(self._status_label.clear)

        watcher.text_copied.connect(self._on_text_copied)
        self._refresh_list()

    # ====================
    # Private
    # ====================
    def _make_toolbar(self) -> QWidget:
        """「記録を一時停止」「履歴をクリア」ボタンを右端に並べたツールバーを作る。"""
        bar = QWidget()
        bar.setObjectName("toolBar")
        bar.setFixedHeight(44)

        self._pause_button = QPushButton(_PAUSE_BUTTON_TEXT)
        self._pause_button.setCheckable(True)
        self._pause_button.setFixedHeight(28)
        self._pause_button.setToolTip("一時停止中にコピーした内容は、履歴に記録しない")
        self._pause_button.toggled.connect(self._on_pause_toggled)

        clear_button = QPushButton("履歴をクリア")
        clear_button.setProperty("danger", True)
        clear_button.setFixedHeight(28)
        clear_button.setToolTip("ピン留めしていない履歴をすべて削除する")
        clear_button.clicked.connect(self._on_clear_clicked)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)
        layout.addStretch(1)
        layout.addWidget(self._pause_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(clear_button, 0, Qt.AlignmentFlag.AlignVCenter)
        return bar

    def _refresh_list(self) -> None:
        """検索欄の内容で絞り込んだ履歴を、一覧に表示し直す。"""
        query = self._search_edit.text()
        entries = self._history.visible_entries(query)

        self._list.clear()
        for entry in entries:
            row = ClipRow(entry)
            item = QListWidgetItem()
            item.setData(_ENTRY_ID_ROLE, entry.id)
            item.setSizeHint(row.sizeHint())
            self._list.addItem(item)
            self._list.setItemWidget(item, row)

        has_entries = bool(entries)
        self._list.setVisible(has_entries)
        self._placeholder_label.setVisible(not has_entries)
        self._placeholder_label.setText(_NO_MATCH_TEXT if query.strip() else _PLACEHOLDER_TEXT)
        self._update_count_label(len(entries))

    def _update_count_label(self, visible_count: int) -> None:
        """件数（絞り込み中は「表示件数 / 全件数」）とピン留めの件数を表示する。"""
        total = len(self._history)
        text = f"{visible_count} / {total}件" if self._search_edit.text().strip() else f"{total}件"
        pinned_count = len(self._history.pinned_entries())
        if pinned_count:
            text += f"（ピン留め {pinned_count}）"
        self._count_label.setText(text)

    def _show_status(self, message: str) -> None:
        """操作結果を一定時間だけ表示する。"""
        self._status_label.setText(message)
        self._status_timer.start()

    def _save_pinned(self) -> None:
        """ピン留めした項目を保存する。"""
        self._repository.save(self._history.pinned_entries())

    def _entry_id_of(self, item: QListWidgetItem | None) -> str | None:
        """一覧の行に対応する履歴のidを返す。"""
        if item is None:
            return None
        entry_id = item.data(_ENTRY_ID_ROLE)
        return entry_id if isinstance(entry_id, str) else None

    def _copy_entry(self, entry_id: str) -> None:
        """指定idの項目を、もう一度クリップボードへコピーする。

        コピーによるクリップボードの変更は監視側でも検知され、同じテキストとして先頭へ移る。
        """
        entry = self._history.find(entry_id)
        if entry is None:
            return
        self._watcher.copy_text(entry.text)
        self._show_status("コピーしました")

    def _toggle_pin(self, entry_id: str) -> None:
        """指定idの項目のピン留めを切り替えて保存する。"""
        entry = self._history.toggle_pin(entry_id)
        if entry is None:
            return
        self._save_pinned()
        self._refresh_list()
        self._show_status("ピン留めしました" if entry.pinned else "ピン留めを解除しました")

    def _remove_entry(self, entry_id: str) -> None:
        """指定idの項目を削除する。ピン留めした項目なら保存し直す。"""
        entry = self._history.remove(entry_id)
        if entry is None:
            return
        if entry.pinned:
            self._save_pinned()
        self._refresh_list()

    def _copy_current(self) -> None:
        """選択中の行をコピーする（Enterキー用）。"""
        entry_id = self._entry_id_of(self._list.currentItem())
        if entry_id is not None:
            self._copy_entry(entry_id)

    def _remove_current(self) -> None:
        """選択中の行を削除する（Deleteキー用）。"""
        entry_id = self._entry_id_of(self._list.currentItem())
        if entry_id is not None:
            self._remove_entry(entry_id)

    def _on_text_copied(self, text: str) -> None:
        """コピーされたテキストを履歴に加える。ピン留めした項目が先頭へ移った場合は並び順を保存する。"""
        entry = self._history.add(text)
        if entry.pinned:
            self._save_pinned()
        self._refresh_list()

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        """クリックされた行をコピーする。"""
        entry_id = self._entry_id_of(item)
        if entry_id is not None:
            self._copy_entry(entry_id)

    def _show_context_menu(self, pos: QPoint) -> None:
        """右クリックされた行に対する操作（コピー・ピン留め・削除）のメニューを表示する。"""
        entry_id = self._entry_id_of(self._list.itemAt(pos))
        if entry_id is None:
            return
        entry = self._history.find(entry_id)
        if entry is None:
            return

        menu = QMenu(self)
        menu.addAction("コピー", lambda: self._copy_entry(entry_id))
        menu.addAction("ピン留めを解除" if entry.pinned else "ピン留め", lambda: self._toggle_pin(entry_id))
        menu.addSeparator()
        menu.addAction("削除", lambda: self._remove_entry(entry_id))
        menu.exec(self._list.viewport().mapToGlobal(pos))

    def _on_pause_toggled(self, paused: bool) -> None:
        """記録の一時停止・再開を切り替える。"""
        self._watcher.set_paused(paused)
        self._pause_button.setText(_RESUME_BUTTON_TEXT if paused else _PAUSE_BUTTON_TEXT)
        self._show_status("記録を一時停止しました" if paused else "記録を再開しました")

    def _on_clear_clicked(self) -> None:
        """確認のうえで、ピン留めしていない履歴をすべて削除する。"""
        if len(self._history) == len(self._history.pinned_entries()):
            return
        answer = QMessageBox.question(
            self,
            "履歴をクリア",
            "ピン留めしていない履歴をすべて削除しますか？\nこの操作は取り消せません。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._history.clear_unpinned()
        self._refresh_list()
