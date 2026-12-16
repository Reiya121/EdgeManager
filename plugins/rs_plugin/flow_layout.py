"""品目の入力欄を、パネルの幅いっぱいに広げて並べるレイアウト"""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QWidget


class RsFlowLayout(QLayout):
    """子ウィジェットを同じ幅の列に並べて折り返し、右端に隙間が残らないよう列の幅を広げるレイアウト。"""

    def __init__(
        self,
        min_column_width: int,
        columns: int | None = None,
        margin: int = 0,
        spacing: int = 6,
        parent: QWidget | None = None,
    ) -> None:
        """初期化。

        Args:
            min_column_width: 1列の最小の幅。これより広い幅が必要な子ウィジェットがあれば、その幅にする。
                列がこれより狭くなる場合は、指定より列数を減らす。
            columns: 列数。`None`なら、幅と子ウィジェットの数に合わせて自動で決める。
            margin: 上下左右の余白。
            spacing: 子ウィジェット同士の間隔。
        """
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self.setSpacing(spacing)
        self._min_column_width = min_column_width
        self._columns = columns
        self._items: list[QLayoutItem] = []

    # ====================
    # Override
    # ====================
    def addItem(self, item: QLayoutItem) -> None:
        """アイテムを末尾に追加する。"""
        self._items.append(item)

    def count(self) -> int:
        """保持しているアイテム数を返す。"""
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        """指定インデックスのアイテムを返す（削除はしない）。範囲外なら`None`。"""
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        """指定インデックスのアイテムを取り除いて返す。範囲外なら`None`。"""
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        """このレイアウトはどの方向にも拡張を求めない。"""
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        """幅に応じて折り返すため、高さは幅に依存する。"""
        return True

    def heightForWidth(self, width: int) -> int:
        """指定幅で折り返した場合に必要な高さを返す。"""
        margins = self.contentsMargins()
        columns = self._column_count(width - margins.left() - margins.right())
        # 割り切れない場合は、端数の品目のためにもう1行使う
        rows = (len(self._items) + columns - 1) // columns
        content_height = rows * self._row_height() + max(0, rows - 1) * self.spacing()
        return margins.top() + content_height + margins.bottom()

    def setGeometry(self, rect: QRect) -> None:
        """矩形を設定し、実際に子アイテムを配置する。"""
        super().setGeometry(rect)
        area = rect.marginsRemoved(self.contentsMargins())
        spacing = self.spacing()
        columns = self._column_count(area.width())
        row_height = self._row_height()
        for index, item in enumerate(self._items):
            row, column = divmod(index, columns)
            # 割り切れない端数の分も右端に隙間を残さないよう、列の境界の位置から幅を求める
            left = column * (area.width() + spacing) // columns
            right = (column + 1) * (area.width() + spacing) // columns - spacing
            top = row * (row_height + spacing)
            item.setGeometry(QRect(area.x() + left, area.y() + top, right - left, row_height))

    def sizeHint(self) -> QSize:
        """推奨サイズ（最小サイズと同じ）を返す。"""
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        """1列で1行だけ並べるときの、余白込みの最小サイズを返す。"""
        margins = self.contentsMargins()
        return QSize(
            margins.left() + self._required_column_width() + margins.right(),
            margins.top() + self._row_height() + margins.bottom(),
        )

    # ====================
    # Private
    # ====================
    def _required_column_width(self) -> int:
        """全てのアイテムの内容が収まる、1列の最小の幅を返す。"""
        return max([self._min_column_width, *(item.minimumSize().width() for item in self._items)])

    def _row_height(self) -> int:
        """最も高いアイテムに合わせた、1行の高さを返す。"""
        return max((item.sizeHint().height() for item in self._items), default=0)

    def _column_count(self, width: int) -> int:
        """余白を除いた幅に対する列数（1以上）を返す。"""
        spacing = self.spacing()
        fitting = (width + spacing) // (self._required_column_width() + spacing)
        # 自動のときは、品目が1行に満たなくても右端まで埋まるよう、品目の数より多い列は作らない
        wanted = self._columns if self._columns is not None else len(self._items)
        return max(1, min(wanted, fitting))
