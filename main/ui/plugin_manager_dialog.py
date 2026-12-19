"""GitHub Releases上のプラグインを導入・削除する管理画面。"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from main.core.plugin_manager import PluginManager
from main.core.plugin_updater import AvailablePlugin, GitHubPluginUpdater, PluginCatalogResult

logger = logging.getLogger(__name__)


class _CatalogThread(QtCore.QThread):
    """GitHubのプラグイン一覧をUIを止めずに取得する。"""

    completed = QtCore.Signal(object)

    def __init__(self, updater: GitHubPluginUpdater, parent: QtCore.QObject) -> None:
        super().__init__(parent)
        self._updater = updater

    def run(self) -> None:
        self.completed.emit(self._updater.fetch_catalog())


class _PluginOperationThread(QtCore.QThread):
    """プラグインのダウンロードまたは削除をバックグラウンドで行う。"""

    completed = QtCore.Signal(bool, str)

    def __init__(
        self,
        updater: GitHubPluginUpdater,
        plugin: AvailablePlugin,
        plugins_dir: Path,
        *,
        uninstall: bool,
        parent: QtCore.QObject,
    ) -> None:
        super().__init__(parent)
        self._updater = updater
        self._plugin = plugin
        self._plugins_dir = plugins_dir
        self._uninstall = uninstall

    def run(self) -> None:
        try:
            if self._uninstall:
                self._updater.uninstall_plugin(self._plugin.plugin_id, self._plugins_dir)
                message = f"{self._plugin.name} をアンインストールしました。"
            else:
                self._updater.install_plugin(self._plugin, self._plugins_dir)
                message = f"{self._plugin.name} {self._plugin.version} をインストールしました。"
        except Exception:
            action = "アンインストール" if self._uninstall else "インストール"
            logger.exception("プラグインの%sに失敗しました: %s", action, self._plugin.plugin_id)
            self.completed.emit(False, f"{self._plugin.name} の{action}に失敗しました。詳細はログを確認してください。")
            return
        self.completed.emit(True, message)


class PluginManagerDialog(QtWidgets.QDialog):
    """公開プラグイン一覧と、選択した探索フォルダ内の導入状態を表示する。"""

    plugins_changed = QtCore.Signal()

    def __init__(
        self,
        updater: GitHubPluginUpdater,
        plugin_manager: PluginManager,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._updater = updater
        self._plugin_manager = plugin_manager
        self._plugins: tuple[AvailablePlugin, ...] = ()
        self._catalog_loaded_once = False
        self._catalog_thread: _CatalogThread | None = None
        self._operation_thread: _PluginOperationThread | None = None

        self.setWindowTitle("プラグインマネージャー")
        self.setWindowFlag(QtCore.Qt.WindowType.Window, True)
        self.resize(960, 560)
        self.setMinimumSize(720, 420)

        self._destination_combo = QtWidgets.QComboBox()
        self._destination_combo.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self._destination_combo.currentIndexChanged.connect(self._render_plugins)

        self._refresh_button = QtWidgets.QPushButton("一覧を更新")
        self._refresh_button.clicked.connect(self.refresh_catalog)

        destination_row = QtWidgets.QHBoxLayout()
        destination_row.addWidget(QtWidgets.QLabel("ダウンロード先"))
        destination_row.addWidget(self._destination_combo, 1)
        destination_row.addWidget(self._refresh_button)

        self._table = QtWidgets.QTableWidget(0, 5)
        self._table.setObjectName("pluginManagerTable")
        self._table.setHorizontalHeaderLabels(("プラグイン名", "説明", "公開版", "インストール済み", "操作"))
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setWordWrap(True)
        self._table.verticalHeader().setVisible(False)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)

        self._status_label = QtWidgets.QLabel("GitHubから公開プラグイン一覧を取得します。")
        self._status_label.setProperty("dim", True)
        self._status_label.setWordWrap(True)

        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(destination_row)
        layout.addWidget(self._table, 1)
        layout.addWidget(self._status_label)
        layout.addWidget(buttons)

        self._update_destinations()

    @property
    def is_busy(self) -> bool:
        """一覧取得、インストール、アンインストールのいずれかを実行中か。"""
        return self._catalog_thread is not None or self._operation_thread is not None

    def refresh_catalog(self) -> None:
        """GitHubから公開プラグイン一覧を取得し直す。"""
        if self.is_busy:
            return
        self._status_label.setText("GitHubからプラグイン一覧を取得しています...")
        self._set_controls_enabled(False)
        thread = _CatalogThread(self._updater, self)
        self._catalog_thread = thread
        thread.completed.connect(self._on_catalog_loaded)
        thread.finished.connect(lambda: self._on_catalog_thread_finished(thread))
        thread.finished.connect(thread.deleteLater)
        thread.start()

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        """開くたびに保存先を同期し、初回だけカタログを自動取得する。"""
        super().showEvent(event)
        self._update_destinations()
        if not self._catalog_loaded_once and self._catalog_thread is None:
            QtCore.QTimer.singleShot(0, self.refresh_catalog)

    def _update_destinations(self) -> None:
        selected = self._destination_combo.currentData()
        self._destination_combo.blockSignals(True)
        self._destination_combo.clear()
        # ユーザーが登録した保存先がある場合は、それだけを候補にする。既定フォルダまで
        # 無条件に足すと「2件登録したのに3件ある」ように見えるため、未登録時だけ既定値へ戻す。
        plugin_dirs = self._plugin_manager.extra_plugin_dirs or self._plugin_manager.plugin_dirs
        for plugin_dir in plugin_dirs:
            self._destination_combo.addItem(str(plugin_dir), str(plugin_dir))
        if selected is not None:
            index = self._destination_combo.findData(selected)
            if index >= 0:
                self._destination_combo.setCurrentIndex(index)
        self._destination_combo.blockSignals(False)
        self._render_plugins()

    def _selected_destination(self) -> Path | None:
        value = self._destination_combo.currentData()
        return Path(value) if isinstance(value, str) and value else None

    def _on_catalog_loaded(self, result: PluginCatalogResult) -> None:
        self._catalog_loaded_once = True
        if result.message:
            self._plugins = ()
            self._status_label.setText(result.message)
        else:
            self._plugins = result.plugins
            count = len(result.plugins)
            self._status_label.setText(f"公開プラグインを{count}件取得しました。")
        self._render_plugins()

    def _on_catalog_thread_finished(self, thread: _CatalogThread) -> None:
        if self._catalog_thread is thread:
            self._catalog_thread = None
        self._set_controls_enabled(True)
        self._render_plugins()

    def _render_plugins(self) -> None:
        self._table.setRowCount(0)
        destination = self._selected_destination()
        if destination is None:
            return
        installed_versions = self._plugin_manager.plugin_versions_in(destination)
        discovered = self._plugin_manager.discovered_plugins
        busy = self.is_busy

        for plugin in self._plugins:
            row = self._table.rowCount()
            self._table.insertRow(row)
            display_name = plugin.name
            installed_plugin = discovered.get(plugin.plugin_id)
            if display_name == plugin.plugin_id and installed_plugin is not None:
                candidate = installed_plugin.plugin_class.DISPLAY_NAME
                if isinstance(candidate, str) and candidate:
                    display_name = candidate

            description = plugin.description.strip()
            shown_description = description if len(description) <= 600 else f"{description[:597]}..."
            name_item = QtWidgets.QTableWidgetItem(display_name)
            name_item.setToolTip(plugin.plugin_id)
            description_item = QtWidgets.QTableWidgetItem(shown_description)
            description_item.setToolTip(plugin.description)
            self._table.setItem(row, 0, name_item)
            self._table.setItem(row, 1, description_item)
            self._table.setItem(row, 2, QtWidgets.QTableWidgetItem(plugin.version))

            archive_path = destination / f"{plugin.plugin_id}.emplugin"
            folder_path = destination / plugin.plugin_id
            archive_installed = archive_path.is_file()
            folder_installed = folder_path.is_dir()
            installed_version = installed_versions.get(plugin.plugin_id)
            if archive_installed:
                installed_text = installed_version or "導入済み（読込失敗）"
            elif folder_installed:
                installed_text = f"{installed_version or '導入済み'}（フォルダ版）"
            else:
                installed_text = "未導入"
            self._table.setItem(row, 3, QtWidgets.QTableWidgetItem(installed_text))

            actions = QtWidgets.QWidget()
            actions.setObjectName("pluginManagerActions")
            action_layout = QtWidgets.QHBoxLayout(actions)
            action_layout.setContentsMargins(2, 2, 2, 2)
            action_layout.setSpacing(4)
            if archive_installed and installed_version and installed_version != plugin.version:
                install_label = "更新"
            elif archive_installed:
                install_label = "再インストール"
            else:
                install_label = "インストール"
            install_button = QtWidgets.QPushButton(install_label)
            install_button.setEnabled(not busy and not folder_installed)
            if folder_installed:
                install_button.setToolTip("同名のフォルダ版があるため、上書きしません。")
            install_button.clicked.connect(lambda _checked=False, item=plugin: self._start_install(item))
            action_layout.addWidget(install_button)
            if archive_installed:
                uninstall_button = QtWidgets.QPushButton("アンインストール")
                uninstall_button.setProperty("danger", True)
                uninstall_button.setEnabled(not busy)
                uninstall_button.clicked.connect(lambda _checked=False, item=plugin: self._confirm_uninstall(item))
                action_layout.addWidget(uninstall_button)
            self._table.setCellWidget(row, 4, actions)

        self._table.resizeRowsToContents()

    def _start_install(self, plugin: AvailablePlugin) -> None:
        destination = self._selected_destination()
        if destination is None or self.is_busy:
            return
        self._start_operation(plugin, destination, uninstall=False)

    def _confirm_uninstall(self, plugin: AvailablePlugin) -> None:
        destination = self._selected_destination()
        if destination is None or self.is_busy:
            return
        answer = QtWidgets.QMessageBox.question(
            self,
            "プラグインのアンインストール",
            f"{plugin.name} を {destination} からアンインストールしますか？\n\n保存データは削除されません。",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if answer == QtWidgets.QMessageBox.StandardButton.Yes:
            self._start_operation(plugin, destination, uninstall=True)

    def _start_operation(self, plugin: AvailablePlugin, destination: Path, *, uninstall: bool) -> None:
        self._status_label.setText(
            f"{plugin.name} を{'アンインストール' if uninstall else 'インストール'}しています..."
        )
        self._set_controls_enabled(False)
        thread = _PluginOperationThread(
            self._updater,
            plugin,
            destination,
            uninstall=uninstall,
            parent=self,
        )
        self._operation_thread = thread
        thread.completed.connect(self._on_operation_completed)
        thread.finished.connect(lambda: self._on_operation_thread_finished(thread))
        thread.finished.connect(thread.deleteLater)
        thread.start()
        self._render_plugins()

    def _on_operation_completed(self, success: bool, message: str) -> None:
        self._status_label.setText(message)
        if success:
            self.plugins_changed.emit()

    def _on_operation_thread_finished(self, thread: _PluginOperationThread) -> None:
        if self._operation_thread is thread:
            self._operation_thread = None
        self._set_controls_enabled(True)
        self._render_plugins()

    def _set_controls_enabled(self, enabled: bool) -> None:
        self._destination_combo.setEnabled(enabled)
        self._refresh_button.setEnabled(enabled)
        self._table.setEnabled(enabled)

