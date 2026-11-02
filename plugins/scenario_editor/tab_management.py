"""タブ/グループのCRUD・名前変更・移動・右クリックメニューなど、タブ管理まわり。"""

from __future__ import annotations

from typing import Any
import uuid

from PySide6 import QtCore, QtGui, QtWidgets

from .editor_widgets import GroupedEditorArea, MemoEditor, SecondaryPane
from .graph_items import NodeScene, NodeView
from .theme import _GROUP_COLORS


class TabManagementMixin(QtWidgets.QWidget):
    """GraphMemoTab 用のタブ/グループ管理一式。

    `QtWidgets.QWidget`を継承しているのは型チェック(mypy)のためで、単独では
    インスタンス化されない。実際には常に`GraphMemoTab`側で
    `QtWidgets.QWidget`そのものと組み合わせて使う。以下の属性・メソッドは
    `GraphMemoTab`側で実装される(このmixin内では型チェックのための宣言のみ)。
    """

    _tabs: dict[str, dict[str, Any]]
    _editor_area: GroupedEditorArea
    _secondary_pane: SecondaryPane
    _node_scene: NodeScene
    _node_view: NodeView
    _debounce_timers: dict[str, QtCore.QTimer]
    _undo_stacks: dict[str, Any]
    _group_colors: dict[str, str]
    _dual_pane_mode: bool
    _dual_pane_btn: QtWidgets.QPushButton
    _right_pane_stack: QtWidgets.QStackedWidget
    _preview_mode: bool

    def _make_editor(self, content: str = '', *, attach_highlighter: bool = True) -> MemoEditor: ...
    def _attach_highlighter(self, editor: MemoEditor) -> None: ...
    def _mark_dirty(self) -> None: ...
    def _editor_stylesheet(self) -> str: ...
    def _lookup_glossary_term(self, block_text: str, offset: int) -> tuple[str, str] | None: ...
    def _refresh_preview(self) -> None: ...
    def _log(self, message: str) -> None: ...

    # `_setup_undo`(UndoMixin)・`_get_or_assign_group_color`(NodeGraphMixin)・
    # `_insert_image_paste`(FormattingMixin)は、いずれも並列のmixinが実装する。
    # 実体を持つ2つのmixinをこのクラスの基底に並べる際、片方がもう片方のメソッドを
    # 型チェック用スタブとして再宣言すると、MRO(多重継承の解決順序)次第で実装より
    # スタブが先に解決されてしまう(実際に発生した不具合)。そのためここではあえて
    # 宣言しない。実行時はそれぞれの実装がそのまま使われる。

    # ====================
    # Private
    # ====================
    def _add_tab(
        self, name: str, tab_id: str | None = None, content: str = '', group_id: str | None = None
    ) -> str:
        """新規タブを追加し、対応するエディタ・undoスタック・ノードを作成する。

        Args:
            name: タブの表示名。
            tab_id: タブID。Noneの場合は新規に生成する。
            content: エディタの初期テキスト。
            group_id: 追加先のグループID。Noneの場合はアクティブなグループに追加する。

        Returns:
            追加されたタブのID。
        """
        if tab_id is None:
            tab_id = str(uuid.uuid4())

        if group_id is None:
            group_id = self._editor_area._active_group_id
        if group_id is None or group_id not in self._editor_area._groups:
            if self._editor_area._group_order:
                group_id = self._editor_area._group_order[0]
            else:
                group_id = str(uuid.uuid4())
                self._editor_area.add_group(group_id, 'グループ 1')

        editor = self._make_editor(content)
        editor._tab_id = tab_id
        group = self._editor_area.get_group(group_id)
        assert group is not None
        group.add_tab(tab_id, name, editor)

        self._tabs[tab_id] = {'name': name, 'editor': editor, 'group_id': group_id, 'images': {}}
        self._setup_undo(tab_id, editor, content)
        color = self._get_or_assign_group_color(group_id)
        self._node_scene.add_node(tab_id, name, group_color=color)
        self._mark_dirty()
        return tab_id

    def _on_add_tab(self, group_id: str | None = None) -> None:
        """タブ名を入力させ、確定した場合に新規タブを追加する。"""
        if not group_id:
            group_id = self._editor_area._active_group_id
        name, ok = QtWidgets.QInputDialog.getText(
            self, 'タブ追加', 'タブ名:', text=f'メモ {len(self._tabs) + 1}'
        )
        if ok and name.strip():
            self._add_tab(name.strip(), group_id=group_id)

    def _close_tab(self, tab_id: str | None) -> None:
        """確認ダイアログを表示し、了承されればタブを削除する（最後の1件は削除不可）。"""
        if not tab_id:
            return
        if len(self._tabs) <= 1:
            QtWidgets.QMessageBox.information(self, '削除不可', '最後のタブは削除できません。')
            return
        info = self._tabs.get(tab_id)
        if not info:
            return
        reply = QtWidgets.QMessageBox.question(self, '確認', f'「{info["name"]}」を削除しますか？')
        if reply != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self._remove_tab(tab_id)

    def _remove_tab(self, tab_id: str) -> None:
        """タブに紐づくエディタ・undoスタック・タイマー・ノードを一括で削除する。"""
        info = self._tabs.pop(tab_id, None)
        if not info:
            return
        self._secondary_pane.close_tab(tab_id)
        timer = self._debounce_timers.pop(tab_id, None)
        if timer:
            timer.stop()
        self._undo_stacks.pop(tab_id, None)

        group_id = info['group_id']
        group = self._editor_area.get_group(group_id)
        if group:
            group.remove_tab(tab_id)
            if not group._tab_ids and len(self._editor_area._groups) > 1:
                self._editor_area.remove_group(group_id)

        self._node_scene.remove_node(tab_id)
        self._mark_dirty()

    def _on_group_close(self, group_id: str) -> None:
        """グループを閉じる。内包するタブがあれば確認の上、全タブを削除する。"""
        group = self._editor_area.get_group(group_id)
        if not group or len(self._editor_area._groups) <= 1:
            return

        tab_count = len(group._tab_ids)
        if len(self._tabs) - tab_count <= 0:
            QtWidgets.QMessageBox.information(
                self, '削除不可', 'タブがなくなるためグループを閉じられません。'
            )
            return

        if tab_count > 0:
            reply = QtWidgets.QMessageBox.question(
                self,
                '確認',
                f'グループ「{group._name}」を閉じます。\n'
                f'{tab_count} 個のタブが削除されます。続けますか？',
            )
            if reply != QtWidgets.QMessageBox.StandardButton.Yes:
                return

        for tid in list(group._tab_ids):
            self._remove_tab(tid)

        if group_id in self._editor_area._groups:
            self._editor_area.remove_group(group_id)

    def _rename_tab_dialog(self, tab_id: str | None = None) -> None:
        """タブ名変更ダイアログを表示し、確定した新しい名前をタブ・ノードに反映する。"""
        if tab_id is None:
            tab_id = self._current_tab_id()
        if not tab_id:
            return
        info = self._tabs.get(tab_id)
        if not info:
            return
        old_name = info['name']
        name, ok = QtWidgets.QInputDialog.getText(self, 'タブ名変更', 'タブ名:', text=old_name)
        if ok and name.strip() and name.strip() != old_name:
            new_name = name.strip()
            info['name'] = new_name
            group = self._editor_area.get_group(info['group_id'])
            if group and tab_id in group._tab_ids:
                idx = group._tab_ids.index(tab_id)
                group.tab_widget.setTabText(idx, new_name)
            self._secondary_pane.rename_tab(tab_id, new_name)
            self._node_scene.rename_node(tab_id, new_name)
            self._mark_dirty()

    def _on_group_context_menu(self, group_id: str, global_pos: QtCore.QPoint) -> None:
        """グループ見出しの右クリックメニュー（色変更）を表示する。"""
        group = self._editor_area.get_group(group_id)
        if not group:
            return
        menu = QtWidgets.QMenu(self)
        menu.addAction(
            'グループ内全ノードの色を変更...', lambda: self._change_group_color(group_id)
        )
        menu.exec(global_pos)

    def _change_group_color(self, group_id: str) -> None:
        """カラーダイアログでグループの色を選択し、配下の全ノードに反映する。"""
        group = self._editor_area.get_group(group_id)
        if not group:
            return
        current = QtGui.QColor(self._group_colors.get(group_id, _GROUP_COLORS[0]))
        color = QtWidgets.QColorDialog.getColor(current, self, 'ノードの色を選択')
        if not color.isValid():
            return
        hex_color = color.name()
        self._group_colors[group_id] = hex_color
        for tid in group._tab_ids:
            self._node_scene.update_node_group_color(tid, hex_color)
        self._mark_dirty()

    def _on_tab_context_menu(self, tab_id: str, global_pos: QtCore.QPoint) -> None:
        """タブの右クリックメニュー（右ペインで開く/閉じる、別グループへ移動）を表示する。"""
        info = self._tabs.get(tab_id)
        if not info:
            return
        from_group_id = info['group_id']

        menu = QtWidgets.QMenu(self)

        open_right = menu.addAction('右ペインで開く')
        open_right.triggered.connect(lambda: self._open_tab_in_secondary(tab_id))

        close_right = menu.addAction('右ペインから閉じる')
        close_right.triggered.connect(lambda: self._secondary_pane.close_tab(tab_id))
        close_right.setEnabled(tab_id in self._secondary_pane._views)

        if len(self._editor_area._groups) > 1:
            menu.addSeparator()
            move_menu = menu.addMenu('別グループへ移動')
            for gid in self._editor_area._group_order:
                if gid != from_group_id:
                    g = self._editor_area.get_group(gid)
                    if g:
                        act = move_menu.addAction(g._name)
                        act.triggered.connect(
                            lambda checked=False, tgid=gid: self._move_tab_to_group(
                                tab_id, from_group_id, tgid
                            )
                        )
        menu.exec(global_pos)

    def _open_tab_in_secondary(self, tab_id: str) -> None:
        """指定タブを右側（2画面目）のペインで開き、2画面モードを有効化する。"""
        info = self._tabs.get(tab_id)
        if not info:
            return
        self._secondary_pane.open_tab(
            tab_id,
            info['name'],
            info['editor'].document(),
            self._editor_stylesheet(),
        )
        secondary_editor = self._secondary_pane._views.get(tab_id)
        if secondary_editor is not None:
            secondary_editor._tab_id = tab_id
            secondary_editor._image_paste_handler = self._insert_image_paste
            secondary_editor._glossary_lookup_handler = self._lookup_glossary_term
        if not self._dual_pane_mode:
            self._dual_pane_btn.setChecked(True)
        else:
            self._right_pane_stack.setCurrentWidget(self._secondary_pane)

    def _move_tab_to_group(self, tab_id: str, from_group_id: str, to_group_id: str) -> None:
        """タブを別グループへ移動し、色・アクティブグループを更新する。"""
        info = self._tabs.get(tab_id)
        if not info:
            return
        from_group = self._editor_area.get_group(from_group_id)
        to_group = self._editor_area.get_group(to_group_id)
        if not from_group or not to_group:
            return

        editor = info['editor']
        name = info['name']

        if tab_id in from_group._tab_ids:
            idx = from_group._tab_ids.index(tab_id)
            from_group._tab_ids.remove(tab_id)
            from_group.tab_widget.removeTab(idx)

        to_group._tab_ids.append(tab_id)
        to_idx = to_group.tab_widget.addTab(editor, name)
        to_group.tab_widget.setCurrentIndex(to_idx)
        self._editor_area._set_active_group(to_group_id)

        info['group_id'] = to_group_id
        color = self._get_or_assign_group_color(to_group_id)
        self._node_scene.update_node_group_color(tab_id, color)

        if from_group and not from_group._tab_ids and len(self._editor_area._groups) > 1:
            self._editor_area.remove_group(from_group_id)

        self._mark_dirty()

    def _on_tab_activated(self, tab_id: str) -> None:
        """タブ切替を受けて対応するノードを選択状態にし、必要ならプレビューを更新する。

        起動時の一括復元（`_load_from_data`）でハイライタの生成を後回しにされた
        タブは、実際にここで開かれたタイミングで遅延生成する。
        """
        info = self._tabs.get(tab_id)
        if info is not None:
            self._attach_highlighter(info['editor'])
        self._node_scene.set_active_node(tab_id)
        node = self._node_scene.get_node(tab_id)
        if node:
            self._node_scene.clearSelection()
            node.setSelected(True)
            self._node_view.ensureVisible(node)
        if self._preview_mode:
            self._refresh_preview()

    def _activate_tab(self, tab_id: str) -> None:
        """ノードダブルクリック等から呼ばれ、対応するタブをアクティブにする。"""
        info = self._tabs.get(tab_id)
        if not info:
            return
        self._editor_area._set_active_group(info['group_id'])
        group = self._editor_area.get_group(info['group_id'])
        if group:
            group.set_current_tab(tab_id)

    def _current_tab_id(self) -> str | None:
        """現在アクティブなグループのアクティブタブIDを返す。存在しない場合はNone。"""
        group = self._editor_area.get_active_group()
        if group is None:
            return None
        return group.current_tab_id()

    def _current_editor(self) -> MemoEditor | None:
        """現在アクティブなタブのエディタを返す。タブが存在しない場合はNone。"""
        tab_id = self._current_tab_id()
        if tab_id is None:
            return None
        info = self._tabs.get(tab_id)
        return info['editor'] if info else None

    def _copy_current_tab_to_clipboard(self) -> None:
        """現在のタブの全文をクリップボードにコピーする。"""
        ed = self._current_editor()
        if not ed:
            self._log('コピー対象のタブがありません')
            return
        text = ed.toPlainText()
        cb = QtWidgets.QApplication.clipboard()
        cb.setText(text)
        self._log(f'コピー: {len(text)} 文字')
