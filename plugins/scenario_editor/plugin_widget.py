"""ノードグラフでメモ同士の関係を可視化できる「シナリオエディタ」タブとして表示するプラグイン。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QVBoxLayout, QWidget

from main.core import EdgeManagerPlugin

from .repository import GraphMemoRepository
from .tab import GraphMemoTab
from .theme import STYLESHEET as THEME_STYLESHEET

_DATA_FILE_NAME = "graph_memo.json"


class GraphMemoPlugin(EdgeManagerPlugin):
    """「シナリオエディタ」タブとして、グループ分けされた複数のメモをノードグラフで
    繋いで関係を可視化できる機能を提供するプラグイン。

    各メモは1つのノードとして自動的にノードグラフ上に描画され、ノード同士を
    エッジで接続することでメモ間の関係(話の繋がりなど)を表現できる。
    ドキュメント全体はエクスポート・インポートによって単体のJSONファイルとして
    共有できる(`repository.export_document_to_file`/`import_document_from_file`)。
    """

    DISPLAY_NAME = "シナリオエディタ"
    VERSION = "1.0.0"
    ORDER_PRIORITY = 40
    STYLESHEET = THEME_STYLESHEET

    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(data_dir, parent)
        repository = GraphMemoRepository(data_dir / _DATA_FILE_NAME)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._tab = GraphMemoTab(repository)
        layout.addWidget(self._tab)

    # ====================
    # Override
    # ====================
    def flush_pending_changes(self) -> None:
        """自動保存の待機中の編集内容があれば、即座に保存する。"""
        self._tab.flush_pending_changes()
