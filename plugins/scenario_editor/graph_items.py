"""ノードグラフ(タブ同士の関連図)を構成するグラフィックスアイテム一式。"""

from __future__ import annotations

import math
from typing import Any
import uuid

from PySide6 import QtCore, QtGui, QtWidgets

from main.ui import (
    ACCENT,
    ACCENT_HOVER,
    BORDER,
    BORDER_HOVER,
    INPUT_BG,
    SELECTION_BG,
    SURFACE,
    SURFACE_HOVER,
    TEXT,
)

from .constants import NODE_H, NODE_W
from .theme import _GROUP_COLORS

# ── ノードエディタ ──────────────────────────────────────────────────────────────

PORT_R = 6
JUNCTION_R = 12


def _as_node_scene(scene: QtWidgets.QGraphicsScene | None) -> NodeScene | None:
    """`QGraphicsItem.scene()`/`QGraphicsView.scene()`の戻り値を`NodeScene`として返す。

    このアプリのグラフィックスアイテムは常に`NodeScene`とともに使われるが、
    基底の`scene()`は`QGraphicsScene | None`を返すため、型チェック用に絞り込む。
    """
    return scene if isinstance(scene, NodeScene) else None


class PinItem(QtWidgets.QGraphicsItem):
    """ワイヤーをダブルクリックすることでピン留めできる、ドラッグ可能な経由点。"""

    _R = 5

    def __init__(self, edge: EdgeItem, scene_pos: QtCore.QPointF) -> None:
        """ピンを生成し、指定したシーン座標に配置する。

        Args:
            edge: このピンが属するエッジ。
            scene_pos: シーン座標系での初期配置位置。
        """
        super().__init__()
        self._edge = edge
        self.setPos(scene_pos)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setZValue(2)
        self.setAcceptHoverEvents(True)
        self._hovered = False

    # ====================
    # Public
    # ====================
    def boundingRect(self) -> QtCore.QRectF:
        """描画範囲(バウンディングボックス)を返す。"""
        r = self._R + 3
        return QtCore.QRectF(-r, -r, r * 2, r * 2)

    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: QtWidgets.QWidget | None = None,
    ) -> None:
        """ホバー状態に応じた色で円を描画する(ホバー中は塗りと縁の色を入れ替えて目立たせる)。"""
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        fill, outline = (TEXT, ACCENT) if self._hovered else (ACCENT, TEXT)
        painter.setBrush(QtGui.QColor(fill))
        painter.setPen(QtGui.QPen(QtGui.QColor(outline), 1.5))
        painter.drawEllipse(QtCore.QPointF(0, 0), self._R, self._R)

    def hoverEnterEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー開始時にハイライト表示へ切り替える。"""
        self._hovered = True
        self.update()
        self.setCursor(QtCore.Qt.CursorShape.SizeAllCursor)

    def hoverLeaveEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー終了時に通常表示へ戻す。"""
        self._hovered = False
        self.update()
        self.unsetCursor()

    def itemChange(
        self, change: QtWidgets.QGraphicsItem.GraphicsItemChange, value: object
    ) -> object:
        """位置変更後に接続先エッジのパスを更新する。"""
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self._edge.update_path()
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        """ダブルクリックでこのピンをエッジから取り除く。"""
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._edge.remove_pin(self)
            event.accept()


class JunctionItem(QtWidgets.QGraphicsItem):
    """配線の中継点。複数の入出力接続を受け付ける。"""

    _R = JUNCTION_R

    def __init__(self, junction_id: str) -> None:
        """ジャンクションを生成する。

        Args:
            junction_id: 一意な識別子。
        """
        super().__init__()
        self.junction_id = junction_id
        self._port_orientation = 'horizontal'
        self._edges: list[EdgeItem] = []
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self._hovered = False

    # ====================
    # Public
    # ====================
    def boundingRect(self) -> QtCore.QRectF:
        """描画範囲(バウンディングボックス)を返す。"""
        r = self._R + PORT_R + 2
        return QtCore.QRectF(-r, -r, r * 2, r * 2)

    def shape(self) -> QtGui.QPainterPath:
        """当たり判定用の円形の形状を返す。"""
        path = QtGui.QPainterPath()
        path.addEllipse(QtCore.QPointF(0, 0), self._R + PORT_R, self._R + PORT_R)
        return path

    def center_right(self) -> QtCore.QPointF:
        """右側(縦方向レイアウト時は下側)ポートのシーン座標を返す。"""
        if self._port_orientation == 'vertical':
            return self.mapToScene(QtCore.QPointF(0, self._R))
        return self.mapToScene(QtCore.QPointF(self._R, 0))

    def center_left(self) -> QtCore.QPointF:
        """左側(縦方向レイアウト時は上側)ポートのシーン座標を返す。"""
        if self._port_orientation == 'vertical':
            return self.mapToScene(QtCore.QPointF(0, -self._R))
        return self.mapToScene(QtCore.QPointF(-self._R, 0))

    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: QtWidgets.QWidget | None = None,
    ) -> None:
        """選択・ホバー状態に応じてダイヤモンド形状とポートを描画する。"""
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        sel = self.isSelected()
        hov = self._hovered
        r = self._R
        diamond = QtGui.QPainterPath()
        diamond.moveTo(0, -r)
        diamond.lineTo(r, 0)
        diamond.lineTo(0, r)
        diamond.lineTo(-r, 0)
        diamond.closeSubpath()
        bg = QtGui.QColor(SELECTION_BG)
        border = QtGui.QColor(TEXT if sel else (ACCENT_HOVER if hov else ACCENT))
        port_bg = QtGui.QColor(BORDER)
        port_border = QtGui.QColor(BORDER_HOVER)
        painter.setBrush(bg)
        painter.setPen(QtGui.QPen(border, 2))
        painter.drawPath(diamond)
        painter.setBrush(port_bg)
        painter.setPen(QtGui.QPen(port_border, 1))
        if self._port_orientation == 'vertical':
            painter.drawEllipse(QtCore.QPointF(0, -r), PORT_R - 1, PORT_R - 1)
            painter.drawEllipse(QtCore.QPointF(0, r), PORT_R - 1, PORT_R - 1)
        else:
            painter.drawEllipse(QtCore.QPointF(-r, 0), PORT_R - 1, PORT_R - 1)
            painter.drawEllipse(QtCore.QPointF(r, 0), PORT_R - 1, PORT_R - 1)

    def set_port_orientation(self, orientation: str) -> None:
        """ポートの向き(水平/垂直)を設定する。"""
        if self._port_orientation != orientation:
            self._port_orientation = orientation
            self.update()

    def hoverEnterEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー開始時に再描画する。"""
        self._hovered = True
        self.update()

    def hoverLeaveEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー終了時に再描画する。"""
        self._hovered = False
        self.update()

    def itemChange(
        self, change: QtWidgets.QGraphicsItem.GraphicsItemChange, value: object
    ) -> object:
        """位置変更後に接続されている全エッジのパスを更新する。"""
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            for edge in self._edges:
                edge.update_path()
        return super().itemChange(change, value)

    def add_edge(self, edge: EdgeItem) -> None:
        """接続エッジを登録する。"""
        self._edges.append(edge)

    def remove_edge(self, edge: EdgeItem) -> None:
        """接続エッジの登録を解除する。"""
        if edge in self._edges:
            self._edges.remove(edge)

    def remove_all_edges(self) -> None:
        """接続されている全エッジをピンごと削除する。"""
        for edge in list(self._edges):
            edge.remove_all_pins()
            if edge.scene():
                edge.scene().removeItem(edge)
            other = edge.dst_node if edge.src_node is self else edge.src_node
            other.remove_edge(edge)
        self._edges.clear()


