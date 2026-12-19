"""編集するキャラクターDBのファイル（ユーザーが選んだ場所にあるファイル）の書き込みと、内容の照合。
"""

from __future__ import annotations

import contextlib
import hashlib
from pathlib import Path
import uuid


def content_hash(data: bytes) -> str:
    """ファイルの内容が変わったかどうかを調べるための、内容のハッシュ値。"""
    return hashlib.sha256(data).hexdigest()


def write_atomically(path: Path, data: bytes) -> None:
    """同じフォルダの一時ファイルに書いてから置き換える（書き込み中に強制終了しても元のファイルが壊れない）。

    Raises:
        OSError: 書き込めなかった場合（読み取り専用・他のアプリが使用中・アクセス権が無い等）。
    """
    temp_path = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        temp_path.write_bytes(data)
        temp_path.replace(path)
    except OSError:
        # 一時ファイルが残らないよう消してから、元の例外を知らせる
        with contextlib.suppress(OSError):
            temp_path.unlink(missing_ok=True)
        raise
