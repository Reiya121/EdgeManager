"""Markdown書式コマンド（見出し・強調・表・段組み・ルビ・画像挿入など）。

いずれも現在アクティブなタブのエディタ（`_current_editor()`）に対して、
選択範囲またはカーソル位置を基準にテキストを挿入・置換する。
"""

from __future__ import annotations

import re
from typing import Any
import uuid

from PySide6 import QtCore, QtGui, QtWidgets

from main.ui import TEXT

from .editor_widgets import MemoEditor


class FormattingMixin(QtWidgets.QWidget):
    """GraphMemoTab 用の書式コマンド一式。

    `QtWidgets.QWidget`を継承しているのは型チェック(mypy)のためで、単独では
    インスタンス化されない。実際には常に`GraphMemoTab`側で
    `QtWidgets.QWidget`そのものと組み合わせて使う。以下の属性・メソッドは
    `GraphMemoTab`側で実装される(このmixin内では型チェックのための宣言のみ)。
    """

    _tabs: dict[str, dict[str, Any]]

    # `_current_editor`はTabManagementMixin（並列のmixin）が実装する。実体を持つ
    # 2つのmixinをこのクラスの基底に並べる際、片方がもう片方のメソッドを型チェック
    # 用スタブとして再宣言すると、MRO(多重継承の解決順序)次第で実装よりスタブが
    # 先に解決されてしまう(実際に発生した不具合)。そのためここではあえて宣言しない。
    # 実行時はTabManagementMixin側の実装がそのまま使われる。

    # ====================
    # Private
    # ====================
    def _apply_heading(self, level: int) -> None:
        """現在行の見出しレベルを切り替える（同じレベルなら解除）。"""
        ed = self._current_editor()
        if not ed:
            return
        marker = '#' * level + ' '
        cursor = ed.textCursor()
        cursor.beginEditBlock()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.StartOfLine)
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.EndOfLine, QtGui.QTextCursor.MoveMode.KeepAnchor)
        line = cursor.selectedText()
        stripped = re.sub(r'^#{1,6} ', '', line)
        if line.startswith(marker):
            cursor.insertText(stripped)
        else:
            cursor.insertText(marker + stripped)
        cursor.endEditBlock()
        ed.setTextCursor(cursor)

    def _apply_inline(self, marker: str) -> None:
        """選択範囲をインライン記号（`**`等）で囲む。既に囲まれている場合は外す。"""
        ed = self._current_editor()
        if not ed:
            return
        cursor = ed.textCursor()
        mlen = len(marker)
        if cursor.hasSelection():
            text = cursor.selectedText()
            if text.startswith(marker) and text.endswith(marker) and len(text) >= mlen * 2 + 1:
                new_text = text[mlen:-mlen]
            else:
                new_text = marker + text + marker
            start = cursor.selectionStart()
            cursor.insertText(new_text)
            cursor.setPosition(start)
            cursor.setPosition(start + len(new_text), QtGui.QTextCursor.MoveMode.KeepAnchor)
            ed.setTextCursor(cursor)
        else:
            pos = cursor.position()
            cursor.insertText(marker + marker)
            cursor.setPosition(pos + mlen)
            ed.setTextCursor(cursor)

    def _apply_quote(self) -> None:
        """現在行を引用ブロック（`> `）に切り替える（既に引用なら解除）。"""
        ed = self._current_editor()
        if not ed:
            return
        cursor = ed.textCursor()
        cursor.beginEditBlock()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.StartOfLine)
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.EndOfLine, QtGui.QTextCursor.MoveMode.KeepAnchor)
        line = cursor.selectedText()
        if line.startswith('> '):
            cursor.insertText(line[2:])
        else:
            cursor.insertText('> ' + line)
        cursor.endEditBlock()
        ed.setTextCursor(cursor)

    def _insert_hr(self) -> None:
        """現在行の末尾に水平線（`---`）を挿入する。"""
        ed = self._current_editor()
        if not ed:
            return
        cursor = ed.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.EndOfLine)
        cursor.insertText('\n---\n')
        ed.setTextCursor(cursor)

    def _apply_tag(self, open_tag: str, close_tag: str) -> None:
        """選択範囲を開始/終了タグで囲む。既に囲まれている場合は外す汎用処理。"""
        ed = self._current_editor()
        if not ed:
            return
        cursor = ed.textCursor()
        if cursor.hasSelection():
            text = cursor.selectedText()
            olen, clen = len(open_tag), len(close_tag)
            if text.startswith(open_tag) and text.endswith(close_tag) and len(text) > olen + clen:
                new_text = text[olen:-clen]
            else:
                new_text = open_tag + text + close_tag
            start = cursor.selectionStart()
            cursor.insertText(new_text)
            cursor.setPosition(start)
            cursor.setPosition(start + len(new_text), QtGui.QTextCursor.MoveMode.KeepAnchor)
            ed.setTextCursor(cursor)
        else:
            pos = cursor.position()
            cursor.insertText(open_tag + close_tag)
            cursor.setPosition(pos + len(open_tag))
            ed.setTextCursor(cursor)

    def _apply_color(self, name: str) -> None:
        """選択範囲を色タグ `[color]...[/color]` で囲む。"""
        self._apply_tag(f'[{name}]', f'[/{name}]')

    def _apply_size(self, size: str) -> None:
        """選択範囲を文字サイズタグ `{size}...{/size}` で囲む。"""
        self._apply_tag(f'{{{size}}}', f'{{/{size}}}')

    def _pick_color(self) -> None:
        """カラーダイアログで任意の文字色を選択し、選択範囲にタグを適用する。"""
        color = QtWidgets.QColorDialog.getColor(QtGui.QColor(TEXT), self, '文字色を選択')
        if color.isValid():
            code = color.name()[1:].upper()
            self._apply_tag(f'[#{code}]', f'[/#{code}]')

    def _insert_table_dialog(self) -> None:
        """行数・列数・ヘッダー有無を指定するダイアログを表示し、表を挿入する。"""
        ed = self._current_editor()
        if not ed:
            return

        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle('表を挿入')
        dlg.setModal(True)

        vbox = QtWidgets.QVBoxLayout(dlg)
        form = QtWidgets.QFormLayout()

        row_spin = QtWidgets.QSpinBox()
        row_spin.setRange(1, 50)
        row_spin.setValue(3)

        col_spin = QtWidgets.QSpinBox()
        col_spin.setRange(1, 20)
        col_spin.setValue(3)

        header_chk = QtWidgets.QCheckBox('先頭行をヘッダーとして作成')
        header_chk.setChecked(True)

        col_header_chk = QtWidgets.QCheckBox('左端の列もヘッダーにする')
        col_header_chk.setEnabled(header_chk.isChecked())
        header_chk.toggled.connect(col_header_chk.setEnabled)

        form.addRow('行数', row_spin)
        form.addRow('列数', col_spin)
        form.addRow('', header_chk)
        form.addRow('', col_header_chk)
        vbox.addLayout(form)

        btns = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        vbox.addWidget(btns)

        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return

        rows = row_spin.value()
        cols = col_spin.value()
        use_header = header_chk.isChecked()
        use_col_header = use_header and col_header_chk.isChecked()

        table_lines = []
        if use_header:
            header = '| ' + ' | '.join(f'見出し{i + 1}' for i in range(cols)) + ' |'
            sep_cells = ['---'] * cols
            if use_col_header and sep_cells:
                sep_cells[0] = '#---'
            sep = '| ' + ' | '.join(sep_cells) + ' |'
            table_lines.extend([header, sep])
            body_rows = rows - 1
        else:
            body_rows = rows

        for r in range(max(body_rows, 0)):
            row = '| ' + ' | '.join(f'セル{r + 1}-{c + 1}' for c in range(cols)) + ' |'
            table_lines.append(row)

        table_text = '\n'.join(table_lines)
        cursor = ed.textCursor()
        prev_text = ed.toPlainText()
        if cursor.position() > 0 and prev_text[cursor.position() - 1] != '\n':
            table_text = '\n' + table_text
        cursor.insertText(table_text + '\n')
        ed.setTextCursor(cursor)

    def _insert_columns_dialog(self) -> None:
        """列幅の比率を指定するダイアログを表示し、段組みブロックを挿入する。"""
        ed = self._current_editor()
        if not ed:
            return

        ratio, ok = QtWidgets.QInputDialog.getText(
            self,
            '段組みを挿入',
            '列幅の比率を「:」区切りで指定してください\n(例: 1:1 で二段組、2:1:1 で三段組):',
            text='1:1',
        )
        if not ok:
            return
        parts = [p.strip() for p in ratio.split(':') if p.strip()]
        if len(parts) < 2:
            parts = ['1', '1']
        ratio_text = ':'.join(parts)

        col_lines = [f'{{{{cols={ratio_text}}}}}']
        for idx in range(len(parts)):
            col_lines.append(f'（{idx + 1}列目の内容）')
            if idx < len(parts) - 1:
                col_lines.append('{{col}}')
        col_lines.append('{{/cols}}')
        columns_text = '\n'.join(col_lines)

        cursor = ed.textCursor()
        prev_text = ed.toPlainText()
        if cursor.position() > 0 and prev_text[cursor.position() - 1] != '\n':
            columns_text = '\n' + columns_text
        cursor.insertText(columns_text + '\n')
        ed.setTextCursor(cursor)

    def _insert_image_paste(self, editor: MemoEditor, image: QtGui.QImage) -> None:
        """画像をPNG/Base64でタブのimages辞書に保持し、参照タグをカーソル位置に挿入する。"""
        tab_id = getattr(editor, '_tab_id', None)
        info = self._tabs.get(tab_id) if tab_id else None
        if info is None:
            return
        buf = QtCore.QBuffer()
        buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
        image.save(buf, 'PNG')
        b64 = buf.data().toBase64().data().decode('ascii')
        img_id = uuid.uuid4().hex
        info.setdefault('images', {})[img_id] = b64
        cursor = editor.textCursor()
        cursor.insertText(f'![img:{img_id}]')
        editor.setTextCursor(cursor)

    def _insert_image_dialog(self) -> None:
        """ファイル選択ダイアログで画像を選び、現在のエディタに挿入する。"""
        ed = self._current_editor()
        if not ed:
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            '画像を挿入',
            '',
            '画像ファイル (*.png *.jpg *.jpeg *.gif *.bmp *.webp)',
        )
        if not path:
            return
        image = QtGui.QImage(path)
        if image.isNull():
            QtWidgets.QMessageBox.warning(self, '画像を挿入', '画像を読み込めませんでした。')
            return
        self._insert_image_paste(ed, image)

    def _apply_ruby(self) -> None:
        """選択中の文字（または入力ダイアログで指定した文字）にルビを付与する。"""
        ed = self._current_editor()
        if not ed:
            return

        cursor = ed.textCursor()
        selected = cursor.selectedText().replace(' ', '\n') if cursor.hasSelection() else ''

        if selected:
            ruby, ok = QtWidgets.QInputDialog.getText(self, 'ルビを挿入', 'ルビ文字:')
            if not ok:
                return
            base = selected.strip()
            ruby = ruby.strip()
        else:
            base, ok = QtWidgets.QInputDialog.getText(self, 'ルビを挿入', '元の文字:')
            if not ok:
                return
            ruby, ok = QtWidgets.QInputDialog.getText(self, 'ルビを挿入', 'ルビ文字:')
            if not ok:
                return
            base = base.strip()
            ruby = ruby.strip()

        if not base or not ruby:
            return

        cursor.insertText(f'{{{base}|{ruby}}}')
        ed.setTextCursor(cursor)
