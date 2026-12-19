"""圧縮するファイルの読み込みと、解凍したファイルの書き出し。
"""

from __future__ import annotations

import codecs
from collections.abc import Iterable
import logging
from pathlib import Path

from .codec import is_bundle_text, split_bundle_path
from .constants import (
    BINARY_PROBE_BYTES,
    EXCLUDED_DIR_NAMES,
    FALLBACK_ENCODINGS,
    MAX_BUNDLE_FILE_BYTES,
    MAX_SOURCE_FILE_BYTES,
)
from .models import BundledFile, CollectResult, SkippedPath, SourceFile

logger = logging.getLogger(__name__)

_BUNDLE_SNIFF_BYTES = 4096
"""圧縮したテキストのファイルかどうかを、目印の有無で調べる先頭のバイト数。"""

_DEFAULT_BUNDLE_NAME = "text_bundle"


class NotTextFileError(ValueError):
    """テキストファイルとして読めない（大きすぎる・バイナリ・文字コードを判別できない）ことを表す例外。"""


# ====================
# Public - 圧縮
# ====================
def collect_sources(paths: Iterable[Path], max_count: int) -> CollectResult:
    """ドロップされたファイル・フォルダから、圧縮の対象にできるテキストファイルを集める。

    フォルダは中を再帰的にたどる。キャッシュやバージョン管理のフォルダ（`__pycache__`・`.git`等）は
    たどらず、テキストとして読めないファイルは理由を付けて`skipped`に入れる。

    Args:
        paths: ドロップされたファイル・フォルダの絶対パス。
        max_count: 集めるファイル数の上限。達したら残りは集めず、`limit_reached`を`True`にする。
    """
    result = CollectResult()
    for path in paths:
        if result.limit_reached:
            break
        if path.is_dir():
            _collect_dir(path, path.parent, result, max_count)
        elif path.is_file():
            _collect_file(path, path.parent, result, max_count)
        else:
            result.skipped.append(SkippedPath(path, "見つかりません"))
    return result


def read_text_file(path: Path, bundle_path: str) -> BundledFile:
    """テキストファイルを読み込み、圧縮したテキストに入れる形にする。

    文字コードはUTF-8（BOMの有無を含む）を優先し、読めなければ`FALLBACK_ENCODINGS`を順に試す。
    改行コードは変換せず、元のまま持つ。

    Args:
        path: 読み込むファイル。
        bundle_path: 圧縮したテキストの中でのファイルの場所。

    Raises:
        NotTextFileError: 大きすぎる・バイナリ・文字コードを判別できない場合。
        OSError: ファイルを読めない場合。
    """
    text, encoding, bom = _decode_text(_read_limited(path, MAX_SOURCE_FILE_BYTES))
    return BundledFile(path=bundle_path, text=text, encoding=encoding, bom=bom)


def assign_bundle_paths(sources: list[SourceFile]) -> list[str]:
    """一覧の各ファイルに、圧縮したテキストの中での場所（`/`区切りの相対パス）を割り当てる。

    全ファイルの`anchor`に共通する親フォルダを起点にする。ドライブが違うなど共通の親フォルダが無い
    場合は、ドライブ名を先頭のフォルダ名にする。
    """
    base = _common_parent([source.anchor for source in sources])
    if base is None:
        return ["/".join((_drive_label(source.path), *source.path.parts[1:])) for source in sources]
    return ["/".join(source.path.parts[len(base.parts) :]) for source in sources]


def suggest_bundle_file_name(sources: list[SourceFile]) -> str:
    """圧縮したテキストを保存するときの、既定のファイル名を返す。

    フォルダを1つドロップしていればそのフォルダ名、ファイル1つならその名前、それ以外は共通の親フォルダ名を使う。
    """
    paths = assign_bundle_paths(sources)
    heads = {path.split("/")[0] for path in paths}
    if len(heads) == 1:
        head = next(iter(heads))
        name = head if any("/" in path for path in paths) else Path(head).stem
    else:
        base = _common_parent([source.anchor for source in sources])
        name = base.name if base is not None and base.name else _DEFAULT_BUNDLE_NAME
    return f"{name}_bundle.txt"


def write_bundle_text(path: Path, text: str) -> None:
    """圧縮したテキストを、UTF-8（BOMなし）でファイルに保存する。

    Raises:
        OSError: 書き込めなかった場合。
    """
    path.write_bytes(text.encode("utf-8"))


# ====================
# Public - 解凍
# ====================
def read_bundle_text(path: Path) -> str:
    """圧縮したテキストを保存したファイルを読み込む。

    Raises:
        NotTextFileError: 大きすぎる・テキストとして読めない場合。
        OSError: ファイルを読めない場合。
    """
    text, _encoding, _bom = _decode_text(_read_limited(path, MAX_BUNDLE_FILE_BYTES))
    return text


