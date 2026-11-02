"""エッジ自動表示で使う、メニューバーや最小サイズの制約を持たない軽量な入れ物ウィンドウ。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QIcon,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPixmap,
    QPolygonF,
    QResizeEvent,
    QShortcut,
)
from PySide6.QtWidgets import QBoxLayout, QToolButton, QWidget

from main.core.models import DEFAULT_EDGE, Edge
from main.ui.theme import ACCENT, TEXT_DIM

_GRIP_THICKNESS = 6
_PIN_BUTTON_SIZE = 22
_PIN_BUTTON_MARGIN = 4
_PIN_ICON_PIXMAP_SIZE = 64
PIN_SHORTCUT = "Ctrl+Shift+P"
"""ピン留めを切り替えるショートカット（パネルがアクティブな間だけ有効）。"""
HIDE_SHORTCUT = "Esc"
"""パネルを隠すショートカット（パネルがアクティブな間だけ有効）。ピン留め中でも隠す。"""
_PIN_TOOLTIP_OFF = f"ピン留め（自動で隠さない）  {PIN_SHORTCUT}"
_PIN_TOOLTIP_ON = f"ピン留めを解除  {PIN_SHORTCUT}"
_GRIP_TOOLTIP = "ドラッグでサイズ変更（ダブルクリックで既定のサイズに戻す）"


@runtime_checkable
class CornerWidgetHost(Protocol):
    """ピンボタンを自前のレイアウト内（タブバーの隣など）に置ける中身が満たすインターフェース。

    パネルの上に重ねて置くと、中身の右上にある操作部品（タブのスクロールボタン等）と
    重なってしまうため、中身の側で場所を確保できる場合はそちらに任せる。
    """

    def set_corner_widget(self, widget: QWidget | None) -> None:
        """右上の角に置くウィジェットを設定する（Noneで取り外す）。"""
        ...


def _paint_pin_pixmap(color: str, pinned: bool) -> QPixmap:
    """画鋲の形をしたピンアイコンを描画する。

    ピン留め中はまっすぐ立った画鋲、解除中は45°傾けた画鋲にして、状態を形でも見分けられるようにする。
    """
    pixmap = QPixmap(_PIN_ICON_PIXMAP_SIZE, _PIN_ICON_PIXMAP_SIZE)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    # 16x16の座標系で描く。
    painter.scale(_PIN_ICON_PIXMAP_SIZE / 16, _PIN_ICON_PIXMAP_SIZE / 16)
    if not pinned:
        painter.translate(8, 8)
        painter.rotate(45)
        painter.translate(-8, -8)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRect(QRectF(5, 1, 6, 2))  # 頭
    body = QPolygonF(
        [QPointF(6, 3), QPointF(10, 3), QPointF(10, 7), QPointF(12, 10), QPointF(4, 10), QPointF(6, 7)]
    )
    painter.drawPolygon(body)  # 胴
    painter.drawRect(QRectF(7.25, 10, 1.5, 5))  # 針
    painter.end()
    return pixmap


def _build_pin_icon() -> QIcon:
    """ピンボタン用に、オン/オフそれぞれの見た目を持つアイコンを作る。"""
    icon = QIcon()
    icon.addPixmap(_paint_pin_pixmap(TEXT_DIM, pinned=False), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(_paint_pin_pixmap(ACCENT, pinned=True), QIcon.Mode.Normal, QIcon.State.On)
    return icon


class _ResizeGrip(QWidget):
    """パネルの内側の辺をドラッグしてサイズ変更するための細いつまみ。

    細く目立たないため、カーソルを乗せるとアクセント色で光らせて存在に気付けるようにする
    （配色は`theme.py`の`QWidget#resizeGrip`を参照）。
    """

    dragged = Signal(int)
    drag_finished = Signal()
    reset_requested = Signal()
    """ダブルクリックで、パネルサイズを既定値へ戻すよう求められたときに発火する。"""

    def __init__(self, vertical_drag: bool, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            vertical_drag: 上下ドラッグでサイズ変更するなら`True`（上端ドック用）、
                左右ドラッグでサイズ変更するなら`False`（左端/右端ドック用）。
        """
        super().__init__(parent)
        self._vertical_drag = vertical_drag
        self._drag_origin: int | None = None
        self.setObjectName("resizeGrip")
        # 素のQWidget派生クラスは、これを指定しないとスタイルシートの背景色が描画されない。
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(_GRIP_TOOLTIP)
        if vertical_drag:
            self.setFixedHeight(_GRIP_THICKNESS)
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        else:
            self.setFixedWidth(_GRIP_THICKNESS)
            self.setCursor(Qt.CursorShape.SizeHorCursor)

    # ====================
    # Override
    # ====================
    def mousePressEvent(self, event: QMouseEvent) -> None:
        """ドラッグ開始位置を記録する。"""
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_origin = self._axis_pos(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """ドラッグ中の移動量を`dragged`シグナルで通知する。"""
        if self._drag_origin is None:
            return
        current = self._axis_pos(event.globalPosition().toPoint())
        delta = current - self._drag_origin
        self._drag_origin = current
        if delta != 0:
            self.dragged.emit(delta)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """ドラッグ終了を`drag_finished`シグナルで通知する。"""
        if event.button() == Qt.MouseButton.LeftButton and self._drag_origin is not None:
            self._drag_origin = None
            self.drag_finished.emit()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """ダブルクリックで、パネルサイズを既定値へ戻すよう求める。"""
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_origin = None
            self.reset_requested.emit()

    # ====================
    # Private
    # ====================
    def _axis_pos(self, global_pos: QPoint) -> int:
        """ドラッグ方向に応じて、判定に使う軸（縦ならy、横ならx）の座標を取り出す。"""
        return global_pos.y() if self._vertical_drag else global_pos.x()


class EdgePanel(QWidget):
    """中身を一時的に受け取って表示するための専用ウィンドウ。

    QMainWindowが持つメニューバーや`setMinimumSize`による最小サイズ制約を引き継がないため、
    モニター端いっぱいの狭いパネルとして表示してもレイアウトが崩れない。
    内側の辺（画面端に接していない側）にはドラッグでサイズ変更できるつまみを備える。
    上・左・右いずれの端にもドッキングできる（下端はタスクバーと干渉しやすいため対象外）。
    パネルがアクティブな間は、`HIDE_SHORTCUT`で隠すよう求め（`hide_requested`）、`PIN_SHORTCUT`で
    ピン留めを切り替えられる。
    右上にはピンボタンを置き、オンの間はカーソルが外れても自動で隠さない
    （判定自体は`EdgeAutoHideController`が`is_pinned()`を参照して行う）。中身が
    `CornerWidgetHost`を満たす場合はピンボタンを中身へ預け（タブバーの隣など）、
    そうでなければパネルの上に重ねて置く。
    """

    resize_dragged = Signal(int)
    resize_finished = Signal()
    resize_reset_requested = Signal()
    """つまみのダブルクリックで、パネルサイズを既定値へ戻すよう求められたときに発火する。"""
    hide_requested = Signal()
    """ショートカットでパネルを隠すよう求められたときに発火する。"""

    def __init__(self) -> None:
        """初期化。"""
        super().__init__(None)
        self._layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

        self._content: QWidget | None = None
        self._grip: _ResizeGrip | None = None
        self._dock_edge: Edge = DEFAULT_EDGE

        # 中身に預けない場合は、レイアウトには入れず中身の上に重ねて右上に置く（中身の領域を狭めないため）。
        self._pin_button = QToolButton(self)
        self._pin_button.setObjectName("pinButton")
        self._pin_button.setCheckable(True)
        self._pin_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._pin_button.setIcon(_build_pin_icon())
        self._pin_button.setIconSize(QSize(_PIN_BUTTON_SIZE - 6, _PIN_BUTTON_SIZE - 6))
        self._pin_button.setFixedSize(_PIN_BUTTON_SIZE, _PIN_BUTTON_SIZE)
        self._pin_button.setToolTip(_PIN_TOOLTIP_OFF)
        self._pin_button.toggled.connect(self._on_pin_toggled)

        # 既定のWindowShortcutのため、パネル（またはその中の入力欄など）がアクティブな間だけ有効。
        QShortcut(QKeySequence(PIN_SHORTCUT), self).activated.connect(self._pin_button.toggle)
        QShortcut(QKeySequence(HIDE_SHORTCUT), self).activated.connect(self.hide_requested)

        self._rebuild_layout()

    # ====================
    # Override
    # ====================
    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """サイズ変更に合わせて、ピンボタンを右上へ置き直す。"""
        super().resizeEvent(event)
        self._place_pin_button()

    # ====================
    # Public
    # ====================
    def is_pinned(self) -> bool:
        """ピン留め中（自動で隠さない状態）かどうか。"""
        return self._pin_button.isChecked()

    def set_pinned(self, pinned: bool) -> None:
        """ピン留め状態を変更する。"""
        self._pin_button.setChecked(pinned)

    def set_dock_edge(self, edge: Edge) -> None:
        """ドック先の端（"top" / "left" / "right"）を切り替え、つまみの向きを合わせる。"""
        if edge == self._dock_edge:
            return
        self._dock_edge = edge
        self._rebuild_layout()

    def set_content(self, widget: QWidget) -> None:
        """表示する中身を差し替える。"""
        widget.setParent(self)
        self._content = widget
        if isinstance(widget, CornerWidgetHost):
            widget.set_corner_widget(self._pin_button)
        self._rebuild_layout()
        widget.show()

    def take_content(self) -> QWidget | None:
        """現在の中身をこのパネルから取り外して返す（中身自体は破棄しない）。"""
        content = self._content
        if content is not None:
            if isinstance(content, CornerWidgetHost):
                content.set_corner_widget(None)
                self._reclaim_pin_button()
            content.setParent(None)
            self._content = None
            self._rebuild_layout()
        return content

    # ====================
    # Private
    # ====================
    def _on_pin_toggled(self, pinned: bool) -> None:
        """ピン留め状態に合わせてツールチップを切り替える。"""
        self._pin_button.setToolTip(_PIN_TOOLTIP_ON if pinned else _PIN_TOOLTIP_OFF)

    def _reclaim_pin_button(self) -> None:
        """中身に預けていたピンボタンを、パネル上に重ねて置く状態へ戻す。"""
        self._pin_button.setParent(self)
        self._pin_button.show()
        self._place_pin_button()

    def _place_pin_button(self) -> None:
        """ピンボタンを中身の右上（つまみと重ならない位置）へ置き、中身より手前に出す。

        中身に預けている場合は、配置は中身側のレイアウトに任せる。
        """
        if self._pin_button.parent() is not self:
            return
        right_inset = _GRIP_THICKNESS if self._dock_edge == "left" else 0  # 左端ドックだけ右側がつまみ
        x = self.width() - right_inset - _PIN_BUTTON_MARGIN - _PIN_BUTTON_SIZE
        self._pin_button.move(x, _PIN_BUTTON_MARGIN)
        self._pin_button.raise_()

    def _rebuild_layout(self) -> None:
        """現在のドック先に合わせて、中身とつまみの配置・向きを再構築する。"""
        while self._layout.count():
            self._layout.takeAt(0)
        if self._grip is not None:
            self._grip.dragged.disconnect(self.resize_dragged)
            self._grip.drag_finished.disconnect(self.resize_finished)
            self._grip.reset_requested.disconnect(self.resize_reset_requested)
            self._grip.deleteLater()
            self._grip = None

        # つまみは画面端に接していない内側の辺に置く。
        # 上端ドックなら下端、左端ドックなら右端、右端ドックなら左端がつまみになる。
        vertical = self._dock_edge == "top"
        self._layout.setDirection(QBoxLayout.Direction.TopToBottom if vertical else QBoxLayout.Direction.LeftToRight)
        grip = _ResizeGrip(vertical_drag=vertical, parent=self)
        grip_first = self._dock_edge == "right"
        if grip_first:
            self._layout.addWidget(grip)
        if self._content is not None:
            self._layout.addWidget(self._content, 1)
        if not grip_first:
            self._layout.addWidget(grip)

        grip.dragged.connect(self.resize_dragged)
        grip.drag_finished.connect(self.resize_finished)
        grip.reset_requested.connect(self.resize_reset_requested)
        self._grip = grip

        # つまみの位置が変わり、中身も後から追加されて手前に来るため、ここで置き直す。
        self._place_pin_button()
