"""キャラクターDBの画面で使うウィジェット部品と、そのスタイルシート。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QMimeData, QSize, Qt
from PySide6.QtGui import QDragEnterEvent, QKeyEvent, QPainter, QPaintEvent, QResizeEvent, QWheelEvent
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from main.ui import BORDER, DANGER_TEXT, SURFACE, TEXT_DISABLED

from .constants import FIELD_CELL_MIN_WIDTH, MAX_FIELD_COLUMNS

STYLESHEET = f"""
/* ツールバーの状態表示は帯の幅いっぱいに広がるため、背景を透過させて帯の色と下線を隠さないようにする。 */
CharacterDbElidedLabel {{
    background-color: transparent;
}}
/* 所属・能力・武器の1件分の枠。 */
CharacterDbEntryRow {{
    background-color: {SURFACE};
    border: 2px solid {BORDER};
}}
CharacterDbEntryRow QLabel {{
    background-color: transparent;
}}
/* 一覧の操作や並べ替えの小さなボタンは、本体の既定より余白を詰めて、狭いパネルにも収まるようにする。 */
QPushButton[characterDbCompact="true"] {{
    padding: 3px 10px;
}}
/* 本体のテーマでは、primary・dangerのボタンは押せないときも押せるときと同じ色になるため、
   押せる・押せないが変わるこのプラグインのボタンに限って、押せないときの見た目を付ける。 */
QPushButton[characterDbCompact="true"]:disabled,
QPushButton[characterDbToolButton="true"]:disabled {{
    background-color: {SURFACE};
    border-color: {SURFACE};
    color: {TEXT_DISABLED};
}}
/* 入力もできる選択欄の中の入力欄には、本体のテーマの入力欄の枠と余白が重ねてかかり、文字が切れるため外す。 */
CharacterDbComboBox QLineEdit {{
    background-color: transparent;
    border: none;
    padding: 0px;
}}
/* 見直した方がよさそうな箇所の警告。 */
QLabel[characterDbWarning="true"] {{
    color: {DANGER_TEXT};
}}
"""
"""このプラグインのウィジェット向けに、アプリケーション全体のスタイルシートへ追加する指定。"""


def has_local_files(mime: QMimeData) -> bool:
    """ドラッグ中のデータに、ローカルのファイル・フォルダが含まれているか。"""
    return mime.hasUrls() and any(url.isLocalFile() for url in mime.urls())


class CharacterDbLineEdit(QLineEdit):
    """1行の入力欄。ファイルのドロップは受け付けず、タブ（ファイルを開く）に任せる。

    通常の入力欄にファイルをドロップすると、ファイルのURLが文字として入ってしまうため。
    """

    # ====================
    # Override
    # ====================
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """ファイルのドラッグは受け付けず、親のウィジェットへ回す。"""
        if has_local_files(event.mimeData()):
            event.ignore()
            return
        super().dragEnterEvent(event)


class CharacterDbComboBox(QComboBox):
    """入力もできる選択欄。他のキャラクターで使われている値から選べる。

    マウスホイールでは値を変えない。フォームをスクロールしている途中でカーソルが欄の上に来ると、
    気付かないうちに値が変わってしまうため。ホイールはフォームのスクロールに回す。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self.setEditable(True)
        self.setLineEdit(CharacterDbLineEdit())
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # 候補に長い値があっても欄の幅が広がらないよう、幅はレイアウトに任せる
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(6)

    # ====================
    # Override
    # ====================
    def wheelEvent(self, event: QWheelEvent) -> None:
        """ホイールでは値を変えず、親（フォームのスクロール）に回す。"""
        event.ignore()


