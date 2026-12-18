"""R.S.プラグインの画面で使うウィジェット部品と、そのスタイルシート"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import datetime
from decimal import Decimal
from functools import cmp_to_key
from typing import NamedTuple

from PySide6.QtCore import (
    QCollator,
    QDate,
    QDateTime,
    QLocale,
    QRegularExpression,
    QSize,
    Qt,
    QTime,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFocusEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QRegularExpressionValidator,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDateTimeEdit,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from main.ui import (
    ACCENT,
    BORDER,
    BORDER_HOVER,
    DANGER_TEXT,
    INPUT_BG,
    ROW_HOVER,
    SELECTION_BG,
    SURFACE,
    TEXT,
    TEXT_DIM,
    TEXT_DISABLED,
)

from .calculation import format_yen
from .models import AmountDisplay, InputType, Item, ItemPrice, SaleLine

ITEM_CELL_MIN_WIDTH = 160
"""品目1つ分の最小の幅。単価が長く、これでは収まらない品目がある場合は、レイアウトが広げる。"""
_ITEM_CELL_HEIGHT = 66
_STEP_BUTTON_SIZE = 26
_QUANTITY_EDIT_WIDTH = 58
_DATE_TIME_FORMAT = "yyyy/MM/dd HH:mm"
_NUMERIC_ALIGNMENT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter

STYLESHEET = f"""
/* --- 品目の入力欄 --- */
RsItemCell {{
    background-color: {SURFACE};
    border: 2px solid {BORDER};
}}
RsItemCell:hover {{ border-color: {BORDER_HOVER}; }}
RsItemCell[rsSelected="true"] {{
    background-color: {SELECTION_BG};
    border-color: {ACCENT};
}}
/* 本体のテーマは全てのQWidgetに背景色を塗るため、選択中の色が隠れないよう透過させる。 */
RsItemCell QLabel, RsItemCell QCheckBox {{ background-color: transparent; }}
RsItemCell QPushButton {{ padding: 0px; }}
RsItemCell QLineEdit {{ padding: 2px 4px; }}
RsElidedLabel {{ background-color: transparent; }}

/* --- 本体のテーマに指定の無い標準ウィジェット --- */
RsCheckBox {{ spacing: 8px; }}
RsCheckBox::indicator {{
    width: 16px;
    height: 16px;
    background-color: {INPUT_BG};
    border: 2px solid {BORDER};
}}
RsCheckBox::indicator:hover {{ border-color: {BORDER_HOVER}; }}
RsCheckBox::indicator:checked {{
    background-color: {ACCENT};
    border-color: {ACCENT};
}}
/* 本体のテーマは選択中の項目の文字色を指定しておらず、暗い背景に黒い文字になるため指定する。 */
RsList::item {{
    color: {TEXT};
    padding: 6px 8px;
}}
RsList::item:selected {{ color: {TEXT}; }}
RsTable {{
    background-color: {INPUT_BG};
    border: 2px solid {BORDER};
    gridline-color: {BORDER};
    outline: none;
}}
RsTable::item:hover {{ background-color: {ROW_HOVER}; }}
RsTable::item:selected {{
    background-color: {SELECTION_BG};
    color: {TEXT};
}}
RsTable QPushButton {{ padding: 2px 10px; }}
RsTable QHeaderView::section {{
    background-color: {SURFACE};
    border: none;
    border-bottom: 2px solid {BORDER};
    color: {TEXT_DIM};
    padding: 5px 8px;
}}
RsDateTimeEdit {{
    background-color: {INPUT_BG};
    border: 2px solid {BORDER};
    color: {TEXT};
    padding: 5px 8px;
}}
RsDateTimeEdit:focus {{ border-color: {ACCENT}; }}
RsDateTimeEdit:disabled {{ color: {TEXT_DISABLED}; }}
/* 無効な入力欄は背景と枠も落とし、操作できないことを明確にする。 */
RsFormDialog QLineEdit:disabled {{
    background-color: {SURFACE};
    border-color: {SURFACE};
    color: {TEXT_DISABLED};
}}
RsFormDialog QLabel:disabled {{ color: {TEXT_DISABLED}; }}
QLabel#rsPriceError {{
    color: {DANGER_TEXT};
    font-size: 11px;
}}
/* 本体のテーマは無効な強調ボタンの色を指定しておらず、押せるように見えるため指定する。 */
RsFormDialog QPushButton[primary="true"]:disabled, RsClockOutDialog QPushButton[primary="true"]:disabled {{
    background-color: {SURFACE};
    border-color: {SURFACE};
    color: {TEXT_DISABLED};
}}

