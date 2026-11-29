"""GitHub Releases から単体 EXE を更新する。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request

from main.core.update_https import open_update_url

logger = logging.getLogger(__name__)

_API_VERSION = "2022-11-28"
_MAX_ASSET_SIZE = 500 * 1024 * 1024
_VERSION_PATTERN = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


class ReleaseUpdateStatus(Enum):
    """Release 更新確認の結果。"""

    UNAVAILABLE = auto()
    UP_TO_DATE = auto()
    UPDATE_READY = auto()
    ERROR = auto()


@dataclass(frozen=True)
class ReleaseUpdateResult:
    """更新確認・ダウンロードの結果。"""

    status: ReleaseUpdateStatus
    message: str = ""
    version: str = ""


class GitHubReleaseUpdater:
    """最新 Release の EXE を取得し、終了後の自己置換を準備する。"""

    def __init__(
        self,
        repository: str,
        current_version: str,
        updates_dir: Path,
        *,
        asset_name: str = "EdgeManager.exe",
        executable_path: Path | None = None,
        frozen: bool | None = None,
        timeout_seconds: int = 30,
    ) -> None:
        self._repository = repository
        self._current_version = current_version
        self._updates_dir = updates_dir
        self._asset_name = asset_name
        self._executable_path = (executable_path or Path(sys.executable)).resolve()
        self._frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
        self._timeout_seconds = timeout_seconds
        self._staged_update: Path | None = None

    def is_available(self) -> bool:
        """Windows の PyInstaller 単体 EXE から実行中の場合だけ利用可能。"""
        return self._frozen and sys.platform == "win32" and self._executable_path.is_file()

    def check_and_download(self) -> ReleaseUpdateResult:
        """最新版を確認し、新しい EXE があれば検証して一時保存する。"""
        if not self.is_available():
            return ReleaseUpdateResult(
                ReleaseUpdateStatus.UNAVAILABLE,
                "単体EXE版でのみGitHub Releasesから更新できます。",
            )

        try:
            release = self._request_json(
                f"https://api.github.com/repos/{self._repository}/releases/latest"
            )
            tag_name = str(release.get("tag_name", ""))
            latest = _parse_version(tag_name)
            current = _parse_version(self._current_version)
            if latest is None:
                return self._error("Releaseのバージョン番号を読み取れませんでした。")
            if current is None:
                return self._error("現在のバージョン番号が不正です。")
            if latest <= current:
                return ReleaseUpdateResult(ReleaseUpdateStatus.UP_TO_DATE, version=tag_name)

            asset = self._find_asset(release)
            if asset is None:
                return self._error(f"Releaseに{self._asset_name}がありません。")
            staged = self._download_asset(asset, tag_name)
            self._staged_update = staged
            logger.info("GitHub Release %s をダウンロードしました: %s", tag_name, staged)
            return ReleaseUpdateResult(ReleaseUpdateStatus.UPDATE_READY, version=tag_name)
        except HTTPError as exc:
            logger.warning("GitHub Releases APIの呼び出しに失敗しました: HTTP %s", exc.code)
            if exc.code == 404:
                message = "公開済みのGitHub Releaseが見つかりません。"
            elif exc.code in (403, 429):
                message = "GitHub APIの利用上限に達しました。しばらく待って再試行してください。"
            else:
                message = f"GitHubへの接続に失敗しました（HTTP {exc.code}）。"
            return self._error(message)
        except (URLError, TimeoutError):
            logger.warning("GitHubへの接続に失敗しました。", exc_info=True)
            return self._error("GitHubへの接続に失敗しました。")
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            logger.exception("Release更新の確認に失敗しました。")
            return self._error("更新の確認またはダウンロードに失敗しました。")

    def install_and_restart(self) -> bool:
        """別プロセスにEXEの置換と再起動を委ねる。"""
        staged = self._staged_update
        if staged is None or not staged.is_file():
            logger.warning("適用する更新EXEが見つかりません: %s", staged)
            return False
        powershell = shutil.which("powershell.exe") or shutil.which("powershell")
        if powershell is None:
            logger.warning("更新用のWindows PowerShellが見つかりません。")
            return False

        script_path = self._updates_dir / "apply_update.ps1"
        updater_log_path = self._updates_dir / "updater.log"
        backup_path = self._executable_path.with_suffix(self._executable_path.suffix + ".old")
        replacement_path = self._executable_path.with_name(
            f".{self._executable_path.stem}.update{self._executable_path.suffix}"
        )
        try:
            self._updates_dir.mkdir(parents=True, exist_ok=True)
            script_path.write_text(_UPDATE_SCRIPT, encoding="utf-8-sig")
            # File.Replaceで同一ボリューム上の原子的な置換を行えるよう、先に実行中EXEの隣へコピーする。
            shutil.copy2(staged, replacement_path)
        except OSError:
            logger.exception("更新の適用に必要なファイルを準備できませんでした。")
            return False
        # Windows PowerShell は DETACHED_PROCESS で起動するとスクリプトを実行しないことがある。
        creation_flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
        # 再起動先の単体EXEに、終了する旧プロセスの展開先を再利用させない。
        restart_env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        try:
            subprocess.Popen(
                [
                    powershell,
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-WindowStyle",
                    "Hidden",
                    "-File",
                    str(script_path),
                    "-ParentProcessId",
                    str(os.getpid()),
                    "-TargetPath",
                    str(self._executable_path),
                    "-UpdatePath",
                    str(replacement_path),
                    "-BackupPath",
                    str(backup_path),
                    "-LogPath",
                    str(updater_log_path),
                ],
                close_fds=True,
                creationflags=creation_flags,
                env=restart_env,
            )
        except OSError:
            logger.exception("更新適用プロセスを開始できませんでした。")
            try:
                replacement_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("更新用の一時EXEを削除できませんでした: %s", replacement_path, exc_info=True)
            return False
        logger.info(
            "更新適用プロセスを開始しました（target=%s, update=%s, log=%s）。",
            self._executable_path,
            replacement_path,
            updater_log_path,
        )
        return True

    def _request_json(self, url: str) -> dict[str, Any]:
        request = Request(url, headers=self._headers())
        with open_update_url(request, timeout=self._timeout_seconds) as response:
            payload = json.load(response)
        if not isinstance(payload, dict):
            raise ValueError("GitHub API response is not an object")
        return payload

    def _find_asset(self, release: dict[str, Any]) -> dict[str, Any] | None:
        assets = release.get("assets", [])
        if not isinstance(assets, list):
            return None
        for asset in assets:
            if isinstance(asset, dict) and asset.get("name") == self._asset_name:
                return asset
        return None

    def _download_asset(self, asset: dict[str, Any], version: str) -> Path:
        url = str(asset.get("browser_download_url", ""))
        parsed_url = urlparse(url)
        if parsed_url.scheme != "https" or parsed_url.hostname != "github.com":
            raise ValueError("Release asset URL is not a trusted GitHub URL")

        expected_size = int(asset.get("size", 0))
        if expected_size <= 0 or expected_size > _MAX_ASSET_SIZE:
            raise ValueError("Release asset size is invalid")

        safe_version = re.sub(r"[^0-9A-Za-z._-]", "_", version)
        self._updates_dir.mkdir(parents=True, exist_ok=True)
        destination = self._updates_dir / f"EdgeManager-{safe_version}.exe"
        partial = destination.with_suffix(".exe.part")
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
            with partial.open("rb") as downloaded:
                if downloaded.read(2) != b"MZ":
                    raise ValueError("Downloaded asset is not a Windows executable")

            expected_digest = str(asset.get("digest") or "")
            if expected_digest.startswith("sha256:"):
                if digest.hexdigest().lower() != expected_digest.removeprefix("sha256:").lower():
                    raise ValueError("Downloaded asset digest does not match")
            partial.replace(destination)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        return destination

    @staticmethod
    def _headers() -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": _API_VERSION,
            "User-Agent": "EdgeManager-Updater",
        }

    @staticmethod
    def _error(message: str) -> ReleaseUpdateResult:
        return ReleaseUpdateResult(ReleaseUpdateStatus.ERROR, message)


def _parse_version(value: str) -> tuple[int, int, int] | None:
    """`v1.2.3`または`1.2.3`を比較可能な値へ変換する。"""
    match = _VERSION_PATTERN.fullmatch(value.strip())
    if match is None:
        return None
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


_UPDATE_SCRIPT = r'''param(
    [Parameter(Mandatory=$true)][int]$ParentProcessId,
    [Parameter(Mandatory=$true)][string]$TargetPath,
    [Parameter(Mandatory=$true)][string]$UpdatePath,
    [Parameter(Mandatory=$true)][string]$BackupPath,
    [Parameter(Mandatory=$true)][string]$LogPath
)

function Write-UpdateLog([string]$Message) {
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss.fff"
    Add-Content -LiteralPath $LogPath -Value "$timestamp $Message" -Encoding UTF8
}

function Replace-WithRetry([string]$Source, [string]$Destination, [string]$Backup) {
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        try {
            if (Test-Path -LiteralPath $Destination) {
                Remove-Item -LiteralPath $Backup -Force -ErrorAction SilentlyContinue
                [System.IO.File]::Replace($Source, $Destination, $Backup, $true)
            }
            else {
                Move-Item -LiteralPath $Source -Destination $Destination -Force -ErrorAction Stop
            }
            return
        }
        catch {
            if ($attempt -eq 30) { throw }
            Start-Sleep -Milliseconds 500
        }
    }
}

try {
    Write-UpdateLog "Waiting for process $ParentProcessId."
    Wait-Process -Id $ParentProcessId -ErrorAction SilentlyContinue
    Write-UpdateLog "Atomically replacing '$TargetPath' with '$UpdatePath'."
    Replace-WithRetry $UpdatePath $TargetPath $BackupPath
    try {
        for ($attempt = 1; $attempt -le 3; $attempt++) {
            Write-UpdateLog "Starting updated application (attempt $attempt)."
            $newProcess = Start-Process -FilePath $TargetPath -WorkingDirectory (Split-Path -Parent $TargetPath) -PassThru -ErrorAction Stop
            Start-Sleep -Seconds 5
            if (-not $newProcess.HasExited) {
                Write-UpdateLog "Update completed successfully; process id is $($newProcess.Id)."
                Remove-Item -LiteralPath $BackupPath -Force -ErrorAction SilentlyContinue
                return
            }
            Write-UpdateLog "Updated application exited with code $($newProcess.ExitCode)."
        }
        throw "The updated application failed to stay running after three attempts."
    }
    catch {
        Write-UpdateLog "Update failed: $($_.Exception.Message). Restoring backup."
        if (Test-Path -LiteralPath $BackupPath) {
            $failedPath = "$TargetPath.failed"
            Remove-Item -LiteralPath $failedPath -Force -ErrorAction SilentlyContinue
            [System.IO.File]::Replace($BackupPath, $TargetPath, $failedPath, $true)
            Remove-Item -LiteralPath $failedPath -Force -ErrorAction SilentlyContinue
        }
        Start-Process -FilePath $TargetPath -WorkingDirectory (Split-Path -Parent $TargetPath)
        throw
    }
}
catch {
    Write-UpdateLog "Updater stopped: $($_.Exception.Message)"
}
finally {
    Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
}
'''