class EdgeItem(QtWidgets.QGraphicsPathItem):
    """ノード間、または中継点との配線を表すパスアイテム。"""

    def __init__(
        self,
        src_node: NodeItem | JunctionItem | TextContentNode,
        dst_node: NodeItem | JunctionItem | TextContentNode,
    ) -> None:
        """エッジを生成し、両端ノードを結ぶパスを初期化する。

        Args:
            src_node: 接続元ノード(NodeItem/JunctionItem/TextContentNode)。
            dst_node: 接続先ノード(NodeItem/JunctionItem/TextContentNode)。
        """
        super().__init__()
        self.src_node = src_node
        self.dst_node = dst_node
        self._pins: list[PinItem] = []
        self._label: EdgeLabelItem | None = None
        self._label_offset = QtCore.QPointF(0, 0)
        self._port_orientation = 'horizontal'
        pen = QtGui.QPen(QtGui.QColor(ACCENT), 2)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        self.setPen(pen)
        self.setZValue(-1)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.update_path()

    # ====================
    # Public
    # ====================
    def set_port_orientation(self, orientation: str) -> None:
        """ポートの向きを設定し、パスを再計算する。"""
        if self._port_orientation != orientation:
            self._port_orientation = orientation
            self.update_path()

    def shape(self) -> QtGui.QPainterPath:
        """クリック判定を広げるため、パスを太くストロークした形状を返す。"""
        stroker = QtGui.QPainterPathStroker()
        stroker.setWidth(12)
        return stroker.createStroke(self.path())

    def update_path(self) -> None:
        """始点・終点(および経由ピン)からベジェ曲線のパスを再計算し、ラベル位置も追従させる。"""
        sp = self.src_node.center_right()
        ep = self.dst_node.center_left()

        if self._pins:
            waypoints = [sp] + [p.scenePos() for p in self._pins] + [ep]
            path = QtGui.QPainterPath(waypoints[0])
            for i in range(1, len(waypoints)):
                a, b = waypoints[i - 1], waypoints[i]
                if self._port_orientation == 'vertical':
                    cy = (a.y() + b.y()) / 2
                    path.cubicTo(QtCore.QPointF(a.x(), cy), QtCore.QPointF(b.x(), cy), b)
                else:
                    cx = (a.x() + b.x()) / 2
                    path.cubicTo(QtCore.QPointF(cx, a.y()), QtCore.QPointF(cx, b.y()), b)
            self.setPath(path)
        else:
            if self._port_orientation == 'vertical':
                cy = (sp.y() + ep.y()) / 2
                path = QtGui.QPainterPath(sp)
                path.cubicTo(QtCore.QPointF(sp.x(), cy), QtCore.QPointF(ep.x(), cy), ep)
            else:
                cx = (sp.x() + ep.x()) / 2
                path = QtGui.QPainterPath(sp)
                path.cubicTo(QtCore.QPointF(cx, sp.y()), QtCore.QPointF(cx, ep.y()), ep)
            self.setPath(path)

        if self._label is not None:
            self._label.setPos(self.path().pointAtPercent(0.5) + self._label_offset)

    def mouseDoubleClickEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        """ダブルクリックした位置に最も近い区間にピンを追加する。"""
        if event.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        click = event.scenePos()
        sp = self.src_node.center_right()
        ep = self.dst_node.center_left()
        waypoints = [sp] + [p.scenePos() for p in self._pins] + [ep]

        def seg_dist(a: QtCore.QPointF, b: QtCore.QPointF, p: QtCore.QPointF) -> float:
            """点pから線分a-bまでの最短距離を返す。"""
            dx, dy = b.x() - a.x(), b.y() - a.y()
            d2 = dx * dx + dy * dy
            if d2 < 1e-6:
                return math.hypot(p.x() - a.x(), p.y() - a.y())
            t = max(0.0, min(1.0, ((p.x() - a.x()) * dx + (p.y() - a.y()) * dy) / d2))
            return math.hypot(p.x() - a.x() - t * dx, p.y() - a.y() - t * dy)

        idx = min(
            range(len(waypoints) - 1), key=lambda i: seg_dist(waypoints[i], waypoints[i + 1], click)
        )
        pin = PinItem(self, click)
        if self.scene():
            self.scene().addItem(pin)
        self._pins.insert(idx, pin)
        self.update_path()
        event.accept()

    def remove_pin(self, pin: PinItem) -> None:
        """指定したピンを取り除き、パスを再計算する。"""
        if pin in self._pins:
            self._pins.remove(pin)
        if pin.scene():
            pin.scene().removeItem(pin)
        self.update_path()
        s = self.scene()
        if s and hasattr(s, 'scene_changed_signal'):
            s.scene_changed_signal.emit()

    def remove_all_pins(self) -> None:
        """すべてのピンとラベルを取り除く。エッジをシーンから外す前の後始末に使う。"""
        for pin in list(self._pins):
            if pin.scene():
                pin.scene().removeItem(pin)
        self._pins.clear()
        self.remove_label()

    def get_pin_positions(self) -> list[list[float]]:
        """全ピンのシーン座標を`[x, y]`のリストとして返す。"""
        return [[p.scenePos().x(), p.scenePos().y()] for p in self._pins]

    def get_label_text(self) -> str:
        """ラベルのテキストを返す。ラベルが無い場合は空文字を返す。"""
        return self._label.get_text() if self._label is not None else ''

    def get_label_offset(self) -> list[float]:
        """パス中央からのラベルの相対オフセットを`[x, y]`として返す。"""
        return [self._label_offset.x(), self._label_offset.y()]

    def set_label_text(self, text: str, offset: QtCore.QPointF | None = None) -> None:
        """ラベルのテキストを設定する。空文字を渡すとラベルを削除する。

        Args:
            text: 表示するテキスト。
            offset: パス中央からの相対オフセット。Noneの場合は既存の値を維持する
                (新規作成時は中央 (0, 0) を使う)。
        """
        text = text.strip()
        if offset is not None:
            self._label_offset = offset
        if not text:
            self.remove_label()
            return
        if self._label is None:
            self._label = EdgeLabelItem(self, text)
            if self.scene():
                self.scene().addItem(self._label)
            self._label.setPos(self.path().pointAtPercent(0.5) + self._label_offset)
        else:
            self._label.set_text(text)

    def remove_label(self) -> None:
        """ラベルを取り除く。"""
        if self._label is not None:
            if self._label.scene():
                self._label.scene().removeItem(self._label)
            self._label = None

    def notify_label_moved(self) -> None:
        """ラベルがドラッグされた際、パス中央からの相対オフセットを更新する。"""
        if self._label is not None:
            self._label_offset = self._label.pos() - self.path().pointAtPercent(0.5)


