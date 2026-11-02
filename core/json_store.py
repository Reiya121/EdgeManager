"""JSONファイルをアトミックに読み書きする、本体・プラグイン共通のユーティリティ。

書き込みは一時ファイル経由で行うため、書き込み中にプロセスが強制終了してもファイルが
壊れない。壊れたJSONを読み込もうとした場合は、手動復旧できるよう別名で退避してから
空のデータとして扱う。他のプロセスが一時的に開いている等で読めない場合は、少し待って
読み直す（それでも読めなければ、退避はせず空のデータとして扱う）。プラグインが独自に
データを永続化する際にも利用できる。
"""

from __future__ import annotations

from datetime import datetime
import json
import logging
from pathlib import Path
import tempfile
import time
from typing import IO, Any

logger = logging.getLogger(__name__)

_READ_ATTEMPTS = 5
"""読み込みに失敗した（他のプロセスが一時的に開いている等）場合に、読み直しも含めて試す回数。"""
_READ_RETRY_INTERVAL_SEC = 0.05
"""読み直すまでの待ち時間（秒）。"""


def read_json_object(path: Path) -> dict[str, Any]:
    """JSONファイルからオブジェクトを読み込む。存在しない・壊れている場合は空辞書を返す。"""
    data = _read_json(path, dict)
    return data if data is not None else {}


def write_json_object(path: Path, data: dict[str, Any]) -> None:
    """JSONファイルにオブジェクトを書き込む。"""
    _write_json(path, data)


def read_json_list(path: Path) -> list[dict[str, Any]]:
    """JSONファイルからリストを読み込む。存在しない・壊れている場合は空リストを返す。"""
    data = _read_json(path, list)
    return data if data is not None else []


def write_json_list(path: Path, items: list[Any]) -> None:
    """JSONファイルにリストを書き込む。"""
    _write_json(path, items)


def _read_json(path: Path, expected_type: type) -> Any:
    """JSONファイルを読み込み、最上位の値が`expected_type`であればそれを返す。

    Returns:
        読み込んだ値。ファイルが存在しない・読めない・壊れている・最上位の型が異なる場合は`None`。
        壊れている・型が異なる場合は、手動復旧できるようファイルを別名で退避する。読めない場合
        （アクセス権が無い・他のプロセスが開いたままにしている等）は、中身が壊れているとは限らない
        ため退避しない。
    """
    if not path.exists():
        return None
    try:
        data = _load_json_with_retry(path)
    except FileNotFoundError:
        # 存在を確認した直後に削除された場合
        return None
    except OSError:
        logger.warning(f"JSONファイルを読み込めないため、退避はせず空として扱います: {path}", exc_info=True)
        return None
    except (json.JSONDecodeError, UnicodeDecodeError):
        logger.warning(f"JSONファイルが壊れているため空として扱います: {path}", exc_info=True)
        _quarantine_corrupted_file(path)
        return None
    if not isinstance(data, expected_type):
        # 有効なJSONだが想定した形式ではない。呼び出し側での型エラーを防ぐため
        # 壊れたファイルと同様に扱う。
        logger.warning(f"JSONファイルの形式が不正なため空として扱います: {path}")
        _quarantine_corrupted_file(path)
        return None
    return data


def _load_json_with_retry(path: Path) -> Any:
    """JSONファイルを読み込む。読めなかった場合は、少し待ってから読み直す。

    ウイルス対策・バックアップ等の他のプロセスが一時的にファイルを開いていると、読み込みが
    アクセス拒否で失敗することがある。そのまま空として扱うと、直後の保存で他の内容を失うため、
    すぐに解放されることを期待して何度か読み直す。

    Raises:
        FileNotFoundError: ファイルが存在しない場合。
        OSError: 読み直しても読めなかった場合。
        json.JSONDecodeError: 内容がJSONとして壊れている場合。
        UnicodeDecodeError: 内容がUTF-8として読めない場合。
    """
    for _ in range(_READ_ATTEMPTS - 1):
        try:
            return _load_json(path)
        except FileNotFoundError:
            raise
        except OSError:
            logger.debug(f"JSONファイルを読み込めなかったため読み直します: {path}", exc_info=True)
            time.sleep(_READ_RETRY_INTERVAL_SEC)
    return _load_json(path)


def _load_json(path: Path) -> Any:
    """JSONファイルを読み込む。"""
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: Path, data: list[Any] | dict[str, Any]) -> None:
    """JSONを書き込む。

    一時ファイルへ書き出してからファイルを置き換えることで、書き込み中にプロセスが
    強制終了してもファイルが壊れないようにする（アトミックな書き込み）。失敗した場合は
    一時ファイルを削除し、元の例外をそのまま送出する。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    ) as tmp_file:
        tmp_path = Path(tmp_file.name)
        try:
            json.dump(data, tmp_file, ensure_ascii=False, indent=2)
        except Exception:
            _discard_temp_file(tmp_file, tmp_path)
            raise
    try:
        tmp_path.replace(path)
    except OSError:
        _discard_temp_file(tmp_file, tmp_path)
        raise


def _discard_temp_file(tmp_file: IO[str], tmp_path: Path) -> None:
    """書き込みに失敗した一時ファイルを閉じて削除する。

    Windowsでは開いたままのファイルを削除できないため、先に閉じる。ここでの失敗は、呼び出し元が
    送出する元の例外を隠さないよう、ログに記録するだけにする。
    """
    try:
        tmp_file.close()
    except OSError:
        # 書き出し待ちの内容を書き出せなくても、ファイル自体は閉じられている
        logger.debug(f"一時ファイルを閉じる際にエラーが発生しました: {tmp_path}", exc_info=True)
    try:
        tmp_path.unlink(missing_ok=True)
    except OSError:
        logger.warning(f"一時ファイルを削除できませんでした: {tmp_path}", exc_info=True)


def _quarantine_corrupted_file(path: Path) -> None:
    """壊れたJSONファイルを、手動復旧できるよう別名でリネームして退避する。"""
    backup_path = path.with_name(f"{path.name}.corrupted-{datetime.now().strftime('%Y%m%d%H%M%S')}")
    try:
        path.replace(backup_path)
    except OSError:
        logger.warning(f"壊れたファイルの退避にも失敗しました: {path}", exc_info=True)
