"""バージョンを検証してから配布用 EdgeManager.exe をビルドする。"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

from main.core.version import APP_VERSION

_VERSION_PATTERN = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def normalized_version(value: str) -> str:
    """Release用のバージョンを`1.2.3`形式へ正規化する。"""
    match = _VERSION_PATTERN.fullmatch(value.strip())
    if match is None:
        raise ValueError("バージョンは 1.2.3 または v1.2.3 の形式で指定してください。")
    return ".".join(match.groups())


def validate_version(expected_version: str) -> str:
    """Release予定バージョンとソース内バージョンが一致することを確認する。"""
    expected = normalized_version(expected_version)
    actual = normalized_version(APP_VERSION)
    if expected != actual:
        raise ValueError(
            f"Release予定バージョンは {expected} ですが、"
            f"main/core/version.py の APP_VERSION は {actual} です。"
        )
    return actual


def main() -> int:
    parser = argparse.ArgumentParser(description="配布用EdgeManager.exeをバージョン検証付きでビルドします。")
    parser.add_argument("version", help="公開予定のバージョン（例: 1.0.1 または v1.0.1）")
    args = parser.parse_args()

    try:
        version = validate_version(args.version)
    except ValueError as exc:
        parser.error(str(exc))

    repository_dir = Path(__file__).resolve().parents[2]
    spec_path = repository_dir / "EdgeManager.spec"
    if not spec_path.is_file():
        parser.error(f"{spec_path} が見つかりません。")

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        str(spec_path),
    ]
    print(f"Edge Manager v{version} をビルドします。", flush=True)
    completed = subprocess.run(command, cwd=repository_dir, check=False)
    if completed.returncode != 0:
        return completed.returncode

    executable = repository_dir / "dist" / "EdgeManager.exe"
    if not executable.is_file():
        print(f"エラー: {executable} が生成されませんでした。", file=sys.stderr)
        return 1
    print(f"ビルド完了: {executable}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