class EdgeLabelItem(QtWidgets.QGraphicsItem):
    """エッジのパス中央付近に表示する、ドラッグ可能な短いテキストラベル。"""

    _FONT_SIZE = 9
    _PAD_X = 6.0
    _PAD_Y = 3.0

    def __init__(self, edge: EdgeItem, text: str) -> None:
        """ラベルを生成する。

        Args:
            edge: このラベルが属するエッジ。
            text: 表示するテキスト。
        """
        super().__init__()
        self._edge = edge
        self._text = text
        self._hovered = False
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.setZValue(3)

    # ====================
    # Public
    # ====================
    def boundingRect(self) -> QtCore.QRectF:
        """描画範囲(バウンディングボックス)を返す。"""
        size = self._text_size()
        return QtCore.QRectF(-size.width() / 2, -size.height() / 2, size.width(), size.height())

    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: QtWidgets.QWidget | None = None,
    ) -> None:
        """選択・ホバー状態に応じた背景パネル(角丸なしの2px枠)とテキストを描画する。"""
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        rect = self.boundingRect()
        sel = self.isSelected()
        bg = QtGui.QColor(SELECTION_BG if sel else SURFACE)
        border = QtGui.QColor(ACCENT if (sel or self._hovered) else BORDER)
        text_color = QtGui.QColor(TEXT)
        painter.setBrush(bg)
        painter.setPen(QtGui.QPen(border, 2))
        # 枠線がバウンディングボックスからはみ出して描画の残りかすが出ないよう、線幅の半分だけ内側に描く
        painter.drawRect(rect.adjusted(1, 1, -1, -1))
        painter.setPen(text_color)
        painter.setFont(self._font())
        painter.drawText(rect, QtCore.Qt.AlignmentFlag.AlignCenter, self._text)

    def get_text(self) -> str:
        """表示テキストを返す。"""
        return self._text

    def set_text(self, text: str) -> None:
        """表示テキストを変更する。"""
        self.prepareGeometryChange()
        self._text = text
        self.update()

    def hoverEnterEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー開始時に再描画する。"""
        self._hovered = True
        self.update()

    def hoverLeaveEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー終了時に再描画する。"""
        self._hovered = False
        self.update()

    def itemChange(
        self, change: QtWidgets.QGraphicsItem.GraphicsItemChange, value: object
    ) -> object:
        """位置変更後、エッジ側にオフセットの再計算を通知する。"""
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self._edge.notify_label_moved()
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        """ダブルクリックでテキストをその場で編集する。"""
        if event.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        views = self.scene().views() if self.scene() else []
        parent = views[0] if views else None
        text, ok = QtWidgets.QInputDialog.getText(
            parent,  # type: ignore[arg-type]
            'テキスト編集',
            '線上に表示するテキスト:',
            text=self._text,
        )
        if ok:
            self._edge.set_label_text(text)
            scene = _as_node_scene(self.scene())
            if scene:
                scene.scene_changed_signal.emit()
        event.accept()

    # ====================
    # Private
    # ====================
    def _font(self) -> QtGui.QFont:
        """ラベル描画に使うフォントを返す。"""
        font = QtGui.QFont()
        font.setPointSize(self._FONT_SIZE)
        return font

    def _text_size(self) -> QtCore.QSizeF:
        """パディングを含めた描画サイズを返す。"""
        fm = QtGui.QFontMetricsF(self._font())
        rect = fm.boundingRect(self._text or ' ')
        return QtCore.QSizeF(rect.width() + self._PAD_X * 2, rect.height() + self._PAD_Y * 2)


class NodeItem(QtWidgets.QGraphicsItem):
    """タブに対応するノードを表すグラフィックスアイテム。"""

    def __init__(self, tab_id: str, name: str, group_color: str = _GROUP_COLORS[0]) -> None:
        """ノードを生成する。

        Args:
            tab_id: 対応するタブのID。
            name: 表示名。
            group_color: 枠線・ポートに使うグループカラー。
        """
        super().__init__()
        self.tab_id = tab_id
        self.name = name
        self.group_color = group_color
        self._is_active = False
        self._port_orientation = 'horizontal'
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self._hovered = False
        self._edges: list[EdgeItem] = []

    # ====================
    # Public
    # ====================
    def boundingRect(self) -> QtCore.QRectF:
        """描画範囲(バウンディングボックス)を返す。"""
        return QtCore.QRectF(-PORT_R, -PORT_R, NODE_W + PORT_R * 2, NODE_H + PORT_R * 2)

    def shape(self) -> QtGui.QPainterPath:
        """当たり判定用の長方形の形状を返す。"""
        path = QtGui.QPainterPath()
        path.addRect(0, 0, NODE_W, NODE_H)
        return path

    def center_right(self) -> QtCore.QPointF:
        """右側(縦方向レイアウト時は下側)ポートのシーン座標を返す。"""
        if self._port_orientation == 'vertical':
            return self.mapToScene(QtCore.QPointF(NODE_W / 2, NODE_H))
        return self.mapToScene(QtCore.QPointF(NODE_W, NODE_H / 2))

    def center_left(self) -> QtCore.QPointF:
        """左側(縦方向レイアウト時は上側)ポートのシーン座標を返す。"""
        if self._port_orientation == 'vertical':
            return self.mapToScene(QtCore.QPointF(NODE_W / 2, 0))
        return self.mapToScene(QtCore.QPointF(0, NODE_H / 2))

    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: QtWidgets.QWidget | None = None,
    ) -> None:
        """選択・ホバー・アクティブ状態に応じて本体・ポート・ラベルを描画する。

        枠線はグループカラー(グループの識別色)で描き、状態は背景色と線幅で表す。
        """
        sel = self.isSelected()
        hov = self._hovered
        act = self._is_active
        gc = QtGui.QColor(self.group_color)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)

        if act:
            bg = QtGui.QColor(SELECTION_BG)
        elif sel:
            bg = QtGui.QColor(SURFACE_HOVER)
        else:
            bg = QtGui.QColor(SURFACE)
        border = gc.lighter(130) if hov else gc
        border_w = 3.0 if (sel or act) else 2.0
        port_bg = QtGui.QColor(BORDER)
        port_col = gc
        text_color = QtGui.QColor(TEXT)

        painter.setBrush(bg)
        painter.setPen(QtGui.QPen(border, border_w))
        painter.drawRect(QtCore.QRectF(0, 0, NODE_W, NODE_H))
        painter.setBrush(port_bg)
        painter.setPen(QtGui.QPen(port_col, 1))
        if self._port_orientation == 'vertical':
            painter.drawEllipse(QtCore.QPointF(NODE_W / 2, 0), PORT_R - 1, PORT_R - 1)
            painter.drawEllipse(QtCore.QPointF(NODE_W / 2, NODE_H), PORT_R - 1, PORT_R - 1)
        else:
            painter.drawEllipse(QtCore.QPointF(0, NODE_H / 2), PORT_R - 1, PORT_R - 1)
            painter.drawEllipse(QtCore.QPointF(NODE_W, NODE_H / 2), PORT_R - 1, PORT_R - 1)
        painter.setPen(text_color)
        font = painter.font()
        font.setPointSize(10)
        font.setBold(act)
        painter.setFont(font)
        painter.drawText(
            QtCore.QRectF(PORT_R + 6, 0, NODE_W - PORT_R * 2 - 12, NODE_H),
            QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft,
            self.name,
        )

    def set_port_orientation(self, orientation: str) -> None:
        """ポートの向き(水平/垂直)を設定する。"""
        if self._port_orientation != orientation:
            self._port_orientation = orientation
            self.update()

    def set_active(self, active: bool) -> None:
        """アクティブ状態を切り替える。"""
        if self._is_active != active:
            self._is_active = active
            self.update()

    def set_group_color(self, color: str) -> None:
        """グループカラーを変更する。"""
        if self.group_color != color:
            self.group_color = color
            self.update()

    def hoverEnterEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー開始時に再描画する。"""
        self._hovered = True
        self.update()

    def hoverLeaveEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー終了時に再描画する。"""
        self._hovered = False
        self.update()

    def itemChange(
        self, change: QtWidgets.QGraphicsItem.GraphicsItemChange, value: object
    ) -> object:
        """位置変更後に接続エッジのパスを更新し、シーンへ移動を通知する。"""
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            for edge in self._edges:
                edge.update_path()
            s = self.scene()
            if s and hasattr(s, '_node_moved'):
                s._node_moved = True
        return super().itemChange(change, value)

    def add_edge(self, edge: EdgeItem) -> None:
        """接続エッジを登録する。"""
        self._edges.append(edge)

    def remove_edge(self, edge: EdgeItem) -> None:
        """接続エッジの登録を解除する。"""
        if edge in self._edges:
            self._edges.remove(edge)

    def remove_all_edges(self) -> None:
        """接続されている全エッジをピンごと削除する。"""
        for edge in list(self._edges):
            edge.remove_all_pins()
            if edge.scene():
                edge.scene().removeItem(edge)
            other = edge.dst_node if edge.src_node is self else edge.src_node
            other.remove_edge(edge)
        self._edges.clear()


