"""進捗メモ画面本体。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from .models import CATEGORY_COLOR_PALETTE, ProgressCategory, ProgressPage
from .repository import ProgressPageRepository
from .widgets import NoteTextEdit

_AUTOSAVE_DELAY_MS = 600
_DOT_SIZE = 10
_EMPTY_PLACEHOLDER = "右上の「＋ カテゴリ追加」からカテゴリを作成してください"


def _make_indicator_icon(color: str) -> QIcon:
    """カテゴリ識別用の角形インジケーターランプ風アイコンを生成する。

    QTabBarのタブ文字色はアプリ共通スタイルシートの`color`指定で上書きされてしまい
    `setTabTextColor`が効かないため、アイコンとして色を表現する。
    """
    pixmap = QPixmap(_DOT_SIZE, _DOT_SIZE)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setBrush(QColor(color))
    painter.setPen(QColor("#000000"))
    painter.drawRect(0, 0, _DOT_SIZE - 1, _DOT_SIZE - 1)
    painter.end()
    return QIcon(pixmap)


def _next_category_color(existing: list[ProgressCategory]) -> str:
    """パレットのうち未使用の色を返す。全て使用済みならパレットを巡回する。"""
    used = {category.color for category in existing}
    for color in CATEGORY_COLOR_PALETTE:
        if color not in used:
            return color
    return CATEGORY_COLOR_PALETTE[len(existing) % len(CATEGORY_COLOR_PALETTE)]


class ProgressTab(QWidget):
    """進捗メモ画面（カテゴリタブ + カテゴリごとに1ページのテキストエディタ）。

    カテゴリは既定では1件も無く、ユーザーが自由に追加・改名・色変更・削除できる
    （右クリックメニュー、「＋ カテゴリ追加」ボタンから操作する）。タブ見出しをドラッグして
    カテゴリ同士の並び順を入れ替えることもできる。
    """

    def __init__(self, repository: ProgressPageRepository, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            repository: 進捗ページ・カテゴリ定義の永続化に使うリポジトリ。
        """
        super().__init__(parent)
        self._repository = repository
        self._categories: list[ProgressCategory] = self._repository.load_categories()
        self._pages: dict[str, ProgressPage] = self._repository.load_pages(self._categories)
        self._active_category_id: str | None = self._categories[0].id if self._categories else None

        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(_AUTOSAVE_DELAY_MS)
        self._autosave_timer.timeout.connect(self._save_active_page)

        self._tab_bar = QTabBar()
        self._tab_bar.setMovable(True)
        self._tab_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tab_bar.customContextMenuRequested.connect(self._on_tab_context_menu)
        self._tab_bar.currentChanged.connect(self._on_tab_changed)
        self._tab_bar.tabMoved.connect(self._on_tab_moved)

        self._add_button = QPushButton("＋ カテゴリ追加")
        self._add_button.clicked.connect(self._handle_add_category)

        self._editor = NoteTextEdit()
        self._editor.textChanged.connect(self._on_text_changed)

        self._status_label = QLabel()
        self._status_label.setProperty("dim", True)

        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(8)
        bottom_row.addWidget(self._status_label, 1)
        bottom_row.addWidget(self._add_button, 0)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addWidget(self._tab_bar)
        layout.addWidget(self._editor, 1)
        layout.addLayout(bottom_row)

        self._populate_tabs()
        self._show_active_category()

    # ====================
    # Public
    # ====================
    def reload(self) -> None:
        """リポジトリから読み直し、現在表示中のページを更新する。"""
        self._categories = self._repository.load_categories()
        self._pages = self._repository.load_pages(self._categories)
        if self._index_of(self._active_category_id) is None:
            self._active_category_id = self._categories[0].id if self._categories else None
        self._populate_tabs()
        self._show_active_category()

    def flush_pending_changes(self) -> None:
        """自動保存の待機中の編集内容があれば、待たずに即座に保存する（プラグインの破棄前に呼ばれる）。"""
        self._flush_pending_save()

    # ====================
    # Private - タブ構築
    # ====================
    def _populate_tabs(self) -> None:
        """現在の`_categories`の内容でタブバーを作り直す（追加・削除・改名・色変更後に呼ぶ）。"""
        self._tab_bar.blockSignals(True)
        while self._tab_bar.count() > 0:
            self._tab_bar.removeTab(0)
        for category in self._categories:
            self._tab_bar.addTab(_make_indicator_icon(category.color), category.name)

        index = self._index_of(self._active_category_id)
        if index is not None:
            self._tab_bar.setCurrentIndex(index)
        self._tab_bar.blockSignals(False)

    def _index_of(self, category_id: str | None) -> int | None:
        if category_id is None:
            return None
        for index, category in enumerate(self._categories):
            if category.id == category_id:
                return index
        return None

    def _show_active_category(self) -> None:
        """`_active_category_id`が指すカテゴリをエディタに反映する（無ければ空状態を表示する）。"""
        if self._active_category_id is not None:
            self._load_editor_for_category(self._active_category_id)
            return
        self._editor.blockSignals(True)
        self._editor.clear()
        self._editor.blockSignals(False)
        self._editor.setReadOnly(True)
        self._editor.setPlaceholderText(_EMPTY_PLACEHOLDER)
        self._status_label.setText("")

    # ====================
    # Private - タブ操作
    # ====================
    def _on_tab_changed(self, index: int) -> None:
        if index < 0:
            return
        self._flush_pending_save()
        self._load_editor_for_category(self._categories[index].id)

    def _on_tab_moved(self, from_index: int, to_index: int) -> None:
        """タブをドラッグで並べ替えた結果を、カテゴリの並び順に反映して永続化する。"""
        category = self._categories.pop(from_index)
        self._categories.insert(to_index, category)
        self._repository.save_categories(self._categories)

    def _handle_add_category(self) -> None:
        name, ok = QInputDialog.getText(self, "カテゴリを追加", "カテゴリ名:")
        name = name.strip()
        if not ok or not name:
            return

        category = ProgressCategory(name=name, color=_next_category_color(self._categories))
        self._categories.append(category)
        self._pages[category.id] = ProgressPage(category_id=category.id)
        self._repository.save_categories(self._categories)
        self._active_category_id = category.id
        self._populate_tabs()
        self._show_active_category()

    def _on_tab_context_menu(self, pos: QPoint) -> None:
        index = self._tab_bar.tabAt(pos)
        if index < 0:
            return
        category = self._categories[index]

        menu = QMenu(self)
        rename_action = menu.addAction("名前を変更")
        color_action = menu.addAction("色を変更")
        menu.addSeparator()
        delete_action = menu.addAction("削除")

        action = menu.exec(self._tab_bar.mapToGlobal(pos))
        if action == rename_action:
            self._rename_category(category)
        elif action == color_action:
            self._recolor_category(category)
        elif action == delete_action:
            self._delete_category(category)

    def _rename_category(self, category: ProgressCategory) -> None:
        name, ok = QInputDialog.getText(self, "名前を変更", "カテゴリ名:", text=category.name)
        name = name.strip()
        if not ok or not name or name == category.name:
            return
        category.name = name
        self._repository.save_categories(self._categories)
        self._populate_tabs()

    def _recolor_category(self, category: ProgressCategory) -> None:
        color = QColorDialog.getColor(QColor(category.color), self, "色を変更")
        if not color.isValid():
            return
        category.color = color.name()
        self._repository.save_categories(self._categories)
        self._populate_tabs()

    def _delete_category(self, category: ProgressCategory) -> None:
        reply = QMessageBox.question(
            self,
            "カテゴリを削除",
            f"「{category.name}」を削除します。このカテゴリのメモ内容も削除されます。よろしいですか？",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._flush_pending_save()
        self._categories = [c for c in self._categories if c.id != category.id]
        self._pages.pop(category.id, None)
        self._repository.save_categories(self._categories)

        if self._active_category_id == category.id:
            self._active_category_id = self._categories[0].id if self._categories else None

        self._populate_tabs()
        self._show_active_category()

    # ====================
    # Private - エディタ・自動保存
    # ====================
    def _load_editor_for_category(self, category_id: str) -> None:
        self._active_category_id = category_id
        page = self._pages[category_id]
        self._editor.setReadOnly(False)
        self._editor.setPlaceholderText("")
        self._editor.blockSignals(True)
        self._editor.setPlainText(page.body)
        self._editor.blockSignals(False)
        self._update_status_label(page)

    def _update_status_label(self, page: ProgressPage) -> None:
        if page.body:
            self._status_label.setText(f"LAST UPDATE: {page.updated_at.strftime('%Y-%m-%d %H:%M:%S')}")
        else:
            self._status_label.setText("")

    def _on_text_changed(self) -> None:
        self._autosave_timer.start()

    def _flush_pending_save(self) -> None:
        """保留中の自動保存タイマーがあれば、待たずに即座に保存する。"""
        if not self._autosave_timer.isActive():
            return
        self._autosave_timer.stop()
        self._save_active_page()

    def _save_active_page(self) -> None:
        if self._active_category_id is None:
            return
        page = self._pages[self._active_category_id]
        page.body = self._editor.toPlainText()
        self._repository.save_page(page)
        self._update_status_label(page)
