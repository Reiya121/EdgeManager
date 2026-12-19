"""複数のテキストファイルを1つのテキストにまとめる（圧縮）・元のファイルの内容に戻す（解凍）変換。

圧縮したテキストは、次の2つの形式のどちらかで表す。どちらも先頭行の目印で形式を見分けるため、
解凍するときに形式を選ぶ必要はない。前後に余計な行（チャットの本文など）が付いていても読める。

圧縮形式（zlibで圧縮してBase64にしたもの。短く、貼り付け先で崩れにくい）::

    TEXTBUNDLE/1 zlib
    eNqrVkrLzClJLVKyUlAqS8wpTlWqBQBG1gcH...（76文字ごとに改行）
    TEXTBUNDLE/END

プレーン形式（内容をそのまま並べたもの。人やAIがそのまま読める）::

    TEXTBUNDLE/1 plain 5f0c9a3e1b7d2468
    @@ 5f0c9a3e1b7d2468 {"path": "foo/a.py"}
    （a.pyの内容）
    @@ 5f0c9a3e1b7d2468 {"path": "foo/b.md", "newline": "crlf"}
    （b.mdの内容）
    @@ 5f0c9a3e1b7d2468 END

プレーン形式の区切り行には、どのファイルの内容とも重ならない乱数の目印を付ける。内容の改行コードは
LFにそろえて並べ、元の改行コードは区切り行に書いておき、解凍するときに戻す（貼り付けの途中で
改行コードが変わっても元に戻せるようにするため）。圧縮形式は、改行コードを含め内容をそのまま持つ。
"""

from __future__ import annotations

import base64
import codecs
import json
import secrets
from typing import Any
import zlib

from .constants import (
    BASE64_LINE_LENGTH,
    COMPRESSED_END_LINE,
    FORMAT_MAGIC,
    FORMAT_MAGIC_PREFIX,
    PLAIN_END_WORD,
    PLAIN_MARK,
    PLAIN_TOKEN_BYTES,
    ZLIB_LEVEL,
)
from .models import BundledFile, BundleFormat

_NEWLINES = {"lf": "\n", "crlf": "\r\n", "cr": "\r"}
"""プレーン形式の区切り行に書く改行コードの名前と、実際の改行コード。"""

_DEFAULT_ENCODING = "utf-8"

_FORBIDDEN_PATH_CHARS = frozenset('<>:"|?*')
"""Windowsのファイル名に使えない文字（`:`はドライブ指定や代替データストリームにもなる）。"""

_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
)
"""Windowsでファイル名に使えない（デバイスを指してしまう）名前。"""

_TRUNCATED_MESSAGE = "終わりの目印が見つかりません。テキストが途中で切れている可能性があります。"


class BundleDecodeError(ValueError):
    """テキストを解凍できない（形式が違う・壊れている・途中で切れている）ことを表す例外。"""


# ====================
# Public
# ====================
def encode_bundle(files: list[BundledFile], bundle_format: BundleFormat) -> str:
    """ファイルの一覧を、指定した形式の1つのテキストにまとめる。"""
    if bundle_format is BundleFormat.COMPRESSED:
        return _encode_compressed(files)
    return _encode_plain(files)


def decode_bundle(text: str) -> list[BundledFile]:
    """圧縮したテキストから、ファイルの一覧を取り出す。

    形式は先頭行の目印から判断する。目印より前の行と、終わりの目印より後の行は無視する。

    Raises:
        BundleDecodeError: 目印が無い・版や形式に対応していない・途中で切れている・内容が壊れている場合や、
            解凍先のフォルダの外を指すなど不正なファイルの場所を含む場合。
    """
    lines = _to_lf(text).split("\n")
    index, words = _find_header(lines)
    if words[0] != FORMAT_MAGIC:
        raise BundleDecodeError(f"対応していない版です: {words[0]}")

    body = lines[index + 1 :]
    kind = words[1] if len(words) > 1 else ""
    if kind == BundleFormat.COMPRESSED.value:
        files = _decode_compressed(body)
    elif kind == BundleFormat.PLAIN.value and len(words) > 2:
        files = _decode_plain(body, words[2])
    else:
        raise BundleDecodeError(f"対応していない形式です: {kind or '（なし）'}")
    _check_duplicates(files)
    return files


def is_bundle_text(text: str) -> bool:
    """`text`に、圧縮したテキストの先頭行の目印があるか（版は問わない）。"""
    try:
        _find_header(_to_lf(text).split("\n"))
    except BundleDecodeError:
        return False
    return True


