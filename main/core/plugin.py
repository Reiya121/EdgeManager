"""プラグインが実装する表示ウィジェットの基底クラス。

メモ機能・備忘録機能など、エッジ表示以外の新機能はすべてこのクラスを継承したプラグインとして
追加する。本体（edge_manager）のコードを変更する必要はない。

プラグインの作り方:
    1. `PluginLoader.PLUGIN_WIDGET_FILE`（既定では`plugin_widget.py`）という名前のファイルを
       プラグイン用フォルダの直下に作成し、その中で`EdgeManagerPlugin`を継承したクラスを
       1つ定義する。
    2. そのフォルダ、または`.emplugin`へ梱包した単一ファイルを、ユーザープラグイン置き場
       （`core.paths.get_user_plugins_dir()`）に配置する。
       任意の場所（リポジトリ直下の`plugins/`など）に置く場合は、プラグインのフォルダを入れた
       親フォルダを、トレイメニューの「Option」→「追加のプラグインフォルダ」→「フォルダを追加...」で
       読み込み先に登録する。本体は自分のパッケージの場所を基準にしたフォルダを自動では探索しない
       （アプリとして配布した際に場所が変わるため）。
    3. トレイメニューの「プラグイン」→「再読み込み」（またはアプリの再起動）で読み込み、
       同じメニューからプラグインを有効化する。

`plugin_widget.py`以外にもファイルを分けたい場合（models.py・repository.py等）は、
プラグインフォルダ直下に`__init__.py`（空でよい）を置くことで、フォルダ内のファイル同士が
`from .models import ...`のような相対importで参照し合えるようになる（`plugins/memo/`・
`plugins/dictionary/`を参照）。

本体の機能（この基底クラス・JSON読み書き・テーマの配色定数など）は、`main.core`・
`main.ui`のパッケージから直接importする（例: `from main.core import EdgeManagerPlugin`）。
`main.core.plugin`のような個別モジュールのパスは、本体の整理で変わる可能性がある。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QWidget


class EdgeManagerPlugin(QWidget):
    """PluginLoaderが動的に読み込むプラグインウィジェットの基底クラス。"""

    DISPLAY_NAME: str = "プラグイン"
    """トレイメニューやタブに表示される名前。プラグインごとに上書きする。"""
    VERSION: str = "0.0.0"
    """プラグインのSemantic Version。GitHub Releasesからの自動更新に使用する。"""
    ORDER_PRIORITY: int = 999
    """タブ順番の優先度（値が小さいほど先頭に並ぶ）。"""
    STYLESHEET: str = ""
    """このプラグイン固有のウィジェット向けに、アプリケーション全体のスタイルシートへ追加する指定。

    本体のテーマ（`main.ui.theme`）は標準のQt Widgetsの見た目だけを定義するため、
    プラグイン独自のウィジェットクラスやプロパティ向けの指定はここに書く。アプリ全体に効くため、
    セレクタは自プラグインのクラス名や独自プロパティで限定し、配色は`theme`のトークンを使うこと。
    ウィジェット単体への`setStyleSheet`では効かない指定（ptで指定するfont-size等）もここなら効く。
    """

    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            data_dir: このプラグイン専用のデータ保存先ディレクトリ。プラグインごとに分離されており、
                他のプラグインのデータと混ざることはない。存在しない場合は呼び出し側では作成されない
                ため、保存時に必要なら`data_dir.mkdir(parents=True, exist_ok=True)`を行うこと。
        """
        super().__init__(parent)
        self._data_dir = data_dir

    # ====================
    # Public
    # ====================
    @property
    def data_dir(self) -> Path:
        """このプラグイン専用のデータ保存先ディレクトリ。"""
        return self._data_dir

    def flush_pending_changes(self) -> None:
        """保留中の変更（自動保存の待機中の編集内容など）があれば、即座に永続化する。

        本体は、プラグインの無効化・再読み込みでこのウィジェットを破棄する直前と、アプリの終了時に
        呼び出す。一定時間後にまとめて保存するような遅延保存を行うプラグインは、これを
        オーバーライドして保留中の内容を書き出すこと（しないと破棄・終了と同時に失われる）。
        プラグイン側で`aboutToQuit`に保存処理を接続する必要はない。既定では何もしない。
        """
