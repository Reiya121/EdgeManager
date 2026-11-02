"""メモ本文編集欄・タグチップなど、備忘録画面で使う小さなウィジェット部品。"""

from __future__ import annotations

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QCompleter, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextEdit, QVBoxLayout, QWidget

from main.ui import ACCENT, ACCENT_TEXT, BORDER, DANGER, DANGER_BG_HOVER, DANGER_FILL_TEXT, TEXT, TEXT_DIM

from .flow_layout import FlowLayout

STYLESHEET = f"""
/* Ctrl+ホイールで拡大縮小する本文欄は、他の部品と違いptでサイズ指定する。
   pxで指定するとフォントのポイントサイズが無効になり、zoomIn/zoomOutが無反応になるため。 */
NoteTextEdit {{
    font-size: 9pt;
}}

/* --- タグエディタ: 付与中のタグ（実線・アンバー地、×で解除） --- */
QWidget[tagChip="true"][attached="true"] {{
    background-color: {ACCENT};
    border: 1px solid {ACCENT};
}}
QLabel[tagChipLabel="true"] {{
    color: {ACCENT_TEXT};
    font-weight: 700;
    font-size: 11px;
    padding: 3px 0px;
    background-color: transparent;
}}
QPushButton[chipClose="true"] {{
    background-color: transparent;
    border: none;
    border-radius: 0px;
    color: {ACCENT_TEXT};
    font-weight: 700;
    padding: 2px 6px;
}}
QPushButton[chipClose="true"]:hover {{
    background-color: {DANGER};
    color: {DANGER_FILL_TEXT};
}}

/* --- タグエディタ: 追加候補のタグ（破線・幽霊地。左側クリックで紐づけ、×で完全削除） --- */
QWidget[tagChip="true"][ghost="true"] {{
    background-color: transparent;
}}
QPushButton[chipGhostMain="true"] {{
    background-color: transparent;
    border: 1px dashed {BORDER};
    border-right: none;
    border-radius: 0px;
    color: {TEXT_DIM};
    padding: 3px 10px;
    font-size: 11px;
}}
QPushButton[chipGhostMain="true"]:hover {{
    border-color: {ACCENT};
    color: {TEXT};
}}
QPushButton[chipGhostDelete="true"] {{
    background-color: transparent;
    border: 1px dashed {BORDER};
    border-left: none;
    border-radius: 0px;
    color: {TEXT_DIM};
    padding: 3px 4px;
    font-size: 11px;
}}
QPushButton[chipGhostDelete="true"]:hover {{
    background-color: {DANGER_BG_HOVER};
    border-color: {DANGER};
    color: {DANGER};
}}
"""
"""このファイルのウィジェット（本文欄・タグエディタ）向けに、アプリケーション全体のスタイルシートへ追加する指定。"""


class NoteTextEdit(QTextEdit):
    """メモ本文編集用のテキストエディタ。

    クリップボードに書式（フォントサイズ・色等）付きのテキストがあっても、
    貼り付け時は常にプレーンテキストとして挿入し、通常のデザインに揃える。
    Ctrl+マウスホイールで表示倍率を拡大縮小できる。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。

        zoomIn/zoomOutを機能させるためのフォントサイズのpt指定は、このクラス自身に
        setStyleSheetするのではなく、`STYLESHEET`でアプリケーション全体のスタイルシートへ
        クラス名`NoteTextEdit`宛に追加している（ウィジェット単体へのsetStyleSheetでは
        font-sizeが反映されないため）。
        """
        super().__init__(parent)
        self.setAcceptRichText(False)

    # ====================
    # Override
    # ====================
    def wheelEvent(self, event: QWheelEvent) -> None:
        """Ctrl押下中はホイールで表示倍率を拡大縮小し、それ以外は通常のスクロールに任せる。"""
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoomIn(1)
            elif delta < 0:
                self.zoomOut(1)
            event.accept()
            return
        super().wheelEvent(event)