def split_bundle_path(path: str) -> tuple[str, ...]:
    """圧縮したテキストの中でのファイルの場所を、フォルダ名・ファイル名の並びに分ける。

    解凍先のフォルダの外へ書き込まないよう、絶対パス・ドライブ指定・`..`などを含む場所は受け付けない。

    Raises:
        BundleDecodeError: 解凍先のフォルダの中を指す相対パスでない場合や、Windowsのファイル名に使えない
            文字・名前を含む場合。
    """
    parts = tuple(path.replace("\\", "/").split("/"))
    if not all(_is_safe_path_part(part) for part in parts):
        raise BundleDecodeError(f"ファイルの場所が不正です: {path}")
    return parts


# ====================
# Private - 圧縮形式
# ====================
def _encode_compressed(files: list[BundledFile]) -> str:
    """ファイルの一覧を、圧縮形式のテキストにする。"""
    payload = {"files": [_file_to_dict(file) for file in files]}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    packed = base64.b64encode(zlib.compress(raw, ZLIB_LEVEL)).decode("ascii")
    chunks = [packed[start : start + BASE64_LINE_LENGTH] for start in range(0, len(packed), BASE64_LINE_LENGTH)]
    return "\n".join([f"{FORMAT_MAGIC} {BundleFormat.COMPRESSED.value}", *chunks, COMPRESSED_END_LINE]) + "\n"


def _decode_compressed(body: list[str]) -> list[BundledFile]:
    """圧縮形式の、先頭行より後の行からファイルの一覧を取り出す。"""
    chunks: list[str] = []
    for line in body:
        if line.strip() == COMPRESSED_END_LINE:
            break
        # 貼り付け先で行の途中に空白や折り返しが入っても読めるよう、空白はすべて取り除く
        chunks.append("".join(line.split()))
    else:
        raise BundleDecodeError(_TRUNCATED_MESSAGE)

    try:
        raw = zlib.decompress(base64.b64decode("".join(chunks), validate=True))
        payload = json.loads(raw.decode("utf-8"))
    except (zlib.error, ValueError) as error:
        # Base64の誤り（binascii.Error）・文字コードの誤り・JSONの誤りは、いずれもValueErrorの派生
        raise BundleDecodeError("圧縮されたデータが壊れています。") from error

    items = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise BundleDecodeError("圧縮されたデータの中身が不正です。")
    return [_file_from_dict(item) for item in items]


def _file_to_dict(file: BundledFile) -> dict[str, Any]:
    """圧縮形式に入れる1ファイル分の辞書にする。"""
    return {"path": file.path, "text": file.text, "encoding": file.encoding, "bom": file.bom}


# ====================
# Private - プレーン形式
# ====================
def _encode_plain(files: list[BundledFile]) -> str:
    """ファイルの一覧を、プレーン形式のテキストにする。"""
    bodies = [_to_lf(file.text) for file in files]
    token = _make_plain_token(bodies)
    mark = f"{PLAIN_MARK} {token}"

    lines = [f"{FORMAT_MAGIC} {BundleFormat.PLAIN.value} {token}"]
    for file, body in zip(files, bodies):
        lines.append(f"{mark} {json.dumps(_plain_header(file, body), ensure_ascii=False)}")
        if not body:
            continue
        # 末尾の改行は区切り行の前の改行で表すため、最後の1つは除いてから行に分ける
        lines.extend((body[:-1] if body.endswith("\n") else body).split("\n"))
    lines.append(f"{mark} {PLAIN_END_WORD}")
    return "\n".join(lines) + "\n"


def _decode_plain(body: list[str], token: str) -> list[BundledFile]:
    """プレーン形式の、先頭行より後の行からファイルの一覧を取り出す。"""
    mark = f"{PLAIN_MARK} {token} "
    end_line = f"{PLAIN_MARK} {token} {PLAIN_END_WORD}"
    files: list[BundledFile] = []
    header: dict[str, Any] | None = None
    content: list[str] = []
    for line in body:
        if line.rstrip() == end_line:
            break
        if line.startswith(mark):
            if header is not None:
                files.append(_plain_file(header, content))
            header = _parse_plain_header(line[len(mark) :])
            content = []
        elif header is not None:
            content.append(line)
        elif line.strip():
            raise BundleDecodeError("最初のファイルの区切りより前に、余計な行があります。")
    else:
        raise BundleDecodeError(_TRUNCATED_MESSAGE)

    if header is not None:
        files.append(_plain_file(header, content))
    return files


def _make_plain_token(bodies: list[str]) -> str:
    """どのファイルの内容にも現れない、区切り行の目印を作る。"""
    while True:
        token = secrets.token_hex(PLAIN_TOKEN_BYTES)
        if not any(f"{PLAIN_MARK} {token}" in body for body in bodies):
            return token


