"""このPCで接続済みの Google 共有先を設定した R.S. プラグインを梱包する。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from main.core import get_app_data_dir, read_json_object
from main.utility.pack_plugin import pack_plugin
from plugins.rs_plugin.constants import SYNC_CONFIG_FILE_NAME
from plugins.rs_plugin.google_api import GoogleApiError
from plugins.rs_plugin.sync_store import GOOGLE_SETUP_FILE_NAME, export_google_setup


def pack_connected_plugin(source: Path, output: Path, config_path: Path) -> Path:
    """配布用の設定をアーカイブだけに追加し、書き込みが済んでから出力先へ置く。"""
    setup = export_google_setup(read_json_object(config_path))
    output = output.resolve()
    if output.name != "rs_plugin.emplugin":
        raise ValueError("プラグイン ID を保つため、出力ファイル名を rs_plugin.emplugin にしてください。")
    if output.is_relative_to(source.resolve()):
        raise ValueError("配布ファイルの出力先をプラグインのソースフォルダ外に指定してください。")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="rs-package-", dir=output.parent) as temp_dir:
        archive = pack_plugin(source, Path(temp_dir) / output.name)
        with ZipFile(archive, "a") as packaged:
            if GOOGLE_SETUP_FILE_NAME in packaged.namelist():
                raise ValueError("ソースフォルダに配布用設定ファイルが含まれています。")
            packaged.writestr(GOOGLE_SETUP_FILE_NAME, json.dumps(setup, ensure_ascii=False))
        archive.replace(output)
    return output


def main() -> None:
    """既定の保存先から接続設定を読み、関係者に配布するファイルを作る。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=Path("dist") / "rs-private" / "rs_plugin.emplugin"
    )
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[2] / "plugins" / "rs_plugin"
    config_path = get_app_data_dir() / "plugins" / "rs_plugin" / SYNC_CONFIG_FILE_NAME
    try:
        output = pack_connected_plugin(source, args.output, config_path)
    except (GoogleApiError, OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(output)


if __name__ == "__main__":
    main()
