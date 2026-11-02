"""シナリオエディタのドキュメントの永続化と、他の人とファイル共有するためのインポート・エクスポート。"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from main.core import read_json_object, write_json_object

from .models import Document

logger = logging.getLogger(__name__)


class GraphMemoRepository:
    """このプラグインが持つシナリオエディタのドキュメントをJSONファイルに永続化するリポジトリ。

    プラグイン1インスタンスにつき1つのドキュメント(グループ・タブ・ノードグラフ等を
    まとめて持つ)を扱う。複数プロジェクトを切り替えたい場合は、グループで
    分けて運用するか、`export_document_to_file`/`import_document_from_file`で
    ファイル単位のバックアップ・共有を行う。
    """

    def __init__(self, file_path: Path) -> None:
        """初期化。

        Args:
            file_path: 保存先のJSONファイルパス。
        """
        self._file_path = file_path

    # ====================
    # Public
    # ====================
    def load(self) -> Document:
        """ドキュメントを読み込む。ファイルが存在しない場合は空のドキュメントを返す。"""
        return Document.from_dict(read_json_object(self._file_path))

    def save(self, document: Document) -> None:
        """ドキュメントを書き込む。"""
        write_json_object(self._file_path, document.to_dict())


def export_document_to_file(document: Document, file_path: Path) -> None:
    """ドキュメント全体を、他の人と共有できる単体のJSONファイルとして書き出す。

    このファイルを共有し、相手が`import_document_from_file`で読み込めば、
    同じ内容のシナリオエディタを自分のプラグインに取り込める。
    """
    file_path.write_text(
        json.dumps(document.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )


def import_document_from_file(file_path: Path) -> Document:
    """共有されたシナリオエディタファイル(`export_document_to_file`で書き出したJSON)を読み込む。

    Raises:
        ValueError: ファイルの中身がシナリオエディタのドキュメントとして不正な場合。
    """
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError("シナリオエディタのファイルとして読み込めませんでした。") from error
    if not isinstance(data, dict):
        raise ValueError("シナリオエディタのファイルの形式が不正です。")
    return Document.from_dict(data)
