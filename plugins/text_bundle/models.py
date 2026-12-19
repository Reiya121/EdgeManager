"""テキスト圧縮プラグインのデータモデル。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class BundleFormat(Enum):
    """圧縮したテキストの形式。値は、圧縮したテキストの先頭行に書く形式名を兼ねる。"""

    COMPRESSED = "zlib"
    """zlibで圧縮してBase64にした形式。短く、貼り付け先で崩れにくいが、人は読めない。"""
    PLAIN = "plain"
    """ファイルの内容をそのまま並べた形式。人やAIがそのまま読めるが、短くはならない。"""


@dataclass(frozen=True)
class BundledFile:
    """圧縮したテキストに入れる（または、圧縮したテキストから取り出した）1ファイル分の内容。"""

    path: str
    """圧縮したテキストの中でのファイルの場所（`/`区切りの相対パス）。"""
    text: str
    """ファイルの内容。改行コードは元のファイルのまま持つ。"""
    encoding: str = "utf-8"
    """元のファイルの文字コード。解凍するときは、この文字コードで書き戻す。"""
    bom: bool = False
    """元のファイルの先頭にUTF-8のBOMが付いていたか。"""


@dataclass(frozen=True)
class SourceFile:
    """圧縮の対象として一覧に追加した1ファイル。"""

    path: Path
    """ファイルの絶対パス。"""
    anchor: Path
    """圧縮したテキストの中での相対パスの起点の候補にするフォルダ。

    ドロップしたファイルならその親フォルダ、ドロップしたフォルダの中のファイルならドロップした
    フォルダの親フォルダ（圧縮したテキストの中にフォルダ名を残すため）。実際の起点は、一覧にある
    全ファイルの`anchor`に共通する親フォルダになる。
    """
    size: int
    """一覧に追加した時点のファイルのバイト数。"""


@dataclass(frozen=True)
class SkippedPath:
    """圧縮の対象にしなかったファイル・フォルダと、その理由。"""

    path: Path
    reason: str


@dataclass
class CollectResult:
    """ドロップされたファイル・フォルダから、圧縮の対象を集めた結果。"""

    sources: list[SourceFile] = field(default_factory=list)
    skipped: list[SkippedPath] = field(default_factory=list)
    limit_reached: bool = False
    """集めるファイル数の上限に達し、残りを集めなかったか。"""


@dataclass
class TextBundleSettings:
    """このプラグインの設定。タブを作り直しても前回の選択を引き継ぐよう、変更のたびに保存する。"""

    bundle_format: BundleFormat = BundleFormat.COMPRESSED
    """圧縮するときの形式。"""
    output_dir: str = ""
    """解凍先のフォルダ。"""
    save_dir: str = ""
    """圧縮したテキストを最後に保存したフォルダ（保存ダイアログの初期位置）。"""

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {
            "bundle_format": self.bundle_format.value,
            "output_dir": self.output_dir,
            "save_dir": self.save_dir,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TextBundleSettings:
        """JSON辞書からインスタンスを復元する。無い・型が違う項目は既定値にする（設定は必須の値を持たない）。"""
        format_value = data.get("bundle_format")
        bundle_format = next((item for item in BundleFormat if item.value == format_value), BundleFormat.COMPRESSED)
        output_dir = data.get("output_dir")
        save_dir = data.get("save_dir")
        return cls(
            bundle_format=bundle_format,
            output_dir=output_dir if isinstance(output_dir, str) else "",
            save_dir=save_dir if isinstance(save_dir, str) else "",
        )
