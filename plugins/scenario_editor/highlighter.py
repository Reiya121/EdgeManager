"""Markdown + カラータグ構文のシンタックスハイライター。"""

from __future__ import annotations

import re

from PySide6 import QtGui

from main.ui import SURFACE_HOVER, TEXT, TEXT_DIM

from .theme import (
    COLOR_TAG_COLORS,
    HEADING_COLORS,
    MD_BOLD,
    MD_CODE_FG,
    MD_GLOSSARY,
    MD_ITALIC,
    MD_LINK,
    MD_MARK_BG,
    MD_MARK_FG,
    MD_QUOTE,
    MD_RUBY,
    MD_SMALL,
    MD_TABLE_ROW,
    MD_TABLE_SEP,
)
from .url_utils import find_urls


class GraphMemoHighlighter(QtGui.QSyntaxHighlighter):
    """Markdown + カラータグ構文用のシンタックスハイライター。"""

    def __init__(self, document: QtGui.QTextDocument) -> None:
        """初期化する。

        Args:
            document: ハイライト対象のテキストドキュメント。
        """
        super().__init__(document)
        self._glossary_terms_raw: list[str] = []
        self._glossary_pattern: re.Pattern[str] | None = None
        self._build_rules()

    # ====================
    # Public
    # ====================
    def set_glossary_terms(self, terms: list[str]) -> None:
        """ハイライト対象の用語一覧(用語集)を更新し、再ハイライトする。

        Args:
            terms: ハイライトする用語の一覧。空文字・重複は取り除かれる。
        """
        self._glossary_terms_raw = list(dict.fromkeys(t for t in terms if t))
        self._compile_glossary_pattern()
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        """1ブロック分のテキストにハイライトルールを適用する。"""
        for pattern, fmt in self._rules:
            for m in pattern.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), fmt)
        self._highlight_hex_colors(text)
        self._highlight_glossary_terms(text)
        self._highlight_urls(text)

    # ====================
    # Private
    # ====================
    def _build_rules(self) -> None:
        """正規表現ハイライトルール一覧を構築する(配色は`theme`の構文用の色と本体のトークン)。"""

        def cfmt(
            fg: str | None = None,
            bg: str | None = None,
            bold: bool = False,
            italic: bool = False,
            strike: bool = False,
            underline: bool = False,
            size: int | None = None,
            family: str | None = None,
        ) -> QtGui.QTextCharFormat:
            """指定した装飾を持つ `QTextCharFormat` を生成する。"""
            f = QtGui.QTextCharFormat()
            if fg:
                f.setForeground(QtGui.QColor(fg))
            if bg:
                f.setBackground(QtGui.QColor(bg))
            if bold:
                f.setFontWeight(QtGui.QFont.Weight.Bold)
            if italic:
                f.setFontItalic(True)
            if strike:
                f.setFontStrikeOut(True)
            if underline:
                f.setFontUnderline(True)
            if size:
                f.setFontPointSize(size)
            if family:
                if hasattr(f, 'setFontFamilies'):
                    f.setFontFamilies([family])
                else:
                    f.setFontFamily(family)
            return f

        h1, h2, h3 = HEADING_COLORS
        # 取り消し線・区切り線は控えめに見せるため、本体の補足用の文字色にする
        strike_col = TEXT_DIM
        hr_col = TEXT_DIM
        red_fg, red_bg = COLOR_TAG_COLORS['red']
        blue_fg, blue_bg = COLOR_TAG_COLORS['blue']
        green_fg, green_bg = COLOR_TAG_COLORS['green']
        purple_fg, purple_bg = COLOR_TAG_COLORS['purple']
        cyan_fg, cyan_bg = COLOR_TAG_COLORS['cyan']

        self._url_format = QtGui.QTextCharFormat()
        self._url_format.setForeground(QtGui.QColor(MD_LINK))
        self._url_format.setFontUnderline(True)

        self._glossary_format = QtGui.QTextCharFormat()
        self._glossary_format.setUnderlineStyle(QtGui.QTextCharFormat.UnderlineStyle.DotLine)
        self._glossary_format.setUnderlineColor(QtGui.QColor(MD_GLOSSARY))
        self._compile_glossary_pattern()

        self._rules = [
            # 見出し
            (re.compile(r'^### .+'), cfmt(h3, bold=True, size=13)),
            (re.compile(r'^## .+'), cfmt(h2, bold=True, size=15)),
            (re.compile(r'^# .+'), cfmt(h1, bold=True, size=18)),
            # インライン装飾
            (re.compile(r'\*\*[^*\n]+\*\*'), cfmt(MD_BOLD, bold=True)),
            (re.compile(r'(?<!\*)\*(?!\*)[^*\n]+(?<!\*)\*(?!\*)'), cfmt(MD_ITALIC, italic=True)),
            (re.compile(r'~~[^~\n]+~~'), cfmt(strike_col, strike=True)),
            (re.compile(r'__[^_\n]+__'), cfmt(TEXT, underline=True)),
            (re.compile(r'`[^`\n]+`'), cfmt(MD_CODE_FG, bg=SURFACE_HOVER, family='Consolas')),
            # 引用 / 区切り線
            (re.compile(r'^> .+'), cfmt(MD_QUOTE, italic=True)),
            (re.compile(r'^(-{3,}|ー{3,})$'), cfmt(hr_col)),
            # 段組み {{cols=比率}} / {{col}} / {{/cols}}
            (re.compile(r'^\{\{cols(?:=[0-9:.\s]*)?\}\}\s*$'), cfmt(hr_col, bold=True)),
            (re.compile(r'^\{\{col\}\}\s*$'), cfmt(hr_col, bold=True)),
            (re.compile(r'^\{\{/cols\}\}\s*$'), cfmt(hr_col, bold=True)),
            # ハイライト ==text==
            (re.compile(r'==[^=\n]+=='), cfmt(MD_MARK_FG, bg=MD_MARK_BG)),
            # カラータグ [color]...[/color]
            (re.compile(r'\[red\][^\[\n]+\[/red\]'), cfmt(red_fg, bg=red_bg)),
            (re.compile(r'\[blue\][^\[\n]+\[/blue\]'), cfmt(blue_fg, bg=blue_bg)),
            (re.compile(r'\[green\][^\[\n]+\[/green\]'), cfmt(green_fg, bg=green_bg)),
            (re.compile(r'\[purple\][^\[\n]+\[/purple\]'), cfmt(purple_fg, bg=purple_bg)),
            (re.compile(r'\[cyan\][^\[\n]+\[/cyan\]'), cfmt(cyan_fg, bg=cyan_bg)),
            # フォントサイズ {big}...{/big} {small}...{/small}
            (re.compile(r'\{big\}[^{\n]+\{/big\}'), cfmt(TEXT, size=16)),
            (re.compile(r'\{small\}[^{\n]+\{/small\}'), cfmt(MD_SMALL, size=9)),
            # テーブル
            (re.compile(r'^\|[-: |]+\|$'), cfmt(MD_TABLE_SEP)),
            (re.compile(r'^\|.+\|$'), cfmt(MD_TABLE_ROW)),
            # ルビ {base|ruby}
            (re.compile(r'\{[^|{}\n]+\|[^|{}\n]+\}'), cfmt(MD_RUBY)),
        ]

    def _highlight_hex_colors(self, text: str) -> None:
        """`[#RRGGBB]...[/#RRGGBB]` 形式のカラータグをハイライトする。"""
        pat = re.compile(r'\[#([0-9A-Fa-f]{6})\]([^\[\n]+)\[/#[0-9A-Fa-f]{6}\]')
        for m in pat.finditer(text):
            fmt = QtGui.QTextCharFormat()
            fmt.setForeground(QtGui.QColor(f'#{m.group(1)}'))
            self.setFormat(m.start(), m.end() - m.start(), fmt)

    def _highlight_glossary_terms(self, text: str) -> None:
        """登録済みの用語集の用語が出現する箇所に破線の下線を付ける。

        既存の書式(色・太字など)は上書きせず、下線だけを重ねて表示する。
        """
        if self._glossary_pattern is None:
            return
        for m in self._glossary_pattern.finditer(text):
            self.setFormat(m.start(), m.end() - m.start(), self._glossary_format)

    def _highlight_urls(self, text: str) -> None:
        """`http(s)://`で始まるURLをリンク風の書式(色+下線)でハイライトする。"""
        for start, end, _url in find_urls(text):
            self.setFormat(start, end - start, self._url_format)

    def _compile_glossary_pattern(self) -> None:
        """`_glossary_terms_raw` から検索用の正規表現をコンパイルする。

        長い用語ほど先にマッチするよう、長さの降順に並べてから結合する
        (短い用語が長い用語の一部を横取りしないようにするため)。
        """
        if not self._glossary_terms_raw:
            self._glossary_pattern = None
            return
        ordered = sorted(self._glossary_terms_raw, key=len, reverse=True)
        self._glossary_pattern = re.compile('|'.join(re.escape(t) for t in ordered))
