"""タブ内容のエクスポート(TXT/MD/HTML/PDF)とインポート。"""

from __future__ import annotations

import html as _html
import logging
from pathlib import Path
import re
from typing import Any

from PySide6 import QtGui, QtWidgets

from main.ui import BG, BORDER, TEXT

from .dialogs import ExportDialog
from .editor_widgets import GroupedEditorArea
from .markdown_render import render_content_html
from .theme import MD_LINK

logger = logging.getLogger(__name__)


def _build_toc_html(headings: list[dict[str, Any]]) -> str:
    """見出し一覧から、各見出しへジャンプできる目次のHTMLを生成する(HTML出力限定)。

    Args:
        headings: `render_content_html`の`heading_collector`で収集した
            `{'level', 'text', 'anchor'}`の辞書のリスト。

    Returns:
        見出しが1件も無い場合は空文字。それ以外は`<nav>`要素のHTML文字列。
    """
    if not headings:
        return ''
    border = BORDER
    link_col = MD_LINK
    items = []
    for h in headings:
        indent = (h['level'] - 1) * 16
        items.append(
            f'<li style="margin-left:{indent}px;list-style:none;">'
            f'<a href="#{h["anchor"]}" style="color:{link_col};text-decoration:none;">'
            f'{_html.escape(h["text"])}</a></li>'
        )
    return (
        f'<nav id="toc" style="margin:0 0 24px;padding:12px 16px;'
        f'border:2px solid {border};">'
        '<div style="font-weight:bold;margin-bottom:6px;">目次</div>'
        '<ul style="margin:0;padding:0;">' + ''.join(items) + '</ul>'
        '</nav>\n'
    )


