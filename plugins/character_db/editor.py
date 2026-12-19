"""キャラクター1件分を編集するフォーム。

フォームは表示中のキャラクター（辞書）を直接書き換え、書き換えた項目のキーを`changed`で知らせる。
ファイルへの保存や一覧の更新は、知らせを受けた画面本体（`tab.py`）が行う。
"""

from __future__ import annotations

from functools import partial
from typing import Any

from PySide6.QtCore import QStringListModel, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLayout,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .characters import (
    Character,
    coerce_input,
    collect_choices,
    collect_nested_choices,
    display_text,
    image_url_for,
    is_number,
    set_ordered,
)
from .constants import (
    BASIC_FIELDS,
    CHARACTER_KEY_ORDER,
    DESCRIPTION_FIELD,
    ENTRY_LISTS,
    IMAGE_URL_FIELD,
    KNOWN_KEYS,
    QUOTE_FIELD,
    SCALAR_FIELDS,
    EntryListSpec,
    FieldKind,
    FieldSpec,
)
from .js_literal import is_scalar
from .widgets import CharacterDbComboBox, CharacterDbFieldGrid, CharacterDbLineEdit, CharacterDbTextEdit

_MISSING = object()
"""キャラクターに項目そのものが無いことを表す目印。"""
_MISSING_PLACEHOLDER = "（未設定）"
_NOT_EDITABLE_TEXT = "（配列・オブジェクトのため、ここでは編集できません。保存時はそのまま残します）"


def _make_compact_button(text: str, tooltip: str = "", *, danger: bool = False) -> QPushButton:
    """一覧の操作に使う、余白を詰めた小さなボタンを作る。"""
    button = QPushButton(text)
    button.setProperty("characterDbCompact", True)
    if danger:
        button.setProperty("danger", True)
    if tooltip:
        button.setToolTip(tooltip)
    button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    return button


def _make_heading(text: str) -> QLabel:
    """区切りの小見出しを作る。"""
    label = QLabel(text)
    label.setProperty("heading", True)
    return label


def _number_preferred(value: Any, kind: FieldKind) -> bool:
    """数字だけの入力を数値として書き出すか。元が数値の項目と、空の「数値か文字列」の項目で数値にする。"""
    if is_number(value):
        return True
    return kind == FieldKind.NUMBER_OR_TEXT and (value is _MISSING or value == "")


def _discard_widget(widget: QWidget, layout: QLayout) -> None:
    """作り直すために要らなくなった部品を、すぐにレイアウトから外して隠し、後で破棄する。

    `deleteLater()`だけでは破棄されるまでレイアウトに残り、新しい行と一緒に表示されてしまうため。
    部品のボタンのクリック処理の中から呼ばれることもあるため、その場では破棄しない。
    """
    layout.removeWidget(widget)
    widget.hide()
    widget.deleteLater()


def _make_completer(choices: list[str], parent: QWidget) -> QCompleter:
    """入力中に、他のキャラクターで使われている値を候補として出す補完を作る（部分一致）。"""
    completer = QCompleter(QStringListModel(choices), parent)
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    completer.setFilterMode(Qt.MatchFlag.MatchContains)
    return completer


