"""シナリオエディタのデータモデル。

memoTool の保存JSONスキーマ(groups/tabs/connections/node_positions/junctions/
text_nodes/editor_font/editor_bg/snippets/glossary/group_colors/node_layout)を
そのまま踏襲した `Document` 集約として定義する。

以前のスキーマにあった`ui_theme`(ライト/ダークのテーマ切替)は廃止した。本体のテーマに
合わせるようになったため書き出さず、古い保存データに残っていても読込時に無視する。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import uuid

from .theme import EDITOR_BG_DEFAULT, resolve_editor_bg


@dataclass
class Group:
    """メモをまとめる「グループ」。"""

    name: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {"id": self.id, "name": self.name}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Group:
        """JSON辞書からインスタンスを復元する。"""
        return cls(id=data.get("id", uuid.uuid4().hex), name=data.get("name", ""))


@dataclass
class Note:
    """1件分のメモ本文(ノードグラフ上では1ノードに対応する)。"""

    name: str
    content: str = ""
    group_id: str = ""
    images: dict[str, str] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {
            "id": self.id,
            "name": self.name,
            "content": self.content,
            "group_id": self.group_id,
            "images": dict(self.images),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Note:
        """JSON辞書からインスタンスを復元する。"""
        return cls(
            id=data.get("id", uuid.uuid4().hex),
            name=data.get("name", ""),
            content=data.get("content", ""),
            group_id=data.get("group_id", ""),
            images=dict(data.get("images", {})),
        )


@dataclass
class Connection:
    """ノード・中継点・テキストノード同士を結ぶ接続(エッジ)。"""

    from_id: str
    to_id: str
    pins: list[list[float]] | None = None
    label: str | None = None
    label_offset: list[float] | None = None

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        data: dict[str, Any] = {"from": self.from_id, "to": self.to_id}
        if self.pins:
            data["pins"] = self.pins
        if self.label:
            data["label"] = self.label
            data["label_offset"] = self.label_offset
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Connection:
        """JSON辞書からインスタンスを復元する。"""
        return cls(
            from_id=data.get("from", ""),
            to_id=data.get("to", ""),
            pins=data.get("pins"),
            label=data.get("label"),
            label_offset=data.get("label_offset"),
        )


@dataclass
class Junction:
    """配線の中継点。"""

    x: float = 0.0
    y: float = 0.0
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {"id": self.id, "x": self.x, "y": self.y}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Junction:
        """JSON辞書からインスタンスを復元する。"""
        return cls(
            id=data.get("id", uuid.uuid4().hex),
            x=data.get("x", 0.0),
            y=data.get("y", 0.0),
        )


@dataclass
class TextNode:
    """タブに紐付かない、ノードグラフ上だけに存在する独立したテキストノード。"""

    x: float = 0.0
    y: float = 0.0
    title: str = "テキスト"
    content: str = ""
    body_h: int = 140
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {
            "id": self.id,
            "title": self.title,
            "content": self.content,
            "x": self.x,
            "y": self.y,
            "body_h": self.body_h,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TextNode:
        """JSON辞書からインスタンスを復元する。"""
        return cls(
            id=data.get("id", uuid.uuid4().hex),
            title=data.get("title", "テキスト"),
            content=data.get("content", ""),
            x=data.get("x", 0.0),
            y=data.get("y", 0.0),
            body_h=data.get("body_h", 140),
        )


@dataclass
class Snippet:
    """エディタに挿入できる定型文。"""

    name: str
    content: str = ""
    group: str = "デフォルト"

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {"name": self.name, "content": self.content, "group": self.group}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Snippet:
        """JSON辞書からインスタンスを復元する。"""
        return cls(
            name=data.get("name", ""),
            content=data.get("content", ""),
            group=data.get("group") or "デフォルト",
        )


@dataclass
class GlossaryTerm:
    """本文中の用語をハイライト・ツールチップ表示するための用語集エントリ。"""

    term: str
    description: str = ""

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {"term": self.term, "description": self.description}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GlossaryTerm:
        """JSON辞書からインスタンスを復元する。"""
        return cls(term=data.get("term", ""), description=data.get("description", ""))


@dataclass
class Document:
    """シナリオエディタが保持する全データ(1プラグインインスタンス分)の集約。"""

    groups: list[Group] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    connections: list[Connection] = field(default_factory=list)
    junctions: list[Junction] = field(default_factory=list)
    text_nodes: list[TextNode] = field(default_factory=list)
    node_positions: dict[str, list[float]] = field(default_factory=dict)
    editor_font: str = "Consolas"
    editor_bg: str = EDITOR_BG_DEFAULT
    snippets: list[Snippet] = field(default_factory=list)
    glossary: list[GlossaryTerm] = field(default_factory=list)
    group_colors: dict[str, str] = field(default_factory=dict)
    node_layout: str = "horizontal"

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {
            "groups": [g.to_dict() for g in self.groups],
            "tabs": [n.to_dict() for n in self.notes],
            "connections": [c.to_dict() for c in self.connections],
            "node_positions": {k: list(v) for k, v in self.node_positions.items()},
            "junctions": [j.to_dict() for j in self.junctions],
            "text_nodes": [t.to_dict() for t in self.text_nodes],
            "editor_font": self.editor_font,
            "editor_bg": self.editor_bg,
            "snippets": [s.to_dict() for s in self.snippets],
            "glossary": [g.to_dict() for g in self.glossary],
            "group_colors": dict(self.group_colors),
            "node_layout": self.node_layout,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Document:
        """JSON辞書からインスタンスを復元する。壊れているエントリはスキップする。

        廃止した`ui_theme`キーが含まれていても無視する。`editor_bg`が旧テーマの既定値のままの
        場合は、本体に合わせた既定値に置き換える(`theme.resolve_editor_bg`を参照)。
        """
        groups = []
        for item in data.get("groups", []):
            if isinstance(item, dict):
                groups.append(Group.from_dict(item))
        notes = []
        for item in data.get("tabs", []):
            if isinstance(item, dict):
                notes.append(Note.from_dict(item))
        connections = []
        for item in data.get("connections", []):
            if isinstance(item, dict):
                connections.append(Connection.from_dict(item))
        junctions = []
        for item in data.get("junctions", []):
            if isinstance(item, dict):
                junctions.append(Junction.from_dict(item))
        text_nodes = []
        for item in data.get("text_nodes", []):
            if isinstance(item, dict):
                text_nodes.append(TextNode.from_dict(item))
        snippets = []
        for item in data.get("snippets", []):
            if isinstance(item, dict):
                snippets.append(Snippet.from_dict(item))
        glossary = []
        for item in data.get("glossary", []):
            if isinstance(item, dict):
                glossary.append(GlossaryTerm.from_dict(item))
        node_positions = {
            str(k): [float(x) for x in v]
            for k, v in data.get("node_positions", {}).items()
            if isinstance(v, list)
        }
        return cls(
            groups=groups,
            notes=notes,
            connections=connections,
            junctions=junctions,
            text_nodes=text_nodes,
            node_positions=node_positions,
            editor_font=data.get("editor_font", "Consolas"),
            editor_bg=resolve_editor_bg(data.get("editor_bg")),
            snippets=snippets,
            glossary=glossary,
            group_colors=dict(data.get("group_colors", {})),
            node_layout=data.get("node_layout", "horizontal"),
        )
