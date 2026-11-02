"""プラグインフォルダを動的に読み込むローダー。

社内の`dfPysideLib.dock.DockPluginLoader`と同様に、指定フォルダ配下の各サブフォルダを
1プラグインとして扱い、決められたファイル名（`PLUGIN_WIDGET_FILE`）から
`EdgeManagerPlugin`を継承したクラスを動的にインポートする。
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import logging
from pathlib import Path
import sys
from types import ModuleType

from core.plugin import EdgeManagerPlugin

logger = logging.getLogger(__name__)

PLUGIN_WIDGET_FILE = "plugin_widget.py"
"""各プラグインフォルダの直下に置く、プラグイン本体を定義するファイル名。"""

_IMPORT_NAMESPACE_FORMAT = "edge_manager_plugin__{name}"


@dataclass
class DiscoveredPlugin:
    """探索で見つかった1プラグイン分の情報。"""

    plugin_id: str
    plugin_class: type[EdgeManagerPlugin]
    path: Path


@dataclass
class PluginLoadFailure:
    """探索中に読み込めなかった1プラグイン分の情報。

    プラグインを探索するフォルダ自体を読めなかった場合は、`plugin_id`・`path`ともにそのフォルダを指す。
    """

    plugin_id: str
    path: Path


class PluginLoader:
    """指定フォルダ配下のサブフォルダから`EdgeManagerPlugin`を継承したクラスを読み込む。"""

    def __init__(self, plugin_dirs: list[Path]) -> None:
        """初期化。

        Args:
            plugin_dirs: プラグインを探索するフォルダのリスト。後ろにあるフォルダほど優先される
                （同名のプラグインIDが複数フォルダに存在する場合、後勝ちで上書きされる）。
        """
        self._plugin_dirs = plugin_dirs
        self._failures: list[PluginLoadFailure] = []

    # ====================
    # Public
    # ====================
    @property
    def failures(self) -> list[PluginLoadFailure]:
        """直前の`discover()`で読み込めなかったプラグインの一覧（詳細はログに記録済み）。"""
        return list(self._failures)

    def discover(self) -> dict[str, DiscoveredPlugin]:
        """プラグインを探索し、`{プラグインID: DiscoveredPlugin}`の辞書を返す。

        読み込みに失敗したプラグインはログに記録した上でスキップし、他のプラグインの探索は続行する。
        """
        self._failures = []
        discovered: dict[str, DiscoveredPlugin] = {}
        for plugin_dir in self._plugin_dirs:
            for sub_dir in self._list_plugin_dir(plugin_dir):
                plugin = self._load_one(sub_dir)
                if plugin is not None:
                    discovered[plugin.plugin_id] = plugin
        return discovered

    # ====================
    # Private
    # ====================
    def _list_plugin_dir(self, plugin_dir: Path) -> list[Path]:
        """プラグインを探索するフォルダの直下にある項目を、名前順に返す。

        存在しないフォルダは空として扱う。アクセス権が無い等で一覧を取得できない場合は、そのフォルダを
        読み込み失敗として記録したうえで空として扱う（ユーザーが追加で登録したフォルダが読めなくなっても、
        他のフォルダのプラグインの読み込みや、本体の起動は止めないため）。
        """
        try:
            if not plugin_dir.is_dir():
                return []
            return sorted(plugin_dir.iterdir())
        except OSError:
            logger.exception(f"プラグインフォルダを読み込めませんでした: {plugin_dir}")
            self._failures.append(PluginLoadFailure(plugin_id=str(plugin_dir), path=plugin_dir))
            return []

    def _load_one(self, sub_dir: Path) -> DiscoveredPlugin | None:
        """1プラグインフォルダを読み込む。失敗した場合はログに記録して`None`を返す。"""
        if not sub_dir.is_dir():
            return None
        widget_path = sub_dir / PLUGIN_WIDGET_FILE
        if not widget_path.is_file():
            return None

        try:
            plugin_class = self._load_plugin_class(widget_path, sub_dir.name)
        except Exception:
            # プラグイン側のコードは任意の例外を送出しうるため、1件の失敗で探索全体を止めないよう広く捕捉する
            logger.exception(f"プラグインの読み込みに失敗しました: {sub_dir}")
            self._failures.append(PluginLoadFailure(plugin_id=sub_dir.name, path=widget_path))
            return None

        if plugin_class is None:
            logger.warning(f"EdgeManagerPluginを継承したクラスが見つかりません: {widget_path}")
            self._failures.append(PluginLoadFailure(plugin_id=sub_dir.name, path=widget_path))
            return None

        return DiscoveredPlugin(plugin_id=sub_dir.name, plugin_class=plugin_class, path=widget_path)

    def _load_plugin_class(self, path: Path, name: str) -> type[EdgeManagerPlugin] | None:
        """プラグインファイルをモジュールとしてインポートし、プラグインクラスを取り出す。"""
        namespace = _IMPORT_NAMESPACE_FORMAT.format(name=name)
        self._forget_modules(namespace)

        # プラグインフォルダ内で相対インポート（`from .models import ...`等）を使えるよう、
        # 先に__init__.pyをパッケージとして登録する。
        init_path = path.parent / "__init__.py"
        if init_path.is_file():
            self._import_module_from_path(namespace, init_path, package_dir=path.parent)

        module = self._import_module_from_path(f"{namespace}.{path.stem}", path)
        return self._extract_plugin_class(module)

    def _forget_modules(self, namespace: str) -> None:
        """`namespace`自身とその配下のモジュールを`sys.modules`から取り除く。

        同じプラグインIDが複数のフォルダにある場合（既定のフォルダのプラグインを追加のフォルダの
        プラグインで上書きする場合など）、先に読み込んだ側のサブモジュール（`{namespace}.models`等）が
        残っていると、後から読み込む側の`from .models import ...`がそれを使い回してしまう。
        """
        prefix = f"{namespace}."
        for module_name in [name for name in sys.modules if name == namespace or name.startswith(prefix)]:
            del sys.modules[module_name]

    def _import_module_from_path(self, namespace: str, path: Path, package_dir: Path | None = None) -> ModuleType:
        """指定パスのファイルを、指定した名前のモジュールとしてインポートする。

        Args:
            namespace: `sys.modules`に登録するモジュール名。
            path: インポートするファイルのパス。
            package_dir: 指定した場合は`path`（`__init__.py`）をこのフォルダのパッケージとして
                インポートする。`submodule_search_locations`を指定することで、生成されるモジュールに
                `__path__`が設定され、配下のファイル（models.py等）への相対インポートが解決できるようになる。

        Raises:
            ImportError: モジュールの読み込み仕様を作成できない場合。
        """
        search_locations = [str(package_dir)] if package_dir is not None else None
        spec = importlib.util.spec_from_file_location(namespace, path, submodule_search_locations=search_locations)
        if spec is None or spec.loader is None:
            raise ImportError(f"モジュールを読み込めません: {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[namespace] = module
        spec.loader.exec_module(module)
        return module

    def _extract_plugin_class(self, module: ModuleType) -> type[EdgeManagerPlugin] | None:
        """モジュールの中から`EdgeManagerPlugin`を継承しているクラスを取り出す。

        複数見つかった場合は、最も継承関係の深いものを選ぶ（インポート文で持ち込まれた
        基底クラス自体を誤検出しないようにするため）。
        """
        classes = [
            obj
            for obj in vars(module).values()
            if isinstance(obj, type) and issubclass(obj, EdgeManagerPlugin) and obj is not EdgeManagerPlugin
        ]
        if not classes:
            return None
        classes.sort(key=lambda cls: len(cls.mro()))
        return classes[-1]
