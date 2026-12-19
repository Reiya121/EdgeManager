"""キャラクターDBのファイル（JavaScript）と、編集中のキャラクター一覧との変換。

ファイルのうちキャラクターの配列（`const characters = [ ... ];`の`[ ... ]`の部分）だけを読み書きし、
その前後（先頭のコメント・宣言・後に続くコード）は1文字も変えずに残す。改行コード（CRLF/LF）と
UTF-8のBOMの有無も、読み込んだファイルに合わせて書き戻す。
"""

from __future__ import annotations

import codecs
from dataclasses import dataclass, field
import re
from typing import Any

from .constants import DEFAULT_INDENT, NEW_FILE_PREFIX, NEW_FILE_SUFFIX, PREFERRED_ARRAY_NAME
from .js_literal import JsParseError, format_object_array, parse_array

_DECLARATION = re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?=\[)")
"""配列を代入している変数の宣言（`[`の直前まで）。"""
_INDENT = re.compile(r"\n([ \t]+)\S")
"""配列の中で最初にインデントされた行の、行頭の空白。"""
_CRLF = "\r\n"


class DocumentError(Exception):
    """ファイルがキャラクターDBとして読めない・書けない場合の例外。メッセージはそのままユーザーに見せる。"""


@dataclass
class CharacterDocument:
    """編集中のキャラクターDBのファイル1つ分。"""

    entries: list[dict[str, Any]] = field(default_factory=list)
    """キャラクターの一覧（ファイルでの並び順）。各キャラクターの項目は、ファイルでの並びのまま持つ。"""
    prefix: str = NEW_FILE_PREFIX
    """キャラクターの配列より前の内容（改行は`\\n`）。"""
    suffix: str = NEW_FILE_SUFFIX
    """キャラクターの配列より後の内容（改行は`\\n`）。"""
    indent: str = DEFAULT_INDENT
    """1段分のインデント。"""
    newline: str = "\n"
    """ファイルに書き出すときの改行コード。"""
    bom: bool = False
    """ファイルの先頭にUTF-8のBOMを付けるか。"""
    has_inner_comments: bool = False
    """読み込んだとき、配列の中にコメントがあったか（書き戻すとコメントは消える）。"""

    # ====================
    # Public
    # ====================
    def render_text(self) -> str:
        """ファイル全体のテキストを作る（改行は`\\n`）。"""
        return self.prefix + format_object_array(self.entries, self.indent) + self.suffix

    def encode(self) -> bytes:
        """ファイルに書き出す内容を作る。

        Raises:
            DocumentError: UTF-8にできない文字（対になっていないサロゲート等）が含まれている場合。
        """
        text = self.render_text()
        if self.newline != "\n":
            text = text.replace("\n", self.newline)
        try:
            data = text.encode("utf-8")
        except UnicodeEncodeError as e:
            raise DocumentError(f"UTF-8で保存できない文字が含まれています。\n{e}") from e
        return codecs.BOM_UTF8 + data if self.bom else data


def decode_document(data: bytes) -> CharacterDocument:
    """ファイルの内容（バイト列）から、キャラクターDBを読み込む。

    Raises:
        DocumentError: UTF-8のテキストでない、またはキャラクターの配列が見つからない・読めない場合。
    """
    bom = data.startswith(codecs.BOM_UTF8)
    try:
        text = data[len(codecs.BOM_UTF8) if bom else 0 :].decode("utf-8")
    except UnicodeDecodeError as e:
        raise DocumentError(f"UTF-8のテキストとして読めません。\n{e}") from e
    document = parse_document(text)
    document.newline = _CRLF if _CRLF in text else "\n"
    document.bom = bom
    return document


def parse_document(text: str) -> CharacterDocument:
    """テキストから、キャラクターDBを読み込む。改行コードはLFとして扱う（CRLFはLFにそろえる）。

    Raises:
        DocumentError: キャラクターの配列が見つからない、または読めない場合。
    """
    text = text.replace(_CRLF, "\n")
    declaration = _find_declaration(text)
    if declaration is None:
        raise DocumentError(
            "キャラクターの配列が見つかりません。\n"
            "「const characters = [ ... ];」の形で書かれたファイルを開いてください。"
        )
    try:
        parsed = parse_array(text, declaration.end())
    except JsParseError as e:
        raise DocumentError(f"「{declaration.group(1)}」の配列を読み込めませんでした。\n{e}") from e

    for index, value in enumerate(parsed.values):
        if not isinstance(value, dict):
            raise DocumentError(f"配列の{index + 1}番目の要素が、オブジェクト（{{ ... }}）ではありません。")

    indent = _INDENT.search(text, parsed.start, parsed.end)
    return CharacterDocument(
        entries=parsed.values,
        prefix=text[: parsed.start],
        suffix=text[parsed.end :],
        indent=indent.group(1) if indent is not None else DEFAULT_INDENT,
        has_inner_comments=parsed.has_comments,
    )


def _find_declaration(text: str) -> re.Match[str] | None:
    """キャラクターの配列の宣言を探す。複数ある場合は`characters`を優先し、無ければ最初のものを使う。"""
    matches = list(_DECLARATION.finditer(text))
    preferred = next((match for match in matches if match.group(1) == PREFERRED_ARRAY_NAME), None)
    if preferred is not None:
        return preferred
    return matches[0] if matches else None
