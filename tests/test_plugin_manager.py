"""GitHubプラグインマネージャーのカタログ・導入・削除テスト。"""

from __future__ import annotations

import hashlib
from io import BytesIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from main.core.plugin_manager import PluginManager
from main.core.plugin_updater import AvailablePlugin, GitHubPluginUpdater, PluginCatalogResult
from main.core.repository import PluginSettingsRepository
from main.ui.plugin_manager_dialog import PluginManagerDialog


def _release(
    plugin_id: str,
    version: str,
    *,
    body: str = "",
    draft: bool = False,
    prerelease: bool = False,
) -> dict[str, object]:
    asset_name = f"{plugin_id}.emplugin"
    return {
        "name": f"Plugin {plugin_id} v{version}",
        "body": body,
        "draft": draft,
        "prerelease": prerelease,
        "assets": [
            {
                "name": asset_name,
                "browser_download_url": f"https://github.com/example/project/releases/download/v{version}/{asset_name}",
                "size": 123,
                "digest": "",
            }
        ],
    }


def _plugin_archive() -> bytes:
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(
            "plugin_widget.py",
            "from main.core.plugin import EdgeManagerPlugin\n"
            "class SamplePlugin(EdgeManagerPlugin):\n"
            "    DISPLAY_NAME = 'Sample'\n"
            "    VERSION = '1.0.0'\n",
        )
        archive.writestr("__init__.py", "")
    return stream.getvalue()


class PluginCatalogTest(unittest.TestCase):
    def test_catalog_uses_latest_release_and_release_body_metadata(self) -> None:
        updater = GitHubPluginUpdater("example/project", Path("plugins"))
        releases = [
            _release("sample", "1.0.0", body="表示名: サンプル\n\nプラグインの基本説明です。"),
            _release("sample", "1.2.0", body="不具合を修正しました。"),
            _release("sample", "2.0.0", draft=True),
            _release("preview", "1.0.0", prerelease=True),
        ]

        with patch.object(updater, "_request_releases", return_value=releases):
            result = updater.fetch_catalog()

        self.assertEqual(result.message, "")
        self.assertEqual(len(result.plugins), 1)
        plugin = result.plugins[0]
        self.assertEqual(plugin.plugin_id, "sample")
        self.assertEqual(plugin.name, "サンプル")
        self.assertEqual(plugin.description, "プラグインの基本説明です。")
        self.assertEqual(plugin.version, "1.2.0")

    def test_catalog_skips_release_without_a_valid_download(self) -> None:
        updater = GitHubPluginUpdater("example/project", Path("plugins"))
        release = _release("sample", "1.0.0")
        release["assets"][0]["browser_download_url"] = "http://example.com/sample.emplugin"  # type: ignore[index]

        with patch.object(updater, "_request_releases", return_value=[release]):
            result = updater.fetch_catalog()

        self.assertEqual(result.plugins, ())


class PluginInstallTest(unittest.TestCase):
    def test_install_and_uninstall_use_the_selected_folder(self) -> None:
        archive = _plugin_archive()
        digest = hashlib.sha256(archive).hexdigest()
        plugin = AvailablePlugin(
            plugin_id="sample",
            name="サンプル",
            description="説明",
            version="1.0.0",
            download_url="https://github.com/example/project/releases/download/v1.0.0/sample.emplugin",
            size=len(archive),
            digest=f"sha256:{digest}",
        )
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "registered"
            updater = GitHubPluginUpdater("example/project", Path(directory) / "default")

            with patch("main.core.plugin_updater.open_update_url", return_value=BytesIO(archive)):
                updater.install_plugin(plugin, destination)

            installed = destination / "sample.emplugin"
            self.assertEqual(installed.read_bytes(), archive)

            updater.uninstall_plugin("sample", destination)
            self.assertFalse(installed.exists())

    def test_install_does_not_overwrite_a_folder_plugin(self) -> None:
        archive = _plugin_archive()
        plugin = AvailablePlugin(
            plugin_id="sample",
            name="sample",
            description="説明",
            version="1.0.0",
            download_url="https://github.com/example/project/releases/download/v1.0.0/sample.emplugin",
            size=len(archive),
        )
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory)
            (destination / "sample").mkdir()
            updater = GitHubPluginUpdater("example/project", destination)

            with self.assertRaises(FileExistsError):
                updater.install_plugin(plugin, destination)


class PluginManagerDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_registered_plugin_folders_are_available_as_destinations(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            default_dir = root / "default"
            extra_dirs = (root / "extra1", root / "extra2")
            manager = PluginManager(
                [default_dir],
                root / "data",
                PluginSettingsRepository(root / "settings.json"),
            )
            for extra_dir in extra_dirs:
                manager.add_extra_plugin_dir(extra_dir)
            manager.reload()
            updater = GitHubPluginUpdater("example/project", default_dir)
            dialog = PluginManagerDialog(updater, manager)
            dialog._on_catalog_loaded(
                PluginCatalogResult(
                    plugins=(
                        AvailablePlugin(
                            "sample",
                            "サンプル",
                            "1行目の説明\n\n2行目の説明",
                            "1.0.0",
                            "https://github.com/example/project/releases/download/v1.0.0/sample.emplugin",
                            123,
                        ),
                    )
                )
            )

            self.assertEqual(dialog._destination_combo.count(), 2)
            self.assertEqual(
                {dialog._destination_combo.itemData(index) for index in range(2)},
                {str(plugin_dir) for plugin_dir in extra_dirs},
            )
            self.assertEqual(dialog._table.rowCount(), 1)
            self.assertEqual(dialog._table.item(0, 0).text(), "サンプル")
            self.assertEqual(dialog._table.item(0, 1).text(), "1行目の説明\n\n2行目の説明")
            dialog.close()

    def test_default_folder_is_used_when_no_folder_is_registered(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            default_dir = root / "default"
            manager = PluginManager(
                [default_dir],
                root / "data",
                PluginSettingsRepository(root / "settings.json"),
            )
            dialog = PluginManagerDialog(GitHubPluginUpdater("example/project", default_dir), manager)

            self.assertEqual(dialog._destination_combo.count(), 1)
            self.assertEqual(dialog._destination_combo.itemData(0), str(default_dir))
            dialog.close()


if __name__ == "__main__":
    unittest.main()