class ExportImportMixin(QtWidgets.QWidget):
    """GraphMemoTab 用のエクスポート/インポート配線。

    `QtWidgets.QWidget`を継承しているのは型チェック(mypy)のためで、単独では
    インスタンス化されない。実際には常に
    `GraphMemoTab(ExportImportMixin, UndoMixin, QtWidgets.QWidget)`として
    `QtWidgets.QWidget`そのものと組み合わせて使う。以下の属性・メソッドは
    `GraphMemoTab`側で実装される(このmixin内では型チェックのための宣言のみ)。
    """

    _editor_area: GroupedEditorArea
    _tabs: dict[str, dict[str, Any]]

    def _log(self, message: str) -> None: ...

    # `_current_tab_id`/`_add_tab` は TabManagementMixin（並列のmixin）が実装する。
    # 実体を持つ2つのmixinをこのクラスの基底に並べる際、片方がもう片方のメソッドを
    # 型チェック用スタブとして再宣言すると、MRO(多重継承の解決順序)次第で実装より
    # スタブが先に解決されてしまう(実際に発生した不具合)。そのためここではあえて
    # 宣言しない。実行時はTabManagementMixin側の実装がそのまま使われる。

    # ====================
    # Private
    # ====================
    def _ordered_tabs(self) -> list[tuple[str, str, dict[str, str]]]:
        """グループ・タブ順に (タブ名, 本文, 画像) を返す。"""
        result = []
        for gid in self._editor_area._group_order:
            group = self._editor_area.get_group(gid)
            if not group:
                continue
            for tid in group._tab_ids:
                info = self._tabs.get(tid)
                if info:
                    result.append(
                        (info['name'], info['editor'].toPlainText(), info.get('images', {}))
                    )
        return result

    def _ordered_tabs_by_group(self) -> list[tuple[str, list[tuple[str, str, dict[str, str]]]]]:
        """グループ順に (グループ名, [(タブ名, 本文, 画像), ...]) を返す。"""
        result = []
        for gid in self._editor_area._group_order:
            group = self._editor_area.get_group(gid)
            if not group:
                continue
            tabs = []
            for tid in group._tab_ids:
                info = self._tabs.get(tid)
                if info:
                    tabs.append(
                        (info['name'], info['editor'].toPlainText(), info.get('images', {}))
                    )
            result.append((group._name, tabs))
        return result

    def _export_dialog(self) -> None:
        """エクスポート設定ダイアログを開き、選択された範囲・書式で出力する。"""
        current_name = ''
        tid = self._current_tab_id()
        if tid and tid in self._tabs:
            current_name = self._tabs[tid]['name']
        active_group = self._editor_area.get_active_group()
        current_group_name = active_group._name if active_group else ''

        dlg = ExportDialog(current_name, current_group_name, self)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        fmt = dlg.get_format()
        scope = dlg.get_scope()
        hdr = dlg.use_header()
        sep = dlg.use_separator()
        ext = {'TXT': 'txt', 'MD': 'md', 'HTML': 'html', 'PDF': 'pdf'}[fmt]

        if scope == 'group_sep':
            folder = QtWidgets.QFileDialog.getExistingDirectory(self, '保存先フォルダを選択')
            if not folder:
                return
            groups = [(name, tabs) for name, tabs in self._ordered_tabs_by_group() if tabs]
            for name, tabs in groups:
                safe = re.sub(r'[\\/:*?"<>|]', '_', name or 'group')
                self._write_export_file(fmt, str(Path(folder) / f'{safe}.{ext}'), tabs, hdr, sep)
            self._log(f'エクスポート完了: {len(groups)} ファイル → {folder}')
            return

        if scope == 'current':
            if not tid or tid not in self._tabs:
                return
            info = self._tabs[tid]
            tabs = [(info['name'], info['editor'].toPlainText(), info.get('images', {}))]
        elif scope == 'group_current':
            if not active_group:
                return
            tabs = [
                (
                    self._tabs[t]['name'],
                    self._tabs[t]['editor'].toPlainText(),
                    self._tabs[t].get('images', {}),
                )
                for t in active_group._tab_ids
                if t in self._tabs
            ]
        else:
            tabs = self._ordered_tabs()

        if not tabs:
            return

        if scope == 'all_sep':
            folder = QtWidgets.QFileDialog.getExistingDirectory(self, '保存先フォルダを選択')
            if not folder:
                return
            for name, content, images in tabs:
                safe = re.sub(r'[\\/:*?"<>|]', '_', name)
                self._write_export_file(
                    fmt,
                    str(Path(folder) / f'{safe}.{ext}'),
                    [(name, content, images)],
                    False,
                    False,
                )
            self._log(f'エクスポート完了: {len(tabs)} ファイル → {folder}')
        else:
            default = (tabs[0][0] if len(tabs) == 1 else current_group_name or 'export') + f'.{ext}'
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, 'エクスポート先', default, f'{fmt} (*.{ext})'
            )
            if not path:
                return
            self._write_export_file(fmt, path, tabs, hdr, sep)
            self._log(f'エクスポート完了: {path}')

    def _write_export_file(
        self,
        fmt: str,
        path: str,
        tabs: list[tuple[str, str, dict[str, str]]],
        use_header: bool,
        use_sep: bool,
    ) -> None:
        """指定した書式でタブ内容をファイルに書き出す。

        Args:
            fmt: 出力形式（'TXT' / 'MD' / 'HTML' / 'PDF'）。
            path: 出力先ファイルパス。
            tabs: (タブ名, 本文, 画像) のリスト。
            use_header: タブが複数のとき見出しを付けるか。
            use_sep: タブが複数のとき区切り線を入れるか。
        """
        multi = len(tabs) > 1

        if fmt == 'TXT':
            parts = []
            for name, content, _images in tabs:
                if use_header and multi:
                    parts.append(f'■ {name}\n')
                parts.append(content)
                if use_sep and multi:
                    parts.append('\n' + '─' * 40 + '\n')
            Path(path).write_text('\n'.join(parts), encoding='utf-8')

        elif fmt == 'MD':
            parts = []
            for name, content, _images in tabs:
                if use_header and multi:
                    parts.append(f'# {name}\n\n')
                parts.append(content)
                if use_sep and multi:
                    parts.append('\n\n---\n\n')
            Path(path).write_text(''.join(parts), encoding='utf-8')

        elif fmt == 'HTML':
            # 配色はedge_manager本体のダークテーマに合わせる(アプリ上の見た目のまま書き出す)
            bg = BG
            fg = TEXT
            headings: list[dict[str, Any]] = []
            body_parts = []
            for tab_idx, (name, content, images) in enumerate(tabs):
                if use_header and multi:
                    body_parts.append(f'<h1>{_html.escape(name)}</h1>\n')
                body_parts.append(
                    render_content_html(
                        content,
                        images,
                        heading_collector=headings,
                        heading_id_prefix=f't{tab_idx}-',
                    )
                )
                if use_sep and multi:
                    body_parts.append('<hr>\n')
            toc_html = _build_toc_html(headings)
            html = (
                '<!DOCTYPE html>\n<html><head>\n'
                '<meta charset="utf-8">\n'
                f'<style>body{{background:{bg};color:{fg};'
                "font-family:'Yu Gothic UI','Meiryo UI',sans-serif;font-size:11pt;"
                'max-width:860px;margin:40px auto;line-height:1.7}}'
                '</style>\n</head>\n<body>\n' + toc_html + ''.join(body_parts) + '</body></html>'
            )
            Path(path).write_text(html, encoding='utf-8')

        elif fmt == 'PDF':
            bg = BG
            fg = TEXT
            body_parts = []
            for name, content, images in tabs:
                if use_header and multi:
                    body_parts.append(f'<h1>{_html.escape(name)}</h1>\n')
                body_parts.append(render_content_html(content, images))
                if use_sep and multi:
                    body_parts.append('<hr>\n')
            html = (
                f'<html><head><meta charset="utf-8">'
                f'<style>body{{background:{bg};color:{fg};'
                "font-family:'Yu Gothic UI','Meiryo UI',sans-serif;font-size:11pt;"
                'line-height:1.7}}</style></head><body>' + ''.join(body_parts) + '</body></html>'
            )
            try:
                from PySide6 import QtPrintSupport

                printer = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.PrinterMode.HighResolution)
                printer.setOutputFormat(QtPrintSupport.QPrinter.OutputFormat.PdfFormat)
                printer.setOutputFileName(path)
                doc = QtGui.QTextDocument()
                doc.setHtml(html)
                doc.print_(printer)
            except Exception as e:
                logger.error(f'PDF出力に失敗しました: {e}')
                QtWidgets.QMessageBox.warning(self, 'PDF出力エラー', str(e))

    def _import_files(self) -> None:
        """ファイル選択ダイアログから TXT/MD/HTML/PDF を読み込んでタブに追加する。"""
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            'インポート',
            '',
            'テキスト / Markdown / HTML / PDF (*.txt *.md *.html *.htm *.pdf)',
        )
        if not paths:
            return
        imported = 0
        for path in paths:
            path_obj = Path(path)
            name = path_obj.stem
            ext = path_obj.suffix.lower()
            try:
                if ext == '.pdf':
                    try:
                        import fitz  # type: ignore[import-not-found]  # PyMuPDF (任意依存)

                        doc = fitz.open(path)
                        content = '\n\n'.join(page.get_text() for page in doc)
                    except ImportError:
                        QtWidgets.QMessageBox.warning(
                            self,
                            'PDF読込不可',
                            'PDFの読込には PyMuPDF が必要です。\n'
                            'ターミナルで  pip install PyMuPDF  を実行してください。',
                        )
                        continue
                elif ext in ('.html', '.htm'):
                    raw = path_obj.read_text(encoding='utf-8', errors='replace')
                    content = re.sub(r'<[^>]+>', '', raw)
                    content = _html.unescape(content)
                    content = re.sub(r'\n{3,}', '\n\n', content).strip()
                else:
                    content = path_obj.read_text(encoding='utf-8', errors='replace')
                self._add_tab(name, content=content)
                imported += 1
            except Exception as e:
                logger.warning(f'ファイルのインポートに失敗しました: {path}: {e}')
                QtWidgets.QMessageBox.warning(self, 'インポートエラー', f'{name}: {e}')
        if imported:
            self._log(f'インポート完了: {imported} ファイル')
