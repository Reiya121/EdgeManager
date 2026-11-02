"""クリップボード履歴の一覧1行分のウィジェット部品。
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter, QPaintEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from main.ui import ACCENT

from .models import ClipEntry

_PIN_MARK = "★"
_TOOLTIP_MAX_CHARS = 1000
"""ツールチップに表示する本文の最大文字数。長いテキストでツールチップが画面を覆わないようにする。"""

STYLESHEET = f"""
/* 本体テーマの`QWidget`の背景色がラベルにも塗られると、一覧の行の背景（ホバー・選択時の色）が
   ラベルの部分だけ隠れてしまうため、行の中のラベルは透過させる。 */
ClipRow QLabel {{
    background-color: transparent;
}}
QLabel[clipPinMark="true"] {{
    color: {ACCENT};
    font-weight: 700;
}}
"""


def _first_line(text: str) -> str:
    """一覧に表示する、最初の空でない行を返す。"""
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def _format_meta(entry: ClipEntry, now: datetime) -> str:
    """コピーした時刻・文字数・行数を、一覧の右側に添える短い文字列にする。"""
    time_format = "%H:%M" if entry.copied_at.date() == now.date() else "%m/%d %H:%M"
    parts = [entry.copied_at.strftime(time_format), f"{len(entry.text)}文字"]
    line_count = len(entry.text.splitlines())
    if line_count > 1:
        parts.append(f"{line_count}行")
    return " · ".join(parts)


def _format_tooltip(text: str) -> str:
    """ツールチップに表示する本文を返す。長すぎる場合は先頭だけにする。"""
    if len(text) <= _TOOLTIP_MAX_CHARS:
        return text
    return f"{text[:_TOOLTIP_MAX_CHARS]}…"


class ElidedLabel(QLabel):
    """幅に収まらないテキストを、末尾を「…」で省略して1行で表示するラベル。

    通常のQLabelは文字列の長さに応じて最小幅が広がるため、長い1行をそのまま入れると一覧が
    横に広がってしまう。幅は親のレイアウトに任せ、描画時に収まる長さへ省略する。
    """

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    # ====================
    # Override
    # ====================
    def minimumSizeHint(self) -> QSize:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """テキストの長さに関わらず、横方向の最小幅を0にする。"""
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, event: QPaintEvent) -> None:
        """幅に収まるよう末尾を省略したテキストを描画する。"""
        painter = QPainter(self)
        rect = self.contentsRect()
        elided = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, int(self.alignment() | Qt.AlignmentFlag.AlignVCenter), elided)


class ClipRow(QWidget):
    """履歴1件分の行（ピン留めの印 + 本文の1行目 + 時刻・文字数）。"""

    def __init__(self, entry: ClipEntry, now: datetime | None = None, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            entry: 表示する履歴の項目。
            now: 時刻表示の基準にする現在時刻（今日コピーしたものは時刻だけを表示する）。省略時は現在時刻。
        """
        super().__init__(parent)
        self.setToolTip(_format_tooltip(entry.text))

        pin_label = QLabel(_PIN_MARK)
        pin_label.setProperty("clipPinMark", True)
        pin_label.setToolTip("ピン留め中（アプリを終了しても残ります）")
        pin_label.setVisible(entry.pinned)

        self._preview_label = ElidedLabel(_first_line(entry.text))

        meta_label = QLabel(_format_meta(entry, now or datetime.now()))
        meta_label.setProperty("dim", True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(8)
        layout.addWidget(pin_label)
        layout.addWidget(self._preview_label, 1)
        layout.addWidget(meta_label)

    # ====================
    # Public
    # ====================
    def preview_text(self) -> str:
        """一覧に表示している本文（省略前の1行目）を返す。"""
        return self._preview_label.text()
