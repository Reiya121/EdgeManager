"""テキスト編集用 undo/redo とノードグラフ用 undo/redo。

両者は別系統の設計(スナップショット文字列 vs 状態dict)のまま、
配線先(GraphMemoTab)へまとめて提供する。
"""

from __future__ import annotations

from typing import Any

from PySide6 import QtCore, QtWidgets

from .constants import MAX_UNDO_HISTORY, UNDO_DEBOUNCE_MS
from .graph_items import EdgeItem, JunctionItem, NodeItem, NodeScene, NodeView, TextContentNode


class UndoStack:
    """上限付き履歴を持つ、テキストスナップショット方式のundo/redoスタック。"""

    def __init__(self, initial_text: str = '') -> None:
        """初期化する。

        Args:
            initial_text: undoスタックの初期テキスト。
        """
        self._stack: list[str] = [initial_text]
        self._idx: int = 0

    # ====================
    # Public
    # ====================
    def push(self, text: str) -> bool:
        """テキストをスタックへ積む。

        現在のインデックス以降の履歴を破棄してから新しいテキストを追加し、
        最大履歴数(MAX_UNDO_HISTORY)を超えた場合は最も古い履歴を破棄する。

        Args:
            text: 保存対象のテキスト。直前のスナップショットと同一なら何もしない。

        Returns:
            実際にスタックへ追加した場合は True、変化がなく何もしなかった場合は False。
        """
        if text == self._stack[self._idx]:
            return False
        self._stack = self._stack[: self._idx + 1]
        self._stack.append(text)
        if len(self._stack) > MAX_UNDO_HISTORY:
            self._stack.pop(0)
        else:
            self._idx += 1
        return True

    def undo(self) -> str | None:
        """一つ前のスナップショットに戻る。

        Returns:
            戻り先のテキスト。既に先頭にいる場合は None。
        """
        if self._idx > 0:
            self._idx -= 1
            return self._stack[self._idx]
        return None

    def redo(self) -> str | None:
        """一つ先のスナップショットに進む。

        Returns:
            進み先のテキスト。既に末尾にいる場合は None。
        """
        if self._idx < len(self._stack) - 1:
            self._idx += 1
            return self._stack[self._idx]
        return None

    def can_undo(self) -> bool:
        """undo可能かどうかを返す。"""
        return self._idx > 0

    def can_redo(self) -> bool:
        """redo可能かどうかを返す。"""
        return self._idx < len(self._stack) - 1