/* --- ユーザー画面の下の帯 --- */
QWidget#rsBottomBar {{
    background-color: {SURFACE};
    border-top: 2px solid {BORDER};
}}
QPushButton#rsTotalButton {{
    font-size: 16px;
    padding: 6px 20px;
}}
QLabel#rsStatusLabel {{
    background-color: transparent;
    color: {TEXT_DIM};
    font-size: 11px;
}}
QLabel#rsStatusLabel[rsWarning="true"] {{
    color: {DANGER_TEXT};
    font-weight: 700;
}}

/* --- 管理者メニューの、集計の合計額 --- */
QLabel#rsTotalLabel {{
    font-size: 15px;
    font-weight: 700;
}}

/* --- 共有 --- */
QLabel#rsSyncWarning {{
    background-color: {SURFACE};
    border-bottom: 2px solid {BORDER};
    color: {DANGER_TEXT};
    font-weight: 700;
    padding: 4px 12px;
}}
QLabel#rsSyncError {{ color: {DANGER_TEXT}; }}
RsSyncSection {{
    border: 2px solid {BORDER};
    margin-top: 12px;
    padding: 18px 10px 10px 10px;
}}
RsSyncSection::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0px 4px;
    color: {TEXT_DIM};
}}
"""
"""このプラグインのウィジェット向けに、アプリケーション全体のスタイルシートへ追加する指定。"""


def set_style_property(widget: QWidget, name: str, value: bool) -> None:
    """スタイルシートが参照するプロパティを変更し、表示中でも見た目に反映する。"""
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class RsElidedLabel(QLabel):
    """幅に収まらない文字を「…」で省略するラベル。幅を押し広げず、全文はツールチップで読める。"""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self.setText(text)

    # ====================
    # Override
    # ====================
    def setText(self, text: str) -> None:  # noqa: N802  Qtのメソッド名に合わせる
        """文字を設定し、省略されても読めるようツールチップにも入れる。"""
        super().setText(text)
        self.setToolTip(text)

    def minimumSizeHint(self) -> QSize:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """文字の長さに関わらず縮められるようにする。"""
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, event: QPaintEvent) -> None:
        """現在の幅で省略した文字を描く。"""
        painter = QPainter(self)
        rect = self.contentsRect()
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class RsCheckBox(QCheckBox):
    """このプラグインの配色を適用するためのチェックボックス。"""


class RsList(QListWidget):
    """このプラグインの配色を適用するための、文字だけの一覧。"""


class RsDateTimeEdit(QDateTimeEdit):
    """このプラグインの配色を適用するための日時の入力欄（数字を打つか、上下キーで変える）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self.setDisplayFormat(_DATE_TIME_FORMAT)
        # 枠線をスタイルシートで指定すると増減ボタンの矢印が描かれなくなるため、ボタン自体を出さない
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)

    # ====================
    # Public
    # ====================
    def value(self) -> datetime:
        """入力されている日時を返す。"""
        return self.dateTime().toPython()

    def set_value(self, moment: datetime) -> None:
        """日時を設定する（分単位。秒以下は捨てる）。"""
        self.setDateTime(_to_qdatetime(moment))


