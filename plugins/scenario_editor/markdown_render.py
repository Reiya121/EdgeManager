"""独自Markdown方言 → HTML変換(プレビュー/エクスポート共通)。"""

from __future__ import annotations

import html as _html
import re
from typing import Any

from main.ui import BORDER, DANGER_TEXT, INPUT_BG, SURFACE, SURFACE_HOVER, TEXT

from .theme import (
    COLOR_TAG_COLORS,
    HEADING_COLORS,
    HTML_FONT_FAMILY,
    MD_CODE_FG,
    MD_LINK,
    MD_MARK_BG,
    MD_MARK_FG,
    MD_QUOTE,
    MD_QUOTE_BORDER,
    MD_RUBY,
    MD_SMALL,
)
from .url_utils import linkify_html

_IMAGE_MARKER_RE = re.compile(r'!\[img:([0-9a-f]{32})\]')


def render_to_html(text: str, images: dict[str, str] | None = None) -> str:
    """メモ本文から、プレビュー表示用の完全なHTMLドキュメントを生成する。

    配色・フォントはedge_manager本体のテーマ(入力欄と同じ沈んだ面・本文の文字色・本体のフォント)に合わせる。

    Args:
        text: 変換対象のメモ本文(独自Markdown方言)。
        images: 画像ID(32桁16進文字列)をbase64エンコード済みPNGデータに
            対応付ける辞書。Noneの場合は画像埋め込みなしとして扱う。

    Returns:
        `<html><body>`で全体を囲んだ完全なHTML文字列。
    """
    body_html = render_content_html(text, images)
    return (
        f'<html><body style="background:{INPUT_BG};color:{TEXT};'
        f'font-family:{HTML_FONT_FAMILY};'
        'font-size:13px;padding:8px;margin:0">'
        f'{body_html}</body></html>'
    )