class CharacterDbEntryRow(QFrame):
    """所属・能力・武器の1件分の行。1行の欄を番号と操作ボタンの間に並べ、複数行の欄をその下に並べる。"""

    edited = Signal()
    move_requested = Signal(int, int)
    """並べ替えの要求（この行の番号, 動かす向き: -1 が上・1 が下）。"""
    delete_requested = Signal(int)
    """削除の要求（この行の番号）。"""

    def __init__(
        self,
        spec: EntryListSpec,
        index: int,
        count: int,
        item: Any,
        choices: dict[str, list[str]],
        parent: QWidget | None = None,
    ) -> None:
        """初期化。

        Args:
            spec: 一覧の定義。
            index: 一覧の中でのこの行の番号（0始まり）。
            count: 一覧の件数（並べ替えボタンを押せるかの判定に使う）。
            item: この行で編集する1件分。辞書以外の場合は内容を表示するだけにする。
            choices: 欄ごとの入力候補（キーは欄のキー）。
        """
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._spec = spec
        self._index = index
        self._item = item
        self._first_edit: QWidget | None = None

        number_label = QLabel(str(index + 1))
        number_label.setProperty("dim", True)
        number_label.setMinimumWidth(16)

        header = QHBoxLayout()
        header.setSpacing(6)
        header.addWidget(number_label)
        below = QVBoxLayout()
        below.setSpacing(6)
        if isinstance(item, dict):
            for field_spec in spec.fields:
                edit = self._make_edit(field_spec, choices.get(field_spec.key, []))
                if field_spec.kind == FieldKind.MULTILINE:
                    below.addWidget(edit)
                else:
                    header.addWidget(edit, 1)
                if self._first_edit is None:
                    self._first_edit = edit
        else:
            value_label = QLabel(f"{display_text(item)}（編集できない形式です）")
            value_label.setProperty("dim", True)
            header.addWidget(value_label, 1)

        up_button = _make_compact_button("▲", "上へ移動")
        up_button.setEnabled(index > 0)
        up_button.clicked.connect(lambda: self.move_requested.emit(self._index, -1))
        down_button = _make_compact_button("▼", "下へ移動")
        down_button.setEnabled(index < count - 1)
        down_button.clicked.connect(lambda: self.move_requested.emit(self._index, 1))
        delete_button = _make_compact_button("✕", "削除", danger=True)
        delete_button.clicked.connect(lambda: self.delete_requested.emit(self._index))
        header.addWidget(up_button)
        header.addWidget(down_button)
        header.addWidget(delete_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(6)
        layout.addLayout(header)
        layout.addLayout(below)

    # ====================
    # Public
    # ====================
    def focus_first(self) -> None:
        """最初の欄にフォーカスを移す。"""
        if self._first_edit is not None:
            self._first_edit.setFocus()

    def has_content(self) -> bool:
        """空でない値を持っているか（削除の確認を出すかどうかに使う）。"""
        if not isinstance(self._item, dict):
            return True
        return any(display_text(value).strip() for value in self._item.values())

    def title(self) -> str:
        """削除の確認などに表示する、この行の名前。"""
        if isinstance(self._item, dict):
            first_key = self._spec.fields[0].key
            return display_text(self._item.get(first_key)) or f"{self._index + 1}件目"
        return display_text(self._item)

    # ====================
    # Private
    # ====================
    def _make_edit(self, field_spec: FieldSpec, choices: list[str]) -> QWidget:
        """1つの欄の入力部品を作り、今の値を入れる。"""
        value = self._item.get(field_spec.key, _MISSING)
        if field_spec.kind == FieldKind.MULTILINE:
            text_edit = CharacterDbTextEdit(min_lines=2)
            text_edit.setPlaceholderText(field_spec.label)
            text_edit.setPlainText(display_text(value) if value is not _MISSING else "")
            text_edit.textChanged.connect(
                lambda: self._on_edited(field_spec, text_edit.toPlainText(), number_preferred=False)
            )
            edit: QWidget = text_edit
        else:
            line_edit = CharacterDbLineEdit()
            line_edit.setPlaceholderText(field_spec.label)
            line_edit.setText(display_text(value) if value is not _MISSING else "")
            line_edit.setCursorPosition(0)
            if field_spec.kind == FieldKind.CHOICE and choices:
                line_edit.setCompleter(_make_completer(choices, line_edit))
            line_edit.textChanged.connect(
                partial(self._on_edited, field_spec, number_preferred=_number_preferred(value, field_spec.kind))
            )
            edit = line_edit
        edit.setToolTip(field_spec.label)
        if value is not _MISSING and not is_scalar(value):
            edit.setEnabled(False)
            edit.setToolTip(_NOT_EDITABLE_TEXT)
        return edit

    def _on_edited(self, field_spec: FieldSpec, text: str, *, number_preferred: bool) -> None:
        """入力を1件分の辞書へ反映する。"""
        order = [spec.key for spec in self._spec.fields]
        set_ordered(self._item, field_spec.key, coerce_input(text, number_preferred), order)
        self.edited.emit()


class CharacterDbEntryListEditor(QWidget):
    """所属・能力・武器のように、同じ形の項目を並べた一覧の編集欄（追加・削除・並べ替え）。"""

    changed = Signal()

    def __init__(self, spec: EntryListSpec, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self._spec = spec
        self._entry: Character | None = None
        self._choices: dict[str, list[str]] = {}
        self._rows: list[CharacterDbEntryRow] = []

        self._count_label = QLabel()
        self._count_label.setProperty("dim", True)
        self._add_button = _make_compact_button(f"＋ {spec.label}を追加")
        self._add_button.clicked.connect(self._add_item)

        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(_make_heading(spec.label))
        header.addWidget(self._count_label)
        header.addStretch(1)
        header.addWidget(self._add_button)

        self._notice_label = QLabel(_NOT_EDITABLE_TEXT)
        self._notice_label.setProperty("dim", True)
        self._notice_label.setWordWrap(True)
        self._notice_label.setVisible(False)

        self._rows_layout = QVBoxLayout()
        self._rows_layout.setSpacing(6)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addLayout(header)
        layout.addWidget(self._notice_label)
        layout.addLayout(self._rows_layout)

    # ====================
    # Public
    # ====================
    def set_entry(self, entry: Character, entries: list[Character]) -> None:
        """編集するキャラクターを切り替える。入力候補は、全キャラクターで使われている値から作る。"""
        self._entry = entry
        self._choices = {
            field_spec.key: collect_nested_choices(entries, self._spec.key, field_spec.key)
            for field_spec in self._spec.fields
            if field_spec.kind == FieldKind.CHOICE
        }
        self._rebuild()

    # ====================
    # Private
    # ====================
    def _items(self) -> list[Any] | None:
        """編集中の一覧。項目が無い・配列でない場合はNone。"""
        if self._entry is None:
            return None
        value = self._entry.get(self._spec.key)
        return value if isinstance(value, list) else None

    def _rebuild(self, focus_index: int | None = None) -> None:
        """一覧の行を作り直す。"""
        for row in self._rows:
            _discard_widget(row, self._rows_layout)
        self._rows = []

        value = self._entry.get(self._spec.key, _MISSING) if self._entry is not None else _MISSING
        editable = value is _MISSING or isinstance(value, list)
        self._notice_label.setVisible(not editable)
        self._add_button.setEnabled(self._entry is not None and editable)
        items = value if isinstance(value, list) else []
        self._count_label.setText(f"{len(items)}件" if editable else "")

        for index, item in enumerate(items):
            row = CharacterDbEntryRow(self._spec, index, len(items), item, self._choices)
            row.edited.connect(self.changed)
            row.move_requested.connect(self._move_item)
            row.delete_requested.connect(self._delete_item)
            self._rows_layout.addWidget(row)
            self._rows.append(row)
        if focus_index is not None and 0 <= focus_index < len(self._rows):
            self._rows[focus_index].focus_first()

    def _add_item(self) -> None:
        """空の1件を末尾に足し、その最初の欄にフォーカスを移す。"""
        if self._entry is None:
            return
        items = self._items()
        if items is None:
            items = []
            set_ordered(self._entry, self._spec.key, items, CHARACTER_KEY_ORDER)
        items.append({field_spec.key: "" for field_spec in self._spec.fields})
        self._rebuild(focus_index=len(items) - 1)
        self.changed.emit()

    def _move_item(self, index: int, delta: int) -> None:
        """`index`番目の1件を、`delta`の向きへ1つ動かす。"""
        items = self._items()
        target = index + delta
        if items is None or not (0 <= index < len(items) and 0 <= target < len(items)):
            return
        items[index], items[target] = items[target], items[index]
        self._rebuild()
        self.changed.emit()

    def _delete_item(self, index: int) -> None:
        """`index`番目の1件を削除する。内容がある場合は確認する。"""
        items = self._items()
        if items is None or not 0 <= index < len(items):
            return
        row = self._rows[index]
        if row.has_content():
            answer = QMessageBox.question(
                self,
                f"{self._spec.label}の削除",
                f"{self._spec.label}「{row.title()}」を削除しますか？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        del items[index]
        self._rebuild()
        self.changed.emit()


class CharacterDbExtraFields(QWidget):
    """専用の欄が無い項目（ファイルにだけある項目）の編集欄。文字列・数値の項目は編集でき、項目の追加・削除もできる。"""

    changed = Signal(str)
    """書き換えた項目のキー。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self._entry: Character | None = None
        self._row_widgets: list[QWidget] = []

        add_button = _make_compact_button("＋ 項目を追加")
        add_button.clicked.connect(self._add_field)
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(_make_heading("その他の項目"))
        header.addStretch(1)
        header.addWidget(add_button)

        self._empty_label = QLabel("なし（上の欄に無い項目がファイルにあると、ここに表示します）")
        self._empty_label.setProperty("dim", True)
        self._empty_label.setWordWrap(True)

        self._grid = QGridLayout()
        self._grid.setHorizontalSpacing(8)
        self._grid.setVerticalSpacing(6)
        self._grid.setColumnStretch(1, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addLayout(header)
        layout.addWidget(self._empty_label)
        layout.addLayout(self._grid)

    # ====================
    # Public
    # ====================
    def set_entry(self, entry: Character) -> None:
        """編集するキャラクターを切り替える。"""
        self._entry = entry
        self._rebuild()

    # ====================
    # Private
    # ====================
    def _rebuild(self, focus_key: str | None = None) -> None:
        """項目の行を作り直す。"""
        for widget in self._row_widgets:
            _discard_widget(widget, self._grid)
        self._row_widgets = []

        extra_keys = [key for key in self._entry if key not in KNOWN_KEYS] if self._entry is not None else []
        self._empty_label.setVisible(not extra_keys)
        for row, key in enumerate(extra_keys):
            value = self._entry[key]
            key_label = QLabel(key)
            if is_scalar(value):
                edit = CharacterDbLineEdit(display_text(value))
                edit.textChanged.connect(partial(self._on_edited, key, number_preferred=is_number(value)))
                if key == focus_key:
                    edit.setFocus()
                value_widget: QWidget = edit
            else:
                notice_label = QLabel(_NOT_EDITABLE_TEXT)
                notice_label.setProperty("dim", True)
                notice_label.setWordWrap(True)
                value_widget = notice_label
            delete_button = _make_compact_button("✕", f"項目「{key}」を削除", danger=True)
            delete_button.clicked.connect(partial(self._delete_field, key))
            self._grid.addWidget(key_label, row, 0)
            self._grid.addWidget(value_widget, row, 1)
            self._grid.addWidget(delete_button, row, 2)
            self._row_widgets.extend((key_label, value_widget, delete_button))

    def _on_edited(self, key: str, text: str, *, number_preferred: bool) -> None:
        """入力をキャラクターへ反映する。"""
        if self._entry is None:
            return
        self._entry[key] = coerce_input(text, number_preferred)
        self.changed.emit(key)

    def _add_field(self) -> None:
        """項目名を入力させて、空の項目を末尾に足す。"""
        if self._entry is None:
            return
        key, ok = QInputDialog.getText(self, "項目を追加", "項目名（英数字。例: nickname）:")
        key = key.strip()
        if not ok or not key:
            return
        if key in KNOWN_KEYS:
            QMessageBox.information(self, "項目を追加", f"「{key}」は上の欄で編集できます。")
            return
        if key in self._entry:
            QMessageBox.information(self, "項目を追加", f"「{key}」は既にあります。")
            return
        self._entry[key] = ""
        self._rebuild(focus_key=key)
        self.changed.emit(key)

    def _delete_field(self, key: str) -> None:
        """項目を、確認のうえ削除する。"""
        if self._entry is None or key not in self._entry:
            return
        answer = QMessageBox.question(
            self,
            "項目の削除",
            f"項目「{key}」を削除しますか？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        del self._entry[key]
        self._rebuild()
        self.changed.emit(key)


class CharacterDbEditor(QWidget):
    """キャラクター1件分の編集フォーム（上から基本情報・台詞・画像URL・説明・所属・能力・武器・その他）。"""

    changed = Signal(str)
    """書き換えた項目のキー。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self._entry: Character | None = None
        self._entries: list[Character] = []
        self._populating = False
        """フォームに値を入れている最中か。入れている間の変更の知らせは、編集として扱わない。"""
        self._number_preferred: dict[str, bool] = {}
        """欄ごとの、数字だけの入力を数値として書き出すか（表示したときの元の値で決める）。"""
        self._field_widgets: dict[str, QWidget] = {}

        self._warning_label = QLabel()
        self._warning_label.setProperty("characterDbWarning", True)
        self._warning_label.setWordWrap(True)
        self._warning_label.setVisible(False)

        grid = CharacterDbFieldGrid()
        for field_spec in BASIC_FIELDS:
            grid.add_field(field_spec.label, self._make_field_widget(field_spec))

        self._list_editors = [CharacterDbEntryListEditor(spec) for spec in ENTRY_LISTS]
        for list_editor, spec in zip(self._list_editors, ENTRY_LISTS):
            list_editor.changed.connect(partial(self.changed.emit, spec.key))
        self._extra_fields = CharacterDbExtraFields()
        self._extra_fields.changed.connect(self.changed)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(12, 12, 12, 16)
        content_layout.setSpacing(12)
        content_layout.addWidget(self._warning_label)
        content_layout.addWidget(grid)
        content_layout.addWidget(self._make_captioned(QUOTE_FIELD.label, self._make_field_widget(QUOTE_FIELD)))
        content_layout.addWidget(self._make_captioned(IMAGE_URL_FIELD.label, self._make_image_url_row()))
        content_layout.addWidget(
            self._make_captioned(DESCRIPTION_FIELD.label, self._make_field_widget(DESCRIPTION_FIELD))
        )
        for list_editor in self._list_editors:
            content_layout.addWidget(list_editor)
        content_layout.addWidget(self._extra_fields)
        content_layout.addStretch(1)

        self._scroll_area = QScrollArea()
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # 表示の有無で幅が変わると欄の列数が変わり、高さが変わってまた表示の有無が変わる…と揺れるため、常に表示する
        self._scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self._scroll_area.setWidget(content)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._scroll_area)

    # ====================
    # Public
    # ====================
    def set_entry(self, entry: Character, entries: list[Character]) -> None:
        """編集するキャラクターを切り替える。

        Args:
            entry: 編集するキャラクター。フォームの入力でこの辞書を直接書き換える。
            entries: 全キャラクター。入力候補や画像URLの形式を作るのに使う。
        """
        self._entry = entry
        self._entries = entries
        self._populating = True
        try:
            for field_spec in SCALAR_FIELDS:
                self._show_value(field_spec, entry.get(field_spec.key, _MISSING))
            for list_editor in self._list_editors:
                list_editor.set_entry(entry, entries)
            self._extra_fields.set_entry(entry)
        finally:
            self._populating = False
        self._scroll_area.verticalScrollBar().setValue(0)

    def set_warnings(self, warnings: list[str]) -> None:
        """見直した方がよさそうな箇所を、フォームの先頭に表示する。"""
        self._warning_label.setText("\n".join(f"⚠ {warning}" for warning in warnings))
        self._warning_label.setVisible(bool(warnings))

    def focus_name(self) -> None:
        """名前の欄にフォーカスを移し、全体を選択する（新しく作ったキャラクターの名前を入れやすくする）。"""
        self._scroll_area.verticalScrollBar().setValue(0)
        name_edit = self._field_widgets["name"]
        name_edit.setFocus()
        if isinstance(name_edit, CharacterDbLineEdit):
            name_edit.selectAll()

    # ====================
    # Private
    # ====================
    def _make_field_widget(self, field_spec: FieldSpec) -> QWidget:
        """1つの値を持つ項目の入力部品を作る。"""
        if field_spec.kind == FieldKind.CHOICE:
            combo = CharacterDbComboBox()
            combo.lineEdit().setPlaceholderText(field_spec.placeholder)
            combo.currentTextChanged.connect(partial(self._on_field_edited, field_spec))
            widget: QWidget = combo
        elif field_spec.kind == FieldKind.MULTILINE:
            text_edit = CharacterDbTextEdit(min_lines=3, max_lines=16)
            text_edit.setPlaceholderText(field_spec.placeholder)
            text_edit.textChanged.connect(lambda: self._on_field_edited(field_spec, text_edit.toPlainText()))
            widget = text_edit
        else:
            line_edit = CharacterDbLineEdit()
            line_edit.setPlaceholderText(field_spec.placeholder)
            line_edit.textChanged.connect(partial(self._on_field_edited, field_spec))
            widget = line_edit
        self._field_widgets[field_spec.key] = widget
        return widget

    def _make_image_url_row(self) -> QWidget:
        """画像URLの欄に、ブラウザで開くボタンとIDから作るボタンを並べた行を作る。"""
        open_button = _make_compact_button("開く", "画像URLをブラウザで開く")
        open_button.clicked.connect(self._open_image_url)
        generate_button = _make_compact_button("IDから作成", "他のキャラクターの画像URLの形式で、このIDの画像URLを作る")
        generate_button.clicked.connect(self._generate_image_url)

        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self._make_field_widget(IMAGE_URL_FIELD), 1)
        layout.addWidget(open_button)
        layout.addWidget(generate_button)
        return row

    def _make_captioned(self, caption: str, widget: QWidget) -> QWidget:
        """見出しの下に入力部品を置いたまとまりを作る。"""
        label = QLabel(caption)
        label.setProperty("dim", True)
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(label)
        layout.addWidget(widget)
        return box

    def _show_value(self, field_spec: FieldSpec, value: Any) -> None:
        """項目の値を入力部品に入れる。項目が無い場合は「未設定」と薄く表示する。"""
        widget = self._field_widgets[field_spec.key]
        editable = value is _MISSING or is_scalar(value)
        text = display_text(value) if value is not _MISSING and editable else ""
        placeholder = _MISSING_PLACEHOLDER if value is _MISSING else field_spec.placeholder
        if not editable:
            placeholder = _NOT_EDITABLE_TEXT
        self._number_preferred[field_spec.key] = _number_preferred(value, field_spec.kind)

        if isinstance(widget, QComboBox):
            widget.clear()
            widget.addItems(collect_choices(self._entries, field_spec.key))
            widget.setCurrentText(text)
            widget.lineEdit().setPlaceholderText(placeholder)
            widget.lineEdit().setCursorPosition(0)
        elif isinstance(widget, CharacterDbTextEdit):
            widget.setPlainText(text)
            widget.setPlaceholderText(placeholder)
        elif isinstance(widget, CharacterDbLineEdit):
            widget.setText(text)
            widget.setPlaceholderText(placeholder)
            # 長い値（画像URLなど）は、末尾ではなく先頭から見せる
            widget.setCursorPosition(0)
        widget.setEnabled(editable)

    def _on_field_edited(self, field_spec: FieldSpec, text: str) -> None:
        """入力をキャラクターへ反映する。"""
        if self._populating or self._entry is None:
            return
        value = coerce_input(text, self._number_preferred.get(field_spec.key, False))
        set_ordered(self._entry, field_spec.key, value, CHARACTER_KEY_ORDER)
        self.changed.emit(field_spec.key)

    def _open_image_url(self) -> None:
        """画像URLをブラウザで開く。"""
        url = QUrl(self._field_text(IMAGE_URL_FIELD.key).strip())
        if not url.isValid() or url.scheme() not in ("http", "https", "file"):
            QMessageBox.information(self, "画像URL", "開けるURL（http・https）が入力されていません。")
            return
        QDesktopServices.openUrl(url)

    def _generate_image_url(self) -> None:
        """他のキャラクターの画像URLの形式で、このキャラクターのIDの画像URLを作る。"""
        if self._entry is None:
            return
        entry_id = self._field_text("id").strip()
        url = image_url_for(entry_id, self._entries, exclude=self._entry)
        if not url:
            QMessageBox.information(
                self,
                "画像URL",
                "画像URLを作れませんでした。\nIDが空か、画像URLにIDを含むキャラクターが他にいません。",
            )
            return
        widget = self._field_widgets[IMAGE_URL_FIELD.key]
        if isinstance(widget, CharacterDbLineEdit):
            widget.setText(url)

    def _field_text(self, key: str) -> str:
        """入力部品に入っている文字列を返す。"""
        widget = self._field_widgets[key]
        if isinstance(widget, QComboBox):
            return widget.currentText()
        if isinstance(widget, CharacterDbTextEdit):
            return widget.toPlainText()
        if isinstance(widget, CharacterDbLineEdit):
            return widget.text()
        return ""