class TagToggleButton(QPushButton):
    """チップ風の見た目を持つトグル可能なボタン（タグの絞り込みに使う）。"""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            text: チップに表示するタグ名。
        """
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("chip", True)


class TagEditor(QWidget):
    """メモに付与するタグを編集するウィジェット。

    「付与中のタグ」（×で解除）と「タグを追加」（候補クリックで紐づけ、×で
    そのタグ自体を全メモから削除）の2セクションに分けて表示する。
    """

    changed = Signal()
    tag_delete_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self._all_tags: list[str] = []
        self._selected_tags: list[str] = []
        self._populating = False

        attached_heading = QLabel("付与中のタグ")
        attached_heading.setProperty("heading", True)

        self._attached_container = QWidget()
        self._attached_flow = FlowLayout(self._attached_container, spacing=6)

        self._attached_empty_label = QLabel("タグはまだありません")
        self._attached_empty_label.setProperty("dim", True)

        available_heading = QLabel("タグを追加")
        available_heading.setProperty("heading", True)

        self._available_container = QWidget()
        self._available_flow = FlowLayout(self._available_container, spacing=6)

        self._new_tag_edit = QLineEdit()
        self._new_tag_edit.setPlaceholderText("新規タグを入力してEnter")
        self._new_tag_edit.returnPressed.connect(self._on_new_tag_entered)

        self._completer_model = QStringListModel(self)
        completer = QCompleter(self)
        completer.setModel(self._completer_model)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._new_tag_edit.setCompleter(completer)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(attached_heading)
        layout.addWidget(self._attached_container)
        layout.addWidget(self._attached_empty_label)
        layout.addSpacing(6)
        layout.addWidget(available_heading)
        layout.addWidget(self._available_container)
        layout.addWidget(self._new_tag_edit)

    # ====================
    # Public
    # ====================
    def set_tags(self, existing_tags: list[str], selected_tags: list[str]) -> None:
        """既存タグ候補と選択状態を設定する（変更通知は行わない）。"""
        self._populating = True
        self._all_tags = sorted(set(existing_tags) | set(selected_tags))
        self._selected_tags = list(selected_tags)
        self._completer_model.setStringList(self._all_tags)
        self._rebuild()
        self._populating = False

    def selected_tags(self) -> list[str]:
        """現在付与されているタグの一覧を返す。"""
        return list(self._selected_tags)

    # ====================
    # Private
    # ====================
    def _rebuild(self) -> None:
        _clear_flow(self._attached_flow)
        _clear_flow(self._available_flow)

        for tag in self._selected_tags:
            self._attached_flow.addWidget(self._make_attached_chip(tag))
        self._attached_container.setVisible(bool(self._selected_tags))
        self._attached_empty_label.setVisible(not self._selected_tags)

        available_tags = [tag for tag in self._all_tags if tag not in self._selected_tags]
        for tag in available_tags:
            self._available_flow.addWidget(self._make_available_chip(tag))
        self._available_container.setVisible(bool(available_tags))

    def _make_attached_chip(self, tag: str) -> QWidget:
        chip = QWidget()
        chip.setProperty("tagChip", True)
        chip.setProperty("attached", True)

        label = QLabel(tag)
        label.setProperty("tagChipLabel", True)

        detach_button = QPushButton("×")
        detach_button.setProperty("chipClose", True)
        detach_button.setFixedWidth(20)
        detach_button.setCursor(Qt.CursorShape.PointingHandCursor)
        detach_button.setToolTip("このメモから外す")
        detach_button.clicked.connect(lambda: self._detach_tag(tag))

        row = QHBoxLayout(chip)
        row.setContentsMargins(10, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(label)
        row.addWidget(detach_button)
        return chip

    def _make_available_chip(self, tag: str) -> QWidget:
        chip = QWidget()
        chip.setProperty("tagChip", True)
        chip.setProperty("ghost", True)

        attach_button = QPushButton(f"+ {tag}")
        attach_button.setProperty("chipGhostMain", True)
        attach_button.setCursor(Qt.CursorShape.PointingHandCursor)
        attach_button.setToolTip("このメモに付与する")
        attach_button.clicked.connect(lambda: self._attach_tag(tag))

        delete_button = QPushButton("×")
        delete_button.setProperty("chipGhostDelete", True)
        delete_button.setFixedWidth(20)
        delete_button.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_button.setToolTip("このタグを全メモから削除")
        delete_button.clicked.connect(lambda: self.tag_delete_requested.emit(tag))

        row = QHBoxLayout(chip)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(attach_button)
        row.addWidget(delete_button)
        return chip

    def _attach_tag(self, tag: str) -> None:
        if tag in self._selected_tags:
            return
        self._selected_tags.append(tag)
        self._rebuild()
        self._emit_changed()

    def _detach_tag(self, tag: str) -> None:
        if tag not in self._selected_tags:
            return
        self._selected_tags.remove(tag)
        self._rebuild()
        self._emit_changed()

    def _on_new_tag_entered(self) -> None:
        text = self._new_tag_edit.text().strip()
        self._new_tag_edit.clear()
        if not text:
            return

        # 大文字小文字違いだけの重複タグを作らないよう、既存タグがあればそれを使う
        existing = self._find_existing_tag(text)
        if existing is not None:
            self._attach_tag(existing)
            return

        self._all_tags.append(text)
        self._all_tags.sort()
        self._completer_model.setStringList(self._all_tags)
        self._attach_tag(text)

    def _find_existing_tag(self, text: str) -> str | None:
        lowered = text.lower()
        return next((tag for tag in self._all_tags if tag.lower() == lowered), None)

    def _emit_changed(self) -> None:
        if not self._populating:
            self.changed.emit()


def _clear_flow(flow: FlowLayout) -> None:
    while flow.count():
        item = flow.takeAt(0)
        widget = item.widget() if item is not None else None
        if widget is not None:
            widget.deleteLater()