def render_content_html(
    text: str,
    images: dict[str, str] | None = None,
    heading_collector: list[dict[str, Any]] | None = None,
    heading_id_prefix: str = '',
    _heading_counter: list[int] | None = None,
) -> str:
    """独自Markdown方言のメモ本文を、HTMLフラグメント(`<html>`/`<body>`タグなし)に変換する。

    エクスポート時に使用する。フラグメントは単一のトップレベルドキュメントに
    埋め込まれるため、タブごとに`<html>`/`<body>`タグを重ねて記述すると、
    一部のレンダラーで見出し以外のテキストが継承フォントサイズを失っていた。

    Args:
        text: 変換対象のメモ本文(独自Markdown方言)。
        images: 画像ID(32桁16進文字列)をbase64エンコード済みPNGデータに
            対応付ける辞書。Noneの場合は画像埋め込みなしとして扱う。
        heading_collector: 指定した場合、見出しを検出するたびに
            `{'level', 'text', 'anchor'}` の辞書を追加する(目次生成用)。
        heading_id_prefix: 見出しに付与するアンカーIDの接頭辞。複数タブを
            1つのHTMLにまとめる際に、タブ間でIDが衝突しないようにする。
        _heading_counter: 見出し番号を数える内部用の可変カウンタ(再帰呼び出しで
            段組み内の見出しも含めて連番を維持するために使う)。通常は指定しない。

    Returns:
        各行を`<p>`/`<h1-3>`/`<blockquote>`/`<table>`等に変換し、
        改行で連結したHTMLフラグメント文字列。
    """
    if _heading_counter is None:
        _heading_counter = [0]
    border = BORDER
    table_head_bg = SURFACE
    table_head_fg = TEXT
    quote_fg = MD_QUOTE
    quote_border = MD_QUOTE_BORDER
    images = images or {}

    lines = text.split('\n')
    parts = []
    i = 0
    while i < len(lines):
        raw = lines[i]

        # 段組み {{cols=比率}} 左カラム {{col}} 右カラム {{/cols}}
        m = re.match(r'^\{\{cols(?:=([0-9:.\s]*))?\}\}\s*$', raw)
        if m:
            ratio_str = m.group(1)
            i += 1
            columns_lines: list[list[str]] = [[]]
            while i < len(lines) and not re.match(r'^\{\{/cols\}\}\s*$', lines[i]):
                if re.match(r'^\{\{col\}\}\s*$', lines[i]):
                    columns_lines.append([])
                else:
                    columns_lines[-1].append(lines[i])
                i += 1
            if i < len(lines):
                i += 1  # {{/cols}} を読み飛ばす
            parts.append(
                _render_columns_html(
                    columns_lines,
                    ratio_str,
                    images,
                    heading_collector,
                    heading_id_prefix,
                    _heading_counter,
                )
            )
            continue

        # Markdownテーブル:
        # | h1 | h2 |
        # | --- | --- |
        # | c1 | c2 |
        if re.match(r'^\|.+\|$', raw):
            table_rows = []
            while i < len(lines) and re.match(r'^\|.+\|$', lines[i]):
                table_rows.append(lines[i])
                i += 1
            if len(table_rows) >= 2 and re.match(r'^\|[\s:\-#\|]+\|$', table_rows[1]):
                headers = [c.strip() for c in table_rows[0].strip('|').split('|')]
                sep_cells = [c.strip() for c in table_rows[1].strip('|').split('|')]
                # 区切り行の先頭セルに '#' があれば、左端の列も見出し列として扱う
                # (表を挿入ダイアログの「左端の列もヘッダーにする」で付与される)。
                col_header = bool(sep_cells) and sep_cells[0].startswith('#')
                body_rows = [
                    [c.strip() for c in row.strip('|').split('|')] for row in table_rows[2:]
                ]

                th_style = (
                    f'border:1px solid {border};padding:6px 8px;'
                    f'background:{table_head_bg};color:{table_head_fg};text-align:left;'
                )
                td_style = f'border:1px solid {border};padding:6px 8px;'

                table_html = [
                    '<table style="border-collapse:collapse;margin:6px 0;width:100%;">',
                    '<thead><tr>',
                ]
                for h in headers:
                    cell = apply_inline_html(_html.escape(h), images)
                    table_html.append(f'<th style="{th_style}">{cell}</th>')
                table_html.append('</tr></thead>')
                table_html.append('<tbody>')
                for row in body_rows:
                    table_html.append('<tr>')
                    for c_idx, c in enumerate(row):
                        cell = apply_inline_html(_html.escape(c), images)
                        tag = 'th' if col_header and c_idx == 0 else 'td'
                        style = th_style if tag == 'th' else td_style
                        table_html.append(f'<{tag} style="{style}">{cell}</{tag}>')
                    table_html.append('</tr>')
                table_html.append('</tbody></table>')
                parts.append(''.join(table_html))
                continue
            for raw_row in table_rows:
                body = apply_inline_html(_html.escape(raw_row), images)
                parts.append(f'<p style="margin:2px 0">{body}</p>')
            continue

        m = re.match(r'^(#{1,3}) (.+)$', raw)
        if m:
            lvl = len(m.group(1))
            sz = {1: '18pt', 2: '15pt', 3: '13pt'}[lvl]
            col = HEADING_COLORS[lvl - 1]
            heading_text = m.group(2)
            body = apply_inline_html(_html.escape(heading_text), images)
            _heading_counter[0] += 1
            anchor_id = f'{heading_id_prefix}h{_heading_counter[0]}'
            if heading_collector is not None:
                heading_collector.append({'level': lvl, 'text': heading_text, 'anchor': anchor_id})
            parts.append(
                f'<h{lvl} id="{anchor_id}" style="color:{col};font-size:{sz};'
                f'margin:4px 0;font-weight:bold">{body}</h{lvl}>'
            )
            i += 1
            continue
        if re.match(r'^(-{3,}|ー{3,})$', raw):
            parts.append(f'<hr style="border:none;border-top:1px solid {border};margin:8px 0">')
            i += 1
            continue
        m = re.match(r'^> (.+)$', raw)
        if m:
            body = apply_inline_html(_html.escape(m.group(1)), images)
            parts.append(
                f'<blockquote style="color:{quote_fg};font-style:italic;'
                f'border-left:3px solid {quote_border};padding-left:8px;'
                f'margin:2px 0 2px 4px">{body}</blockquote>'
            )
            i += 1
            continue
        if raw.strip() == '':
            parts.append('<p style="margin:6px 0">&nbsp;</p>')
            i += 1
            continue
        body = apply_inline_html(_html.escape(raw), images)
        parts.append(f'<p style="margin:2px 0">{body}</p>')
        i += 1

    return '\n'.join(parts)


def _render_columns_html(
    columns_lines: list[list[str]],
    ratio_str: str | None,
    images: dict[str, str],
    heading_collector: list[dict[str, Any]] | None,
    heading_id_prefix: str,
    heading_counter: list[int],
) -> str:
    """段組み(二段組・三段組など)の各カラムを`<table>`のセルとしてレンダリングする。

    プレビュー(QTextDocument)はCSSのflexbox/gridに対応していないため、
    既存のMarkdownテーブル機能と同じ`<table>`ベースで幅比率を再現する。

    Args:
        columns_lines: カラムごとの本文行のリスト。
        ratio_str: `{{cols=...}}`の`=`以降の比率文字列(例: `"2:1"`)。
            列数と個数が一致しない場合は等分比率にフォールバックする。
        heading_collector: `render_content_html`と同じ目次収集用リスト。
        heading_id_prefix: `render_content_html`と同じアンカーID接頭辞。
        heading_counter: `render_content_html`と共有する見出し連番の可変カウンタ。

    Returns:
        列幅比率を反映した`<table>`のHTML文字列。
    """
    n = len(columns_lines)
    ratios: list[float] = []
    if ratio_str:
        try:
            ratios = [float(p) for p in ratio_str.split(':') if p.strip()]
        except ValueError:
            ratios = []
    if len(ratios) != n or any(r <= 0 for r in ratios):
        ratios = [1.0] * n
    total = sum(ratios)

    cells = []
    for idx, (col_lines, ratio) in enumerate(zip(columns_lines, ratios)):
        pct = ratio / total * 100
        pad_left = '0' if idx == 0 else '10px'
        pad_right = '0' if idx == n - 1 else '10px'
        col_html = render_content_html(
            '\n'.join(col_lines),
            images,
            heading_collector,
            heading_id_prefix,
            heading_counter,
        )
        cells.append(
            f'<td width="{pct:.4f}%" style="width:{pct:.4f}%;vertical-align:top;'
            f'padding:0 {pad_right} 0 {pad_left};">{col_html}</td>'
        )
    return (
        '<table style="width:100%;border-collapse:collapse;margin:6px 0;'
        f'table-layout:fixed;"><tr>{"".join(cells)}</tr></table>'
    )


