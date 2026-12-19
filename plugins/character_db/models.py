"""キャラクターDB編集プラグインの設定と下書きのデータモデル。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class CharacterDbSettings:
    """このプラグインの設定。"""

    last_path: str = ""
    """最後に開いた・保存したファイルのパス。次にタブを開いたとき、このファイルを読み込む。"""

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {"last_path": self.last_path}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CharacterDbSettings:
        """JSON辞書からインスタンスを復元する。無い・型が違う項目は既定値にする（設定は必須の値を持たない）。"""
        last_path = data.get("last_path")
        return cls(last_path=last_path if isinstance(last_path, str) else "")


@dataclass(frozen=True)
class CharacterDbDraft:
    """保存していない編集内容（下書き）。アプリの終了やプラグインの無効化で編集内容を失わないために残す。"""

    text: str
    """ファイル全体のテキスト（改行は`\\n`）。"""
    path: str = ""
    """保存先のファイルのパス。クリップボードから読み込んだ・新規作成した場合は空。"""
    base_hash: str = ""
    """編集を始めたときのファイルの内容のハッシュ値。保存時に、他で変更されていないかを調べるのに使う。"""
    newline: str = "\n"
    """ファイルに書き出すときの改行コード。"""
    bom: bool = False
    """ファイルの先頭にUTF-8のBOMを付けるか。"""

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {
            "text": self.text,
            "path": self.path,
            "base_hash": self.base_hash,
            "newline": self.newline,
            "bom": self.bom,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CharacterDbDraft:
        """JSON辞書からインスタンスを復元する。

        Raises:
            KeyError: 必須の`text`が無い場合。
            TypeError: `text`が文字列でない場合。
        """
        text = data["text"]
        if not isinstance(text, str):
            raise TypeError("下書きのテキストが文字列ではありません")
        path = data.get("path")
        base_hash = data.get("base_hash")
        newline = data.get("newline")
        return cls(
            text=text,
            path=path if isinstance(path, str) else "",
            base_hash=base_hash if isinstance(base_hash, str) else "",
            newline=newline if newline in ("\n", "\r\n") else "\n",
            bom=data.get("bom") is True,
        )
