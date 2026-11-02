"""ノードグラフ側のグルー: グループ色割当、レイアウト方向切替、自動整列、
ノード右クリックメニュー、全体表示フィット。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from .constants import NODE_H, NODE_W
from .editor_widgets import GroupedEditorArea
from .graph_items import EdgeItem, JunctionItem, NodeItem, NodeScene, NodeView
from .theme import _GROUP_COLORS


class NodeGraphMixin(QtWidgets.QWidget):
    """GraphMemoTab 用のノードグラフ側のグルー一式。

    `QtWidgets.QWidget`を継承しているのは型チェック(mypy)のためで、単独では
    インスタンス化されない。実際には常に`GraphMemoTab`側で
    `QtWidgets.QWidget`そのものと組み合わせて使う。以下の属性・メソッドは
    `GraphMemoTab`側で実装される(このmixin内では型チェックのための宣言のみ)。
    """

    _tabs: dict[str, dict[str, Any]]
    _editor_area: GroupedEditorArea
    _node_scene: NodeScene
    _node_view: NodeView
    _node_layout: str
    _node_layout_btn: QtWidgets.QPushButton
    _group_colors: dict[str, str]
    _dual_pane_mode: bool
    _dual_pane_btn: QtWidgets.QPushButton

    def _mark_dirty(self) -> None: ...
    def _log(self, message: str) -> None: ...

    # `_push_node_undo`(UndoMixin)・`_activate_tab`/`_rename_tab_dialog`/
    # `_open_tab_in_secondary`/`_close_tab`(TabManagementMixin)は、いずれも並列の
    # mixinが実装する。実体を持つ2つのmixinをこのクラスの基底に並べる際、片方が
    # もう片方のメソッドを型チェック用スタブとして再宣言すると、MRO(多重継承の
    # 解決順序)次第で実装よりスタブが先に解決されてしまう(実際に発生した不具合)。
    # そのためここではあえて宣言しない。実行時はそれぞれの実装がそのまま使われる。

    # ====================
    # Private
    # ====================
    def _get_or_assign_group_color(self, group_id: str) -> str:
        """グループの色を返す。未割当なら `_GROUP_COLORS` から順番に割り当てる。"""
        if group_id not in self._group_colors:
            idx = len(self._group_colors)
            self._group_colors[group_id] = _GROUP_COLORS[idx % len(_GROUP_COLORS)]
        return self._group_colors[group_id]

    def _toggle_node_layout(self, vertical: bool) -> None:
        """ノードエディタのレイアウト方向（左右/上下）を切り替え、座標を転置する。"""
        self._node_layout = 'vertical' if vertical else 'horizontal'
        self._node_layout_btn.setText('⬍ 上下' if vertical else '⬌ 左右')

        # 切り替え前の状態をアンドゥスタックに積む
        self._push_node_undo()

        # 全ノード・ジャンクションの座標を中心基準で X↔Y 転置
        nodes = [i for i in self._node_scene.items() if isinstance(i, NodeItem)]
        junctions = [i for i in self._node_scene.items() if isinstance(i, JunctionItem)]
        edges = [i for i in self._node_scene.items() if isinstance(i, EdgeItem)]
        all_items = nodes + junctions

        if all_items:
            xs = [i.pos().x() for i in all_items]
            ys = [i.pos().y() for i in all_items]
            cx = (min(xs) + max(xs)) / 2
            cy = (min(ys) + max(ys)) / 2

            # 横方向・縦方向の標準ステップ比でスケールした転置
            # h_step: 水平レイアウト時の列間距離、v_step: 垂直レイアウト時の行間距離
            h_step = NODE_W + 60  # 200px
            v_step = NODE_H + 40  # 84px
            sx = h_step / v_step  # 旧Y差分 → 新X差分 の倍率
            sy = v_step / h_step  # 旧X差分 → 新Y差分 の倍率

            def transpose_scaled(pos: QtCore.QPointF) -> QtCore.QPointF:
                """中心 (cx, cy) を基準に座標をスケール付きでX↔Y転置する。"""
                dx = pos.x() - cx
                dy = pos.y() - cy
                return QtCore.QPointF(cx + dy * sx, cy + dx * sy)

            for item in all_items:
                item.setPos(transpose_scaled(item.pos()))

            for edge in edges:
                for pin in edge._pins:
                    pin.setPos(transpose_scaled(pin.pos()))

        self._node_scene.set_port_orientation(self._node_layout)

        for edge in edges:
            edge.update_path()

        self._mark_dirty()

    def _auto_arrange_nodes(self) -> None:
        """ノード同士の接続を解析せず、位置の近さだけを基準に行・列へ整列する。"""
        nodes = [item for item in self._node_scene.items() if isinstance(item, NodeItem)]
        edges = [item for item in self._node_scene.items() if isinstance(item, EdgeItem)]
        if not nodes:
            return

        def gap_cluster(
            items: list[NodeItem],
            key: Callable[[NodeItem], float],
            gap_threshold: float,
        ) -> list[list[NodeItem]]:
            """ソート済み隣接要素間ギャップが threshold 超で別グループに分割。"""
            sorted_items = sorted(items, key=key)
            groups = [[sorted_items[0]]]
            for item in sorted_items[1:]:
                if key(item) - key(groups[-1][-1]) <= gap_threshold:
                    groups[-1].append(item)
                else:
                    groups.append([item])
            return groups

        def median_val(items: list[NodeItem], key: Callable[[NodeItem], float]) -> float:
            """要素群を `key` でソートした際の中央値を返す。"""
            vs = sorted(key(n) for n in items)
            return vs[len(vs) // 2]

        # Y方向: 隣接ノードのY差が NODE_H 以下なら同じ行 → 中央値Yに揃える
        for group in gap_cluster(nodes, lambda n: n.pos().y(), NODE_H):
            my = median_val(group, lambda n: n.pos().y())
            for n in group:
                n.setPos(QtCore.QPointF(n.pos().x(), my))

        # X方向: 隣接ノードのX差が NODE_W*0.5 以下なら同じ列 → 中央値Xに揃える
        for group in gap_cluster(nodes, lambda n: n.pos().x(), NODE_W * 0.5):
            mx = median_val(group, lambda n: n.pos().x())
            for n in group:
                n.setPos(QtCore.QPointF(mx, n.pos().y()))

        for edge in edges:
            edge.update_path()
        QtCore.QTimer.singleShot(50, self._fit_nodes)
        self._mark_dirty()
        self._log(f'自動整列: {len(nodes)} ノード')

    def _on_node_context_menu(self, tab_id: str, global_pos: QtCore.QPoint) -> None:
        """ノードの右クリックメニュー（タブ移動・名前変更・色変更・削除）を表示する。"""
        info = self._tabs.get(tab_id)
        if not info:
            return
        menu = QtWidgets.QMenu(self)
        menu.addAction('タブに移動', lambda: self._activate_tab(tab_id))
        menu.addAction('タブ名変更', lambda: self._rename_tab_dialog(tab_id))
        menu.addAction('右ペインで開く', lambda: self._open_tab_in_secondary(tab_id))
        menu.addAction('ノードの色を変更...', lambda: self._change_node_color(tab_id))
        menu.addSeparator()
        menu.addAction('タブを削除', lambda: self._close_tab(tab_id))
        menu.exec(global_pos)

    def _change_node_color(self, tab_id: str) -> None:
        """カラーダイアログでノード（所属グループ）の色を選択し反映する。"""
        info = self._tabs.get(tab_id)
        if not info:
            return
        group_id = info['group_id']
        current = QtGui.QColor(self._group_colors.get(group_id, _GROUP_COLORS[0]))
        color = QtWidgets.QColorDialog.getColor(current, self, 'ノードの色を選択')
        if not color.isValid():
            return
        hex_color = color.name()
        self._group_colors[group_id] = hex_color
        group = self._editor_area.get_group(group_id)
        if group:
            for tid in group._tab_ids:
                self._node_scene.update_node_group_color(tid, hex_color)
        self._mark_dirty()

    def _on_secondary_pane_empty(self) -> None:
        """右ペイン（2画面目）に開いているタブが0件になったら2画面モードを終了する。"""
        if self._dual_pane_mode:
            self._dual_pane_btn.setChecked(False)

    def _fit_nodes(self) -> None:
        """ノードエディタの表示範囲を全ノードが収まるようにフィットさせる。"""
        rect = self._node_scene.itemsBoundingRect().adjusted(-30, -30, 30, 30)
        self._node_view.fitInView(rect, QtCore.Qt.AspectRatioMode.KeepAspectRatio)
