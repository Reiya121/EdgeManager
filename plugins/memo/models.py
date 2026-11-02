"""進捗メモのデータモデル。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
import uuid

# 新規カテゴリ追加時に順番に割り当てる色候補
CATEGORY_COLOR_PALETTE = (
    "#00C853",
    "#FF3B30",
    "#FFB300",
    "#2979FF",
    "#00E5FF",
    "#9E9E9E",
    "#AB47BC",
    "#26A69A",
)


@dataclass
class ProgressCategory:
    """進捗メモのカテゴリ（ユーザーが自由に追加・削除・改名・色変更できる）。"""

    name: str
    color: str = "#9E9E9E"
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {
            "id": self.id,
            "name": self.name,
            "color": self.color,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProgressCategory:
        """JSON辞書からインスタンスを復元する。"""
        return cls(
            id=data["id"],
            name=data.get("name", ""),
            color=data.get("color", "#9E9E9E"),
        )


@dataclass
class ProgressPage:
    """進捗メモの1カテゴリ分のページ（カテゴリごとに1ページのみ存在する）。"""

    category_id: str
    body: str = ""
    updated_at: datetime = field(default_factory=datetime.now)

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {
            "body": self.body,
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, category_id: str, data: dict[str, Any]) -> ProgressPage:
        """JSON辞書からインスタンスを復元する。"""
        return cls(
            category_id=category_id,
            body=data.get("body", ""),
            updated_at=datetime.fromisoformat(data["updated_at"]) if "updated_at" in data else datetime.now(),
        )