class CharacterDbSearchEdit(CharacterDbLineEdit):
    """Escで検索語を消す検索欄。フォーカスがある間は、Escでパネルを隠さない。"""

    # ====================
    # Override
    # ====================
    def event(self, event: QEvent) -> bool:
        """Escを、パネルのショートカットより先に自分で受け取る。"""
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and event.key() == Qt.Key.Key_Escape
            and self.text()
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Escで検索語を消す。"""
        if event.key() == Qt.Key.Key_Escape and self.text():
            self.clear()
            return
        super().keyPressEvent(event)


class CharacterDbTextEdit(QTextEdit):
    """複数行の入力欄。内容に合わせて高さが伸び縮みする（上限を超えるとスクロールする）。

    書式は持たず、貼り付けた文字列も書式を外して入れる。Tabキーは文字として入れず、次の欄へ移る。
    """

    def __init__(self, min_lines: int = 2, max_lines: int = 14, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            min_lines: 内容が少なくても確保する行数。
            max_lines: これより長い内容はスクロールして見る。
        """
        super().__init__(parent)
        self._min_lines = min_lines
        self._max_lines = max_lines
        self._frame_height = 0
        """枠・余白の分の高さ。レイアウトされるまで分からないため、実際の大きさから求めて覚えておく。"""
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.document().documentLayout().documentSizeChanged.connect(self._fit_height)
        self._fit_height()

    # ====================
    # Override
    # ====================
    def canInsertFromMimeData(self, source: QMimeData) -> bool:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """ファイルのドロップ・貼り付けは受け付けない（ファイルのURLが文字として入らないようにする）。"""
        if has_local_files(source):
            return False
        return super().canInsertFromMimeData(source)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """幅が変わると折り返しが変わるため、高さを合わせ直す。"""
        super().resizeEvent(event)
        self._fit_height()

    # ====================
    # Private
    # ====================
    def _fit_height(self, *_args: object) -> None:
        """内容の高さに合わせて、欄の高さを決める。"""
        viewport_height = self.viewport().height()
        if self.isVisible() and viewport_height > 0:
            self._frame_height = self.height() - viewport_height
        frame_height = self._frame_height or 2 * self.frameWidth() + 12

        document = self.document()
        line_height = self.fontMetrics().lineSpacing()
        margin = 2 * document.documentMargin()
        content_height = min(
            max(document.size().height(), self._min_lines * line_height + margin),
            self._max_lines * line_height + margin,
        )
        height = int(content_height + frame_height + 0.5)
        if height != self.height() or self.minimumHeight() != height:
            self.setFixedHeight(height)


class CharacterDbElidedLabel(QLabel):
    """幅に収まらない文字列を、末尾を「…」で省略して1行で表示するラベル。

    通常のQLabelは文字列の長さに応じて最小幅が広がるため、長いメッセージ（パスを含む等）を入れると
    パネルを狭くしたときにツールバーがはみ出す。幅は親のレイアウトに任せ、描画時に収まる長さへ省略する。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    # ====================
    # Override
    # ====================
    def minimumSizeHint(self) -> QSize:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """文字列の長さに関わらず、横方向の最小幅を0にする。"""
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, event: QPaintEvent) -> None:
        """幅に収まるよう末尾を省略した文字列を描画する。"""
        painter = QPainter(self)
        rect = self.contentsRect()
        elided = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, int(self.alignment() | Qt.AlignmentFlag.AlignVCenter), elided)


class CharacterDbFieldGrid(QWidget):
    """名前付きの入力欄を、幅に応じた列数で格子状に並べる部品。

    横長のパネル（画面上端）では1行に複数の欄を並べ、縦長のパネル（画面の左右端）では1列にする。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self._cells: list[QWidget] = []
        self._columns = 1
        self._layout = QGridLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setHorizontalSpacing(12)
        self._layout.setVerticalSpacing(8)
        self._layout.setColumnStretch(0, 1)

    # ====================
    # Public
    # ====================
    def add_field(self, label: str, widget: QWidget) -> None:
        """見出し付きの入力欄を末尾に足す。"""
        caption = QLabel(label)
        caption.setProperty("dim", True)
        cell = QWidget()
        cell_layout = QVBoxLayout(cell)
        cell_layout.setContentsMargins(0, 0, 0, 0)
        cell_layout.setSpacing(4)
        cell_layout.addWidget(caption)
        cell_layout.addWidget(widget)
        self._cells.append(cell)
        index = len(self._cells) - 1
        self._layout.addWidget(cell, index // self._columns, index % self._columns)

    # ====================
    # Override
    # ====================
    def resizeEvent(self, event: QResizeEvent) -> None:
        """幅に応じて、1行に並べる欄の数を変える。"""
        super().resizeEvent(event)
        columns = max(1, min(MAX_FIELD_COLUMNS, event.size().width() // FIELD_CELL_MIN_WIDTH))
        if columns != self._columns:
            self._relayout(columns)

    # ====================
    # Private
    # ====================
    def _relayout(self, columns: int) -> None:
        """欄を`columns`列で並べ直す。"""
        for cell in self._cells:
            self._layout.removeWidget(cell)
        for column in range(max(columns, self._columns)):
            self._layout.setColumnStretch(column, 1 if column < columns else 0)
        for index, cell in enumerate(self._cells):
            self._layout.addWidget(cell, index // columns, index % columns)
        self._columns = columns