def apply_inline_html(esc: str, images: dict[str, str] | None = None) -> str:
    """1行分のエスケープ済みテキストに、インライン記法のHTMLタグを適用する。

    強調・取り消し線・下線・インラインコード・ハイライト・色タグ・
    フォントサイズ・ルビなどの独自インライン記法をHTMLタグへ変換する。

    Args:
        esc: `html.escape`済みの1行テキスト。
        images: 画像ID(32桁16進文字列)をbase64エンコード済みPNGデータに
            対応付ける辞書。Noneの場合は画像埋め込みなしとして扱う。

    Returns:
        インライン記法をHTMLタグに変換した文字列。
    """
    code_fg = MD_CODE_FG
    code_bg = SURFACE_HOVER
    mark_fg = MD_MARK_FG
    mark_bg = MD_MARK_BG
    link_fg = MD_LINK
    images = images or {}

    # 埋め込み画像 ![img:<id>]
    def _img_sub(m: re.Match[str]) -> str:
        """画像マーカーを`<img>`タグ(見つからない場合はエラー表示の`<span>`)に変換する。"""
        b64 = images.get(m.group(1))
        if not b64:
            return f'<span style="color:{DANGER_TEXT}">[画像が見つかりません]</span>'
        return (
            f'<br><img src="data:image/png;base64,{b64}" '
            'style="max-width:100%;margin:4px 0" /><br>'
        )

    esc = _IMAGE_MARKER_RE.sub(_img_sub, esc)

    # URL自動リンク化 http(s)://... (他のインライン記法に巻き込まれないよう先に処理する)
    esc = linkify_html(esc, css=f'color:{link_fg};text-decoration:underline;')

    # 太字 **text** — 色は強制せず、文脈(既定色・色タグ)を継承させる。
    esc = re.sub(r'\*\*([^*\n]+)\*\*', r'<strong>\1</strong>', esc)
    # イタリック *text*
    esc = re.sub(r'(?<!\*)\*(?!\*)([^*\n]+)(?<!\*)\*(?!\*)', r'<em>\1</em>', esc)
    # 取り消し線 ~~text~~
    # Qt の QTextDocument は <del> を認識しないため <s> を使う。
    esc = re.sub(r'~~([^~\n]+)~~', r'<s>\1</s>', esc)
    # 下線 __text__
    esc = re.sub(r'__([^_\n]+)__', r'<u>\1</u>', esc)
    # インラインコード `text`
    esc = re.sub(
        r'`([^`\n]+)`',
        f'<code style="color:{code_fg};background:{code_bg};'
        'font-family:Consolas,monospace;padding:1px 4px">\\1</code>',
        esc,
    )
    # ハイライト ==text==
    esc = re.sub(
        r'==([^=\n]+)==',
        f'<mark style="color:{mark_fg};background:{mark_bg};padding:0 2px">\\1</mark>',
        esc,
    )
    # プリセットカラータグ [name]...[/name]
    for name, (fg, bg) in COLOR_TAG_COLORS.items():
        esc = re.sub(
            r'\[' + name + r'\]([^\[\n]+)\[/' + name + r'\]',
            f'<span style="color:{fg};background:{bg};padding:0 2px">\\1</span>',
            esc,
        )
    # 16進カラータグ [#RRGGBB]...[/#RRGGBB]
    esc = re.sub(
        r'\[#([0-9A-Fa-f]{6})\]([^\[\n]+)\[/#[0-9A-Fa-f]{6}\]',
        r'<span style="color:#\1">\2</span>',
        esc,
    )
    # フォントサイズ {big}...{/big}
    esc = re.sub(r'\{big\}([^{\n]+)\{/big\}', r'<span style="font-size:16pt">\1</span>', esc)
    # フォントサイズ {small}...{/small}
    esc = re.sub(
        r'\{small\}([^{\n]+)\{/small\}',
        f'<span style="font-size:9pt;color:{MD_SMALL}">\\1</span>',
        esc,
    )
    # ルビ {base|ruby}
    # Qt の QTextDocument は <ruby>/<rt> に未対応で同サイズのまま横に並んでしまうため、
    # サポート対象の <sup> (上付き文字) で「本文の後ろに小さく浮かせる」形にする。
    esc = re.sub(
        r'\{([^|{}\n]+)\|([^|{}\n]+)\}',
        f'\\1<sup style="font-size:7pt;color:{MD_RUBY}">\\2</sup>',
        esc,
    )
    return esc
