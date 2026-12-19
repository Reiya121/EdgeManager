"""プラグインの探索・有効状態の永続化・ウィジェット生成をまとめて扱うマネージャ。
"""

from __future__ import annotations

import logging
from pathlib import Path

from main.core.plugin import EdgeManagerPlugin
from main.core.plugin_loader import DiscoveredPlugin, PluginLoader
from main.core.repository import PluginSettingsRepository

logger = logging.getLogger(__name__)


class PluginManager:
    """プラグインの一覧管理と、有効化されたプラグインのウィジェット生成を行う。"""

    def __init__(
        self,
        plugin_dirs: list[Path],
        data_dir: Path,
        settings_repository: PluginSettingsRepository,
    ) -> None:
        """初期化。

        Args:
            plugin_dirs: 既定でプラグインを探索するフォルダのリスト。ユーザーが追加で登録したフォルダ
                （`extra_plugin_dirs`）は、これらの後ろに続けて探索する（同名のプラグインIDは後勝ち）。
            data_dir: アプリのデータ保存先ディレクトリ。プラグインごとのデータ置き場もこの配下に作る。
            settings_repository: 有効化されたプラグインIDの一覧・タブの並び順・最後に開いていたタブ・
                追加のプラグインフォルダを永続化するリポジトリ。
        """
        self._plugin_dirs = plugin_dirs
        self._data_dir = data_dir
        self._settings_repository = settings_repository
        self._extra_plugin_dirs: list[Path] = []
        self._discovered: dict[str, DiscoveredPlugin] = {}
        self._enabled_ids: set[str] = set()
        self._tab_order: list[str] = []
        self._load_failures: list[str] = []
        self.reload()

    # ====================
    # Public
    # ====================
    @property
    def discovered_plugins(self) -> dict[str, DiscoveredPlugin]:
        """発見できたプラグインの一覧を、表示順（ORDER_PRIORITY, プラグインID順）に並べて返す。"""
        return dict(
            sorted(
                self._discovered.items(),
                key=lambda item: (item[1].plugin_class.ORDER_PRIORITY, item[0]),
            )
        )

    def reload(self) -> None:
        """プラグインを探索し直し、保存済みの有効状態・タブの並び順を読み込み直す。

        アプリを再起動せずに、プラグインのファイルの追加・更新や、追加のプラグインフォルダの登録・
        解除を反映するために使う。既に生成済みのウィジェットは古いクラスのまま残るため、呼び出し側で
        破棄して作り直すこと。
        """
        self._extra_plugin_dirs = self._settings_repository.load_extra_plugin_dirs()
        loader = PluginLoader(self._plugin_dirs + self._extra_plugin_dirs)
        self._discovered = loader.discover()
        self._load_failures = list(dict.fromkeys(failure.plugin_id for failure in loader.failures))
        # 今回見つからなかったプラグインの有効状態・並び順も保持する。ネットワーク上のフォルダに
        # 繋がらない等で一時的に見つからないだけの場合に、他の設定の保存と一緒に消してしまわないため。
        self._enabled_ids = set(self._settings_repository.load_enabled())
        self._tab_order = list(dict.fromkeys(self._settings_repository.load_tab_order()))

    @property
    def load_failures(self) -> list[str]:
        """直前の探索（起動時・`reload()`）で読み込めなかったプラグインのID（フォルダ名）の一覧。

        プラグインを探索するフォルダ自体を読めなかった場合は、そのフォルダのパスが入る。
        """
        return list(self._load_failures)

    @property
    def extra_plugin_dirs(self) -> list[Path]:
        """ユーザーが追加で登録したプラグインフォルダの一覧（登録順）。"""
        return list(self._extra_plugin_dirs)

    @property
    def plugin_dirs(self) -> list[Path]:
        """既定と追加登録分を合わせた、現在のプラグイン探索フォルダ一覧。"""
        return list(dict.fromkeys([*self._plugin_dirs, *self._extra_plugin_dirs]))

    def add_extra_plugin_dir(self, plugin_dir: Path) -> bool:
        """プラグインを探索するフォルダを追加で登録し、永続化する。

        登録しただけでは探索し直さないため、呼び出し側で`reload()`（UIからは
        `PluginHostWidget.reload_plugins()`）を呼んで反映すること。

        Returns:
            登録した場合はTrue。既定の探索フォルダ・登録済みのフォルダと同じ場合は登録せずFalse。
        """
        if plugin_dir in self._plugin_dirs or plugin_dir in self._extra_plugin_dirs:
            return False
        self._extra_plugin_dirs.append(plugin_dir)
        self._settings_repository.save_extra_plugin_dirs(self._extra_plugin_dirs)
        return True

    def remove_extra_plugin_dir(self, plugin_dir: Path) -> None:
        """追加で登録したプラグインフォルダの登録を解除し、永続化する。未登録のフォルダは無視する。

        `add_extra_plugin_dir()`と同じく、反映するには呼び出し側で`reload()`を呼ぶこと。
        """
        if plugin_dir not in self._extra_plugin_dirs:
            return
        self._extra_plugin_dirs.remove(plugin_dir)
        self._settings_repository.save_extra_plugin_dirs(self._extra_plugin_dirs)

    def is_enabled(self, plugin_id: str) -> bool:
        """指定プラグインが有効化されているかどうか。見つかっていないプラグインは常に`False`。"""
        return plugin_id in self._discovered and plugin_id in self._enabled_ids

    def set_enabled(self, plugin_id: str, enabled: bool) -> None:
        """プラグインの有効/無効を切り替え、永続化する。未知のプラグインIDは無視する。

        今回見つからなかったプラグインの有効状態は、変えずにそのまま保存する。
        """
        if plugin_id not in self._discovered:
            return
        if enabled:
            self._enabled_ids.add(plugin_id)
        else:
            self._enabled_ids.discard(plugin_id)
        self._settings_repository.save_enabled(sorted(self._enabled_ids))

    def plugin_versions_in(self, plugin_dir: Path) -> dict[str, str]:
        """指定した既定フォルダから読み込まれたプラグインのIDとバージョンを返す。

        追加登録された開発用・共有フォルダのプラグインを自動更新で上書きしないため、
        読み込み元が ``plugin_dir`` 直下のフォルダまたは ``.emplugin`` であるものだけを返す。
        """
        root = plugin_dir.resolve()
        versions: dict[str, str] = {}
        for plugin_id, discovered in self._discovered.items():
            archive_path = (root / f"{plugin_id}.emplugin").resolve()
            widget_path = (root / plugin_id / "plugin_widget.py").resolve()
            try:
                source_path = discovered.path.resolve()
            except OSError:
                continue
            if source_path not in (archive_path, widget_path):
                continue
            version = discovered.plugin_class.VERSION
            if isinstance(version, str):
                versions[plugin_id] = version
        return versions

    def tab_order(self) -> list[str]:
        """有効化されたプラグインを、表示すべき順序（タブの並び順）で返す。

        ユーザーがドラッグで並べ替えた順序を優先し、まだ並べ替えられていない
        （＝初めて有効化された）プラグインは、`discovered_plugins`の既定順で末尾に補う。
        """
        ordered = [plugin_id for plugin_id in self._tab_order if self.is_enabled(plugin_id)]
        ordered_set = set(ordered)
        remaining = [
            plugin_id
            for plugin_id in self.discovered_plugins
            if self.is_enabled(plugin_id) and plugin_id not in ordered_set
        ]
        return ordered + remaining

    def set_tab_order(self, plugin_ids: list[str]) -> None:
        """タブの並び順を保存する。未知のプラグインIDは無視する。

        `plugin_ids`は表示中のタブの並び順なので、表示されていないプラグイン（無効化中・今回見つから
        なかったもの）は、保存済みの位置をそのまま保ち、表示中のプラグイン同士の位置だけを入れ替える。
        """
        new_order = list(dict.fromkeys(plugin_id for plugin_id in plugin_ids if plugin_id in self._discovered))
        moved_ids = set(new_order)
        reordered = iter(new_order)
        merged = [next(reordered) if plugin_id in moved_ids else plugin_id for plugin_id in self._tab_order]
        # 保存済みの並び順に無かったもの（初めて並べ替えたもの）は末尾に続ける
        self._tab_order = merged + list(reordered)
        self._settings_repository.save_tab_order(self._tab_order)

    def current_plugin_id(self) -> str | None:
        """最後に開いていたタブのプラグインID。保存されていない場合は`None`。"""
        return self._settings_repository.load_current_plugin_id()

    def set_current_plugin_id(self, plugin_id: str) -> None:
        """開いているタブのプラグインIDを保存する（次回起動時・タブの作り直し後に同じタブを開くため）。"""
        if plugin_id == self.current_plugin_id():
            return
        self._settings_repository.save_current_plugin_id(plugin_id)

    def create_enabled_widgets(self) -> list[tuple[str, EdgeManagerPlugin]]:
        """有効化されたプラグインのウィジェットを、タブの並び順に生成して返す。

        ウィジェットは呼び出す度に新しく生成される。生成に失敗したプラグインはログに記録して
        スキップし、残りのプラグインの生成は続行する。
        """
        widgets: list[tuple[str, EdgeManagerPlugin]] = []
        for plugin_id in self.tab_order():
            widget = self.create_widget(plugin_id)
            if widget is not None:
                widgets.append((plugin_id, widget))
        return widgets

    def create_widget(self, plugin_id: str) -> EdgeManagerPlugin | None:
        """指定した1件のプラグインのウィジェットを生成する。

        呼び出す度に新しく生成される。`PluginHostWidget`が起動時に全プラグインを
        一度に生成せず、1件ずつ遅延生成するために使う。生成に失敗した場合は
        ログに記録して`None`を返す。未知のプラグインIDの場合も`None`を返す。
        """
        discovered = self._discovered.get(plugin_id)
        if discovered is None:
            return None
        try:
            return discovered.plugin_class(self._plugin_data_dir(plugin_id))
        except Exception:
            logger.exception(f"プラグインの生成に失敗しました: {plugin_id}")
            return None

    # ====================
    # Private
    # ====================
    def _plugin_data_dir(self, plugin_id: str) -> Path:
        """プラグインごとに分離されたデータ保存先ディレクトリを返す。"""
        return self._data_dir / "plugins" / plugin_id
