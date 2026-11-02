"""クリップボード履歴のデータモデル。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
import uuid


@dataclass
class ClipEntry:
    """コピーされたテキスト1件分の履歴。"""

    text: str
    pinned: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    copied_at: datetime = field(default_factory=datetime.now)

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {
            "id": self.id,
            "text": self.text,
            "pinned": self.pinned,
            "copied_at": self.copied_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClipEntry:
        """JSON辞書からインスタンスを復元する。

        Raises:
            KeyError: `text`がない場合。
            ValueError: `copied_at`が日時として解釈できない場合。
        """
        return cls(
            id=data.get("id", uuid.uuid4().hex),
            text=str(data["text"]),
            pinned=bool(data.get("pinned", False)),
            copied_at=datetime.fromisoformat(data["copied_at"]) if "copied_at" in data else datetime.now(),
        )
