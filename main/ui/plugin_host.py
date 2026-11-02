"""有効化されたプラグインをタブとしてまとめて表示するホストウィジェット。
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QLabel, QLayout, QTabBar, QTabWidget, QVBoxLayout, QWidget

from main.core.plugin import EdgeManagerPlugin
from main.core.plugin_loader import DiscoveredPlugin
from main.core.plugin_manager import PluginManager
from main.ui.theme import is_valid_plugin_stylesheet, set_plugin_stylesheets

logger = logging.getLogger(__name__)

_EMPTY_MESSAGE = (
    "有効なプラグインがありません。\nトレイメニューの「プラグイン」から有効化してください。\n"
    "一覧に無い場合は「Option」→「追加のプラグインフォルダ」でフォルダを登録してください。"
)
_MAX_SHORTCUT_TABS = 9
"""Ctrl+1〜Ctrl+9でタブ切り替えできる最大タブ数。"""


class PluginHostWidget(QWidget):
    """有効化中の各プラグインウィジェットをタブとして並べる。プラグインが1つもない場合は案内文を表示する。

    プラグインの有効化状態が変わった場合は`sync_tabs()`で差分だけを反映し、有効なまま残る
    プラグインのウィジェットは作り直さない（編集中の内容や選択中のタブを失わないため）。

    タブはCtrl+1〜Ctrl+9（先頭から9個まで）でも切り替えられる。また、タブ見出しをドラッグして
    プラグイン同士の表示順を入れ替えられ、その並び順はプラグインマネージャー経由で永続化される。
    開いているタブも永続化され、次回起動時やプラグインの再読み込み後に同じタブを開き直す。

    `set_corner_widget`で渡されたウィジェット（EdgePanelのピンボタン）はタブバー右隣の角に置く。
    タブが溢れたときのスクロールボタン（< >）と重ならないよう、QTabWidget側に場所を確保させるため。
    """

    plugins_failed = Signal(list)
    """読み込み・生成に失敗したプラグインがあったときに、その名前の一覧を伴って発火する。

    読み込めなかったものはフォルダ名（探索するフォルダ自体を読めなかった場合はそのパス）、
    生成に失敗したものは表示名になる（詳細はログに記録済み）。
    """

    def __init__(self, plugin_manager: PluginManager, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            plugin_manager: 有効化されたプラグインのウィジェットを生成するマネージャ。
        """
        super().__init__(parent)
        self._plugin_manager = plugin_manager
        self._tab_shortcuts: list[QShortcut] = []
        self._corner_widget: QWidget | None = None
        self._tabs: QTabWidget | None = None
        """現在表示中のタブ。有効なプラグインが1つもない（案内文を表示中の）場合はNone。"""
        self._empty_label: QLabel | None = None
        """有効なプラグインが1つもない場合に表示する案内文。タブを表示中はNone。"""
        self._sync_generation = 0
        """`sync_tabs()`が呼ばれる度に増える世代番号。1件ずつ遅延生成している途中で
        もう一度`sync_tabs()`が呼ばれた場合に、古い世代の生成コールバックを
        無効化するために使う。"""
        self._pending_failures: list[str] = list(plugin_manager.load_failures)
        """まだ`plugins_failed`で通知していない、失敗したプラグインの名前。"""
        self._suppress_current_tab_saving = False
        """Trueの間は、開いているタブが変わっても保存しない。タブを1件ずつ生成・挿入している
        途中では、最初に挿入されたタブが自動的に選択されるため、それで保存済みの値を
        上書きしてしまわないようにする。"""

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        # QVBoxLayoutの既定(SetDefaultConstraint)は、内部レイアウトの計算結果を
        # このウィジェット自身のminimumSize()として強制する。個々のプラグインの
        # 要求サイズがそのままEdgePanel(edge_manager全体の表示パネル)まで伝播しないよう
        # (`minimumSizeHint`のオーバーライドと対で)ここで伝播を断つ。
        self._layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._flush_all_plugins)

        self._apply_plugin_stylesheets()
        self.sync_tabs()

    # ====================
    # Override
    # ====================
    def minimumSizeHint(self) -> QSize:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """個々のプラグインが要求する最小サイズを、そのままパネル全体に強制しない。

        `QTabWidget`は非アクティブなタブのページも含めた最大サイズを要求するため、
        1つのプラグインが大きな最小サイズを持つと、そのプラグインを開いていなくても
        パネル全体（EdgePanel）が縮められなくなってしまう。プラグイン側は内部の
        QSplitter等で自然に詰まるだけで破綻しないことを前提に、小さい値を返す。
        """
        return QSize(0, 0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """個々のプラグインの幅依存の高さ要求（height-for-width）を伝播しない。

        `minimumSizeHint`とは別系統のQtのサイズ交渉APIで、これもネイティブ
        ウィンドウの最小/最大サイズヒントに伝わる（例えばWindowsでは
        `WM_GETMINMAXINFO`相当）。幅の狭い折り返しレイアウトを持つプラグインが
        あると、そのプラグインを開いた（アクティブにした）ときだけパネル全体
        （EdgePanel）の高さが不必要に強制され、タスクバーに被るなどの症状が
        起こり得る。個々のプラグインは内部のQSplitter等で自然に詰まるだけで
        破綻しないことを前提に、幅依存の高さ要求ごと無効化する。
        """
        return False

    def heightForWidth(self, width: int) -> int:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """`hasHeightForWidth`をFalseにしたことと対になる。幅依存の高さ要求なし。"""
        return -1

    # ====================
    # Public
    # ====================
    def set_corner_widget(self, widget: QWidget | None) -> None:
        """タブバー右隣の角に置くウィジェットを設定する（Noneで取り外す）。

        タブの差分反映（`sync_tabs()`）をまたいでも破棄されず、新しいタブにも引き継がれる。
        取り外したウィジェットの後始末（付け替え先の決定）は、取り外した側が行う。
        """
        if self._tabs is not None:
            self._tabs.setCornerWidget(None, Qt.Corner.TopRightCorner)
        elif self._corner_widget is not None:
            self._layout.removeWidget(self._corner_widget)
        self._corner_widget = widget
        self._install_corner_widget()

    def sync_tabs(self) -> None:
        """プラグインの有効化状態の変更を、差分だけタブへ反映する。

        有効なまま残るプラグインのウィジェットは作り直さないため、編集中の内容・選択中のタブ・
        Undo履歴などはそのまま保たれる。無効化されたプラグインは、保留中の変更を
        `flush_pending_changes()`で書き出させてから破棄する。新たに有効化されたプラグインは、
        本体（トレイアイコン等）の起動を遅らせないよう、ここで一度に生成せずイベントループ上で
        1件ずつ順番に生成し、並び順どおりの位置へ挿入する（`_construct_next_plugin`）。
        """
        # 生成途中でもう一度呼ばれた場合に、古い世代の生成コールバックを無効化する。
        # 生成されないまま取り残されたプラグインは、この呼び出しで改めて生成対象になる。
        self._sync_generation += 1
        generation = self._sync_generation
        self._clear_tab_shortcuts()

        plugin_ids = self._plugin_manager.tab_order()
        if not plugin_ids:
            self._show_empty_label()
            # 起動直後は受け取り側がまだ接続していないため、イベントループに戻ってから通知する。
            QTimer.singleShot(0, self._report_failures)
            return

        self._suppress_current_tab_saving = True

        tabs = self._ensure_tabs()
        self._remove_tabs_except(tabs, set(plugin_ids))
        existing_ids = set(self._tab_plugin_ids(tabs))
        missing_ids = [plugin_id for plugin_id in plugin_ids if plugin_id not in existing_ids]
        discovered_plugins = self._plugin_manager.discovered_plugins

        QTimer.singleShot(
            0,
            lambda: self._construct_next_plugin(generation, tabs, discovered_plugins, plugin_ids, missing_ids, 0),
        )

    def reload_plugins(self) -> None:
        """プラグインを探索し直し、有効なプラグインのタブをすべて作り直す。

        アプリを再起動せずに、プラグインのファイルの追加・更新を反映するために使う。既存の
        タブは古いクラスのままなので、保留中の変更を書き出させてから破棄する。
        """
        if self._tabs is not None:
            # 片付けの途中で選択中のタブが移っても、開いていたタブの記録を上書きしない。
            self._suppress_current_tab_saving = True
            self._remove_tabs_except(self._tabs, set())
        self._plugin_manager.reload()
        self._pending_failures.extend(self._plugin_manager.load_failures)
        self._apply_plugin_stylesheets()
        self.sync_tabs()

    # ====================
    # Private
    # ====================
    def _apply_plugin_stylesheets(self) -> None:
        """発見済みの各プラグインが持つスタイルシート（`EdgeManagerPlugin.STYLESHEET`）を適用する。

        タブを生成する前に適用しておき、生成直後から正しい見た目で表示されるようにする。
        書き損じのあるスタイルシートは、本体や他のプラグインの見た目まで崩さないよう、ログに
        記録して適用しない。
        """
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return
        stylesheets: list[str] = []
        for plugin_id, discovered in self._plugin_manager.discovered_plugins.items():
            stylesheet = discovered.plugin_class.STYLESHEET
            if not stylesheet:
                continue
            if not is_valid_plugin_stylesheet(stylesheet):
                logger.warning(f"プラグインのSTYLESHEETに書き損じ（波括弧の対応等）があるため適用しません: {plugin_id}")
                continue
            stylesheets.append(stylesheet)
        set_plugin_stylesheets(app, stylesheets)

    def _install_corner_widget(self) -> None:
        """角のウィジェットを、タブがあればタブバーの右隣に、なければ案内文の上の右端に置く。"""
        widget = self._corner_widget
        if widget is None:
            return
        if self._tabs is not None:
            self._tabs.setCornerWidget(widget, Qt.Corner.TopRightCorner)
        else:
            self._layout.insertWidget(0, widget, 0, Qt.AlignmentFlag.AlignRight)
        widget.show()

    def _show_empty_label(self) -> None:
        """タブを片付けて、有効なプラグインがない旨の案内文に切り替える。"""
        if self._empty_label is not None:
            return
        if self._tabs is not None:
            self._remove_tabs_except(self._tabs, set())
            # 角のウィジェットは古いタブと一緒に破棄されないよう、先に自分の子へ付け替えて退避する。
            if self._corner_widget is not None:
                self._tabs.setCornerWidget(None, Qt.Corner.TopRightCorner)
                self._corner_widget.setParent(self)
            self._discard_widget(self._tabs)
            self._tabs = None

        self._suppress_current_tab_saving = False
        self._empty_label = self._build_empty_label()
        self._layout.addWidget(self._empty_label)
        self._install_corner_widget()

    def _ensure_tabs(self) -> QTabWidget:
        """タブを表示中ならそれを返し、案内文を表示中なら空のタブに切り替えて返す。"""
        if self._tabs is not None:
            return self._tabs
        if self._empty_label is not None:
            if self._corner_widget is not None:
                self._layout.removeWidget(self._corner_widget)
            self._discard_widget(self._empty_label)
            self._empty_label = None

        tabs = QTabWidget()
        tabs.setMovable(True)
        tab_bar = tabs.tabBar()
        tab_bar.tabMoved.connect(lambda *_args: self._on_tabs_reordered(tab_bar))
        tabs.currentChanged.connect(lambda index: self._on_current_tab_changed(tabs, index))
        self._layout.addWidget(tabs)
        self._tabs = tabs
        self._install_corner_widget()
        return tabs

    def _remove_tabs_except(self, tabs: QTabWidget, keep_ids: set[str]) -> None:
        """`keep_ids`に含まれないプラグインのタブを取り除き、そのウィジェットを破棄する。"""
        for index in reversed(range(tabs.count())):
            if str(tabs.tabBar().tabData(index)) in keep_ids:
                continue
            widget = tabs.widget(index)
            tabs.removeTab(index)
            self._dispose_plugin_widget(widget)

    def _dispose_plugin_widget(self, widget: QWidget) -> None:
        """プラグインに保留中の変更を書き出させてから、ウィジェットを破棄する。"""
        self._flush_plugin(widget)
        self._discard_widget(widget)

    def _flush_all_plugins(self) -> None:
        """アプリの終了時に、表示中のすべてのプラグインへ保留中の変更を書き出させる。"""
        if self._tabs is None:
            return
        for index in range(self._tabs.count()):
            self._flush_plugin(self._tabs.widget(index))

    def _flush_plugin(self, widget: QWidget) -> None:
        """プラグインのウィジェットであれば、保留中の変更を書き出させる。"""
        if not isinstance(widget, EdgeManagerPlugin):
            return
        try:
            widget.flush_pending_changes()
        except Exception:
            # プラグイン側のコードは任意の例外を送出しうるため、他のプラグインの保存を止めないよう広く捕捉する
            logger.exception(f"プラグインの保留中の変更の保存に失敗しました: {type(widget).__name__}")

    def _discard_widget(self, widget: QWidget) -> None:
        """ウィジェットを即座に親子関係から切り離し、破棄を予約する。

        `deleteLater`だけだと実際の破棄がイベントループ後になり、直後に`findChild`しても
        見つかってしまう（レイアウトやタブからの除去だけでは親子関係は変わらないため）。
        """
        widget.setParent(None)
        widget.deleteLater()

    def _construct_next_plugin(
        self,
        generation: int,
        tabs: QTabWidget,
        discovered_plugins: dict[str, DiscoveredPlugin],
        plugin_ids: list[str],
        missing_ids: list[str],
        index: int,
    ) -> None:
        """`missing_ids[index]`のウィジェットを1件だけ生成してタブに挿入し、次の1件を予約する。

        `generation`が現在の世代と一致しない場合は、この呼び出しの後で別の`sync_tabs()`が
        実行された（＝生成対象や`tabs`自体が変わっている）ということなので、何もせず中断する。

        Args:
            plugin_ids: 有効化されたプラグイン全体の並び順。挿入位置の決定に使う。
            missing_ids: `plugin_ids`のうち、まだタブが存在せず生成が必要なもの。
        """
        if generation != self._sync_generation:
            return
        if index >= len(missing_ids):
            self._restore_current_tab(tabs)
            # 全件生成が終わった時点のタブ数を基準にショートカットを割り当てる。
            self._setup_tab_shortcuts(tabs)
            self._report_failures()
            return

        plugin_id = missing_ids[index]
        widget = self._plugin_manager.create_widget(plugin_id)
        if widget is None:
            self._pending_failures.append(discovered_plugins[plugin_id].plugin_class.DISPLAY_NAME)
        else:
            position = self._insert_position(tabs, plugin_ids, plugin_id)
            tab_index = tabs.insertTab(position, widget, discovered_plugins[plugin_id].plugin_class.DISPLAY_NAME)
            tabs.tabBar().setTabData(tab_index, plugin_id)

        QTimer.singleShot(
            0,
            lambda: self._construct_next_plugin(
                generation, tabs, discovered_plugins, plugin_ids, missing_ids, index + 1
            ),
        )

    def _insert_position(self, tabs: QTabWidget, plugin_ids: list[str], plugin_id: str) -> int:
        """`plugin_id`のタブを、`plugin_ids`の並び順どおりになるよう挿入すべき位置を返す。"""
        preceding_ids = set(plugin_ids[: plugin_ids.index(plugin_id)])
        return sum(1 for existing_id in self._tab_plugin_ids(tabs) if existing_id in preceding_ids)

    def _tab_plugin_ids(self, tabs: QTabWidget) -> list[str]:
        """タブに表示中のプラグインIDを、タブの並び順で返す。"""
        tab_bar = tabs.tabBar()
        return [str(tab_bar.tabData(index)) for index in range(tab_bar.count())]

    def _report_failures(self) -> None:
        """読み込み・生成に失敗したプラグインがあれば、`plugins_failed`で通知する。"""
        if not self._pending_failures:
            return
        failures = list(dict.fromkeys(self._pending_failures))
        self._pending_failures = []
        self.plugins_failed.emit(failures)

    def _restore_current_tab(self, tabs: QTabWidget) -> None:
        """前回開いていたタブを開き直し、以降のタブの切り替えを保存するようにする。

        前回開いていたプラグインが無効化されている等で見つからない場合は、その時点で開いている
        タブをそのまま保存する。
        """
        saved_id = self._plugin_manager.current_plugin_id()
        plugin_ids = self._tab_plugin_ids(tabs)
        if saved_id in plugin_ids:
            tabs.setCurrentIndex(plugin_ids.index(saved_id))
        self._suppress_current_tab_saving = False
        self._on_current_tab_changed(tabs, tabs.currentIndex())

    def _on_current_tab_changed(self, tabs: QTabWidget, index: int) -> None:
        """開いているタブが変わったら、そのプラグインIDを保存する。"""
        if self._suppress_current_tab_saving or index < 0:
            return
        self._plugin_manager.set_current_plugin_id(str(tabs.tabBar().tabData(index)))

    def _on_tabs_reordered(self, tab_bar: QTabBar) -> None:
        """タブをドラッグで並べ替えた結果を、プラグインマネージャー経由で永続化する。"""
        new_order = [str(tab_bar.tabData(index)) for index in range(tab_bar.count())]
        self._plugin_manager.set_tab_order(new_order)

    def _build_empty_label(self) -> QLabel:
        """有効なプラグインが1つもない場合に表示する案内ラベルを作る。"""
        label = QLabel(_EMPTY_MESSAGE)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        label.setProperty("dim", True)
        return label

    def _setup_tab_shortcuts(self, tabs: QTabWidget) -> None:
        """Ctrl+1〜Ctrl+9（先頭から9個まで）にタブ切り替えを割り当てる。"""
        for index in range(min(tabs.count(), _MAX_SHORTCUT_TABS)):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index + 1}"), self)
            shortcut.activated.connect(lambda i=index: tabs.setCurrentIndex(i))
            self._tab_shortcuts.append(shortcut)

    def _clear_tab_shortcuts(self) -> None:
        """前回のタブ切り替えショートカットを破棄する。

        deleteLaterだけでは実際の破棄がイベントループ後になり、直後にfindChildrenしても
        見つかってしまうため、setParentで即座に親子関係を切ってから破棄予約する。
        """
        for shortcut in self._tab_shortcuts:
            shortcut.setParent(None)
            shortcut.deleteLater()
        self._tab_shortcuts = []
