"""JavaScriptのオブジェクト・配列リテラルの読み書き（キャラクターDBのファイルで使う範囲）。

JSONとの違いとして、引用符の無いキー・末尾のカンマ・コメント・シングルクォートや
バッククォート（`${}`を含まないもの）の文字列を読める。式（変数・関数呼び出し・計算）は読めない。

書き出しは、元のファイルの体裁に合わせる。
    - キーは、英数字だけなら引用符を付けない
    - 文字列はダブルクォートで囲み、改行などは`\\n`のようにエスケープする（日本語はそのまま）
    - 配列の要素は1行に1つずつ並べ、最後の要素にもカンマを付ける
    - オブジェクトの項目は1行に1つずつ並べ、最後の項目にはカンマを付けない
    - 配列の要素のうち、値が文字列・数値だけのオブジェクトは`{ name: "...", role: "..." }`のように1行にする
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
import re
from typing import Any


class JsSpecial(Enum):
    """JSONに無い、JavaScript特有の値。読み込んだときのまま書き戻すために区別する。"""

    UNDEFINED = "undefined"


class JsParseError(ValueError):
    """リテラルとして読めない箇所があった場合の例外。位置は行・列（1始まり）で表す。"""

    def __init__(self, message: str, text: str, position: int) -> None:
        """初期化。

        Args:
            message: 読めなかった理由。
            text: 読んでいたテキスト全体。
            position: 読めなかった位置（`text`の先頭からの文字数）。
        """
        self.line = text.count("\n", 0, position) + 1
        self.column = position - (text.rfind("\n", 0, position) + 1) + 1
        super().__init__(f"{self.line}行目 {self.column}文字目: {message}")


@dataclass(frozen=True)
class ParsedArray:
    """配列リテラルを読んだ結果。"""

    values: list[Any]
    start: int
    """配列の`[`の位置。"""
    end: int
    """配列の`]`の次の位置。"""
    has_comments: bool
    """配列の中にコメントがあったか（書き戻すとコメントは消える）。"""


_IDENTIFIER = re.compile(r"(?:[^\W\d]|\$)[\w$]*")
"""引用符の無いキー（日本語などの識別子も読めるようにする）。"""
_PLAIN_KEY = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
"""書き出すときに引用符を付けないキー。どの環境でも確実に読めるよう、英数字だけに限る。"""
_NUMBER = re.compile(r"[-+]?(?:0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
_NUMERIC_KEY = re.compile(r"\d+(?:\.\d+)?")
_HEX = re.compile(r"[0-9a-fA-F]+")
_KEYWORD_VALUES: dict[str, Any] = {
    "true": True,
    "false": False,
    "null": None,
    "undefined": JsSpecial.UNDEFINED,
    "NaN": math.nan,
    "Infinity": math.inf,
}
_SIMPLE_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}
"""読むときの、`\\`の後の1文字のエスケープ。"""
_QUOTE_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t", "\b": "\\b", "\f": "\\f"}
"""書き出すときの、文字列の中でエスケープする文字。"""
_LINE_TERMINATORS = "\n  "


def parse_array(text: str, start: int) -> ParsedArray:
    """`text`の`start`の位置にある配列リテラルを読む。

    Raises:
        JsParseError: 配列として読めない場合。
    """
    parser = _Parser(text, start)
    values = parser.parse_array()
    return ParsedArray(values, start, parser.position, parser.has_comments)


def format_object_array(items: list[Any], indent: str) -> str:
    """オブジェクトの配列を、要素ごとに複数行に分けたリテラルにする（改行は`\\n`）。

    Args:
        items: 配列の要素。オブジェクトは、値が文字列・数値だけでも1行にまとめない。
        indent: 1段分のインデント。
    """
    if not items:
        return "[]"
    lines = [f"{indent}{_format_value(item, 1, indent, inline_flat=False)},\n" for item in items]
    return "[\n" + "".join(lines) + "]"


def format_scalar(value: Any) -> str:
    """文字列・数値などの値を、JavaScriptのリテラルにする。

    Raises:
        TypeError: リテラルにできない値の場合。
    """
    if isinstance(value, JsSpecial):
        return value.value
    if value is None:
        return "null"
    # boolはintのサブクラスのため、intより先に判定する
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return repr(value)
    if isinstance(value, str):
        return quote_string(value)
    raise TypeError(f"JavaScriptのリテラルにできない値です: {value!r}")


def quote_string(text: str) -> str:
    """文字列をダブルクォートで囲んだリテラルにする。日本語などはエスケープせずにそのまま書く。"""
    parts = ['"']
    for char in text:
        escaped = _QUOTE_ESCAPES.get(char)
        if escaped is not None:
            parts.append(escaped)
        elif ord(char) < 0x20 or char in "  ":
            parts.append(f"\\u{ord(char):04x}")
        else:
            parts.append(char)
    parts.append('"')
    return "".join(parts)


def format_key(key: str) -> str:
    """オブジェクトのキーを書き出す。英数字だけなら引用符を付けない。"""
    return key if _PLAIN_KEY.fullmatch(key) else quote_string(key)


def is_scalar(value: Any) -> bool:
    """配列・オブジェクトではない値（文字列・数値など）か。"""
    return not isinstance(value, (dict, list))


def _format_value(value: Any, depth: int, indent: str, *, inline_flat: bool = True) -> str:
    """値をリテラルにする。

    Args:
        depth: 値を書き始める行のインデントの段数。
        inline_flat: 値が文字列・数値だけのオブジェクトを1行にまとめるか。
    """
    if isinstance(value, dict):
        return _format_object(value, depth, indent, inline_flat=inline_flat)
    if isinstance(value, list):
        return _format_list(value, depth, indent)
    return format_scalar(value)


def _format_object(obj: dict[str, Any], depth: int, indent: str, *, inline_flat: bool) -> str:
    """オブジェクトをリテラルにする。項目は1行に1つずつ並べ、最後の項目にはカンマを付けない。"""
    if not obj:
        return "{}"
    if inline_flat and all(is_scalar(value) for value in obj.values()):
        props = ", ".join(f"{format_key(key)}: {format_scalar(value)}" for key, value in obj.items())
        return f"{{ {props} }}"
    inner = indent * (depth + 1)
    props = ",\n".join(
        f"{inner}{format_key(key)}: {_format_value(value, depth + 1, indent)}" for key, value in obj.items()
    )
    return "{\n" + props + "\n" + indent * depth + "}"


def _format_list(values: list[Any], depth: int, indent: str) -> str:
    """配列をリテラルにする。要素が文字列・数値だけなら1行にし、それ以外は1行に1要素ずつ並べる。"""
    if not values:
        return "[]"
    if all(is_scalar(value) for value in values):
        return "[" + ", ".join(format_scalar(value) for value in values) + "]"
    inner = indent * (depth + 1)
    lines = "".join(f"{inner}{_format_value(value, depth + 1, indent)},\n" for value in values)
    return "[\n" + lines + indent * depth + "]"


class _Parser:
    """配列・オブジェクトのリテラルを先頭から順に読む、再帰下降の読み取り器。"""

    def __init__(self, text: str, position: int) -> None:
        """初期化。

        Args:
            text: 読むテキスト全体（改行は`\\n`にそろえてあること）。
            position: 読み始める位置。
        """
        self._text = text
        self.position = position
        """次に読む位置。"""
        self.has_comments = False
        """ここまでにコメントを読み飛ばしたか。"""

    # ====================
    # Public
    # ====================
    def parse_array(self) -> list[Any]:
        """配列を読む（`[`の位置から始める）。"""
        self._skip_blank()
        self._expect("[")
        values: list[Any] = []
        while True:
            self._skip_blank()
            if self._peek() == "]":
                self.position += 1
                return values
            values.append(self._parse_value())
            self._skip_blank()
            char = self._peek()
            if char == ",":
                self.position += 1
            elif char != "]":
                raise self._error("「,」か「]」が必要です")

    # ====================
    # Private
    # ====================
    def _parse_value(self) -> Any:
        """値を1つ読む。"""
        self._skip_blank()
        char = self._peek()
        if not char:
            raise self._error("ファイルが途中で終わっています")
        if char == "{":
            return self._parse_object()
        if char == "[":
            return self.parse_array()
        if char in "\"'`":
            return self._parse_string()
        if char in "+-" and self._text.startswith("Infinity", self.position + 1):
            self.position += 1 + len("Infinity")
            return math.inf if char == "+" else -math.inf
        number = _NUMBER.match(self._text, self.position)
        if number is not None:
            return self._parse_number(number)
        identifier = _IDENTIFIER.match(self._text, self.position)
        if identifier is not None and identifier.group() in _KEYWORD_VALUES:
            self.position = identifier.end()
            return _KEYWORD_VALUES[identifier.group()]
        raise self._error("値として読めません（変数・関数呼び出し・計算式は使えません）")

    def _parse_number(self, number: re.Match[str]) -> int | float:
        """数値を読む。`12px`のように後ろに文字が続く場合は読めないものとする。"""
        end = number.end()
        if end < len(self._text) and (self._text[end].isalnum() or self._text[end] in "_$"):
            raise self._error("数値として読めません")
        self.position = end
        raw = number.group()
        sign = -1 if raw.startswith("-") else 1
        body = raw.lstrip("+-")
        if body[:2].lower() == "0x":
            return sign * int(body, 16)
        if any(char in body for char in ".eE"):
            return sign * float(body)
        return sign * int(body)

    def _parse_object(self) -> dict[str, Any]:
        """オブジェクトを読む。同じキーが複数ある場合は、JavaScriptと同じく後の値を使う。"""
        self._expect("{")
        result: dict[str, Any] = {}
        while True:
            self._skip_blank()
            if self._peek() == "}":
                self.position += 1
                return result
            key = self._parse_key()
            self._skip_blank()
            self._expect(":")
            result[key] = self._parse_value()
            self._skip_blank()
            char = self._peek()
            if char == ",":
                self.position += 1
            elif char != "}":
                raise self._error("「,」か「}」が必要です")

    def _parse_key(self) -> str:
        """オブジェクトのキーを読む。"""
        char = self._peek()
        if char and char in "\"'":
            return self._parse_string()
        numeric = _NUMERIC_KEY.match(self._text, self.position)
        if numeric is not None:
            self.position = numeric.end()
            return numeric.group()
        identifier = _IDENTIFIER.match(self._text, self.position)
        if identifier is not None:
            self.position = identifier.end()
            return identifier.group()
        raise self._error("キーが必要です（計算されたキーや「...」は使えません）")

    def _parse_string(self) -> str:
        """文字列を読む（開きの引用符の位置から始める）。"""
        text = self._text
        start = self.position
        quote = text[start]
        self.position += 1
        parts: list[str] = []
        while True:
            if self.position >= len(text):
                raise JsParseError("文字列が閉じられていません", text, start)
            char = text[self.position]
            if char == quote:
                self.position += 1
                return _join_surrogates("".join(parts))
            if char == "\\":
                parts.append(self._parse_escape())
                continue
            if char == "\n" and quote != "`":
                raise self._error("文字列の途中で改行されています")
            if quote == "`" and text.startswith("${", self.position):
                raise self._error("テンプレート文字列の「${}」は使えません")
            parts.append(char)
            self.position += 1

    def _parse_escape(self) -> str:
        """文字列の中の`\\`から始まるエスケープを読む。"""
        text = self._text
        self.position += 1
        if self.position >= len(text):
            raise self._error("文字列が閉じられていません")
        char = text[self.position]
        self.position += 1
        if char in _SIMPLE_ESCAPES:
            return _SIMPLE_ESCAPES[char]
        if char == "x":
            return chr(self._read_hex(2))
        if char == "u":
            if self._peek() != "{":
                return chr(self._read_hex(4))
            end = text.find("}", self.position)
            if end < 0:
                raise self._error("「\\u{...}」が閉じられていません")
            digits = text[self.position + 1 : end]
            if not _HEX.fullmatch(digits) or int(digits, 16) > 0x10FFFF:
                raise self._error("「\\u{...}」の文字コードが不正です")
            self.position = end + 1
            return chr(int(digits, 16))
        if char in _LINE_TERMINATORS:
            # 行末の`\`は、改行を含めずに次の行へ続けることを表す
            return ""
        return char

    def _read_hex(self, length: int) -> int:
        """16進数を`length`桁読む。"""
        digits = self._text[self.position : self.position + length]
        if len(digits) != length or not _HEX.fullmatch(digits):
            raise self._error("エスケープの16進数が不正です")
        self.position += length
        return int(digits, 16)

    def _skip_blank(self) -> None:
        """空白とコメントを読み飛ばす。"""
        text = self._text
        while self.position < len(text):
            char = text[self.position]
            if char.isspace() or char == "﻿":
                self.position += 1
            elif text.startswith("//", self.position):
                end = text.find("\n", self.position)
                self.position = len(text) if end < 0 else end
                self.has_comments = True
            elif text.startswith("/*", self.position):
                end = text.find("*/", self.position + 2)
                if end < 0:
                    raise self._error("コメントが閉じられていません")
                self.position = end + 2
                self.has_comments = True
            else:
                return

    def _expect(self, char: str) -> None:
        """次の文字が`char`であることを確かめて読み進める。"""
        if self._peek() != char:
            raise self._error(f"「{char}」が必要です")
        self.position += 1

    def _peek(self) -> str:
        """次の文字を返す。末尾まで読んだ場合は空文字列。"""
        return self._text[self.position] if self.position < len(self._text) else ""

    def _error(self, message: str) -> JsParseError:
        """今の位置で読めなかったことを表す例外を作る。"""
        return JsParseError(message, self._text, self.position)


def _join_surrogates(text: str) -> str:
    """`\\uD83D\\uDE00`のようにサロゲートペアで書かれた文字を、1文字にまとめる。"""
    if not any("\ud800" <= char <= "\udfff" for char in text):
        return text
    try:
        return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
    except UnicodeDecodeError:
        # 対になっていないサロゲートは、そのまま残す（保存時にエラーとして知らせる）
        return text
