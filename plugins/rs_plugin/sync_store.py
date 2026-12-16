"""変更を読み書きする共有先（Qtに依存しない）"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
from typing import Any

from edge_manager.core import read_json_object, write_json_object

from .constants import SYNC_FORMAT_VERSION, SYNC_SHEET_PREFIX
from .sync import SheetBatch, SyncRow

logger = logging.getLogger(__name__)

_FOLDER_KEY = "folder"
_FOLDER_INFO_FILE_NAME = "info.json"
_FOLDER_SHEET_SUFFIX = ".jsonl"
_FORMAT_VERSION_KEY = "format_version"
_INFO_NOTE = "R.S.プラグインの共有データです。このフォルダのファイルを編集・削除しないでください。"


class RsSyncStoreError(Exception):
    """共有先を読み書きできなかったことを表す。メッセージはそのまま画面に表示できる。"""


@dataclass(frozen=True)
class StoreRead:
    """共有先から1回で読んだ変更。"""

    batches: list[SheetBatch]
    has_more: bool
    """読む行数の上限に達したため、まだ続きがあるかどうか。"""


class RsSyncStore(ABC):
    """PCごとに分けた変更を読み書きする共有先。

    各PCは自分のシートにだけ追記し、全員のシートを読む。複数のPCが同じ場所に同時に追記すると、
    書き込みが失われることがあるため。どのメソッドも、作業スレッドから呼ぶ。
    """

    # ====================
    # Public
    # ====================
    @property
    @abstractmethod
    def identity(self) -> str:
        """共有先を表す文字列。前と同じ共有先に接続し直したかどうかの判定に使う。"""

    @property
    @abstractmethod
    def description(self) -> str:
        """画面に表示する、共有先の名前。"""

    @abstractmethod
    def to_config(self) -> dict[str, Any]:
        """次に起動したときに同じ共有先に接続するための、接続設定の項目を返す。"""

    @abstractmethod
    def has_data(self) -> bool:
        """いずれかのPCの変更が書き込まれているかどうかを返す。

        Raises:
            RsSyncStoreError: 読めない場合と、このプラグインより新しい形式の場合。
        """

    @abstractmethod
    def prepare(self, own_title: str) -> None:
        """共有先の情報と、このPCのシートが無ければ作る。

        Raises:
            RsSyncStoreError: 作れない場合と、このプラグインより新しい形式の場合。
        """

    @abstractmethod
    def read(self, positions: Mapping[str, int], limit: int) -> StoreRead:
        """各PCのシートを、読み終えた位置の続きから、合わせて`limit`行まで読む。

        Args:
            positions: シートの名前ごとの、読み終えた位置。無いシートは初めから読む。

        Raises:
            RsSyncStoreError: 読めない場合と、このプラグインより新しい形式の場合。
        """

    @abstractmethod
    def append(self, own_title: str, rows: Sequence[SyncRow]) -> None:
        """このPCのシートの末尾に、変更を追記する。

        Raises:
            RsSyncStoreError: 書き込めない場合。
        """


class RsFolderStore(RsSyncStore):
    """フォルダを共有先にする。PCごとの変更は、1行に1件のJSONのファイルに置く。

    位置は、ファイルの先頭からのバイト数で表す。書き込みの途中の行を読まないよう、改行で終わる行だけを読む。
    """

    def __init__(self, folder: Path) -> None:
        """初期化。

        Args:
            folder: 共有先のフォルダ。全てのPCから読み書きできる場所にする。
        """
        self._folder = folder

    # ====================
    # Public
    # ====================
    @property
    def folder(self) -> Path:
        """共有先のフォルダ。"""
        return self._folder

    @property
    def identity(self) -> str:
        """共有先を表す文字列。"""
        return f"folder:{os.path.normcase(os.path.abspath(self._folder))}"  # noqa: PTH100  正規化した文字列が要る

    @property
    def description(self) -> str:
        """画面に表示する、共有先の名前。"""
        return str(self._folder)

    def to_config(self) -> dict[str, Any]:
        """接続設定の項目を返す。"""
        return {_FOLDER_KEY: str(self._folder)}

    def has_data(self) -> bool:
        """いずれかのPCの変更が書き込まれているかどうかを返す。"""
        self._check_folder()
        try:
            return any(path.stat().st_size > 0 for path in self._sheet_paths())
        except OSError as e:
            raise RsSyncStoreError(f"共有先のフォルダを読めませんでした。\n{e}") from e

    def prepare(self, own_title: str) -> None:
        """共有先の情報と、このPCのファイルが無ければ作る。"""
        self._check_folder()
        try:
            if not self._info_path().exists():
                write_json_object(self._info_path(), {_FORMAT_VERSION_KEY: SYNC_FORMAT_VERSION, "note": _INFO_NOTE})
            self._sheet_path(own_title).touch(exist_ok=True)
        except OSError as e:
            raise RsSyncStoreError(f"共有先のフォルダに書き込めませんでした。\n{e}") from e

    def read(self, positions: Mapping[str, int], limit: int) -> StoreRead:
        """各PCのファイルを、読み終えた位置の続きから読む。"""
        self._check_folder()
        batches: list[SheetBatch] = []
        remaining = limit
        try:
            for path in self._sheet_paths():
                title = path.stem
                start = positions.get(title, 0)
                if path.stat().st_size <= start:
                    continue
                if remaining == 0:
                    return StoreRead(batches, has_more=True)
                lines, end = _read_lines(path, start, remaining)
                if not lines:
                    continue
                remaining -= len(lines)
                batches.append(SheetBatch(title, [_parse_line(line) for line in lines], end))
        except OSError as e:
            raise RsSyncStoreError(f"共有先のフォルダを読めませんでした。\n{e}") from e
        return StoreRead(batches, has_more=remaining == 0)

    def append(self, own_title: str, rows: Sequence[SyncRow]) -> None:
        """このPCのファイルの末尾に、変更を1行ずつ追記する。"""
        self._check_folder()
        payload = "".join(f"{json.dumps(row.to_values(), ensure_ascii=False)}\n" for row in rows).encode("utf-8")
        try:
            with self._sheet_path(own_title).open("a+b") as file:
                size = file.seek(0, os.SEEK_END)
                if size:
                    file.seek(size - 1)
                    # 前回の書き込みが途中で終わっていれば、その行を閉じてから書く（その行は読めない行として飛ばされる）
                    if file.read(1) != b"\n":
                        payload = b"\n" + payload
                file.write(payload)
                file.flush()
                os.fsync(file.fileno())
        except OSError as e:
            raise RsSyncStoreError(f"共有先のフォルダに書き込めませんでした。\n{e}") from e

    # ====================
    # Private
    # ====================
    def _info_path(self) -> Path:
        """共有先の情報のファイルのパスを返す。"""
        return self._folder / _FOLDER_INFO_FILE_NAME

    def _sheet_path(self, title: str) -> Path:
        """PCごとの変更のファイルのパスを返す。"""
        return self._folder / f"{title}{_FOLDER_SHEET_SUFFIX}"

    def _sheet_paths(self) -> list[Path]:
        """PCごとの変更のファイルを、名前の順に返す。"""
        return sorted(self._folder.glob(f"{SYNC_SHEET_PREFIX}*{_FOLDER_SHEET_SUFFIX}"))

    def _check_folder(self) -> None:
        """フォルダが使えることと、このプラグインが読める形式であることを確かめる。"""
        if not self._folder.is_dir():
            raise RsSyncStoreError(f"共有先のフォルダが見つかりません。\n{self._folder}")
        version = read_json_object(self._info_path()).get(_FORMAT_VERSION_KEY)
        if isinstance(version, int) and version > SYNC_FORMAT_VERSION:
            raise RsSyncStoreError(
                f"共有先は、このプラグインより新しい形式です（版: {version}）。プラグインを更新してください。"
            )


def store_from_config(config: Mapping[str, Any]) -> RsSyncStore | None:
    """接続設定の項目から共有先を作る。共有先の指定が無ければ`None`。"""
    folder = config.get(_FOLDER_KEY)
    return RsFolderStore(Path(folder)) if isinstance(folder, str) and folder else None


def _read_lines(path: Path, start: int, limit: int) -> tuple[list[bytes], int]:
    """ファイルの`start`バイト目から、改行で終わる行を`limit`行まで読む。

    Returns:
        (改行を除いた行の一覧, 読み終えた位置)。改行で終わらない行（書き込みの途中の行）は、まだ読まない。

    Raises:
        OSError: 読めない場合。
    """
    lines: list[bytes] = []
    end = start
    with path.open("rb") as file:
        file.seek(start)
        while len(lines) < limit:
            line = file.readline()
            if not line.endswith(b"\n"):
                break
            lines.append(line[:-1])
            end += len(line)
    return lines, end


def _parse_line(line: bytes) -> list[object]:
    """ファイルの1行を、列の値の一覧にする。読めない行は、ログに残せるよう元の文字だけにする。"""
    text = line.decode("utf-8", errors="replace")
    try:
        values = json.loads(text)
    except ValueError:
        return [text]
    return values if isinstance(values, list) else [text]