def _plain_header(file: BundledFile, body: str) -> dict[str, Any]:
    """プレーン形式の区切り行に書く、ファイルの情報。読みやすいよう、既定値と違う項目だけを書く。"""
    header: dict[str, Any] = {"path": file.path}
    if file.encoding != _DEFAULT_ENCODING:
        header["encoding"] = file.encoding
    if file.bom:
        header["bom"] = True
    newline = _detect_newline(file.text)
    if newline != "lf":
        header["newline"] = newline
    if body and not body.endswith("\n"):
        header["eol"] = False
    return header


def _parse_plain_header(text: str) -> dict[str, Any]:
    """プレーン形式の区切り行から、ファイルの情報を読む。"""
    try:
        header = json.loads(text)
    except ValueError as error:
        raise BundleDecodeError(f"ファイルの区切り行が壊れています: {text}") from error
    if not isinstance(header, dict):
        raise BundleDecodeError(f"ファイルの区切り行が壊れています: {text}")
    return header


def _plain_file(header: dict[str, Any], lines: list[str]) -> BundledFile:
    """区切り行の情報と、続く内容の行から、1ファイル分の内容を組み立てる。"""
    newline = header.get("newline", "lf")
    eol = header.get("eol", True)
    if newline not in _NEWLINES or not isinstance(eol, bool):
        raise BundleDecodeError(f"ファイルの区切り行が壊れています: {header!r}")
    text = "\n".join(lines)
    if lines and eol:
        text += "\n"
    return _file_from_dict(
        {
            "path": header.get("path"),
            "text": text.replace("\n", _NEWLINES[newline]),
            "encoding": header.get("encoding", _DEFAULT_ENCODING),
            "bom": header.get("bom", False),
        }
    )


# ====================
# Private - 共通
# ====================
def _find_header(lines: list[str]) -> tuple[int, list[str]]:
    """先頭行の目印を探し、その行番号と、空白で区切った語を返す。

    Raises:
        BundleDecodeError: 目印が見つからない場合。
    """
    for index, line in enumerate(lines):
        words = line.split()
        if words and words[0].startswith(FORMAT_MAGIC_PREFIX) and words[0] != COMPRESSED_END_LINE:
            return index, words
    raise BundleDecodeError("テキスト圧縮の形式ではありません（先頭の目印が見つかりません）。")


def _file_from_dict(item: Any) -> BundledFile:
    """1ファイル分の辞書を検証して、内容を取り出す。"""
    if not isinstance(item, dict):
        raise BundleDecodeError("ファイルの情報が不正です。")
    path = item.get("path")
    text = item.get("text")
    encoding = item.get("encoding", _DEFAULT_ENCODING)
    bom = item.get("bom", False)
    if not (isinstance(path, str) and isinstance(text, str) and isinstance(encoding, str) and isinstance(bom, bool)):
        raise BundleDecodeError(f"ファイルの情報が不正です: {path!r}")
    try:
        codecs.lookup(encoding)
    except LookupError as error:
        raise BundleDecodeError(f"対応していない文字コードです: {encoding}（{path}）") from error
    split_bundle_path(path)
    return BundledFile(path=path, text=text, encoding=encoding, bom=bom)


def _check_duplicates(files: list[BundledFile]) -> None:
    """同じ場所（Windowsでは大文字・小文字の違いも同じ場所になる）のファイルが重複していないか確かめる。"""
    seen: set[str] = set()
    for file in files:
        key = file.path.replace("\\", "/").casefold()
        if key in seen:
            raise BundleDecodeError(f"同じ場所のファイルが重複しています: {file.path}")
        seen.add(key)


def _is_safe_path_part(part: str) -> bool:
    """ファイルの場所を`/`で区切った1つ分が、解凍先のフォルダの中に安全に作れる名前か。"""
    if part in ("", ".", ".."):
        return False
    # Windowsは名前の末尾の`.`と空白を取り除くため、別の名前のファイルと重なりうる
    if part[-1] in ". ":
        return False
    if any(char in _FORBIDDEN_PATH_CHARS or ord(char) < 0x20 for char in part):
        return False
    return part.split(".")[0].upper() not in _WINDOWS_RESERVED_NAMES


def _to_lf(text: str) -> str:
    """改行コードをLFにそろえる。"""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _detect_newline(text: str) -> str:
    """最も多く使われている改行コードの名前を返す（改行が無ければ`lf`）。"""
    crlf = text.count("\r\n")
    cr = text.count("\r") - crlf
    lf = text.count("\n") - crlf
    if crlf > lf and crlf >= cr:
        return "crlf"
    if cr > lf and cr > crlf:
        return "cr"
    return "lf"
