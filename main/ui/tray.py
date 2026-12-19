"""タスクトレイに常駐し、エッジ自動表示の一時停止・表示位置・プラグインの有効化を操作するメニューを提供する。
"""

from __future__ import annotations

from collections.abc import Callable
import logging
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from main.core.autostart import AutostartRegistration
from main.core.models import Edge
from main.core.paths import get_log_dir, get_user_plugins_dir
from main.core.plugin_loader import PLUGIN_WIDGET_FILE
from main.core.plugin_manager import PluginManager
from main.core.plugin_updater import GitHubPluginUpdater, PluginUpdateResult, PluginUpdateStatus
from main.core.repository import EdgeModeSettingsRepository
from main.core.release_updater import GitHubReleaseUpdater, ReleaseUpdateResult, ReleaseUpdateStatus
from main.core.version import APP_VERSION
from main.ui.edge_display_controller import EdgeAutoHideController
from main.ui.plugin_host import PluginHostWidget
from main.ui.plugin_manager_dialog import PluginManagerDialog
from main.ui.settings_dialog import SettingsDialog
from main.ui.tray_icon_backend import create_tray_icon_backend

logger = logging.getLogger(__name__)

_APP_NAME = f"Edge Manager v{APP_VERSION}"
_EDGE_LABELS: tuple[tuple[Edge, str], ...] = (
    ("top", "上端"),
    ("left", "左端"),
    ("right", "右端"),
)
_PAUSED_ICON_SIZE = 64
_TOOLTIP_PAUSED = f"{_APP_NAME}（停止中）"
_ALREADY_RUNNING_MESSAGE = "既に起動しています。トレイアイコンのメニューから操作してください。"
_RELOADED_MESSAGE_FORMAT = "プラグインを再読み込みしました（{count}件）。"
_PLUGIN_FAILED_MESSAGE_FORMAT = "次のプラグインを読み込めませんでした: {names}\n詳細はログを確認してください: {log_dir}"
_AUTOSTART_FAILED_MESSAGE = "スタートアップ登録を変更できませんでした。詳細はログを確認してください。"
_HOTKEY_FAILED_MESSAGE = "ショートカットを登録できませんでした。他のアプリで使われていないキーを指定してください。"
_UPDATE_READY_MESSAGE = "新しいバージョン {version} をダウンロードしました。\n今すぐ再起動して適用しますか？"
_NO_PLUGIN_FOUND_LABEL = "プラグインが見つかりません（Option →「追加のプラグインフォルダ」で登録）"
"""探索したフォルダにプラグインが1つも無い場合に「プラグイン」メニューへ表示する案内。

本体は自分の場所を基準にしたフォルダを自動では探索しないため、初回はここからフォルダの登録へ誘導する。
"""
_SELECT_PLUGIN_DIR_CAPTION = "プラグインを入れたフォルダを選択"
_PLUGIN_DIR_ALREADY_REGISTERED_MESSAGE = "このフォルダは既にプラグインの読み込み先に登録されています。"
_PLUGIN_DIR_IS_PLUGIN_MESSAGE_FORMAT = (
    "選択したフォルダはプラグイン本体（{file_name}があるフォルダ）です。\n"
    "プラグインのフォルダを入れた、1つ上のフォルダを選択してください。"
)


def _set_checked_silently(action: QtGui.QAction, checked: bool) -> None:
    """`toggled`シグナルを発火させずにアクションのチェック状態を変更する（保存済み設定の表示反映用）。"""
    action.blockSignals(True)
    action.setChecked(checked)
    action.blockSignals(False)


def _build_paused_icon(icon: QtGui.QIcon) -> QtGui.QIcon:
    """停止中の状態を表す、グレーアウトしたアイコンを作る。"""
    pixmap = icon.pixmap(QtCore.QSize(_PAUSED_ICON_SIZE, _PAUSED_ICON_SIZE), QtGui.QIcon.Mode.Disabled)
    return QtGui.QIcon(pixmap)


def _defer_until_tray_menu_closed(callback: Callable[[], None]) -> None:
    """トレイメニューのアクション処理を抜けた後に、メニューを作り直す処理を実行する。"""
    QtCore.QTimer.singleShot(0, callback)


