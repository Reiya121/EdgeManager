"""メモ本文中のURL検出・リンク化のための共通ヘルパー。

ハイライター(highlighter.py)・エディタ(editor_widgets.py)・
Markdownプレビュー(markdown_render.py)の3箇所で同じURL検出ロジックを
共有するために切り出している。
"""

from __future__ import annotations

import re

URL_PATTERN = re.compile(r'https?://[^\s<　]+')
"""URL検出用の正規表現。`<`と空白(全角スペース含む)で区切る。"""

_INNER_SCHEME_RE = re.compile(r'https?://')
"""区切り文字なしで2つのURLが連続している場合に、2つ目の開始位置を検出する。"""

_TRAILING_CHARS = '.,;:!?)]}。、」』）】’”\'"'
"""URL末尾に文中の句読点・閉じ括弧が紛れ込んだ場合に取り除く文字集合。"""


def _clean_match(raw: str) -> str:
    """マッチした文字列から、後続URLの混入や末尾の句読点を取り除く。"""
    inner = _INNER_SCHEME_RE.search(raw, 7)
    if inner:
        raw = raw[: inner.start()]
    while raw and raw[-1] in _TRAILING_CHARS:
        raw = raw[:-1]
    return raw


def find_urls(text: str) -> list[tuple[int, int, str]]:
    """1行分のテキストからURLを検出する。

    Args:
        text: 検索対象の1行分のテキスト。

    Returns:
        `(開始位置, 終了位置, URL文字列)` のタプルのリスト。
    """
    results = []
    for m in URL_PATTERN.finditer(text):
        cleaned = _clean_match(m.group(0))
        if cleaned:
            results.append((m.start(), m.start() + len(cleaned), cleaned))
    return results


def find_url_at(text: str, col: int) -> str | None:
    """指定した文字位置を含むURLがあれば、そのURL文字列を返す。

    Args:
        text: 検索対象の1行分のテキスト。
        col: `text` 内の文字位置。

    Returns:
        該当するURL文字列。見つからない場合はNone。
    """
    for start, end, url in find_urls(text):
        if start <= col < end:
            return url
    return None


def linkify_html(text: str, css: str = '') -> str:
    """テキスト中のURLを`<a>`タグに変換する。

    Args:
        text: 変換対象のテキスト(HTMLエスケープ済みを想定)。
        css: リンクに付与するインラインスタイル(`style`属性の内容)。

    Returns:
        URL部分が`<a href="...">`タグに置き換えられたHTML文字列。
    """
    spans = find_urls(text)
    if not spans:
        return text
    style_attr = f' style="{css}"' if css else ''
    parts = []
    pos = 0
    for start, end, url in spans:
        parts.append(text[pos:start])
        parts.append(f'<a href="{url}"{style_attr}>{text[start:end]}</a>')
        pos = end
    parts.append(text[pos:])
    return ''.join(parts)