# ── テキストコンテンツノード ────────────────────────────────────────────────────

TEXT_NODE_W = 240
TEXT_NODE_HEADER_H = 28
_GRIP_H = 8


class _NodeResizeHandle(QtWidgets.QGraphicsRectItem):
    """TextContentNodeの下部にあるドラッグ可能なグリップ。ノードのリサイズに使う。"""

    def __init__(self, parent_node: TextContentNode) -> None:
        """リサイズハンドルを生成する。

        Args:
            parent_node: リサイズ対象の親ノード。
        """
        super().__init__(0, 0, TEXT_NODE_W, _GRIP_H, parent_node)
        self._node = parent_node
        self._dragging = False
        self._start_y = 0.0
        self._start_body = 0
        self.setPen(QtCore.Qt.PenStyle.NoPen)
        self.setBrush(QtGui.QBrush(QtCore.Qt.GlobalColor.transparent))
        self.setCursor(QtCore.Qt.CursorShape.SizeVerCursor)
        self.setAcceptHoverEvents(True)

    # ====================
    # Public
    # ====================
    def hoverEnterEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー時にグリップを半透明のアクセント色でハイライト表示する。"""
        color = QtGui.QColor(ACCENT)
        color.setAlpha(60)
        self.setBrush(QtGui.QBrush(color))
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー終了時にグリップを透明に戻す。"""
        self.setBrush(QtGui.QBrush(QtCore.Qt.GlobalColor.transparent))
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        """左クリックでドラッグ開始位置と親ノードの高さを記録する。"""
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._dragging = True
            self._start_y = event.scenePos().y()
            self._start_body = self._node._body_h
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        """ドラッグ中は移動量に応じて親ノードをリサイズする。"""
        if self._dragging:
            delta = event.scenePos().y() - self._start_y
            self._node._resize_to(int(self._start_body + delta))
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        """ドラッグ終了時にシーン変更を通知する。"""
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            sc = _as_node_scene(self._node.scene())
            if sc:
                sc.scene_changed_signal.emit()
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class TextContentNode(QtWidgets.QGraphicsObject):
    """プレーンテキストエディタを内包する、タブに紐付かない単独のメモノード。"""

    _BODY_H_DEFAULT = 140
    _BODY_H_MIN = 60

    def __init__(
        self,
        node_id: str,
        title: str = 'テキスト',
        content: str = '',
        body_h: int = _BODY_H_DEFAULT,
    ) -> None:
        """テキストコンテンツノードを生成する。

        Args:
            node_id: 一意な識別子。
            title: ヘッダーに表示するタイトル。
            content: エディタの初期テキスト。
            body_h: 本体(エディタ部分)の初期高さ。最小値未満は補正される。
        """
        super().__init__()
        self.node_id = node_id
        self._title = title
        self._body_h = max(body_h, self._BODY_H_MIN)
        self._port_orientation = 'horizontal'
        self._edges: list[EdgeItem] = []
        self._hovered = False

        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setAcceptHoverEvents(True)

        self._editor = QtWidgets.QPlainTextEdit()
        self._editor.setPlainText(content)
        self._editor.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.NoContextMenu)
        # 配色はプラグインの`STYLESHEET`でこのobjectName宛に指定している
        self._editor.setObjectName('graphMemoTextNodeEditor')

        self._proxy = QtWidgets.QGraphicsProxyWidget(self)
        self._proxy.setWidget(self._editor)
        self._proxy.setPos(0, TEXT_NODE_HEADER_H)
        self._sync_editor_size()

        self._handle = _NodeResizeHandle(self)
        self._handle.setPos(0, TEXT_NODE_HEADER_H + self._body_h)

    # ====================
    # Public
    # ====================
    def boundingRect(self) -> QtCore.QRectF:
        """描画範囲(バウンディングボックス)を返す。"""
        return QtCore.QRectF(
            -PORT_R, -PORT_R, TEXT_NODE_W + PORT_R * 2, self._total_h() + PORT_R * 2
        )

    def shape(self) -> QtGui.QPainterPath:
        """当たり判定用の長方形の形状を返す。"""
        path = QtGui.QPainterPath()
        path.addRect(0, 0, TEXT_NODE_W, self._total_h())
        return path

    def center_right(self) -> QtCore.QPointF:
        """右側(縦方向レイアウト時は下側)ポートのシーン座標を返す。"""
        if self._port_orientation == 'vertical':
            return self.mapToScene(QtCore.QPointF(TEXT_NODE_W / 2, self._total_h()))
        return self.mapToScene(QtCore.QPointF(TEXT_NODE_W, self._total_h() / 2))

    def center_left(self) -> QtCore.QPointF:
        """左側(縦方向レイアウト時は上側)ポートのシーン座標を返す。"""
        if self._port_orientation == 'vertical':
            return self.mapToScene(QtCore.QPointF(TEXT_NODE_W / 2, 0))
        return self.mapToScene(QtCore.QPointF(0, self._total_h() / 2))

    def set_port_orientation(self, orientation: str) -> None:
        """ポートの向き(水平/垂直)を設定する。"""
        if self._port_orientation != orientation:
            self._port_orientation = orientation
            self.update()

    def get_title(self) -> str:
        """タイトルを返す。"""
        return self._title

    def set_title(self, title: str) -> None:
        """タイトルを変更する。"""
        self._title = title
        self.update()

    def get_content(self) -> str:
        """エディタ内のプレーンテキストを返す。"""
        return self._editor.toPlainText()

    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: QtWidgets.QWidget | None = None,
    ) -> None:
        """選択・ホバー状態に応じて本体・ヘッダー・グリップ・ポートを描画する。"""
        sel = self.isSelected()
        hov = self._hovered
        h = self._total_h()
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)

        body_col = QtGui.QColor(SURFACE)
        border_col = QtGui.QColor(ACCENT if sel else (BORDER_HOVER if hov else BORDER))
        header_col = QtGui.QColor(SURFACE_HOVER)
        title_col = QtGui.QColor(TEXT)
        port_bg = QtGui.QColor(BORDER)
        port_col = QtGui.QColor(BORDER_HOVER)

        painter.setBrush(body_col)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.drawRect(QtCore.QRectF(0, 0, TEXT_NODE_W, h))

        painter.setBrush(header_col)
        painter.drawRect(QtCore.QRectF(0, 0, TEXT_NODE_W, TEXT_NODE_HEADER_H))

        # 枠線はヘッダーの塗りの上から描く(本体テーマに合わせた角丸なしの2px枠)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.setPen(QtGui.QPen(border_col, 2))
        painter.drawRect(QtCore.QRectF(0, 0, TEXT_NODE_W, h))

        painter.setPen(QtGui.QPen(border_col, 1))
        painter.drawLine(0, TEXT_NODE_HEADER_H, TEXT_NODE_W, TEXT_NODE_HEADER_H)

        font = painter.font()
        font.setPointSize(10)
        painter.setFont(font)
        painter.setPen(title_col)
        painter.drawText(
            QtCore.QRectF(8, 0, TEXT_NODE_W - 16, TEXT_NODE_HEADER_H),
            QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft,
            self._title,
        )

        # リサイズグリップの表示 — 下部中央に短い横線を3本描く
        grip_y = TEXT_NODE_HEADER_H + self._body_h + _GRIP_H / 2
        grip_col = QtGui.QColor(border_col)
        grip_col.setAlpha(100)
        painter.setPen(QtGui.QPen(grip_col, 1.5, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.RoundCap))
        cx = TEXT_NODE_W / 2
        for dy in (-4, 0, 4):
            painter.drawLine(
                QtCore.QPointF(cx - 12, grip_y + dy),
                QtCore.QPointF(cx + 12, grip_y + dy),
            )

        painter.setBrush(port_bg)
        painter.setPen(QtGui.QPen(port_col, 1))
        if self._port_orientation == 'vertical':
            painter.drawEllipse(QtCore.QPointF(TEXT_NODE_W / 2, 0), PORT_R - 1, PORT_R - 1)
            painter.drawEllipse(QtCore.QPointF(TEXT_NODE_W / 2, h), PORT_R - 1, PORT_R - 1)
        else:
            painter.drawEllipse(QtCore.QPointF(0, h / 2), PORT_R - 1, PORT_R - 1)
            painter.drawEllipse(QtCore.QPointF(TEXT_NODE_W, h / 2), PORT_R - 1, PORT_R - 1)

    def hoverEnterEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー開始時に再描画する。"""
        self._hovered = True
        self.update()

    def hoverLeaveEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        """ホバー終了時に再描画する。"""
        self._hovered = False
        self.update()

    def itemChange(
        self, change: QtWidgets.QGraphicsItem.GraphicsItemChange, value: object
    ) -> object:
        """位置変更後に接続エッジのパスを更新し、シーンへ移動を通知する。"""
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            for edge in self._edges:
                edge.update_path()
            s = self.scene()
            if s and hasattr(s, '_node_moved'):
                s._node_moved = True
        return super().itemChange(change, value)

    def add_edge(self, edge: EdgeItem) -> None:
        """接続エッジを登録する。"""
        self._edges.append(edge)

    def remove_edge(self, edge: EdgeItem) -> None:
        """接続エッジの登録を解除する。"""
        if edge in self._edges:
            self._edges.remove(edge)

    def remove_all_edges(self) -> None:
        """接続されている全エッジをピンごと削除する。"""
        for edge in list(self._edges):
            edge.remove_all_pins()
            if edge.scene():
                edge.scene().removeItem(edge)
            other = edge.dst_node if edge.src_node is self else edge.src_node
            other.remove_edge(edge)
        self._edges.clear()

    def get_save_data(self) -> dict[str, Any]:
        """保存用データ(ID・タイトル・本文・位置・高さ)を辞書として返す。"""
        p = self.pos()
        return {
            'id': self.node_id,
            'title': self._title,
            'content': self.get_content(),
            'x': p.x(),
            'y': p.y(),
            'body_h': self._body_h,
        }

    # ====================
    # Private
    # ====================
    def _total_h(self) -> int:
        """ヘッダー・本体・グリップを合わせた全高を返す。"""
        return TEXT_NODE_HEADER_H + self._body_h + _GRIP_H

    def _sync_editor_size(self) -> None:
        """現在の本体高さに合わせてエディタとプロキシのサイズを揃える。"""
        self._editor.setFixedSize(TEXT_NODE_W, self._body_h)
        self._proxy.setGeometry(QtCore.QRectF(0, TEXT_NODE_HEADER_H, TEXT_NODE_W, self._body_h))

    def _resize_to(self, new_body_h: int) -> None:
        """本体の高さを変更し、エディタ・グリップ・接続エッジを追従させる。"""
        self.prepareGeometryChange()
        self._body_h = max(new_body_h, self._BODY_H_MIN)
        self._sync_editor_size()
        self._handle.setPos(0, TEXT_NODE_HEADER_H + self._body_h)
        self.update()
        for edge in self._edges:
            edge.update_path()


class NodeScene(QtWidgets.QGraphicsScene):
    """ノード・エッジ・ジャンクション・テキストノードを管理するグラフィックスシーン。"""

    node_activated = QtCore.Signal(str)
    scene_changed_signal = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        """シーンを生成し、広いキャンバス範囲を設定する。"""
        super().__init__(parent)
        # ノードを自由に配置できるよう広いキャンバスにする
        self.setSceneRect(-5000, -5000, 10000, 10000)
        self._drag_edge: QtWidgets.QGraphicsPathItem | None = None
        self._drag_src: NodeItem | JunctionItem | TextContentNode | None = None
        self._port_orientation = 'horizontal'
        self._node_moved = False

    # ====================
    # Public
    # ====================
    def mousePressEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        """右ポートを左クリックした場合はドラッグ配線を開始する。"""
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            node, port = self._node_at_port(event.scenePos())
            if node and port == 'right':
                self._drag_src = node
                pen = QtGui.QPen(QtGui.QColor(ACCENT), 2, QtCore.Qt.PenStyle.DashLine)
                self._drag_edge = QtWidgets.QGraphicsPathItem()
                self._drag_edge.setPen(pen)
                self._drag_edge.setZValue(100)
                self.addItem(self._drag_edge)
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        """配線ドラッグ中は仮のエッジパスをマウス位置まで追従させる。"""
        if self._drag_edge and self._drag_src:
            sp = self._drag_src.center_right()
            ep = event.scenePos()
            if self._port_orientation == 'vertical':
                cy = (sp.y() + ep.y()) / 2
                path = QtGui.QPainterPath(sp)
                path.cubicTo(QtCore.QPointF(sp.x(), cy), QtCore.QPointF(ep.x(), cy), ep)
            else:
                cx = (sp.x() + ep.x()) / 2
                path = QtGui.QPainterPath(sp)
                path.cubicTo(QtCore.QPointF(cx, sp.y()), QtCore.QPointF(cx, ep.y()), ep)
            self._drag_edge.setPath(path)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        """配線ドラッグを確定し、左ポート上でリリースされていればエッジを追加する。"""
        if self._drag_edge and self._drag_src:
            node, port = self._node_at_port(event.scenePos())
            if node and port == 'left' and node is not self._drag_src:
                self._add_edge(self._drag_src, node)
            self.removeItem(self._drag_edge)
            self._drag_edge = None
            self._drag_src = None
            return
        super().mouseReleaseEvent(event)
        if self._node_moved:
            self._node_moved = False
            self.scene_changed_signal.emit()

    def mouseDoubleClickEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        """ノードのダブルクリックはタブ切り替えを、空白部分は中継点の作成を行う。"""
        if event.button() != QtCore.Qt.MouseButton.LeftButton:
            super().mouseDoubleClickEvent(event)
            return
        pos = event.scenePos()
        node = self._node_at(pos)
        if node:
            self.node_activated.emit(node.tab_id)
            return
        if not list(self.items(pos)):
            jid = str(uuid.uuid4())
            self.add_junction(jid, pos)
            self.scene_changed_signal.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """DeleteまたはBackspaceで選択中のエッジ・ジャンクション・テキストノード・ラベルを削除する。"""
        if event.key() in (QtCore.Qt.Key.Key_Delete, QtCore.Qt.Key.Key_Backspace):
            for item in list(self.selectedItems()):
                if isinstance(item, EdgeItem):
                    item.remove_all_pins()
                    item.src_node.remove_edge(item)
                    item.dst_node.remove_edge(item)
                    self.removeItem(item)
                elif isinstance(item, JunctionItem) or isinstance(item, TextContentNode):
                    item.remove_all_edges()
                    self.removeItem(item)
                elif isinstance(item, EdgeLabelItem):
                    item._edge.remove_label()
            self.scene_changed_signal.emit()
        super().keyPressEvent(event)

    def add_node(
        self,
        tab_id: str,
        name: str,
        pos: QtCore.QPointF | None = None,
        group_color: str = _GROUP_COLORS[0],
    ) -> NodeItem:
        """ノードを生成しシーンに追加する。

        Args:
            tab_id: 対応するタブのID。
            name: 表示名。
            pos: 配置位置。Noneの場合はビュー中央、またはグリッド状の空き位置に配置する。
            group_color: 枠線・ポートに使うグループカラー。
        """
        node = NodeItem(tab_id, name, group_color)
        node.set_port_orientation(self._port_orientation)
        if pos is None:
            views = self.views()
            if views:
                view = views[0]
                center = view.mapToScene(view.viewport().rect().center())
                pos = QtCore.QPointF(center.x() - NODE_W / 2, center.y() - NODE_H / 2)
            else:
                existing = [i for i in self.items() if isinstance(i, NodeItem)]
                x = 40 + (len(existing) % 4) * (NODE_W + 30)
                y = 40 + (len(existing) // 4) * (NODE_H + 30)
                pos = QtCore.QPointF(x, y)
        node.setPos(pos)
        self.addItem(node)
        return node

    def remove_node(self, tab_id: str) -> None:
        """指定タブIDに対応するノードを、接続エッジも含めて削除する。"""
        for item in list(self.items()):
            if isinstance(item, NodeItem) and item.tab_id == tab_id:
                item.remove_all_edges()
                self.removeItem(item)
                break

    def rename_node(self, tab_id: str, new_name: str) -> None:
        """指定タブIDに対応するノードの表示名を変更する。"""
        for item in self.items():
            if isinstance(item, NodeItem) and item.tab_id == tab_id:
                item.name = new_name
                item.update()
                break

    def get_node(self, tab_id: str) -> NodeItem | None:
        """指定タブIDに対応するノードを返す。存在しない場合はNoneを返す。"""
        for item in self.items():
            if isinstance(item, NodeItem) and item.tab_id == tab_id:
                return item
        return None

    def set_active_node(self, tab_id: str) -> None:
        """指定タブIDのノードのみをアクティブ状態にする。"""
        for item in self.items():
            if isinstance(item, NodeItem):
                item.set_active(item.tab_id == tab_id)

    def update_node_group_color(self, tab_id: str, color: str) -> None:
        """指定タブIDに対応するノードのグループカラーを更新する。"""
        for item in self.items():
            if isinstance(item, NodeItem) and item.tab_id == tab_id:
                item.set_group_color(color)
                break

    def set_port_orientation(self, orientation: str) -> None:
        """シーン全体のポート向きを設定し、対応する全アイテムに反映する。"""
        self._port_orientation = orientation
        for item in self.items():
            if hasattr(item, 'set_port_orientation'):
                item.set_port_orientation(orientation)

    def add_junction(self, junction_id: str, pos: QtCore.QPointF) -> JunctionItem:
        """中継点(ジャンクション)を生成しシーンに追加する。"""
        junction = JunctionItem(junction_id)
        junction.set_port_orientation(self._port_orientation)
        junction.setPos(pos)
        self.addItem(junction)
        return junction

    def clear_edges(self) -> None:
        """シーン内の全エッジをピンごと削除する。"""
        for item in list(self.items()):
            if isinstance(item, EdgeItem):
                item.src_node.remove_edge(item)
                item.dst_node.remove_edge(item)
                item.remove_all_pins()
                self.removeItem(item)

    def clear_junctions(self) -> None:
        """シーン内の全中継点を、接続エッジも含めて削除する。"""
        for item in list(self.items()):
            if isinstance(item, JunctionItem):
                item.remove_all_edges()
                self.removeItem(item)

    def get_junction_data(self) -> list[dict[str, Any]]:
        """全中継点のID・位置を保存用データのリストとして返す。"""
        result = []
        for item in self.items():
            if isinstance(item, JunctionItem):
                p = item.pos()
                result.append({'id': item.junction_id, 'x': p.x(), 'y': p.y()})
        return result

    def get_connections(self) -> list[dict[str, Any]]:
        """全エッジの接続情報(接続元・接続先・ピン位置・ラベル)を保存用データのリストとして返す。"""
        result = []
        seen = set()
        for item in self.items():
            if isinstance(item, EdgeItem):
                src = item.src_node
                dst = item.dst_node
                src_id = (
                    src.junction_id
                    if isinstance(src, JunctionItem)
                    else src.node_id
                    if isinstance(src, TextContentNode)
                    else src.tab_id
                )
                dst_id = (
                    dst.junction_id
                    if isinstance(dst, JunctionItem)
                    else dst.node_id
                    if isinstance(dst, TextContentNode)
                    else dst.tab_id
                )
                key = (src_id, dst_id)
                if key not in seen:
                    seen.add(key)
                    entry: dict[str, Any] = {'from': src_id, 'to': dst_id}
                    pins = item.get_pin_positions()
                    if pins:
                        entry['pins'] = pins
                    label = item.get_label_text()
                    if label:
                        entry['label'] = label
                        entry['label_offset'] = item.get_label_offset()
                    result.append(entry)
        return result

    def get_positions(self) -> dict[str, list[float]]:
        """全ノードのタブIDと位置`[x, y]`の対応を辞書として返す。"""
        result: dict[str, list[float]] = {}
        for item in self.items():
            if isinstance(item, NodeItem):
                p = item.pos()
                result[item.tab_id] = [p.x(), p.y()]
        return result

    def add_text_node(
        self,
        node_id: str,
        title: str = 'テキスト',
        content: str = '',
        pos: QtCore.QPointF | None = None,
        body_h: int = TextContentNode._BODY_H_DEFAULT,
    ) -> TextContentNode:
        """テキストコンテンツノードを生成しシーンに追加する。

        Args:
            node_id: 一意な識別子。
            title: ヘッダーに表示するタイトル。
            content: エディタの初期テキスト。
            pos: 配置位置。Noneの場合はビュー中央、またはデフォルト座標に配置する。
            body_h: 本体(エディタ部分)の初期高さ。
        """
        node = TextContentNode(node_id, title, content, body_h)
        node.set_port_orientation(self._port_orientation)
        if pos is None:
            views = self.views()
            if views:
                v = views[0]
                center = v.mapToScene(v.viewport().rect().center())
                pos = QtCore.QPointF(center.x() - TEXT_NODE_W / 2, center.y() - 100)
            else:
                pos = QtCore.QPointF(200, 200)
        node.setPos(pos)
        self.addItem(node)
        return node

    def remove_text_node(self, node_id: str) -> None:
        """指定IDに対応するテキストノードを、接続エッジも含めて削除する。"""
        for item in list(self.items()):
            if isinstance(item, TextContentNode) and item.node_id == node_id:
                item.remove_all_edges()
                self.removeItem(item)
                self.scene_changed_signal.emit()
                break

    def clear_text_nodes(self) -> None:
        """シーン内の全テキストノードを、接続エッジも含めて削除する。"""
        for item in list(self.items()):
            if isinstance(item, TextContentNode):
                item.remove_all_edges()
                self.removeItem(item)

    def get_text_node_data(self) -> list[dict[str, Any]]:
        """全テキストノードの保存用データをリストとして返す。"""
        return [item.get_save_data() for item in self.items() if isinstance(item, TextContentNode)]

    # ====================
    # Private
    # ====================
    def _node_at_port(
        self, scene_pos: QtCore.QPointF
    ) -> tuple[NodeItem | JunctionItem | TextContentNode | None, str]:
        """指定座標にあるポート(ノード/ジャンクション/テキストノード)とその左右種別を返す。"""
        for item in self.items(scene_pos):
            if isinstance(item, NodeItem):
                local = item.mapFromScene(scene_pos)
                if self._port_orientation == 'vertical':
                    tp = QtCore.QPointF(NODE_W / 2, 0)
                    bp = QtCore.QPointF(NODE_W / 2, NODE_H)
                    if (local - bp).manhattanLength() < PORT_R * 2 + 2:
                        return item, 'right'
                    if (local - tp).manhattanLength() < PORT_R * 2 + 2:
                        return item, 'left'
                else:
                    lp = QtCore.QPointF(0, NODE_H / 2)
                    rp = QtCore.QPointF(NODE_W, NODE_H / 2)
                    if (local - lp).manhattanLength() < PORT_R * 2 + 2:
                        return item, 'left'
                    if (local - rp).manhattanLength() < PORT_R * 2 + 2:
                        return item, 'right'
            elif isinstance(item, JunctionItem):
                local = item.mapFromScene(scene_pos)
                if self._port_orientation == 'vertical':
                    tp = QtCore.QPointF(0, -JUNCTION_R)
                    bp = QtCore.QPointF(0, JUNCTION_R)
                    if (local - bp).manhattanLength() < PORT_R * 2 + 2:
                        return item, 'right'
                    if (local - tp).manhattanLength() < PORT_R * 2 + 2:
                        return item, 'left'
                else:
                    lp = QtCore.QPointF(-JUNCTION_R, 0)
                    rp = QtCore.QPointF(JUNCTION_R, 0)
                    if (local - lp).manhattanLength() < PORT_R * 2 + 2:
                        return item, 'left'
                    if (local - rp).manhattanLength() < PORT_R * 2 + 2:
                        return item, 'right'
            else:
                tn: TextContentNode | None = None
                if isinstance(item, TextContentNode):
                    tn = item
                else:
                    parent = item.parentItem()
                    if isinstance(parent, TextContentNode):
                        tn = parent
                if tn is not None:
                    result = self._text_node_port(tn, scene_pos)
                    if result[1]:
                        return result
        return None, ''

    def _text_node_port(
        self, tn: TextContentNode, scene_pos: QtCore.QPointF
    ) -> tuple[TextContentNode, str]:
        """テキストノード上の指定座標が左右どちらのポートに該当するかを判定する。"""
        local = tn.mapFromScene(scene_pos)
        th = tn._total_h()
        if self._port_orientation == 'vertical':
            if (local - QtCore.QPointF(TEXT_NODE_W / 2, th)).manhattanLength() < PORT_R * 2 + 2:
                return tn, 'right'
            if (local - QtCore.QPointF(TEXT_NODE_W / 2, 0)).manhattanLength() < PORT_R * 2 + 2:
                return tn, 'left'
        else:
            if (local - QtCore.QPointF(0, th / 2)).manhattanLength() < PORT_R * 2 + 2:
                return tn, 'left'
            if (local - QtCore.QPointF(TEXT_NODE_W, th / 2)).manhattanLength() < PORT_R * 2 + 2:
                return tn, 'right'
        return tn, ''

    def _node_at(self, scene_pos: QtCore.QPointF) -> NodeItem | None:
        """指定座標にあるノードを返す。存在しない場合はNoneを返す。"""
        for item in self.items(scene_pos):
            if isinstance(item, NodeItem):
                return item
        return None

    def _add_edge(
        self,
        src: NodeItem | JunctionItem | TextContentNode,
        dst: NodeItem | JunctionItem | TextContentNode,
        pins: list[list[float]] | None = None,
        label: str | None = None,
        label_offset: list[float] | None = None,
    ) -> None:
        """2つのノード間にエッジを追加する。既に同方向の接続があれば何もしない。

        Args:
            src: 接続元。
            dst: 接続先。
            pins: 経由ピンの座標`[x, y]`のリスト。
            label: 線上に表示するテキスト。Noneまたは空文字なら付与しない。
            label_offset: パス中央からのラベルの相対オフセット`[x, y]`。
        """
        for edge in src._edges:
            if edge.dst_node is dst and edge.src_node is src:
                return
        edge = EdgeItem(src, dst)
        edge._port_orientation = self._port_orientation
        src.add_edge(edge)
        dst.add_edge(edge)
        self.addItem(edge)
        if pins:
            for px, py in pins:
                pin = PinItem(edge, QtCore.QPointF(px, py))
                self.addItem(pin)
                edge._pins.append(pin)
            edge.update_path()
        if label:
            offset = QtCore.QPointF(*label_offset) if label_offset else QtCore.QPointF(0, 0)
            edge.set_label_text(label, offset)
        self.scene_changed_signal.emit()

    def _junction_at(self, scene_pos: QtCore.QPointF) -> JunctionItem | None:
        """指定座標にある中継点を返す。存在しない場合はNoneを返す。"""
        for item in self.items(scene_pos):
            if isinstance(item, JunctionItem):
                return item
        return None

    def _edge_at(self, scene_pos: QtCore.QPointF) -> EdgeItem | None:
        """指定座標にあるエッジを返す。存在しない場合はNoneを返す。"""
        for item in self.items(scene_pos):
            if isinstance(item, EdgeItem):
                return item
        return None

    def _label_at(self, scene_pos: QtCore.QPointF) -> EdgeLabelItem | None:
        """指定座標にあるラベルを返す。存在しない場合はNoneを返す。"""
        for item in self.items(scene_pos):
            if isinstance(item, EdgeLabelItem):
                return item
        return None

    def _text_node_at(self, scene_pos: QtCore.QPointF) -> TextContentNode | None:
        """指定座標にあるテキストノード(その子アイテム含む)を返す。存在しない場合はNoneを返す。"""
        for item in self.items(scene_pos):
            if isinstance(item, TextContentNode):
                return item
            p = item.parentItem()
            if isinstance(p, TextContentNode):
                return p
        return None


class NodeView(QtWidgets.QGraphicsView):
    """ノードグラフを表示・操作するためのグラフィックスビュー。"""

    node_context_menu_requested = QtCore.Signal(str, QtCore.QPoint)
    canvas_add_tab_requested = QtCore.Signal()
    scene_image_copied = QtCore.Signal()

    def __init__(self, scene: NodeScene, parent: QtWidgets.QWidget | None = None) -> None:
        """ビューを生成し、描画・操作関連の初期設定を行う。"""
        super().__init__(scene, parent)
        self.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        self.setDragMode(QtWidgets.QGraphicsView.DragMode.RubberBandDrag)
        # 背景色はプラグインの`STYLESHEET`(`GraphMemoTab NodeView`宛)で指定している
        self.setTransformationAnchor(QtWidgets.QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QtWidgets.QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self._panning = False
        self._pan_start = QtCore.QPoint()

    # ====================
    # Public
    # ====================
    def _node_scene(self) -> NodeScene:
        """このビューに設定されているシーンを`NodeScene`として返す(常にNodeSceneと共に生成される)。"""
        scene = self.scene()
        assert isinstance(scene, NodeScene)
        return scene

    def copy_scene_to_clipboard_image(self, scale: float = 2.0) -> None:
        """シーン全体を画像としてレンダリングし、クリップボードへコピーする。"""
        sc = self.scene()
        rect = sc.itemsBoundingRect().adjusted(-30, -30, 30, 30)
        if rect.isEmpty():
            return
        size = QtCore.QSize(max(int(rect.width() * scale), 1), max(int(rect.height() * scale), 1))
        image = QtGui.QImage(size, QtGui.QImage.Format.Format_ARGB32)
        # ノードエディタ上の見た目のまま貼り付けられるよう、キャンバスと同じ背景色で塗る
        image.fill(QtGui.QColor(INPUT_BG))

        painter = QtGui.QPainter(image)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        prev_selection = list(sc.selectedItems())
        for item in prev_selection:
            item.setSelected(False)
        sc.render(painter, QtCore.QRectF(image.rect()), rect)
        for item in prev_selection:
            item.setSelected(True)
        painter.end()

        QtWidgets.QApplication.clipboard().setImage(image)
        self.scene_image_copied.emit()

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        """マウスホイールでズームイン・ズームアウトする。"""
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        """中クリックでパン開始、右ポート上の左クリックではラバーバンド選択を無効化する。"""
        if event.button() == QtCore.Qt.MouseButton.MiddleButton:
            self._panning = True
            self._pan_start = event.position().toPoint()
            self.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
            return
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            scene_pos = self.mapToScene(event.position().toPoint())
            _, port = self._node_scene()._node_at_port(scene_pos)
            if port == 'right':
                self.setDragMode(QtWidgets.QGraphicsView.DragMode.NoDrag)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        """パン中はマウス移動量に応じてスクロールバーを動かす。"""
        if self._panning:
            pos = event.position().toPoint()
            delta = pos - self._pan_start
            self._pan_start = pos
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        """中クリックでパン終了、左クリックでラバーバンド選択を再度有効化する。"""
        if event.button() == QtCore.Qt.MouseButton.MiddleButton:
            self._panning = False
            self.setCursor(QtCore.Qt.CursorShape.ArrowCursor)
            return
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.setDragMode(QtWidgets.QGraphicsView.DragMode.RubberBandDrag)
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event: QtGui.QContextMenuEvent) -> None:
        """クリック位置のアイテム種別に応じて適切なコンテキストメニューを表示する。"""
        scene_pos = self.mapToScene(event.pos())
        sc = self._node_scene()

        node = sc._node_at(scene_pos)
        if node:
            self.node_context_menu_requested.emit(node.tab_id, event.globalPos())
            event.accept()
            return

        text_node = sc._text_node_at(scene_pos)
        if text_node:
            self._show_text_node_menu(text_node, event.globalPos())
            event.accept()
            return

        label = sc._label_at(scene_pos)
        if label:
            self._show_edge_menu(label._edge, event.globalPos())
            event.accept()
            return

        edge = sc._edge_at(scene_pos)
        if edge:
            self._show_edge_menu(edge, event.globalPos())
            event.accept()
            return

        self._show_canvas_menu(scene_pos, event.globalPos())
        event.accept()

    # ====================
    # Private
    # ====================
    def _show_canvas_menu(self, scene_pos: QtCore.QPointF, global_pos: QtCore.QPoint) -> None:
        """キャンバス空白部分向けのコンテキストメニュー(ノード追加・選択操作等)を表示する。"""
        sc = self._node_scene()
        menu = QtWidgets.QMenu(self)

        add_menu = menu.addMenu('ノードを追加')
        txt_act = add_menu.addAction('テキストノード')
        jnc_act = add_menu.addAction('中継点 (ジャンクション)')
        menu.addSeparator()
        tab_act = menu.addAction('新しいタブを追加...')
        menu.addSeparator()
        sel_all_act = menu.addAction('全選択')
        del_sel_act = menu.addAction('選択を削除')
        menu.addSeparator()
        fit_act = menu.addAction('全体表示')
        copy_img_act = menu.addAction('画像としてコピー')

        action = menu.exec(global_pos)
        if action == txt_act:
            sc.add_text_node(str(uuid.uuid4()), pos=scene_pos)
            sc.scene_changed_signal.emit()
        elif action == jnc_act:
            sc.add_junction(str(uuid.uuid4()), scene_pos)
            sc.scene_changed_signal.emit()
        elif action == tab_act:
            self.canvas_add_tab_requested.emit()
        elif action == sel_all_act:
            for item in sc.items():
                item.setSelected(True)
        elif action == del_sel_act:
            for item in list(sc.selectedItems()):
                if isinstance(item, EdgeItem):
                    item.remove_all_pins()
                    item.src_node.remove_edge(item)
                    item.dst_node.remove_edge(item)
                    sc.removeItem(item)
                elif isinstance(item, (JunctionItem, TextContentNode)):
                    item.remove_all_edges()
                    sc.removeItem(item)
                elif isinstance(item, EdgeLabelItem):
                    item._edge.remove_label()
            sc.scene_changed_signal.emit()
        elif action == fit_act:
            rect = sc.itemsBoundingRect().adjusted(-30, -30, 30, 30)
            self.fitInView(rect, QtCore.Qt.AspectRatioMode.KeepAspectRatio)
        elif action == copy_img_act:
            self.copy_scene_to_clipboard_image()

    def _show_text_node_menu(self, node: TextContentNode, global_pos: QtCore.QPoint) -> None:
        """テキストノード向けのコンテキストメニュー(タイトル変更・切断・削除)を表示する。"""
        sc = self._node_scene()
        menu = QtWidgets.QMenu(self)
        rename_act = menu.addAction('タイトル変更...')
        menu.addSeparator()
        disc_act = menu.addAction('全接続を切断')
        delete_act = menu.addAction('削除')

        action = menu.exec(global_pos)
        if action == rename_act:
            title, ok = QtWidgets.QInputDialog.getText(
                self, 'タイトル変更', '新しいタイトル:', text=node.get_title()
            )
            if ok and title.strip():
                node.set_title(title.strip())
                sc.scene_changed_signal.emit()
        elif action == disc_act:
            node.remove_all_edges()
            sc.scene_changed_signal.emit()
        elif action == delete_act:
            sc.remove_text_node(node.node_id)

    def _show_edge_menu(self, edge: EdgeItem, global_pos: QtCore.QPoint) -> None:
        """エッジ向けのコンテキストメニュー(テキスト追加・編集・削除・接続を切断)を表示する。"""
        sc = self._node_scene()
        menu = QtWidgets.QMenu(self)
        has_label = bool(edge.get_label_text())
        label_act = menu.addAction('テキストを編集...' if has_label else 'テキストを追加...')
        remove_label_act = menu.addAction('テキストを削除') if has_label else None
        menu.addSeparator()
        delete_act = menu.addAction('接続を切断')

        action = menu.exec(global_pos)
        if action == label_act:
            text, ok = QtWidgets.QInputDialog.getText(
                self, 'テキスト編集', '線上に表示するテキスト:', text=edge.get_label_text()
            )
            if ok:
                edge.set_label_text(text)
                sc.scene_changed_signal.emit()
        elif remove_label_act is not None and action == remove_label_act:
            edge.remove_label()
            sc.scene_changed_signal.emit()
        elif action == delete_act:
            edge.remove_all_pins()
            edge.src_node.remove_edge(edge)
            edge.dst_node.remove_edge(edge)
            sc.removeItem(edge)
            sc.scene_changed_signal.emit()