def _prepare_attention_dialog(dialog: QtWidgets.QMessageBox) -> None:
    """フルスクリーンの背後で待機状態にならない確認・結果ダイアログにする。"""
    dialog.setOption(QtWidgets.QMessageBox.Option.DontUseNativeDialog)
    dialog.setWindowModality(QtCore.Qt.WindowModality.ApplicationModal)
    dialog.setWindowFlags(
        dialog.windowFlags() | QtCore.Qt.WindowType.WindowStaysOnTopHint
    )


def _exec_attention_dialog(dialog: QtWidgets.QMessageBox) -> None:
    """最前面化を明示してダイアログを実行する。"""
    _prepare_attention_dialog(dialog)
    QtCore.QTimer.singleShot(0, dialog.raise_)
    QtCore.QTimer.singleShot(0, dialog.activateWindow)
    dialog.exec()


class _ReleaseUpdateThread(QtCore.QThread):
    """UI を止めずにReleaseの確認とダウンロードを行う。"""

    completed = QtCore.Signal(object)

    def __init__(self, updater: GitHubReleaseUpdater, parent: QtCore.QObject) -> None:
        super().__init__(parent)
        self._updater = updater

    def run(self) -> None:
        self.completed.emit(self._updater.check_and_download())


class _PluginUpdateThread(QtCore.QThread):
    """UIを止めずにプラグインのRelease確認・更新を行う。"""

    completed = QtCore.Signal(object)

    def __init__(
        self,
        updater: GitHubPluginUpdater,
        installed_versions: dict[str, str],
        parent: QtCore.QObject,
    ) -> None:
        super().__init__(parent)
        self._updater = updater
        self._installed_versions = installed_versions

    def run(self) -> None:
        self.completed.emit(self._updater.check_and_install(self._installed_versions))