class UndoMixin(QtWidgets.QWidget):
    """GraphMemoTab 用のテキスト undo 配線とノードグラフ undo 配線。

    `QtWidgets.QWidget`を継承しているのは型チェック(mypy)のためで、単独では
    インスタンス化されない。実際には常に
    `GraphMemoTab(ExportImportMixin, UndoMixin, QtWidgets.QWidget)`として
    `QtWidgets.QWidget`そのものと組み合わせて使う。以下の属性・メソッドは
    `GraphMemoTab`側で実装される(このmixin内では型チェックのための宣言のみ)。
    """

    _tabs: dict[str, dict[str, Any]]
    _undo_stacks: dict[str, UndoStack]
    _debounce_timers: dict[str, QtCore.QTimer]
    _restoring: bool
    _node_view: NodeView
    _node_scene: NodeScene
    _node_layout: str
    _node_undo_stack: list[dict[str, Any]]
    _node_undo_idx: int
    _node_restoring: bool

    def _mark_dirty(self) -> None: ...

    # `_current_tab_id`/`_current_editor` は TabManagementMixin（並列のmixin）が
    # 実装する。実体を持つ2つのmixinをこのクラスの基底に並べる際、片方がもう片方の
    # メソッドを型チェック用スタブとして再宣言すると、MRO(多重継承の解決順序)次第で
    # 実装よりスタブが先に解決されてしまう(実際に発生した不具合)。そのためここでは
    # あえて宣言しない。実行時はGraphMemoTab側の実装がそのまま使われる。

    # ====================
    # Private
    # ====================
    def _setup_undo(
        self, tab_id: str, editor: QtWidgets.QPlainTextEdit, initial_text: str = ''
    ) -> None:
        """指定タブのテキストundoスタックとデバウンス付き変更検知を初期化する。

        テキスト変更のたびに即座にpushするのではなく、一定時間操作が止まった
        タイミングでまとめてスタックへ積むためのタイマーを用意する。

        Args:
            tab_id: 対象タブのID。
            editor: 監視対象のエディタウィジェット。
            initial_text: undoスタックの初期テキスト。
        """
        self._undo_stacks[tab_id] = UndoStack(initial_text)
        timer = QtCore.QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(UNDO_DEBOUNCE_MS)
        timer.timeout.connect(lambda tid=tab_id: self._commit_undo(tid))
        self._debounce_timers[tab_id] = timer
        editor.textChanged.connect(lambda tid=tab_id: self._on_text_changed_for_undo(tid))

    def _on_text_changed_for_undo(self, tab_id: str) -> None:
        """エディタのテキスト変更を検知し、デバウンスタイマーを再起動する。

        Args:
            tab_id: 対象タブのID。
        """
        if self._restoring:
            return
        timer = self._debounce_timers.get(tab_id)
        if timer:
            timer.start()

    def _commit_undo(self, tab_id: str) -> None:
        """デバウンスタイマー満了時に現在のテキストをundoスタックへ積む。

        Args:
            tab_id: 対象タブのID。
        """
        if self._restoring:
            return
        info = self._tabs.get(tab_id)
        stack = self._undo_stacks.get(tab_id)
        if info and stack:
            stack.push(info['editor'].toPlainText())

    def _apply_undo_text(self, editor: QtWidgets.QPlainTextEdit, text: str) -> None:
        """undo/redoで取得したテキストをエディタへ反映し、カーソル位置を復元する。

        反映中は `_restoring` フラグを立てて `_on_text_changed_for_undo` の再入を防ぐ。

        Args:
            editor: 反映先のエディタウィジェット。
            text: 反映するテキスト。
        """
        self._restoring = True
        pos = editor.textCursor().position()
        editor.setPlainText(text)
        cursor = editor.textCursor()
        cursor.setPosition(min(pos, len(text)))
        editor.setTextCursor(cursor)
        self._restoring = False

    def _undo(self) -> None:
        """テキストundoまたはノードグラフundoを実行する。

        フォーカスがノードグラフビューにある場合はノードグラフ側のundoに委譲する。
        """
        if self._node_view_focused():
            self._undo_node()
            return
        tab_id = self._current_tab_id()
        ed = self._current_editor()
        if not tab_id or not ed:
            return
        timer = self._debounce_timers.get(tab_id)
        if timer:
            timer.stop()
        stack = self._undo_stacks.get(tab_id)
        if not stack:
            return
        stack.push(ed.toPlainText())
        text = stack.undo()
        if text is not None:
            self._apply_undo_text(ed, text)

    def _redo(self) -> None:
        """テキストredoまたはノードグラフredoを実行する。

        フォーカスがノードグラフビューにある場合はノードグラフ側のredoに委譲する。
        """
        if self._node_view_focused():
            self._redo_node()
            return
        tab_id = self._current_tab_id()
        ed = self._current_editor()
        if not tab_id or not ed:
            return
        timer = self._debounce_timers.get(tab_id)
        if timer:
            timer.stop()
        stack = self._undo_stacks.get(tab_id)
        if not stack:
            return
        stack.push(ed.toPlainText())
        text = stack.redo()
        if text is not None:
            self._apply_undo_text(ed, text)

    def _node_view_focused(self) -> bool:
        """ノードグラフビュー（またはその子ウィジェット）にフォーカスがあるかを返す。"""
        fw = QtWidgets.QApplication.focusWidget()
        if fw is None:
            return False
        return fw is self._node_view or self._node_view.isAncestorOf(fw)

    def _capture_node_state(self) -> dict[str, Any]:
        """ノードグラフの現在状態をdictとして取得する。

        ノード位置・分岐点・テキストノード・接続・向きをまとめて1つの状態dictにする。

        Returns:
            `_restore_node_state` にそのまま渡せる状態dict。
        """
        positions = {}
        junctions = []
        text_nodes = []
        connections = []
        for item in self._node_scene.items():
            if isinstance(item, NodeItem):
                p = item.pos()
                positions[item.tab_id] = [p.x(), p.y()]
            elif isinstance(item, JunctionItem):
                p = item.pos()
                junctions.append({'id': item.junction_id, 'x': p.x(), 'y': p.y()})
            elif isinstance(item, TextContentNode):
                text_nodes.append(item.get_save_data())
            elif isinstance(item, EdgeItem):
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
                pins = item.get_pin_positions()
                label = item.get_label_text()
                connections.append(
                    {
                        'from': src_id,
                        'to': dst_id,
                        'pins': pins or None,
                        'label': label or None,
                        'label_offset': item.get_label_offset() if label else None,
                    }
                )
        return {
            'positions': positions,
            'junctions': junctions,
            'text_nodes': text_nodes,
            'connections': connections,
            'orientation': self._node_layout,
        }

    def _push_node_undo(self) -> None:
        """現在のノードグラフ状態をundoスタックへ積む。"""
        if self._node_restoring:
            return
        state = self._capture_node_state()
        self._node_undo_stack = self._node_undo_stack[: self._node_undo_idx + 1]
        self._node_undo_stack.append(state)
        if len(self._node_undo_stack) > 20:
            self._node_undo_stack.pop(0)
        self._node_undo_idx = len(self._node_undo_stack) - 1

    def _restore_node_state(self, state: dict[str, Any]) -> None:
        """状態dictからノードグラフを再構築する。

        Args:
            state: `_capture_node_state` が返した形式の状態dict。
        """
        self._node_restoring = True
        try:
            for item in self._node_scene.items():
                if isinstance(item, NodeItem):
                    pos = state['positions'].get(item.tab_id)
                    if pos:
                        item.setPos(QtCore.QPointF(*pos))
            self._node_scene.clear_edges()
            self._node_scene.clear_junctions()
            self._node_scene.clear_text_nodes()
            junction_map: dict[str, JunctionItem] = {}
            for j in state['junctions']:
                junc = self._node_scene.add_junction(j['id'], QtCore.QPointF(j['x'], j['y']))
                junction_map[j['id']] = junc
            text_node_map: dict[str, TextContentNode] = {}
            for tn in state.get('text_nodes', []):
                n = self._node_scene.add_text_node(
                    tn['id'],
                    tn.get('title', 'テキスト'),
                    tn.get('content', ''),
                    QtCore.QPointF(tn.get('x', 0), tn.get('y', 0)),
                    tn.get('body_h', TextContentNode._BODY_H_DEFAULT),
                )
                text_node_map[tn['id']] = n
            node_map = {
                item.tab_id: item for item in self._node_scene.items() if isinstance(item, NodeItem)
            }
            for conn in state['connections']:
                src = (
                    node_map.get(conn['from'])
                    or junction_map.get(conn['from'])
                    or text_node_map.get(conn['from'])
                )
                dst = (
                    node_map.get(conn['to'])
                    or junction_map.get(conn['to'])
                    or text_node_map.get(conn['to'])
                )
                if src and dst:
                    self._node_scene._add_edge(
                        src, dst, conn.get('pins'), conn.get('label'), conn.get('label_offset')
                    )

            orientation = state.get('orientation', self._node_layout)
            if orientation != self._node_layout:
                self._node_layout = orientation
                self._node_scene.set_port_orientation(orientation)
                if hasattr(self, '_node_layout_btn'):
                    self._node_layout_btn.blockSignals(True)
                    self._node_layout_btn.setChecked(orientation == 'vertical')
                    self._node_layout_btn.setText(
                        '⬍ 上下' if orientation == 'vertical' else '⬌ 左右'
                    )
                    self._node_layout_btn.blockSignals(False)
        finally:
            self._node_restoring = False

    def _init_node_undo(self) -> None:
        """ノードグラフundoスタックを現在状態で初期化する。"""
        self._node_undo_stack = [self._capture_node_state()]
        self._node_undo_idx = 0

    def _undo_node(self) -> None:
        """ノードグラフをひとつ前の状態に戻す。"""
        if self._node_undo_idx <= 0:
            return
        self._node_undo_idx -= 1
        self._restore_node_state(self._node_undo_stack[self._node_undo_idx])
        self._mark_dirty()

    def _redo_node(self) -> None:
        """ノードグラフをひとつ先の状態に進める。"""
        if self._node_undo_idx >= len(self._node_undo_stack) - 1:
            return
        self._node_undo_idx += 1
        self._restore_node_state(self._node_undo_stack[self._node_undo_idx])
        self._mark_dirty()
