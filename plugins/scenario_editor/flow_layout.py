"""ツールバー・書式バーなど、幅に応じて折り返す表示に使う左詰めレイアウト。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QSizePolicy, QWidget


class FlowLayout(QLayout):
    """子ウィジェットを左詰めで並べ、幅に収まらない分は次の行に折り返すレイアウト。"""

    def __init__(self, parent: QWidget | None = None, margin: int = 0, spacing: int = 6) -> None:
        """初期化。

        Args:
            parent: レイアウトを設定する親ウィジェット。
            margin: 上下左右の余白。
            spacing: アイテム間の間隔。
        """
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self.setSpacing(spacing)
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

    def itemAt(self, index: int) -> QLayoutItem | None:  # type: ignore[override]
        """指定インデックスのアイテムを返す（削除はしない）。範囲外なら`None`。

        PySide6のスタブは戻り値を非Optionalとして宣言しているが、実際のQt実装は
        範囲外の場合Noneを返すため、実挙動に合わせて型を上書きしている。
        """
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:  # type: ignore[override]
        """指定インデックスのアイテムを取り除いて返す。範囲外なら`None`。"""
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        """このレイアウトはどの方向にも拡張しない。"""
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        """幅に応じて折り返すため、高さは幅に依存する。"""
        return True

    def heightForWidth(self, width: int) -> int:
        """指定幅で折り返した場合に必要な高さを返す。"""
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        """矩形を設定し、実際に子アイテムを配置する。"""
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        """推奨サイズ（最小サイズと同じ）を返す。"""
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        """全アイテムの最小サイズを包含する、余白込みの最小サイズを返す。"""
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    # ====================
    # Private
    # ====================
    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        """左詰め・折り返しでアイテムを配置し、使用した高さを返す。

        Args:
            test_only: Trueの場合は実際の配置は行わず、必要な高さの計算のみ行う。
        """
        x = rect.x()
        y = rect.y()
        line_height = 0
        spacing = self.spacing()

        for item in self._items:
            item_size = item.sizeHint()
            item.widget().setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            next_x = x + item_size.width() + spacing
            if next_x - spacing > rect.right() and line_height > 0:
                x = rect.x()
                y = y + line_height + spacing
                next_x = x + item_size.width() + spacing
                line_height = 0

            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item_size))

            x = next_x
            line_height = max(line_height, item_size.height())

        return y + line_height - rect.y()