class SystemTrayIcon(QtCore.QObject):
    """エッジ表示ウィジェットをタスクトレイに常駐させ、各種設定をメニューから操作できるようにする。

    このアプリにはエッジ自動表示のみが存在し、通常ウィンドウへ戻す手段は用意しない。
    トレイアイコンのクリック、またはメニューの「エッジ表示を有効化」で
    一時停止・再開ができる。停止中はアイコンをグレーアウトし、ツールチップにも状態を出す。

    通知領域へのアイコンの登録自体は`TrayIconBackend`に任せる（Windowsでは、同じ`pythonw.exe`から
    起動される他のツールと区別されるよう、`QSystemTrayIcon`ではなくWin32 APIで登録する）。
    """

    def __init__(
        self,
        icon: QtGui.QIcon,
        edge_mode_settings_repository: EdgeModeSettingsRepository,
        autostart: AutostartRegistration,
    ) -> None:
        """初期化。トレイアイコンだけをすぐに表示し、プラグインに依存する機能は`attach()`が
        呼ばれるまで無効のままにする。

        プラグインの探索・生成はデータ量やプラグイン数に応じて時間がかかりうるため、
        それを待たずにトレイアイコン自体の表示を済ませ、体感の起動時間を短くするための構成。

        Args:
            icon: トレイに表示するアイコン（エッジ表示が有効な状態のもの）。
            edge_mode_settings_repository: エッジ自動表示の設定を永続化するリポジトリ。
            autostart: 「スタートアップに登録」メニューで操作する自動起動の登録。
        """
        super().__init__()
        self._backend = create_tray_icon_backend(icon, self)
        self._active_icon = icon
        self._paused_icon = _build_paused_icon(icon)
        self._edge_mode_settings_repository = edge_mode_settings_repository
        self._autostart = autostart
        self._plugin_host: PluginHostWidget | None = None
        self._plugin_manager: PluginManager | None = None
        self._controller: EdgeAutoHideController | None = None
        self._release_updater: GitHubReleaseUpdater | None = None
        self._update_thread: _ReleaseUpdateThread | None = None
        self._manual_update_check = False
        self._plugin_updater: GitHubPluginUpdater | None = None
        self._plugin_update_thread: _PluginUpdateThread | None = None
        self._manual_plugin_update_check = False
        self._plugin_manager_dialog: PluginManagerDialog | None = None
        self._backend.set_tool_tip(_APP_NAME)

        # 通知領域の実装はメニューを所有しないため、ここで参照を保持し続ける。
        self._menu = QtWidgets.QMenu()
        menu = self._menu

        self._active_action = menu.addAction("エッジ表示を有効化")
        self._active_action.setCheckable(True)
        # attach()でプラグインの準備が整うまでは操作できないようにしておく。
        self._active_action.setEnabled(False)
        self._active_action.toggled.connect(self._on_active_toggled)

        edge_menu = menu.addMenu("表示位置")
        edge_group = QtGui.QActionGroup(edge_menu)
        edge_group.setExclusive(True)
        self._edge_actions: dict[Edge, QtGui.QAction] = {}
        for value, label in _EDGE_LABELS:
            action = edge_menu.addAction(label)
            action.setCheckable(True)
            action.toggled.connect(lambda checked, v=value: self._on_edge_selected(v, checked))
            edge_group.addAction(action)
            self._edge_actions[value] = action

        self._plugin_menu = menu.addMenu("プラグイン")
        self._show_plugin_menu_loading()

        option_menu = menu.addMenu("Option")
        self._settings_action = option_menu.addAction("設定...")
        self._settings_action.triggered.connect(self._open_settings_dialog)
        # attach()でプラグインの準備が整うまでは操作できないようにしておく。
        self._settings_action.setEnabled(False)
        option_menu.addSeparator()

        self._fullscreen_action = option_menu.addAction("フルスクリーン中は表示しない")
        self._fullscreen_action.setCheckable(True)
        self._fullscreen_action.setEnabled(False)
        self._fullscreen_action.toggled.connect(self._on_pause_in_fullscreen_toggled)

        self._restore_focus_action = option_menu.addAction("隠すときにフォーカスを元に戻す")
        self._restore_focus_action.setCheckable(True)
        self._restore_focus_action.setEnabled(False)
        self._restore_focus_action.toggled.connect(self._on_restore_focus_on_hide_toggled)

        self._autostart_action = option_menu.addAction("スタートアップに登録")
        self._autostart_action.setCheckable(True)
        self._autostart_action.setEnabled(autostart.is_available())
        _set_checked_silently(self._autostart_action, autostart.is_enabled())
        self._autostart_action.toggled.connect(self._on_autostart_toggled)

        self._update_action = option_menu.addAction("アップデートを確認")
        self._update_action.setEnabled(False)
        self._update_action.triggered.connect(lambda: self._start_release_update(manual=True))

        option_menu.addSeparator()
        self._plugin_dirs_menu = option_menu.addMenu("追加のプラグインフォルダ")
        # attach()でプラグインの準備が整うまでは操作できないようにしておく。
        self._plugin_dirs_menu.menuAction().setEnabled(False)

        menu.addSeparator()
        menu.addAction("終了", self._quit)
        self._backend.set_context_menu(menu)

        self._backend.activated.connect(self._on_activated)
        self._backend.show()

    # ====================
    # Public
    # ====================
    def attach(self, plugin_host: PluginHostWidget, plugin_manager: PluginManager) -> None:
        """プラグインの探索・生成が完了した後に呼び、本体機能を有効化する。

        コンストラクタの時点ではまだプラグインに依存する機能（エッジ自動表示・
        プラグインメニュー）を組み立てず、ここでまとめて有効化する。
        """
        self._plugin_host = plugin_host
        self._plugin_manager = plugin_manager
        plugin_host.plugins_failed.connect(self._on_plugins_failed)
        self._controller = EdgeAutoHideController(plugin_host, self._edge_mode_settings_repository)

        self._active_action.setEnabled(True)
        _set_checked_silently(self._active_action, self._controller.active)
        # QActionGroupは各アクションのシグナルで現在の選択を把握するため、ここはシグナルを止めずに
        # チェックする（止めるとグループが選択を把握できず、次に選んだ項目と両方にチェックが残る）。
        # 発火する`toggled`は現在と同じ端の`set_edge()`になるため、何も変わらない。
        self._edge_actions[self._controller.edge].setChecked(True)
        self._fullscreen_action.setEnabled(True)
        _set_checked_silently(self._fullscreen_action, self._controller.pause_in_fullscreen)
        self._restore_focus_action.setEnabled(True)
        _set_checked_silently(self._restore_focus_action, self._controller.restore_focus_on_hide)
        self._settings_action.setEnabled(True)
        self._plugin_dirs_menu.menuAction().setEnabled(True)

        if not self._controller.global_hotkey_registered:
            self._backend.show_message(_APP_NAME, _HOTKEY_FAILED_MESSAGE, warning=True)

        self._build_plugin_menu()
        self._build_plugin_dirs_menu()
        self._update_status_indicator()
        self._start_plugin_update(manual=False)

    def set_release_updater(self, updater: GitHubReleaseUpdater) -> None:
        """Release更新を有効化し、起動後に一度だけ自動確認する。"""
        self._release_updater = updater
        available = updater.is_available()
        self._update_action.setEnabled(available)
        if available:
            QtCore.QTimer.singleShot(1000, lambda: self._start_release_update(manual=False))

    def set_plugin_updater(self, updater: GitHubPluginUpdater) -> None:
        """プラグインのGitHub Release更新を有効化する。"""
        self._plugin_updater = updater
        if hasattr(self, "_plugin_manager_action"):
            self._plugin_manager_action.setEnabled(self._plugin_manager is not None)

    def show_already_running_message(self) -> None:
        """多重起動しようとした際に、既に起動中であることをトレイの通知で知らせる。"""
        self._backend.show_message(_APP_NAME, _ALREADY_RUNNING_MESSAGE)

    def hide(self) -> None:
        """通知領域からアイコンを取り除く。"""
        self._backend.hide()

    # ====================
    # Private
    # ====================
    def _update_status_indicator(self) -> None:
        """エッジ表示の有効/停止に合わせて、アイコンとツールチップを切り替える。"""
        active = self._controller is None or self._controller.active
        self._backend.set_icon(self._active_icon if active else self._paused_icon)
        self._backend.set_tool_tip(_APP_NAME if active else _TOOLTIP_PAUSED)

    def _show_plugin_menu_loading(self) -> None:
        """プラグインの準備が整うまでの間、「プラグイン」メニューに表示する案内。"""
        self._plugin_menu.clear()
        action = self._plugin_menu.addAction("読み込み中...")
        action.setEnabled(False)

    def _build_plugin_menu(self) -> None:
        """発見済みプラグインの一覧から、有効/無効を切り替えるチェック項目と再読み込みの項目を構築する。"""
        assert self._plugin_manager is not None
        self._plugin_menu.clear()
        discovered_plugins = self._plugin_manager.discovered_plugins
        if not discovered_plugins:
            action = self._plugin_menu.addAction(_NO_PLUGIN_FOUND_LABEL)
            action.setEnabled(False)

        for plugin_id, discovered in discovered_plugins.items():
            label = f"{discovered.plugin_class.DISPLAY_NAME} (v{discovered.plugin_class.VERSION})"
            action = self._plugin_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self._plugin_manager.is_enabled(plugin_id))
            action.toggled.connect(lambda checked, pid=plugin_id: self._on_plugin_toggled(pid, checked))

        # プラグインが1つも見つからない場合でも、フォルダへ追加した後に再読み込みできるようにする。
        self._plugin_menu.addSeparator()
        self._plugin_manager_action = self._plugin_menu.addAction(
            "プラグインマネージャー...", self._open_plugin_manager
        )
        self._plugin_manager_action.setEnabled(self._plugin_updater is not None)
        self._plugin_update_action = self._plugin_menu.addAction(
            "更新を確認", lambda: self._start_plugin_update(manual=True)
        )
        self._plugin_update_action.setEnabled(
            self._plugin_updater is not None and self._plugin_update_thread is None and bool(discovered_plugins)
        )
        self._plugin_menu.addAction("再読み込み", lambda: self._reload_plugins(show_dialog=True))

    def _build_plugin_dirs_menu(self) -> None:
        """追加で登録したプラグインフォルダの一覧と、フォルダを追加する項目を構築する。

        登録済みのフォルダはそれぞれサブメニューにし、そこから登録を解除できるようにする。
        """
        assert self._plugin_manager is not None
        # clear()ではサブメニュー自体は破棄されないため、作り直す度に溜まらないよう明示的に破棄する。
        for submenu in self._plugin_dirs_menu.findChildren(
            QtWidgets.QMenu, options=QtCore.Qt.FindChildOption.FindDirectChildrenOnly
        ):
            submenu.deleteLater()
        self._plugin_dirs_menu.clear()

        plugin_dirs = self._plugin_manager.extra_plugin_dirs
        for plugin_dir in plugin_dirs:
            dir_menu = self._plugin_dirs_menu.addMenu(str(plugin_dir))
            dir_menu.addAction("登録を解除", lambda d=plugin_dir: self._remove_plugin_dir(d))
        if plugin_dirs:
            self._plugin_dirs_menu.addSeparator()
        self._plugin_dirs_menu.addAction("フォルダを追加...", self._add_plugin_dir)

    def _add_plugin_dir(self) -> None:
        """選択したフォルダをプラグインの読み込み先に追加し、プラグインを再読み込みする。

        各サブフォルダを1プラグインとして探索するため、プラグイン本体のフォルダそのものが
        選ばれた場合は登録せずに案内する。
        """
        assert self._plugin_manager is not None
        selected = QtWidgets.QFileDialog.getExistingDirectory(None, _SELECT_PLUGIN_DIR_CAPTION)
        if not selected:
            return
        plugin_dir = Path(selected)
        if (plugin_dir / PLUGIN_WIDGET_FILE).is_file():
            message = _PLUGIN_DIR_IS_PLUGIN_MESSAGE_FORMAT.format(file_name=PLUGIN_WIDGET_FILE)
            self._backend.show_message(_APP_NAME, message, warning=True)
            return
        if not self._plugin_manager.add_extra_plugin_dir(plugin_dir):
            self._backend.show_message(_APP_NAME, _PLUGIN_DIR_ALREADY_REGISTERED_MESSAGE)
            return
        self._reload_plugins()

    def _remove_plugin_dir(self, plugin_dir: Path) -> None:
        """追加で登録したプラグインフォルダの登録を解除し、プラグインを再読み込みする。"""
        assert self._plugin_manager is not None
        self._plugin_manager.remove_extra_plugin_dir(plugin_dir)
        self._reload_plugins()

    def _on_plugin_toggled(self, plugin_id: str, checked: bool) -> None:
        """プラグインの有効/無効切り替えを反映し、ホストウィジェットのタブへ差分を反映する。"""
        assert self._plugin_manager is not None
        assert self._plugin_host is not None
        self._plugin_manager.set_enabled(plugin_id, checked)
        self._plugin_host.sync_tabs()

    def _reload_plugins(self, *, show_dialog: bool = False) -> None:
        """トレイメニューが閉じてから、プラグインの再読み込みを実行する。"""
        _defer_until_tray_menu_closed(lambda: self._perform_reload_plugins(show_dialog=show_dialog))

    def _perform_reload_plugins(self, *, show_dialog: bool) -> None:
        """プラグインを探索し直してタブとメニューを作り直す。"""
        assert self._plugin_manager is not None
        assert self._plugin_host is not None
        self._plugin_host.reload_plugins()
        self._build_plugin_menu()
        self._build_plugin_dirs_menu()
        count = len(self._plugin_manager.discovered_plugins)
        message = _RELOADED_MESSAGE_FORMAT.format(count=count)
        if show_dialog:
            self._show_attention_message(message)
        else:
            self._backend.show_message(_APP_NAME, message)

    def _show_attention_message(self, message: str, *, warning: bool = False) -> None:
        """手動操作の結果を、フルスクリーンより手前で確認できるよう表示する。"""
        icon = QtWidgets.QMessageBox.Icon.Warning if warning else QtWidgets.QMessageBox.Icon.Information
        dialog = QtWidgets.QMessageBox(icon, _APP_NAME, message, QtWidgets.QMessageBox.StandardButton.Ok)
        _exec_attention_dialog(dialog)

    def _on_plugins_failed(self, names: list[str]) -> None:
        """読み込み・生成に失敗したプラグインを、ログの場所と合わせて警告の通知で知らせる。"""
        message = _PLUGIN_FAILED_MESSAGE_FORMAT.format(names="、".join(names), log_dir=get_log_dir())
        self._backend.show_message(_APP_NAME, message, warning=True)

    def _start_plugin_update(self, *, manual: bool) -> None:
        """インストール済みプラグインの更新確認をバックグラウンドで開始する。"""
        if self._plugin_updater is None or self._plugin_manager is None or self._plugin_update_thread is not None:
            return
        versions = self._plugin_manager.plugin_versions_in(get_user_plugins_dir())
        self._manual_plugin_update_check = manual
        thread = _PluginUpdateThread(self._plugin_updater, versions, self)
        self._plugin_update_thread = thread
        if hasattr(self, "_plugin_update_action"):
            self._plugin_update_action.setEnabled(False)
        thread.completed.connect(self._on_plugin_update_completed)
        thread.finished.connect(self._on_plugin_update_thread_finished)
        thread.finished.connect(thread.deleteLater)
        thread.start()

    def _on_plugin_update_completed(self, result: PluginUpdateResult) -> None:
        """更新済みプラグインを再読み込みし、結果を通知する。"""
        if result.status is PluginUpdateStatus.UPDATED:
            assert self._plugin_host is not None
            self._plugin_host.reload_plugins()
            self._build_plugin_menu()
            self._build_plugin_dirs_menu()
            changes = "、".join(
                f"{item.plugin_id} {item.old_version} → {item.new_version}" for item in result.updated
            )
            message = f"プラグインを更新しました: {changes}"
            if result.errors:
                message += "\n一部の更新に失敗しました: " + "、".join(result.errors)
            self._backend.show_message(_APP_NAME, message, warning=bool(result.errors))
        elif self._manual_plugin_update_check and result.status in (
            PluginUpdateStatus.UP_TO_DATE,
            PluginUpdateStatus.NO_PLUGINS,
        ):
            message = "プラグインは最新版です。" if result.status is PluginUpdateStatus.UP_TO_DATE else (
                "自動更新対象のプラグインがありません。"
            )
            self._backend.show_message(_APP_NAME, message)
        elif result.status is PluginUpdateStatus.ERROR:
            details = result.message or "、".join(result.errors) or "詳細はログを確認してください。"
            message = f"プラグインの更新に失敗しました。\n{details}"
            self._backend.show_message(_APP_NAME, message, warning=True)

    def _on_plugin_update_thread_finished(self) -> None:
        """プラグイン更新スレッドを解放する。"""
        self._plugin_update_thread = None
        if hasattr(self, "_plugin_update_action") and self._plugin_manager is not None:
            self._plugin_update_action.setEnabled(bool(self._plugin_manager.discovered_plugins))

    def _open_plugin_manager(self) -> None:
        """GitHub上の公開プラグインを導入・削除する管理画面を開く。"""
        if self._plugin_updater is None or self._plugin_manager is None:
            return
        if self._plugin_manager_dialog is None:
            dialog = PluginManagerDialog(self._plugin_updater, self._plugin_manager)
            dialog.plugins_changed.connect(self._on_managed_plugins_changed)
            self._plugin_manager_dialog = dialog
        self._plugin_manager_dialog.show()
        self._plugin_manager_dialog.raise_()
        self._plugin_manager_dialog.activateWindow()

    def _on_managed_plugins_changed(self) -> None:
        """マネージャーによる導入・削除を、タブとトレイメニューへ即時反映する。"""
        if self._plugin_host is None:
            return
        self._plugin_host.reload_plugins()
        self._build_plugin_menu()
        self._build_plugin_dirs_menu()

    def _on_active_toggled(self, checked: bool) -> None:
        """エッジ自動表示の有効/無効切り替えをコントローラーへ反映する。

        `attach()`が呼ばれてプラグインの準備が整うまではコントローラーが存在しないため、
        その間は何もしない（メニュー項目自体も`attach()`まで無効化されているが、
        トレイアイコンのクリック（`_on_activated`）経由でも呼ばれ得るため二重に防御する）。
        """
        if self._controller is not None:
            self._controller.set_active(checked)
            self._update_status_indicator()

    def _on_activated(self, reason: QtWidgets.QSystemTrayIcon.ActivationReason) -> None:
        """クリックでエッジ表示の有効/無効をトグルする。

        `DoubleClick`には反応しない。Windowsではダブルクリックの1回目のクリックで既に
        `Trigger`が通知されるため、両方でトグルすると有効→無効→有効と元に戻ってしまう。
        `Trigger`だけに反応すれば、ダブルクリックでもクリックと同じく1回だけトグルされる。
        """
        if self._controller is None:
            return
        if reason != QtWidgets.QSystemTrayIcon.ActivationReason.Trigger:
            return
        self._active_action.setChecked(not self._active_action.isChecked())

    def _on_edge_selected(self, edge: Edge, checked: bool) -> None:
        """表示位置サブメニューでの選択をコントローラーへ反映する。"""
        if checked and self._controller is not None:
            self._controller.set_edge(edge)

    def _on_pause_in_fullscreen_toggled(self, checked: bool) -> None:
        """「フルスクリーン中は表示しない」の切り替えをコントローラーへ反映する。"""
        if self._controller is not None:
            self._controller.set_pause_in_fullscreen(checked)

    def _on_restore_focus_on_hide_toggled(self, checked: bool) -> None:
        """「隠すときにフォーカスを元に戻す」の切り替えをコントローラーへ反映する。"""
        if self._controller is not None:
            self._controller.set_restore_focus_on_hide(checked)

    def _open_settings_dialog(self) -> None:
        """設定ダイアログを開き、OKで閉じられたら編集内容をコントローラーへ反映する。"""
        if self._controller is None:
            return
        dialog = SettingsDialog(self._controller.settings)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        settings = dialog.result_settings()
        hotkey_changed = settings.global_hotkey != self._controller.global_hotkey
        if hotkey_changed and not self._controller.set_global_hotkey(settings.global_hotkey):
            self._backend.show_message(_APP_NAME, _HOTKEY_FAILED_MESSAGE, warning=True)
        self._controller.set_show_delay_ms(settings.show_delay_ms)
        self._controller.set_hide_delay_ms(settings.hide_delay_ms)
        self._controller.set_panel_sizes(settings.panel_sizes)

    def _on_autostart_toggled(self, checked: bool) -> None:
        """スタートアップ登録を切り替える。失敗した場合はチェックを元に戻して知らせる。"""
        if self._autostart.set_enabled(checked):
            return
        _set_checked_silently(self._autostart_action, self._autostart.is_enabled())
        self._backend.show_message(_APP_NAME, _AUTOSTART_FAILED_MESSAGE, warning=True)

    def _start_release_update(self, *, manual: bool) -> None:
        """Release更新をバックグラウンドで開始する。"""
        if self._release_updater is None or self._update_thread is not None:
            return
        self._manual_update_check = manual
        self._update_action.setEnabled(False)
        thread = _ReleaseUpdateThread(self._release_updater, self)
        self._update_thread = thread
        thread.completed.connect(self._on_release_update_completed)
        thread.finished.connect(self._on_release_update_thread_finished)
        thread.finished.connect(thread.deleteLater)
        thread.start()

    def _on_release_update_completed(self, result: ReleaseUpdateResult) -> None:
        """更新結果を通知し、メニューを再び操作可能にする。"""
        manual = self._manual_update_check
        if result.status is ReleaseUpdateStatus.UPDATE_READY:
            dialog = QtWidgets.QMessageBox(
                QtWidgets.QMessageBox.Icon.Question,
                _APP_NAME,
                _UPDATE_READY_MESSAGE.format(version=result.version),
            )
            apply_button = dialog.addButton("今すぐ更新", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            later_button = dialog.addButton("後で", QtWidgets.QMessageBox.ButtonRole.RejectRole)
            dialog.setDefaultButton(apply_button)
            dialog.setEscapeButton(later_button)
            _exec_attention_dialog(dialog)
            if dialog.clickedButton() == apply_button:
                logger.info("更新の適用が承認されました（version=%s）。", result.version)
                if self._release_updater is not None and self._release_updater.install_and_restart():
                    app = QtCore.QCoreApplication.instance()
                    if app is not None:
                        app.quit()
                else:
                    logger.warning("更新の適用を開始できませんでした（version=%s）。", result.version)
                    QtWidgets.QMessageBox.warning(
                        None, _APP_NAME, "更新の適用を開始できませんでした。詳細はアプリのログを確認してください。"
                    )
            else:
                logger.info("更新の適用が見送られました（version=%s）。", result.version)
        elif manual and result.status is ReleaseUpdateStatus.UP_TO_DATE:
            self._backend.show_message(_APP_NAME, "最新版です。")
        elif result.status not in (ReleaseUpdateStatus.UP_TO_DATE, ReleaseUpdateStatus.UNAVAILABLE):
            self._backend.show_message(_APP_NAME, result.message, warning=True)

    def _on_release_update_thread_finished(self) -> None:
        """更新スレッドを解放し、メニューを再び操作可能にする。"""
        self._update_thread = None
        if self._release_updater is not None:
            self._update_action.setEnabled(self._release_updater.is_available())

    def _quit(self) -> None:
        """アプリケーションを終了する。"""
        manager_busy = self._plugin_manager_dialog is not None and self._plugin_manager_dialog.is_busy
        if self._update_thread is not None or self._plugin_update_thread is not None or manager_busy:
            self._backend.show_message(_APP_NAME, "更新確認・プラグイン操作が終わってから終了してください。")
            return
        app = QtCore.QCoreApplication.instance()
        if app is not None:
            app.quit()