def looks_like_bundle_file(path: Path) -> bool:
    """`path`が、圧縮したテキストを保存したファイルらしいか（先頭付近に目印があるか）。"""
    try:
        with path.open("rb") as file:
            head = file.read(_BUNDLE_SNIFF_BYTES)
    except OSError:
        logger.debug(f"圧縮したテキストかどうかを確かめられませんでした: {path}", exc_info=True)
        return False
    return is_bundle_text(head.decode("utf-8", errors="replace"))


def resolve_output_path(output_dir: Path, bundle_path: str) -> Path:
    """圧縮したテキストの中でのファイルの場所から、解凍先のファイルのパスを求める。

    Raises:
        BundleDecodeError: 解凍先のフォルダの外を指すなど、不正な場所の場合。
    """
    return output_dir.joinpath(*split_bundle_path(bundle_path))


def write_bundled_file(target: Path, file: BundledFile) -> None:
    """取り出したファイルを、元の文字コード・BOMの有無で書き出す（途中のフォルダも作る）。

    Raises:
        OSError: 書き込めなかった場合（同じ名前のフォルダがある・アクセス権が無い等）。
        UnicodeEncodeError: 内容を元の文字コードで表せない場合。
    """
    data = file.text.encode(file.encoding)
    if file.bom:
        data = codecs.BOM_UTF8 + data
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


# ====================
# Private
# ====================
def _collect_dir(directory: Path, anchor: Path, result: CollectResult, max_count: int) -> None:
    """フォルダの中を名前順に再帰的にたどり、テキストファイルを集める。"""
    try:
        children = sorted(directory.iterdir(), key=lambda child: child.name.casefold())
    except OSError:
        logger.warning(f"フォルダの中を読めませんでした: {directory}", exc_info=True)
        result.skipped.append(SkippedPath(directory, "フォルダの中を読めません"))
        return

    for child in children:
        if result.limit_reached:
            return
        if child.is_dir():
            # シンボリックリンクのフォルダは、たどると同じフォルダを何度も回ることがあるため対象外にする
            if child.name not in EXCLUDED_DIR_NAMES and not child.is_symlink():
                _collect_dir(child, anchor, result, max_count)
        elif child.is_file():
            _collect_file(child, anchor, result, max_count)


def _collect_file(path: Path, anchor: Path, result: CollectResult, max_count: int) -> None:
    """ファイルがテキストとして読めることを確かめて、圧縮の対象に加える。"""
    if len(result.sources) >= max_count:
        result.limit_reached = True
        return
    try:
        read_text_file(path, "")
        size = path.stat().st_size
    except NotTextFileError as error:
        logger.debug(f"テキストでないため対象外にしました: {path}（{error}）")
        result.skipped.append(SkippedPath(path, str(error)))
        return
    except OSError:
        logger.warning(f"ファイルを読み込めませんでした: {path}", exc_info=True)
        result.skipped.append(SkippedPath(path, "読み込めません"))
        return
    result.sources.append(SourceFile(path=path, anchor=anchor, size=size))


def _read_limited(path: Path, max_bytes: int) -> bytes:
    """大きさの上限を確かめてから、ファイルの内容を読む。

    Raises:
        NotTextFileError: 上限より大きい場合。
        OSError: ファイルを読めない場合。
    """
    if path.stat().st_size > max_bytes:
        raise NotTextFileError(f"大きすぎます（{max_bytes // (1024 * 1024)}MBまで）")
    return path.read_bytes()


def _decode_text(data: bytes) -> tuple[str, str, bool]:
    """ファイルの内容を文字列にする。

    Returns:
        (内容, 文字コード, UTF-8のBOMが付いていたか)。

    Raises:
        NotTextFileError: バイナリ、または文字コードを判別できない場合。
    """
    if b"\x00" in data[:BINARY_PROBE_BYTES]:
        raise NotTextFileError("バイナリファイルです")
    if data.startswith(codecs.BOM_UTF8):
        try:
            return data[len(codecs.BOM_UTF8) :].decode("utf-8"), "utf-8", True
        except UnicodeDecodeError as error:
            raise NotTextFileError("文字コードを判別できません") from error

    for encoding in ("utf-8", *FALLBACK_ENCODINGS):
        try:
            return data.decode(encoding), encoding, False
        except UnicodeDecodeError:
            logger.debug(f"{encoding}としては読めないため、次の文字コードを試します")
    raise NotTextFileError("文字コードを判別できません")


def _common_parent(paths: list[Path]) -> Path | None:
    """全てのパスに共通する親フォルダを返す。無い（ドライブが違う・空の一覧）場合は`None`。

    Windowsのパスは大文字・小文字を区別しないため、比べるときは区別しない。
    """
    if not paths:
        return None
    common = paths[0].parts
    for path in paths[1:]:
        parts = path.parts
        length = 0
        while length < min(len(common), len(parts)) and common[length].casefold() == parts[length].casefold():
            length += 1
        common = common[:length]
    return Path(*common) if common else None


def _drive_label(path: Path) -> str:
    """ドライブ名（`C:`・`\\\\server\\share`）を、フォルダ名として使える形にする。"""
    label = path.drive.strip("\\/").replace(":", "").replace("\\", "_")
    return label or "root"
