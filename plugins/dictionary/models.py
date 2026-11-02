"""備忘録（メモ辞書）のデータモデル。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
import uuid


@dataclass
class DictionaryNote:
    """メモ辞書1件分のデータ。"""

    name: str
    body: str = ""
    tags: list[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {
            "id": self.id,
            "name": self.name,
            "body": self.body,
            "tags": list(self.tags),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }

    def matches_keyword(self, keyword: str) -> bool:
        """メモ名・タグのいずれかにキーワードが含まれるかを返す。

        大文字・小文字は区別しない。キーワードが空（空白のみを含む）の場合は常にTrue。
        """
        keyword = keyword.strip().lower()
        if not keyword:
            return True
        if keyword in self.name.lower():
            return True
        return any(keyword in tag.lower() for tag in self.tags)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DictionaryNote:
        """JSON辞書からインスタンスを復元する。"""
        return cls(
            id=data["id"],
            name=data["name"],
            body=data.get("body", ""),
            tags=list(data.get("tags", [])),
            created_at=datetime.fromisoformat(data["created_at"]),
            updated_at=datetime.fromisoformat(data["updated_at"]),
        )
