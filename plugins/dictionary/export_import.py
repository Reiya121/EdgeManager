"""メモ辞書のエクスポート・インポート（JSON形式）。

エクスポートしたファイルは、別の環境への移行やバックアップからの復元時にインポートできる。インポート時は
メモ名で照合し、同名のメモがあれば本文・タグを上書きし、無ければ新規メモとして追加する。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
import json
import logging
from pathlib import Path
import re
from typing import Any

from main.core import write_json_object

from .models import DictionaryNote

logger = logging.getLogger(__name__)

EXPORT_FORMAT = "edge_manager.dictionary"
"""エクスポートファイルの種類を示す識別子。"""
EXPORT_VERSION = 1
"""エクスポートファイルの形式のバージョン。"""
_INVALID_FILE_NAME_CHARS = re.compile(r'[\\/:*?"<>|]')
"""ファイル名に使えない文字（Windows）。"""


class ImportFileError(Exception):
    """インポートするファイルが読めない、またはメモ辞書の形式ではない場合の例外。"""


@dataclass(frozen=True)
class ImportResult:
    """インポートしたメモを既存のメモに反映した結果。"""

    notes: list[DictionaryNote]
    """反映後の全メモ。"""
    added_count: int
    """新規追加したメモの件数。"""
    overwritten_count: int
    """同名のため上書きした既存メモの件数。"""
    skipped_count: int
    """形式が不正なためスキップしたエントリの件数。"""


def default_export_file_name(notes: list[DictionaryNote]) -> str:
    """エクスポート先ファイル名の初期値を返す。

    1件だけエクスポートする場合はメモ名（ファイル名に使えない文字は`_`に置き換える）、それ以外は日付入りの名前。
    """
    if len(notes) == 1 and notes[0].name.strip():
        return f"{_INVALID_FILE_NAME_CHARS.sub('_', notes[0].name.strip())}.json"
    return f"dictionary_notes_{datetime.now():%Y%m%d}.json"


def export_notes(path: Path, notes: list[DictionaryNote]) -> None:
    """メモ一覧をエクスポート用のJSONファイルに書き出す。

    Raises:
        OSError: ファイルに書き込めない場合。
    """
    write_json_object(
        path,
        {
            "format": EXPORT_FORMAT,
            "version": EXPORT_VERSION,
            "exported_at": datetime.now().isoformat(),
            "notes": [_to_export_dict(note) for note in notes],
        },
    )


def read_import_file(path: Path) -> list[Any]:
    """インポートするファイルを読み込み、メモのエントリ一覧を返す。

    エクスポートしたファイルのほか、データファイル（dictionary_notes.json）そのものも読み込める。
    ユーザーが選んだファイルのため、`read_json_list`等と違い壊れていても退避（リネーム）はしない。

    Returns:
        メモ1件分ずつのエントリ。各エントリの中身は検証していない（`merge_imported_notes`で検証する）。

    Raises:
        ImportFileError: ファイルが読めない、JSONとして壊れている、またはメモ一覧が含まれていない場合。
    """
    try:
        # メモ帳などで編集・保存されたBOM付きのファイルも読めるようにする
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise ImportFileError(f"ファイルを読み込めませんでした。\n{e}") from e

    if isinstance(data, dict):
        data = data.get("notes")
    if not isinstance(data, list):
        raise ImportFileError("メモ辞書のエクスポートファイルではありません。")
    return data


def merge_imported_notes(existing: list[DictionaryNote], entries: list[Any]) -> ImportResult:
    """インポートしたエントリを既存のメモに反映した結果を返す（引数のメモ自体は変更しない）。

    同名のメモがあれば本文・タグを上書きし（id・作成日時は既存のものを引き継ぐ）、無ければ新規メモとして
    末尾に追加する。既存に同名のメモが複数ある場合は先頭の1件を、ファイル内に同名のエントリが複数ある場合は
    後のものを優先する。形式が不正なエントリはスキップする。
    """
    imported_by_name: dict[str, DictionaryNote] = {}
    skipped_count = 0
    for entry in entries:
        try:
            note = _from_export_dict(entry)
        except (KeyError, TypeError, ValueError):
            logger.warning(f"インポートできないメモのエントリをスキップしました: {entry!r}", exc_info=True)
            skipped_count += 1
            continue
        imported_by_name[note.name] = note

    merged = list(existing)
    index_by_name: dict[str, int] = {}
    for index, note in enumerate(merged):
        index_by_name.setdefault(note.name, index)

    added_count = 0
    overwritten_count = 0
    now = datetime.now()
    for name, imported in imported_by_name.items():
        index = index_by_name.get(name)
        if index is None:
            merged.append(imported)
            added_count += 1
            continue
        merged[index] = replace(merged[index], body=imported.body, tags=imported.tags, updated_at=now)
        overwritten_count += 1

    return ImportResult(merged, added_count, overwritten_count, skipped_count)


def _to_export_dict(note: DictionaryNote) -> dict[str, Any]:
    """メモをエクスポート用の辞書に変換する。

    idは環境ごとに振られる内部的な値のため書き出さない（インポート時はメモ名で照合する）。
    """
    data = note.to_dict()
    del data["id"]
    return data


def _from_export_dict(data: Any) -> DictionaryNote:
    """エクスポートファイルの1エントリからメモを作る（idは新規に振る）。

    日時が無い場合は現在日時にする。

    Raises:
        KeyError: メモ名が無い場合。
        TypeError: エントリが辞書でない、または各項目の型が不正な場合。
        ValueError: 日時の書式が不正な場合。
    """
    name = data["name"]
    body = data.get("body", "")
    tags = data.get("tags", [])
    if not isinstance(name, str) or not isinstance(body, str):
        raise TypeError("メモ名・本文は文字列である必要があります")
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        raise TypeError("タグは文字列のリストである必要があります")

    now = datetime.now()
    created_at = data.get("created_at")
    updated_at = data.get("updated_at")
    return DictionaryNote(
        name=name,
        body=body,
        tags=list(tags),
        created_at=datetime.fromisoformat(created_at) if created_at is not None else now,
        updated_at=datetime.fromisoformat(updated_at) if updated_at is not None else now,
    )
