"""EdgeManagerプラグインのフォルダを単一の`.emplugin`へ梱包する。"""

from __future__ import annotations

import argparse
from pathlib import Path
import zipfile

from main.core.plugin_loader import PLUGIN_ARCHIVE_SUFFIX, PLUGIN_WIDGET_FILE

_EXCLUDED_DIR_NAMES = {".git", ".mypy_cache", ".pytest_cache", ".ruff_cache", "__pycache__"}
_EXCLUDED_SUFFIXES = {".pyc", ".pyo"}


def pack_plugin(source_dir: Path, output_path: Path) -> Path:
    """プラグインフォルダの内容をアーカイブ直下へ格納して返す。"""
    source_dir = source_dir.resolve()
    if not (source_dir / PLUGIN_WIDGET_FILE).is_file():
        raise ValueError(f"{PLUGIN_WIDGET_FILE} が見つかりません: {source_dir}")
    if output_path.suffix.lower() != PLUGIN_ARCHIVE_SUFFIX:
        raise ValueError(f"出力ファイルの拡張子は {PLUGIN_ARCHIVE_SUFFIX} にしてください")

    output_path = output_path.resolve()
    candidates = [
        path
        for path in source_dir.rglob("*")
        if not any(part in _EXCLUDED_DIR_NAMES for part in path.relative_to(source_dir).parts)
        and path.suffix.lower() not in _EXCLUDED_SUFFIXES
        and path.resolve() != output_path
    ]
    symlinks = [path for path in candidates if path.is_symlink()]
    if symlinks:
        raise ValueError(f"シンボリックリンクは梱包できません: {symlinks[0]}")
    files = sorted(
        path
        for path in candidates
        if path.is_file()
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            relative = path.relative_to(source_dir).as_posix()
            info = zipfile.ZipInfo(relative, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes())
    return output_path


def pack_plugin_directory(source_root: Path, output_dir: Path) -> list[Path]:
    """直下にある全プラグインフォルダを、それぞれ1つのアーカイブへ梱包する。"""
    source_root = source_root.resolve()
    plugin_dirs = sorted(
        path for path in source_root.iterdir() if path.is_dir() and (path / PLUGIN_WIDGET_FILE).is_file()
    )
    return [pack_plugin(path, output_dir / f"{path.name}{PLUGIN_ARCHIVE_SUFFIX}") for path in plugin_dirs]


def main() -> None:
    """コマンドライン引数を読み、プラグインを梱包する。"""
    parser = argparse.ArgumentParser(description="EdgeManagerプラグインを1ファイルへ梱包します。")
    parser.add_argument("source", type=Path, help="plugin_widget.pyを含むプラグインフォルダ")
    parser.add_argument("output", nargs="?", type=Path, help="出力先（既定: dist/plugins）")
    parser.add_argument("--all", action="store_true", help="source直下の全プラグインを個別に梱包する")
    args = parser.parse_args()
    if args.all:
        outputs = pack_plugin_directory(args.source, args.output or Path("dist") / "plugins")
    else:
        output = args.output or Path("dist") / "plugins" / f"{args.source.name}{PLUGIN_ARCHIVE_SUFFIX}"
        outputs = [pack_plugin(args.source, output)]
    for output in outputs:
        print(output)


if __name__ == "__main__":
    main()