class RsUserCombo(QComboBox):
    """マウスホイールで選択が変わらないユーザー選択欄。

    カーソルを乗せたままホイールを回しただけで、気付かないうちに別のユーザーの記録に
    なってしまわないようにする（一覧を開いている間のスクロールには影響しない）。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """検索入力と、人数が多くても見渡しやすい一覧を設定する。"""
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMaxVisibleItems(20)
        completer = self.completer()
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        if self.lineEdit() is not None:
            self.lineEdit().setPlaceholderText("名前を入力して検索")

    # ====================
    # Override
    # ====================
    def wheelEvent(self, event: QWheelEvent) -> None:
        """選択を変えずに、親へ任せる。"""
        event.ignore()

    def showPopup(self) -> None:
        """長い名前が切れにくい幅で、候補一覧を開く。"""
        width = max(
            self.width(),
            min(
                420,
                max(
                    (self.fontMetrics().horizontalAdvance(self.itemText(i)) + 40 for i in range(self.count())),
                    default=0,
                ),
            ),
        )
        self.view().setMinimumWidth(width)
        super().showPopup()


class _RsNumericEdit(QLineEdit):
    """半角の数字を入力する欄の共通部分。

    日本語入力がオンのままでも半角の数字が入るよう、この欄では日本語入力を使わない。
    """

    def __init__(self, pattern: str, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            pattern: 入力できる文字列の正規表現。空欄や入力途中の文字列も当てはまるようにする。
        """
        super().__init__(parent)
        self.setValidator(QRegularExpressionValidator(QRegularExpression(pattern), self))
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, False)
        self.editingFinished.connect(self._normalize)

    # ====================
    # Override
    # ====================
    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """全選択する。初期値の「0」を残したまま打って「30」のようになるのを防ぐ。"""
        super().focusInEvent(event)
        # クリックでフォーカスした場合、この後の処理でカーソル位置が決まり選択が解除されるため、その後に行う
        QTimer.singleShot(0, self.selectAll)

    # ====================
    # Private
    # ====================
    def _normalize(self) -> None:
        """入力を終えたときに、数としての表記に直す。派生クラスで実装する。"""
        raise NotImplementedError


