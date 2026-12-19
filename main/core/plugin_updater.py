"""GitHub Releasesから`.emplugin`の更新を取得して適用する。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import stat
import threading
from typing import Any, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request
import zipfile

from main.core.plugin_loader import PLUGIN_ARCHIVE_SUFFIX, PLUGIN_WIDGET_FILE
from main.core.update_https import open_update_url

logger = logging.getLogger(__name__)

_API_VERSION = "2022-11-28"
_MAX_ASSET_SIZE = 256 * 1024 * 1024
_MAX_ARCHIVE_FILES = 4096
_MAX_RELEASE_PAGES = 10
_RELEASE_NAME_PATTERN = re.compile(
    r"^Plugin\s+(?P<plugin_id>.+?)\s+v(?P<version>\d+\.\d+\.\d+)$"
)
_VERSION_PATTERN = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


class PluginUpdateStatus(Enum):
    """プラグイン更新確認の結果。"""

    NO_PLUGINS = auto()
    UP_TO_DATE = auto()
    UPDATED = auto()
    ERROR = auto()


@dataclass(frozen=True)
class UpdatedPlugin:
    """更新を適用したプラグイン。"""

    plugin_id: str
    old_version: str
    new_version: str


@dataclass(frozen=True)
class PluginUpdateResult:
    """一括更新の結果。"""

    status: PluginUpdateStatus
    updated: tuple[UpdatedPlugin, ...] = ()
    errors: tuple[str, ...] = ()
    message: str = ""


@dataclass(frozen=True)
class AvailablePlugin:
    """GitHub Releasesで公開されている、インストール可能なプラグイン。"""

    plugin_id: str
    name: str
    description: str
    version: str
    download_url: str
    size: int
    digest: str = ""


@dataclass(frozen=True)
class PluginCatalogResult:
    """公開プラグイン一覧の取得結果。"""

    plugins: tuple[AvailablePlugin, ...] = ()
    message: str = ""


class GitHubPluginUpdater:
    """規約に合うReleaseを探し、インストール済みプラグインを更新する。"""

    def __init__(
        self,
        repository: str,
        plugins_dir: Path,
        *,
        timeout_seconds: int = 30,
    ) -> None:
        self._repository = repository
        self._plugins_dir = plugins_dir
        self._timeout_seconds = timeout_seconds
        self._install_lock = threading.Lock()

    def fetch_catalog(self) -> PluginCatalogResult:
        """公開済みReleaseから、インストール可能なプラグインの最新版一覧を取得する。"""
        try:
            releases = self._request_releases()
            latest = self._latest_releases(releases)
            oldest = self._oldest_releases(releases)
            plugins: list[AvailablePlugin] = []
            for plugin_id, (_parsed, version_text, release) in latest.items():
                asset = self._find_asset(release, f"{plugin_id}{PLUGIN_ARCHIVE_SUFFIX}")
                if asset is None:
                    continue
                try:
                    download_url, size, digest = self._asset_details(asset)
                except (TypeError, ValueError):
                    logger.warning("不正なRelease assetをカタログから除外しました: %s", plugin_id)
                    continue
                latest_name, _latest_description = _catalog_text(release, plugin_id)
                metadata_release = oldest.get(plugin_id, (_parsed, version_text, release))[2]
                oldest_name, description = _catalog_text(metadata_release, plugin_id)
                # 更新Releaseの本文が修正内容だけでも、初版で指定した表示名を引き継ぐ。
                name = latest_name if latest_name != plugin_id else oldest_name
                plugins.append(
                    AvailablePlugin(
                        plugin_id=plugin_id,
                        name=name,
                        description=description,
                        version=version_text,
                        download_url=download_url,
                        size=size,
                        digest=digest,
                    )
                )
            return PluginCatalogResult(
                tuple(sorted(plugins, key=lambda plugin: (plugin.name.casefold(), plugin.plugin_id.casefold())))
            )
        except HTTPError as exc:
            logger.warning("プラグインカタログの取得に失敗しました: HTTP %s", exc.code)
            return PluginCatalogResult(message=f"GitHubへの接続に失敗しました（HTTP {exc.code}）。")
        except (URLError, TimeoutError):
            logger.warning("プラグインカタログの取得に失敗しました。", exc_info=True)
            return PluginCatalogResult(message="GitHubへの接続に失敗しました。")
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            logger.exception("プラグインカタログの取得に失敗しました。")
            return PluginCatalogResult(message="プラグイン一覧を取得できませんでした。")

    def install_plugin(self, plugin: AvailablePlugin, plugins_dir: Path) -> None:
        """選択した探索フォルダへプラグインを安全にインストールする。"""
        asset = {
            "browser_download_url": plugin.download_url,
            "size": plugin.size,
            "digest": plugin.digest,
        }
        with self._install_lock:
            self._download_and_install(plugin.plugin_id, asset, plugins_dir)

    def uninstall_plugin(self, plugin_id: str, plugins_dir: Path) -> None:
        """選択した探索フォルダから、単一ファイル版プラグインだけを削除する。"""
        with self._install_lock:
            root = plugins_dir.resolve()
            archive_path = (root / f"{plugin_id}{PLUGIN_ARCHIVE_SUFFIX}").resolve()
            try:
                archive_path.relative_to(root)
            except ValueError as exc:
                raise ValueError("Plugin ID creates an unsafe path") from exc
            if not archive_path.is_file():
                raise FileNotFoundError(f"{plugin_id}{PLUGIN_ARCHIVE_SUFFIX} が見つかりません。")
            archive_path.unlink()
            logger.info("プラグインをアンインストールしました: %s (%s)", plugin_id, root)

    def check_and_install(self, installed_versions: Mapping[str, str]) -> PluginUpdateResult:
        """公開Releaseを確認し、より新しい`.emplugin`を原子的に配置する。"""
        valid_installed = {
            plugin_id: (version, parsed)
            for plugin_id, version in installed_versions.items()
            if (parsed := _parse_version(version)) is not None
        }
        if not valid_installed:
            return PluginUpdateResult(PluginUpdateStatus.NO_PLUGINS)

        try:
            releases = self._request_releases()
            latest = self._latest_releases(releases, set(valid_installed))
            updated: list[UpdatedPlugin] = []
            errors: list[str] = []
            for plugin_id, (old_version, current) in valid_installed.items():
                candidate = latest.get(plugin_id)
                if candidate is None or candidate[0] <= current:
                    continue
                _newest, version_text, release = candidate
                asset = self._find_asset(release, f"{plugin_id}{PLUGIN_ARCHIVE_SUFFIX}")
                if asset is None:
                    errors.append(f"{plugin_id}: Releaseに{plugin_id}{PLUGIN_ARCHIVE_SUFFIX}がありません")
                    continue
                try:
                    with self._install_lock:
                        self._download_and_install(plugin_id, asset, self._plugins_dir)
                except (OSError, TypeError, ValueError, zipfile.BadZipFile, HTTPError, URLError):
                    logger.exception("プラグインの更新に失敗しました: %s", plugin_id)
                    errors.append(f"{plugin_id}: ダウンロードまたは検証に失敗しました")
                    continue
                updated.append(UpdatedPlugin(plugin_id, old_version, version_text))
                logger.info("プラグインを更新しました: %s %s -> %s", plugin_id, old_version, version_text)

            if updated:
                return PluginUpdateResult(PluginUpdateStatus.UPDATED, tuple(updated), tuple(errors))
            if errors:
                return PluginUpdateResult(PluginUpdateStatus.ERROR, errors=tuple(errors))
            return PluginUpdateResult(PluginUpdateStatus.UP_TO_DATE)
        except HTTPError as exc:
            logger.warning("プラグインReleaseの確認に失敗しました: HTTP %s", exc.code)
            return PluginUpdateResult(PluginUpdateStatus.ERROR, message=f"GitHubへの接続に失敗しました（HTTP {exc.code}）。")
        except (URLError, TimeoutError):
            logger.warning("プラグインReleaseの確認に失敗しました。", exc_info=True)
            return PluginUpdateResult(PluginUpdateStatus.ERROR, message="GitHubへの接続に失敗しました。")
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            logger.exception("プラグイン更新の確認に失敗しました。")
            return PluginUpdateResult(PluginUpdateStatus.ERROR, message="プラグイン更新の確認に失敗しました。")

    def _request_releases(self) -> list[dict[str, Any]]:
        releases: list[dict[str, Any]] = []
        for page in range(1, _MAX_RELEASE_PAGES + 1):
            query = urlencode({"per_page": 100, "page": page})
            url = f"https://api.github.com/repos/{self._repository}/releases?{query}"
            with open_update_url(Request(url, headers=self._headers()), timeout=self._timeout_seconds) as response:
                payload = json.load(response)
            if not isinstance(payload, list):
                raise ValueError("GitHub API response is not a list")
            page_releases = [item for item in payload if isinstance(item, dict)]
            releases.extend(page_releases)
            if len(payload) < 100:
                break
        return releases

    @staticmethod
    def _latest_releases(
        releases: list[dict[str, Any]], plugin_ids: set[str] | None = None
    ) -> dict[str, tuple[tuple[int, int, int], str, dict[str, Any]]]:
        latest: dict[str, tuple[tuple[int, int, int], str, dict[str, Any]]] = {}
        for release in releases:
            if release.get("draft") or release.get("prerelease"):
                continue
            match = _RELEASE_NAME_PATTERN.fullmatch(str(release.get("name", "")).strip())
            if match is None:
                continue
            plugin_id = match.group("plugin_id")
            version_text = match.group("version")
            version = _parse_version(version_text)
            if (plugin_ids is not None and plugin_id not in plugin_ids) or version is None:
                continue
            previous = latest.get(plugin_id)
            if previous is None or version > previous[0]:
                latest[plugin_id] = (version, version_text, release)
        return latest

    @staticmethod
    def _oldest_releases(
        releases: list[dict[str, Any]], plugin_ids: set[str] | None = None
    ) -> dict[str, tuple[tuple[int, int, int], str, dict[str, Any]]]:
        """プラグインごとに、基本説明を持つ最古の公開Releaseを返す。"""
        oldest: dict[str, tuple[tuple[int, int, int], str, dict[str, Any]]] = {}
        for release in releases:
            if release.get("draft") or release.get("prerelease"):
                continue
            match = _RELEASE_NAME_PATTERN.fullmatch(str(release.get("name", "")).strip())
            if match is None:
                continue
            plugin_id = match.group("plugin_id")
            version_text = match.group("version")
            version = _parse_version(version_text)
            if (plugin_ids is not None and plugin_id not in plugin_ids) or version is None:
                continue
            previous = oldest.get(plugin_id)
            if previous is None or version < previous[0]:
                oldest[plugin_id] = (version, version_text, release)
        return oldest

    @staticmethod
    def _find_asset(release: dict[str, Any], asset_name: str) -> dict[str, Any] | None:
        assets = release.get("assets", [])
        if not isinstance(assets, list):
            return None
        return next(
            (asset for asset in assets if isinstance(asset, dict) and asset.get("name") == asset_name),
            None,
        )

    @staticmethod
    def _asset_details(asset: dict[str, Any]) -> tuple[str, int, str]:
        url = str(asset.get("browser_download_url", ""))
        parsed_url = urlparse(url)
        if parsed_url.scheme != "https" or parsed_url.hostname != "github.com":
            raise ValueError("Release asset URL is not a trusted GitHub URL")
        expected_size = int(asset.get("size", 0))
        if expected_size <= 0 or expected_size > _MAX_ASSET_SIZE:
            raise ValueError("Release asset size is invalid")
        return url, expected_size, str(asset.get("digest") or "")

    def _download_and_install(self, plugin_id: str, asset: dict[str, Any], plugins_dir: Path) -> None:
        url, expected_size, expected_digest = self._asset_details(asset)
        plugins_dir.mkdir(parents=True, exist_ok=True)
        root = plugins_dir.resolve()
        destination = (root / f"{plugin_id}{PLUGIN_ARCHIVE_SUFFIX}").resolve()
        try:
            destination.relative_to(root)
        except ValueError as exc:
            raise ValueError("Plugin ID creates an unsafe path") from exc
        if (root / plugin_id).exists():
            raise FileExistsError(f"同名のフォルダ版プラグインが存在します: {plugin_id}")
        partial = destination.with_suffix(f"{PLUGIN_ARCHIVE_SUFFIX}.part")
        digest = hashlib.sha256()
        written = 0
        try:
            with open_update_url(Request(url, headers=self._headers()), timeout=self._timeout_seconds) as response:
                with partial.open("wb") as output:
                    while chunk := response.read(1024 * 1024):
                        written += len(chunk)
                        if written > expected_size or written > _MAX_ASSET_SIZE:
                            raise ValueError("Downloaded asset is larger than expected")
                        digest.update(chunk)
                        output.write(chunk)
            if written != expected_size:
                raise ValueError("Downloaded asset size does not match")
            if expected_digest.startswith("sha256:") and digest.hexdigest().lower() != expected_digest[7:].lower():
                raise ValueError("Downloaded asset digest does not match")
            self._validate_archive(partial)
            os.replace(partial, destination)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise

    @staticmethod
    def _validate_archive(path: Path) -> None:
        with zipfile.ZipFile(path) as archive:
            files = [info for info in archive.infolist() if not info.is_dir()]
            if len(files) > _MAX_ARCHIVE_FILES:
                raise ValueError("Archive contains too many files")
            names: set[str] = set()
            for info in files:
                relative = Path(info.filename.replace("\\", "/"))
                name = relative.as_posix()
                normalized = name.casefold()
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError("Archive contains an unsafe path")
                if normalized in names:
                    raise ValueError("Archive contains a duplicate path")
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise ValueError("Archive contains a symbolic link")
                names.add(normalized)
            if PLUGIN_WIDGET_FILE.casefold() not in names:
                raise ValueError(f"{PLUGIN_WIDGET_FILE} is missing")
            if sum(info.file_size for info in files) > _MAX_ASSET_SIZE:
                raise ValueError("Expanded archive is too large")
            bad_file = archive.testzip()
            if bad_file is not None:
                raise ValueError(f"Archive CRC check failed: {bad_file}")

    @staticmethod
    def _headers() -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": _API_VERSION,
            "User-Agent": "EdgeManager-Plugin-Updater",
        }


def _parse_version(value: str) -> tuple[int, int, int] | None:
    """Semantic Versionの比較に使うmajor/minor/patchを返す。"""
    match = _VERSION_PATTERN.fullmatch(value.strip())
    if match is None:
        return None
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def _catalog_text(release: Mapping[str, Any], plugin_id: str) -> tuple[str, str]:
    """Release本文から任意の表示名と説明を取り出す。"""
    body = str(release.get("body") or "").strip()
    if not body:
        return plugin_id, "説明は登録されていません。"
    lines = body.splitlines()
    first_line = lines[0].strip()
    name = plugin_id
    if first_line.startswith("表示名:"):
        candidate = first_line.removeprefix("表示名:").strip()
        if candidate:
            name = candidate
            body = "\n".join(lines[1:]).strip()
    description = body or "説明は登録されていません。"
    return name, description
