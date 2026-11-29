"""edge_manager のエントリポイント。
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

# Support direct execution with ``python main/main.py``. In that mode Python
# otherwise searches this directory first and mistakes main.py for the
# top-level ``main`` package.
if __package__ in (None, ""):
    project_root = str(Path(__file__).resolve().parent.parent)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from main.core.app_id import set_application_id
from main.core.autostart import AutostartRegistration
from main.core.logging_setup import configure_logging
from main.core.paths import (
    APP_ICON_PATH,
    EDGE_MODE_SETTINGS_FILE_NAME,
    IS_FROZEN,
    LAUNCHER_PATH,
    PLUGIN_SETTINGS_FILE_NAME,
    get_app_data_dir,
    get_log_dir,
    get_user_plugins_dir,
)
from main.core.release_updater import GitHubReleaseUpdater
from main.core.plugin_updater import GitHubPluginUpdater
from main.core.version import APP_VERSION
from main.core.plugin_manager import PluginManager
from main.core.repository import EdgeModeSettingsRepository, PluginSettingsRepository
from main.core.single_instance import APPLICATION_NAME, SingleInstanceGuard
from main.ui.plugin_host import PluginHostWidget
from main.ui.theme import apply_theme
from main.ui.tray import SystemTrayIcon

logger = logging.getLogger(__name__)


def main() -> None:
    """アプリケーションのエントリポイント。"""
    # タスクバー上で他のツール(同じpythonw.exeから起動されるmemoTool等)と
    # アイコンがまとめられないよう、QApplication生成前に専用IDを設定する。
    set_application_id()

    app = QApplication(sys.argv)
    # 多重起動の判定に使うロックファイルにはアプリ名が記録されるため、ロックを取る前に設定する。
    app.setApplicationName(APPLICATION_NAME)
    # ウィンドウを持たないエッジ表示専用アプリのため、トレイアイコンだけでプロセスを維持する。
    app.setQuitOnLastWindowClosed(False)

    data_dir = get_app_data_dir()
    # 2つ目以降の起動は、起動中のインスタンスへ通知だけして終了する（トレイやパネルを作る前に判定する）。
    instance_guard = SingleInstanceGuard(data_dir)
    if not instance_guard.try_acquire():
        sys.exit(0)
    app.aboutToQuit.connect(instance_guard.release)
    # 多重起動で終了するプロセスが同じログファイルへ書き込まないよう、唯一のインスタンスになってから設定する。
    configure_logging(get_log_dir())
    logger.info(
        "Edge Manager v%s を起動しました（executable=%s, frozen=%s）。",
        APP_VERSION,
        sys.executable,
        IS_FROZEN,
    )
    app.aboutToQuit.connect(lambda: logger.info("Edge Manager を終了します。"))

    apply_theme(app)

    # icon.ico は resources/icon.svg から配布前に生成する。
    # EXE化後も __file__ の親フォルダは同梱したリソースの基準になる。
    bundled_icon_path = Path(__file__).resolve().parent / "resources" / "icon.ico"
    icon_path = bundled_icon_path if bundled_icon_path.is_file() else APP_ICON_PATH
    icon = QIcon(str(icon_path))
    app.setWindowIcon(icon)

    edge_mode_settings_repository = EdgeModeSettingsRepository(data_dir / EDGE_MODE_SETTINGS_FILE_NAME)

    autostart = AutostartRegistration(LAUNCHER_PATH)
    if IS_FROZEN:
        # exeの置き場所を移しても登録し直さずに済むよう、トレイメニューに登録状態を反映する前に追従させる。
        autostart.follow_moved_launcher()

    # プラグインの探索・生成（プラグイン数やデータ量に応じて時間がかかりうる）を待たずに
    # トレイアイコンを先に表示し、体感の起動時間を短くする。プラグインに依存する機能
    # （エッジ自動表示・プラグインメニュー）はattach()が呼ばれるまで無効のまま。
    tray = SystemTrayIcon(icon, edge_mode_settings_repository, autostart)
    tray.set_release_updater(
        GitHubReleaseUpdater(
            "Reiya121/EdgeManager",
            APP_VERSION,
            data_dir / "updates",
            frozen=IS_FROZEN,
        )
    )
    tray.set_plugin_updater(GitHubPluginUpdater("Reiya121/EdgeManager", get_user_plugins_dir()))
    instance_guard.another_instance_started.connect(tray.show_already_running_message)

    def _finish_startup() -> None:
        """イベントループ開始後（＝トレイアイコン表示後）にプラグインを探索・生成する。"""
        plugin_settings_repository = PluginSettingsRepository(data_dir / PLUGIN_SETTINGS_FILE_NAME)
        plugin_manager = PluginManager(
            plugin_dirs=[get_user_plugins_dir()],
            data_dir=data_dir,
            settings_repository=plugin_settings_repository,
        )
        plugin_host = PluginHostWidget(plugin_manager)
        tray.attach(plugin_host, plugin_manager)

    QTimer.singleShot(0, _finish_startup)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