class RsNumberEdit(_RsNumericEdit):
    """0以上の整数の入力欄。"""

    def __init__(self, max_digits: int, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(f"[0-9]{{0,{max_digits}}}", parent)
        self.set_value(0)

    # ====================
    # Public
    # ====================
    def value(self) -> int:
        """入力されている数を返す。空欄は0とみなす。"""
        return int(self.text() or "0")

    def set_value(self, value: int) -> None:
        """数を設定する。"""
        self.setText(str(value))

    # ====================
    # Private
    # ====================
    def _normalize(self) -> None:
        """空欄や先頭の余分な0を、数としての表記に直す。"""
        self.set_value(self.value())


class RsCoefficientEdit(_RsNumericEdit):
    """0以上の係数の入力欄（整数部・小数部とも3桁まで）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(r"[0-9]{0,3}(\.[0-9]{0,3})?", parent)
        self.set_value(Decimal(1))

    # ====================
    # Public
    # ====================
    def value(self) -> Decimal:
        """入力されている係数を返す。空欄は、掛けても変わらない1とみなす。"""
        text = self.text()
        return Decimal(1) if text in ("", ".") else Decimal(text)

    def set_value(self, value: Decimal) -> None:
        """係数を設定する。小数部の余分な0は表示しない。"""
        self.setText(f"{value.normalize():f}")

    # ====================
    # Private
    # ====================
    def _normalize(self) -> None:
        """空欄や余分な0を、数としての表記に直す。"""
        self.set_value(self.value())


class RsItemCell(QFrame):
    """品目1つ分の入力欄（品目名・単価と、チェックボックスまたは数量欄）。"""

    quantity_changed = Signal()

    def __init__(
        self, item: Item, amount_display: AmountDisplay = AmountDisplay.FULL, parent: QWidget | None = None
    ) -> None:
        """初期化。"""
        super().__init__(parent)
        self._item = item
        self._amount_display = amount_display
        self._checkbox: RsCheckBox | None = None
        self._quantity_edit: RsNumberEdit | None = None
        self._price_combo: QComboBox | None = None
        self.setFixedHeight(_ITEM_CELL_HEIGHT + (28 if len(item.prices) > 1 else 0))

        # 単価は途中で切れると別の金額に見えるため、省略せずに幅を確保する
        self._price_label = QLabel()
        self._price_label.setProperty("dim", True)

        input_row = QHBoxLayout()
        input_row.setSpacing(2)
        input_row.addWidget(self._price_label, 1)
        if item.input_type is InputType.CHECKBOX:
            self._add_checkbox(input_row)
        else:
            self._add_quantity_controls(input_row)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 6, 4)
        layout.setSpacing(2)
        layout.addWidget(RsElidedLabel(item.name))
        if len(item.prices) > 1:
            self._price_combo = QComboBox()
            for option in item.prices:
                self._price_combo.addItem(option.name or "（名称なし）", option.price)
            self._price_combo.currentIndexChanged.connect(self._on_price_changed)
            layout.addWidget(self._price_combo)
        layout.addLayout(input_row)
        self._refresh_price_label()

    # ====================
    # Public
    # ====================
    @property
    def item(self) -> Item:
        """入力対象の品目。"""
        return self._item

    def quantity(self) -> int:
        """入力されている数量を返す。"""
        if self._checkbox is not None:
            return int(self._checkbox.isChecked())
        assert self._quantity_edit is not None
        return self._quantity_edit.value()

    def set_quantity(self, quantity: int) -> None:
        """数量を設定する。入力できる範囲を外れる場合は、範囲内に収める。"""
        if self._checkbox is not None:
            self._checkbox.setChecked(quantity > 0)
            return
        assert self._quantity_edit is not None
        self._quantity_edit.set_value(max(0, min(quantity, self._item.max_quantity)))

    def price_index(self) -> int:
        """選択中の価格の位置を返す。"""
        return self._price_combo.currentIndex() if self._price_combo is not None else 0

    def set_price_index(self, index: int) -> None:
        """価格の位置を、選べる範囲内で設定する。"""
        if self._price_combo is not None:
            self._price_combo.setCurrentIndex(max(0, min(index, self._price_combo.count() - 1)))

    def to_sale_line(self) -> SaleLine:
        """現在の入力を、取引の内訳1行分にする。"""
        option = self._selected_price()
        has_named_choice = len(self._item.prices) > 1 and bool(option.name)
        name = f"{self._item.name}（{option.name}）" if has_named_choice else self._item.name
        return SaleLine(item_id=self._item.item_id, name=name, unit_price=option.price, quantity=self.quantity())

    # ====================
    # Override
    # ====================
    def mousePressEvent(self, event: QMouseEvent) -> None:
        """離したときに判定できるよう、押下を受け取る。"""
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """チェックボックスの品目は、枠内のどこをクリックしても切り替えられるようにする。"""
        is_click = event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint())
        if self._checkbox is not None and is_click:
            self._checkbox.toggle()

    # ====================
    # Private
    # ====================
    def _add_checkbox(self, row: QHBoxLayout) -> None:
        """チェックボックスを`row`に追加する。"""
        self._checkbox = RsCheckBox()
        # 数量欄の品目と品目名の高さを揃える
        self._checkbox.setFixedHeight(_STEP_BUTTON_SIZE)
        self._checkbox.toggled.connect(self._on_changed)
        row.addWidget(self._checkbox)

    def _add_quantity_controls(self, row: QHBoxLayout) -> None:
        """「−」ボタン・数量欄・「＋」ボタンを`row`に追加する。"""
        self._quantity_edit = RsNumberEdit(len(str(self._item.max_quantity)))
        self._quantity_edit.setFixedSize(_QUANTITY_EDIT_WIDTH, _STEP_BUTTON_SIZE)
        self._quantity_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._quantity_edit.textChanged.connect(self._on_changed)

        row.addWidget(self._make_step_button("−", -1))
        row.addWidget(self._quantity_edit)
        row.addWidget(self._make_step_button("＋", 1))

    def _make_step_button(self, text: str, step: int) -> QPushButton:
        """押すたびに数量を`step`だけ変えるボタンを作る。長押しでは連続入力しない。"""
        button = QPushButton(text)
        button.setFixedSize(_STEP_BUTTON_SIZE, _STEP_BUTTON_SIZE)
        button.setAutoRepeat(False)
        button.clicked.connect(lambda: self.set_quantity(self.quantity() + step))
        return button

    def _on_changed(self) -> None:
        """入力の有無を見た目に反映し、変更を通知する。"""
        if self._quantity_edit is not None and self._quantity_edit.value() > self._item.max_quantity:
            self._quantity_edit.set_value(self._item.max_quantity)
            return
        set_style_property(self, "rsSelected", self.quantity() > 0)
        self.quantity_changed.emit()

    def _selected_price(self) -> ItemPrice:
        """選択中の価格を返す。"""
        return self._item.prices[self.price_index()]

    def _refresh_price_label(self) -> None:
        """選択中の価格を表示する。"""
        self._price_label.setText(format_yen(self._selected_price().price, self._amount_display))

    def _on_price_changed(self) -> None:
        """価格選択を合計へ反映する。"""
        self._refresh_price_label()
        self.quantity_changed.emit()


class RsCellText(NamedTuple):
    """表のセルに表示する文字と、並べ替えるときに比べる値。"""

    text: str
    sort_key: float | datetime
    """金額や日時は、表示する文字のまま比べると正しい順にならないため、元の値を入れる。"""


def yen_cell(amount: int) -> RsCellText:
    """金額のセルの内容を返す。"""
    return RsCellText(format_yen(amount), amount)


def count_cell(count: int) -> RsCellText:
    """件数や数量のセルの内容を返す。"""
    return RsCellText(f"{count:,}", count)


class RsTable(QTableWidget):
    """1行が1件のデータに対応する、読み取り専用の表。

    見出しをクリックするたびに、その列の昇順、降順、元の並びの順に切り替わる。
    """

    rows_arranged = Signal(list)
    """行を並べ終えたときに、上の行から順のデータのIDを渡す。行に置いたウィジェットは並べ直すと消えるため、置き直す。"""

    def __init__(
        self,
        headers: Sequence[str],
        numeric_columns: Collection[int] = (),
        stretch_column: int = 0,
        strikes_inactive: bool = False,
        is_sortable: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        """初期化。

        Args:
            headers: 列の見出し。空の見出しの列では並べ替えない。
            numeric_columns: 桁を見比べられるよう、右寄せにする列。
            stretch_column: 余った幅いっぱいに広げる列。
            strikes_inactive: 無効な行に取り消し線を引くかどうか。
            is_sortable: 見出しのクリックで並べ替えられるようにするかどうか。
        """
        super().__init__(0, len(headers), parent)
        self._headers = list(headers)
        self._numeric_columns = numeric_columns
        self._strikes_inactive = strikes_inactive
        self._rows: list[tuple[int | str, Sequence[str | RsCellText], bool]] = []
        self._sort_column: int | None = None
        self._is_descending = False
        # ひらがなとカタカナが分かれたり、「品目10」が「品目2」より前に来たりしない順で、文字を比べる
        self._collator = QCollator(QLocale(QLocale.Language.Japanese))
        self._collator.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._collator.setNumericMode(True)

        self.setHorizontalHeaderLabels(self._headers)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(stretch_column, QHeaderView.ResizeMode.Stretch)
        for column in numeric_columns:
            self.horizontalHeaderItem(column).setTextAlignment(_NUMERIC_ALIGNMENT)
        if is_sortable:
            for column, text in enumerate(self._headers):
                self.horizontalHeaderItem(column).setToolTip("クリックで並べ替え" if text else "")
            header.sectionClicked.connect(self._switch_sort)
            # 続けて素早く押すと、2回目はクリックとして通知されない
            header.sectionDoubleClicked.connect(self._switch_sort)

    # ====================
    # Public
    # ====================
    def set_rows(self, rows: Sequence[tuple[int | str, Sequence[str | RsCellText], bool]]) -> None:
        """表の内容を置き換える。並べ替えは続けたままにし、選択中だったデータが残っていれば、選択し直す。

        置き換えの途中の選択の変化は通知しない。選択に応じた表示は、呼び出した側で更新する。

        Args:
            rows: (データのID, 各列の内容, 有効かどうか)の一覧。無効な行は控えめな色で表示する。
        """
        self._rows = list(rows)
        self._arrange_rows()

    def current_id(self) -> int | str | None:
        """選択中の行のデータのIDを返す。選択が無ければ`None`。"""
        selected = self.selectedItems()
        return selected[0].data(Qt.ItemDataRole.UserRole) if selected else None

    # ====================
    # Private
    # ====================
    def _switch_sort(self, column: int) -> None:
        """クリックされた見出しの列の、並べ替えの状態を次へ進める。"""
        if not self._headers[column]:
            return
        if column != self._sort_column:
            self._sort_column, self._is_descending = column, False
        elif not self._is_descending:
            self._is_descending = True
        else:
            self._sort_column = None

        mark = "▼" if self._is_descending else "▲"
        for index, text in enumerate(self._headers):
            self.horizontalHeaderItem(index).setText(f"{text} {mark}" if index == self._sort_column else text)
        self._arrange_rows()

    def _arrange_rows(self) -> None:
        """並べ替えの状態に合わせた順で、表の行を作り直す。"""
        rows = self._sorted_rows()
        selected_id = self.current_id()
        self.blockSignals(True)
        self.setRowCount(0)
        self.setRowCount(len(rows))
        for row, (data_id, contents, is_active) in enumerate(rows):
            for column, content in enumerate(contents):
                cell = QTableWidgetItem(content.text if isinstance(content, RsCellText) else content)
                cell.setData(Qt.ItemDataRole.UserRole, data_id)
                if column in self._numeric_columns:
                    cell.setTextAlignment(_NUMERIC_ALIGNMENT)
                if not is_active:
                    cell.setForeground(QBrush(QColor(TEXT_DISABLED)))
                    font = cell.font()
                    font.setStrikeOut(self._strikes_inactive)
                    cell.setFont(font)
                self.setItem(row, column, cell)
        self.blockSignals(False)
        data_ids = [data_id for data_id, _, _ in rows]
        self.rows_arranged.emit(data_ids)

        # 選択すると、その時点の内容で列幅が決まる。途中で選択すると、残りの行を入れるたびに計算し直されて
        # 極端に遅くなり、ウィジェットを置く前に選択すると、その幅が足りなくなるため、最後に選択する
        if selected_id in data_ids:
            self.blockSignals(True)
            self.selectRow(data_ids.index(selected_id))
            self.blockSignals(False)

    def _sorted_rows(self) -> list[tuple[int | str, Sequence[str | RsCellText], bool]]:
        """並べ替えた行を返す。比べる値が同じ行は、元の並びのままにする。"""
        column = self._sort_column
        if column is None:
            return self._rows
        text_key = cmp_to_key(self._collator.compare)

        def sort_key(row: tuple[int | str, Sequence[str | RsCellText], bool]) -> object:
            """並べ替える列の、比べる値を返す。"""
            content = row[1][column]
            return content.sort_key if isinstance(content, RsCellText) else text_key(content)

        return sorted(self._rows, key=sort_key, reverse=self._is_descending)


class RsClockOutDialog(QDialog):
    """退勤の打刻忘れのときに、実際の退勤日時を入力するダイアログ。"""

    def __init__(self, clock_in_at: datetime, now: datetime, parent: QWidget) -> None:
        """初期化。

        Args:
            clock_in_at: 出勤日時。これより前の日時は入力できない。
            now: 現在の日時。これより後の日時は入力できない。
        """
        super().__init__(parent)
        self.setWindowTitle("退勤日時の入力")
        self._clock_in_at = clock_in_at

        message = QLabel(
            f"{clock_in_at:%Y/%m/%d %H:%M} の出勤から時間が経っています。\n実際に退勤した日時を入力してください。"
        )
        self._edit = RsDateTimeEdit()
        self._edit.setDateTimeRange(_to_qdatetime(clock_in_at), _to_qdatetime(now))
        self._edit.set_value(clock_in_at)
        self._edit.dateTimeChanged.connect(self._update_save_button)

        self._save_button = QPushButton("退勤を記録")
        self._save_button.setProperty("primary", True)
        self._save_button.clicked.connect(self.accept)
        cancel_button = QPushButton("キャンセル")
        cancel_button.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self._save_button)
        buttons.addWidget(cancel_button)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(message)
        layout.addWidget(self._edit)
        layout.addLayout(buttons)
        self._update_save_button()

    # ====================
    # Public
    # ====================
    def clock_out_at(self) -> datetime:
        """入力された退勤日時を返す。"""
        return self._edit.value()

    # ====================
    # Private
    # ====================
    def _update_save_button(self) -> None:
        """初期値（出勤日時）のまま誤って記録しないよう、変更されるまで保存できなくする。"""
        self._save_button.setEnabled(self.clock_out_at() > self._clock_in_at)


def _to_qdatetime(moment: datetime) -> QDateTime:
    """日時をQtの型に変換する（分単位。秒以下は捨てる）。"""
    return QDateTime(QDate(moment.year, moment.month, moment.day), QTime(moment.hour, moment.minute))
