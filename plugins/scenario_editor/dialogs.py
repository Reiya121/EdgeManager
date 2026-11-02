"""エクスポート設定・スニペット管理のモーダルダイアログ。"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from .theme import _dim_label


class ExportDialog(QtWidgets.QDialog):
    """エクスポート形式・対象範囲を選択させるダイアログ。"""

    def __init__(
        self,
        current_name: str,
        current_group_name: str,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        """ダイアログを初期化し、UIを構築する。

        配色は本体のテーマとプラグインの`STYLESHEET`に任せるため、ウィジェット単体には
        スタイルシートを設定しない(`GraphMemoTab`配下に生成されることを前提とする)。
        """
        super().__init__(parent)
        self.setWindowTitle('エクスポート')
        self.setModal(True)
        self.resize(420, 380)
        self._build_ui(current_name, current_group_name)

    # ====================
    # Public
    # ====================
    def get_format(self) -> str:
        """選択中のエクスポート形式（'TXT' / 'MD' / 'HTML' / 'PDF'）を返す。"""
        return next(f for f, rb in self._fmt_btns.items() if rb.isChecked())

    def get_scope(self) -> str:
        """選択中の対象範囲を表す識別子を返す。"""
        if self._rb_current.isChecked():
            return 'current'
        if self._rb_group_current.isChecked():
            return 'group_current'
        if self._rb_group_sep.isChecked():
            return 'group_sep'
        return 'all_one' if self._rb_all_one.isChecked() else 'all_sep'

    def use_header(self) -> bool:
        """タブ名見出しを挿入するかどうかを返す。"""
        return self._cb_header.isChecked()

    def use_separator(self) -> bool:
        """タブ間の区切り線を挿入するかどうかを返す。"""
        return self._cb_sep.isChecked()

    # ====================
    # Private
    # ====================
    def _build_ui(self, current_name: str, current_group_name: str) -> None:
        """ダイアログ内の各ウィジェットを構築して配置する。"""
        vbox = QtWidgets.QVBoxLayout(self)
        vbox.setSpacing(10)
        vbox.setContentsMargins(16, 16, 16, 16)

        # 形式
        fmt_box = QtWidgets.QGroupBox('形式')
        fmt_h = QtWidgets.QHBoxLayout(fmt_box)
        self._fmt_btns: dict[str, QtWidgets.QRadioButton] = {}
        for fmt in ('TXT', 'MD', 'HTML', 'PDF'):
            rb = QtWidgets.QRadioButton(fmt)
            fmt_h.addWidget(rb)
            self._fmt_btns[fmt] = rb
        self._fmt_btns['MD'].setChecked(True)
        vbox.addWidget(fmt_box)

        # 対象
        scope_box = QtWidgets.QGroupBox('対象')
        scope_v = QtWidgets.QVBoxLayout(scope_box)
        lbl = current_name or '(タブなし)'
        glbl = current_group_name or '(グループなし)'
        self._rb_current = QtWidgets.QRadioButton(f'現在のタブ（{lbl}）')
        self._rb_group_current = QtWidgets.QRadioButton(
            f'現在のグループ（{glbl}）を1ファイルにまとめる'
        )
        self._rb_group_sep = QtWidgets.QRadioButton('グループごとに別ファイル')
        self._rb_all_one = QtWidgets.QRadioButton('すべてのタブ（1ファイルにまとめる）')
        self._rb_all_sep = QtWidgets.QRadioButton('すべてのタブ（タブごとに別ファイル）')
        self._rb_current.setChecked(True)
        self._scope_radios = (
            self._rb_current,
            self._rb_group_current,
            self._rb_group_sep,
            self._rb_all_one,
            self._rb_all_sep,
        )
        for rb in self._scope_radios:
            scope_v.addWidget(rb)
        vbox.addWidget(scope_box)

        # まとめる場合のオプション
        self._opt_box = QtWidgets.QGroupBox('まとめる場合のオプション')
        opt_v = QtWidgets.QVBoxLayout(self._opt_box)
        self._cb_header = QtWidgets.QCheckBox('タブ名を見出しとして挿入')
        self._cb_sep = QtWidgets.QCheckBox('タブ間に区切り線を挿入')
        self._cb_header.setChecked(True)
        self._cb_sep.setChecked(True)
        opt_v.addWidget(self._cb_header)
        opt_v.addWidget(self._cb_sep)
        vbox.addWidget(self._opt_box)

        for rb in self._scope_radios:
            rb.toggled.connect(self._sync_opts)
        self._sync_opts()

        # ボタン
        btn_h = QtWidgets.QHBoxLayout()
        btn_h.addStretch()
        cancel = QtWidgets.QPushButton('キャンセル')
        cancel.clicked.connect(self.reject)
        ok = QtWidgets.QPushButton('エクスポート')
        ok.setProperty('primary', True)
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        btn_h.addWidget(cancel)
        btn_h.addWidget(ok)
        vbox.addLayout(btn_h)

    def _sync_opts(self) -> None:
        """1ファイルに複数タブをまとめる可能性がある対象でのみ、見出し/区切り線を選べるようにする。"""
        self._opt_box.setEnabled(
            self._rb_all_one.isChecked()
            or self._rb_group_current.isChecked()
            or self._rb_group_sep.isChecked()
        )


_DEFAULT_GROUP = 'デフォルト'


class SnippetManagerDialog(QtWidgets.QDialog):
    """スニペットの一覧表示・編集・グループ管理を行うダイアログ。"""

    def __init__(
        self,
        snippets: list[dict[str, str]],
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        """ダイアログを初期化し、渡されたスニペット一覧を取り込んでUIを構築する。"""
        super().__init__(parent)
        self.setWindowTitle('スニペット管理')
        self.setModal(True)
        self.resize(620, 420)
        self._snippets: list[dict[str, str]] = [dict(s) for s in snippets]
        for s in self._snippets:
            s.setdefault('group', _DEFAULT_GROUP)
        # このダイアログ内でのみ有効な、スニペット未所属のグループ
        self._empty_groups: list[str] = []
        self._current_idx: int | None = None
        self._build_ui()
        self._refresh_tree()

    # ====================
    # Public
    # ====================
    def get_snippets(self) -> list[dict[str, str]]:
        """編集後のスニペット一覧を返す。"""
        return self._snippets

    # ====================
    # Private
    # ====================
    def _build_ui(self) -> None:
        """ダイアログ内の各ウィジェット（ツリー・編集領域・ボタン群）を構築して配置する。"""
        vbox = QtWidgets.QVBoxLayout(self)
        vbox.setContentsMargins(8, 8, 8, 8)
        vbox.setSpacing(6)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)

        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(4)

        self._tree = QtWidgets.QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.setColumnCount(1)
        self._tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._tree.currentItemChanged.connect(self._on_current_item_changed)
        self._tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self._tree.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._on_tree_context_menu)
        lv.addWidget(self._tree)

        btn_row = QtWidgets.QHBoxLayout()
        add_group_btn = QtWidgets.QPushButton('+ グループ')
        add_group_btn.setAutoDefault(False)
        add_group_btn.clicked.connect(self._on_add_group)
        add_btn = QtWidgets.QPushButton('+ スニペット')
        add_btn.setAutoDefault(False)
        add_btn.clicked.connect(self._on_add)
        self._del_btn = QtWidgets.QPushButton('削除')
        self._del_btn.setProperty('danger', True)
        self._del_btn.setAutoDefault(False)
        self._del_btn.clicked.connect(self._on_delete)
        btn_row.addWidget(add_group_btn)
        btn_row.addWidget(add_btn)
        btn_row.addWidget(self._del_btn)
        lv.addLayout(btn_row)
        splitter.addWidget(left)

        right = QtWidgets.QWidget()
        rv = QtWidgets.QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(4)

        name_row = QtWidgets.QHBoxLayout()
        name_row.addWidget(_dim_label('名前:'))
        self._name_edit = QtWidgets.QLineEdit()
        self._name_edit.returnPressed.connect(self._content_edit_focus)
        name_row.addWidget(self._name_edit)
        rv.addLayout(name_row)

        rv.addWidget(_dim_label('内容:'))
        self._content_edit = QtWidgets.QPlainTextEdit()
        rv.addWidget(self._content_edit, stretch=1)

        save_row = QtWidgets.QHBoxLayout()
        save_row.addStretch()
        self._save_btn = QtWidgets.QPushButton('保存')
        self._save_btn.setProperty('primary', True)
        self._save_btn.setAutoDefault(False)
        self._save_btn.clicked.connect(self._on_save_current)
        save_row.addWidget(self._save_btn)
        rv.addLayout(save_row)
        splitter.addWidget(right)

        splitter.setSizes([180, 420])
        vbox.addWidget(splitter, stretch=1)

        bottom = QtWidgets.QHBoxLayout()
        bottom.addStretch()
        close_btn = QtWidgets.QPushButton('閉じる')
        close_btn.setAutoDefault(False)
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(close_btn)
        vbox.addLayout(bottom)

        self._set_editor_enabled(False)

    def _content_edit_focus(self) -> None:
        """内容編集欄にフォーカスを移す。"""
        self._content_edit.setFocus()

    def _set_editor_enabled(self, enabled: bool) -> None:
        """名前・内容の編集欄と保存ボタンの有効/無効を切り替える。"""
        self._name_edit.setEnabled(enabled)
        self._content_edit.setEnabled(enabled)
        self._save_btn.setEnabled(enabled)

    def _group_names_in_order(self) -> list[str]:
        """スニペット中の初出順 + このセッションで作成済みの空グループ。"""
        order: list[str] = []
        seen: set[str] = set()
        for s in self._snippets:
            g = s.get('group') or _DEFAULT_GROUP
            if g not in seen:
                seen.add(g)
                order.append(g)
        for g in self._empty_groups:
            if g not in seen:
                seen.add(g)
                order.append(g)
        return order

    def _refresh_tree(self) -> None:
        """スニペット・グループの現在の状態に合わせてツリー表示を再構築する。"""
        self._tree.blockSignals(True)
        self._tree.clear()
        for group_name in self._group_names_in_order():
            group_item = QtWidgets.QTreeWidgetItem([group_name])
            font = group_item.font(0)
            font.setBold(True)
            group_item.setFont(0, font)
            group_item.setData(0, QtCore.Qt.ItemDataRole.UserRole, ('group', group_name))
            for idx, s in enumerate(self._snippets):
                if (s.get('group') or _DEFAULT_GROUP) != group_name:
                    continue
                child = QtWidgets.QTreeWidgetItem([s['name'] or '(名前なし)'])
                child.setData(0, QtCore.Qt.ItemDataRole.UserRole, ('snippet', idx))
                group_item.addChild(child)
            self._tree.addTopLevelItem(group_item)
            group_item.setExpanded(True)
        self._tree.blockSignals(False)
        self._del_btn.setEnabled(self._tree.currentItem() is not None)

    def _select_snippet(self, idx: int) -> None:
        """指定インデックスのスニペットに対応するツリー項目を選択状態にする。"""
        for i in range(self._tree.topLevelItemCount()):
            group_item = self._tree.topLevelItem(i)
            for j in range(group_item.childCount()):
                child = group_item.child(j)
                kind, payload = child.data(0, QtCore.Qt.ItemDataRole.UserRole)
                if kind == 'snippet' and payload == idx:
                    self._tree.setCurrentItem(child)
                    return

    def _target_group_for_add(self) -> str:
        """現在選択中の項目を基準に、新規スニペットを追加すべきグループ名を返す。"""
        item = self._tree.currentItem()
        if item is None:
            names = self._group_names_in_order()
            return names[0] if names else _DEFAULT_GROUP
        kind, payload = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if kind == 'group':
            return str(payload)
        return self._snippets[payload].get('group') or _DEFAULT_GROUP

    def _on_current_item_changed(
        self,
        current: QtWidgets.QTreeWidgetItem | None,
        _previous: QtWidgets.QTreeWidgetItem | None,
    ) -> None:
        """ツリーの選択項目が変化した際に、右側の編集欄を選択内容に合わせて更新する。"""
        self._del_btn.setEnabled(current is not None)
        if current is None:
            self._current_idx = None
            self._name_edit.clear()
            self._content_edit.clear()
            self._set_editor_enabled(False)
            return
        kind, payload = current.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if kind == 'snippet':
            self._current_idx = payload
            s = self._snippets[payload]
            self._name_edit.setText(s['name'])
            self._content_edit.setPlainText(s['content'])
            self._set_editor_enabled(True)
        else:
            # グループ行自体は名前/内容編集の対象ではない(改名は右クリック/ダブルクリックで行う)。
            self._current_idx = None
            self._name_edit.clear()
            self._content_edit.clear()
            self._set_editor_enabled(False)

    def _on_item_double_clicked(self, item: QtWidgets.QTreeWidgetItem, _column: int) -> None:
        """グループ行がダブルクリックされた場合にグループ名変更ダイアログを開く。"""
        kind, payload = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if kind == 'group':
            self._rename_group(payload)

    def _on_tree_context_menu(self, pos: QtCore.QPoint) -> None:
        """ツリー上の右クリックメニュー（グループ移動・改名）を表示する。"""
        item = self._tree.itemAt(pos)
        if item is None:
            return
        kind, payload = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        menu = QtWidgets.QMenu(self)
        if kind == 'snippet':
            current_group = self._snippets[payload].get('group') or _DEFAULT_GROUP
            move_menu = menu.addMenu('別のグループへ移動')
            for g in self._group_names_in_order():
                if g == current_group:
                    continue
                act = move_menu.addAction(g)
                act.triggered.connect(
                    lambda checked=False, gid=g, idx=payload: self._move_snippet(idx, gid)
                )
            move_menu.addSeparator()
            new_act = move_menu.addAction('新しいグループ...')
            new_act.triggered.connect(
                lambda checked=False, idx=payload: self._move_snippet_to_new_group(idx)
            )
        else:
            rename_act = menu.addAction('グループ名を変更...')
            rename_act.triggered.connect(lambda checked=False, gid=payload: self._rename_group(gid))
        menu.exec(self._tree.viewport().mapToGlobal(pos))

    def _move_snippet(self, idx: int, group: str) -> None:
        """指定インデックスのスニペットを別グループへ移動する。"""
        self._snippets[idx]['group'] = group
        self._refresh_tree()
        self._select_snippet(idx)

    def _move_snippet_to_new_group(self, idx: int) -> None:
        """新規グループ名を入力させ、指定スニペットをそのグループへ移動する。"""
        name, ok = QtWidgets.QInputDialog.getText(self, 'グループ追加', 'グループ名:')
        name = name.strip() if ok else ''
        if not name:
            return
        self._move_snippet(idx, name)

    def _rename_group(self, old_name: str) -> None:
        """グループ名を変更し、所属する全スニペットの`group`を更新する。"""
        new_name, ok = QtWidgets.QInputDialog.getText(
            self, 'グループ名変更', 'グループ名:', text=old_name
        )
        new_name = new_name.strip() if ok else ''
        if not new_name or new_name == old_name:
            return
        for s in self._snippets:
            if (s.get('group') or _DEFAULT_GROUP) == old_name:
                s['group'] = new_name
        self._empty_groups = [new_name if g == old_name else g for g in self._empty_groups]
        self._refresh_tree()

    def _on_add_group(self) -> None:
        """新規グループ名を入力させ、空グループとして追加する。"""
        name, ok = QtWidgets.QInputDialog.getText(self, 'グループ追加', 'グループ名:')
        name = name.strip() if ok else ''
        if not name or name in self._group_names_in_order():
            return
        self._empty_groups.append(name)
        self._refresh_tree()

    def _on_add(self) -> None:
        """現在の選択位置を基準に、新しいスニペットを追加する。"""
        group = self._target_group_for_add()
        self._empty_groups = [g for g in self._empty_groups if g != group]
        self._snippets.append({'name': '新しいスニペット', 'content': '', 'group': group})
        self._refresh_tree()
        # 一覧からの明示的な選択があるまで右側の編集は解放しない。
        self._tree.setCurrentItem(None)  # type: ignore[call-overload]

    def _on_delete(self) -> None:
        """選択中のスニペット、またはグループ（所属スニペットを含む）を削除する。"""
        item = self._tree.currentItem()
        if item is None:
            return
        kind, payload = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if kind == 'snippet':
            del self._snippets[payload]
        else:
            group = payload
            count = sum(1 for s in self._snippets if (s.get('group') or _DEFAULT_GROUP) == group)
            if count:
                reply = QtWidgets.QMessageBox.question(
                    self,
                    '確認',
                    f'グループ「{group}」を削除します。\n'
                    f'{count} 個のスニペットも削除されます。続けますか？',
                )
                if reply != QtWidgets.QMessageBox.StandardButton.Yes:
                    return
            self._snippets = [
                s for s in self._snippets if (s.get('group') or _DEFAULT_GROUP) != group
            ]
            self._empty_groups = [g for g in self._empty_groups if g != group]
        self._current_idx = None
        self._refresh_tree()
        self._tree.setCurrentItem(None)  # type: ignore[call-overload]

    def _on_save_current(self) -> None:
        """編集中の名前・内容を選択中のスニペットに保存する。"""
        if self._current_idx is None:
            return
        name = self._name_edit.text().strip() or '(名前なし)'
        content = self._content_edit.toPlainText()
        group = self._snippets[self._current_idx].get('group') or _DEFAULT_GROUP
        self._snippets[self._current_idx] = {'name': name, 'content': content, 'group': group}
        saved_idx = self._current_idx
        self._refresh_tree()
        self._select_snippet(saved_idx)


class GlossaryManagerDialog(QtWidgets.QDialog):
    """用語集(登場人物名など)の一覧表示・追加・編集・削除を行うダイアログ。"""

    def __init__(
        self,
        glossary: list[dict[str, str]],
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        """ダイアログを初期化し、渡された用語集を取り込んでUIを構築する。"""
        super().__init__(parent)
        self.setWindowTitle('用語集')
        self.setModal(True)
        self.resize(560, 400)
        self._glossary: list[dict[str, str]] = [dict(g) for g in glossary]
        self._current_idx: int | None = None
        self._build_ui()
        self._refresh_list()

    # ====================
    # Public
    # ====================
    def get_glossary(self) -> list[dict[str, str]]:
        """編集後の用語集を返す。"""
        return self._glossary

    # ====================
    # Private
    # ====================
    def _build_ui(self) -> None:
        """ダイアログ内の各ウィジェット(一覧・編集領域・ボタン群)を構築して配置する。"""
        vbox = QtWidgets.QVBoxLayout(self)
        vbox.setContentsMargins(8, 8, 8, 8)
        vbox.setSpacing(6)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)

        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(4)

        self._list = QtWidgets.QListWidget()
        self._list.currentRowChanged.connect(self._on_current_row_changed)
        lv.addWidget(self._list)

        btn_row = QtWidgets.QHBoxLayout()
        add_btn = QtWidgets.QPushButton('+ 用語')
        add_btn.setAutoDefault(False)
        add_btn.clicked.connect(self._on_add)
        self._del_btn = QtWidgets.QPushButton('削除')
        self._del_btn.setProperty('danger', True)
        self._del_btn.setAutoDefault(False)
        self._del_btn.clicked.connect(self._on_delete)
        btn_row.addWidget(add_btn)
        btn_row.addWidget(self._del_btn)
        lv.addLayout(btn_row)
        splitter.addWidget(left)

        right = QtWidgets.QWidget()
        rv = QtWidgets.QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(4)

        term_row = QtWidgets.QHBoxLayout()
        term_row.addWidget(_dim_label('用語:'))
        self._term_edit = QtWidgets.QLineEdit()
        self._term_edit.returnPressed.connect(self._description_edit_focus)
        term_row.addWidget(self._term_edit)
        rv.addLayout(term_row)

        rv.addWidget(_dim_label('説明:'))
        self._description_edit = QtWidgets.QPlainTextEdit()
        rv.addWidget(self._description_edit, stretch=1)

        save_row = QtWidgets.QHBoxLayout()
        save_row.addStretch()
        self._save_btn = QtWidgets.QPushButton('保存')
        self._save_btn.setProperty('primary', True)
        self._save_btn.setAutoDefault(False)
        self._save_btn.clicked.connect(self._on_save_current)
        save_row.addWidget(self._save_btn)
        rv.addLayout(save_row)
        splitter.addWidget(right)

        splitter.setSizes([180, 380])
        vbox.addWidget(splitter, stretch=1)

        bottom = QtWidgets.QHBoxLayout()
        bottom.addStretch()
        close_btn = QtWidgets.QPushButton('閉じる')
        close_btn.setAutoDefault(False)
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(close_btn)
        vbox.addLayout(bottom)

        self._set_editor_enabled(False)

    def _description_edit_focus(self) -> None:
        """説明編集欄にフォーカスを移す。"""
        self._description_edit.setFocus()

    def _set_editor_enabled(self, enabled: bool) -> None:
        """用語・説明の編集欄と保存ボタンの有効/無効を切り替える。"""
        self._term_edit.setEnabled(enabled)
        self._description_edit.setEnabled(enabled)
        self._save_btn.setEnabled(enabled)

    def _refresh_list(self) -> None:
        """用語集の現在の状態に合わせて一覧表示を再構築する(用語の五十音/アルファベット順)。"""
        self._list.blockSignals(True)
        self._list.clear()
        for idx in sorted(
            range(len(self._glossary)), key=lambda i: self._glossary[i].get('term', '')
        ):
            entry = self._glossary[idx]
            item = QtWidgets.QListWidgetItem(entry.get('term') or '(用語なし)')
            item.setData(QtCore.Qt.ItemDataRole.UserRole, idx)
            self._list.addItem(item)
        self._list.blockSignals(False)
        self._del_btn.setEnabled(self._list.currentItem() is not None)

    def _select_entry(self, idx: int) -> None:
        """指定インデックスの用語に対応する一覧項目を選択状態にする。"""
        for i in range(self._list.count()):
            item = self._list.item(i)
            if item.data(QtCore.Qt.ItemDataRole.UserRole) == idx:
                self._list.setCurrentItem(item)
                return

    def _on_current_row_changed(self, _row: int) -> None:
        """一覧の選択項目が変化した際に、右側の編集欄を選択内容に合わせて更新する。"""
        item = self._list.currentItem()
        self._del_btn.setEnabled(item is not None)
        if item is None:
            self._current_idx = None
            self._term_edit.clear()
            self._description_edit.clear()
            self._set_editor_enabled(False)
            return
        idx = item.data(QtCore.Qt.ItemDataRole.UserRole)
        self._current_idx = idx
        entry = self._glossary[idx]
        self._term_edit.setText(entry.get('term', ''))
        self._description_edit.setPlainText(entry.get('description', ''))
        self._set_editor_enabled(True)

    def _on_add(self) -> None:
        """新しい用語を追加する。"""
        self._glossary.append({'term': '新しい用語', 'description': ''})
        new_idx = len(self._glossary) - 1
        self._refresh_list()
        self._select_entry(new_idx)
        self._term_edit.selectAll()
        self._term_edit.setFocus()

    def _on_delete(self) -> None:
        """選択中の用語を削除する。"""
        item = self._list.currentItem()
        if item is None:
            return
        idx = item.data(QtCore.Qt.ItemDataRole.UserRole)
        del self._glossary[idx]
        self._current_idx = None
        self._refresh_list()
        self._list.setCurrentItem(None)  # type: ignore[call-overload]

    def _on_save_current(self) -> None:
        """編集中の用語・説明を選択中の用語に保存する。"""
        if self._current_idx is None:
            return
        term = self._term_edit.text().strip() or '(用語なし)'
        description = self._description_edit.toPlainText()
        self._glossary[self._current_idx] = {'term': term, 'description': description}
        saved_idx = self._current_idx
        self._refresh_list()
        self._select_entry(saved_idx)
