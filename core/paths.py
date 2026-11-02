"""アプリのデータ保存先・プラグイン置き場・リソースなどのパス定義。
"""

from __future__ import annotations

import os
from pathlib import Path
import sys

IS_FROZEN = bool(getattr(sys, "frozen", False))
"""PyInstaller等でexe化されたものとして実行されているかどうか。"""

# 本体パッケージ（edge_manager/）のディレクトリ
_PACKAGE_DIR = Path(__file__).resolve().parent.parent

APP_DIR_NAME = "EdgeManager"
APP_ICON_PATH = _PACKAGE_DIR / "resources" / "icon.svg"

EDGE_MODE_SETTINGS_FILE_NAME = "edge_mode_settings.json"
"""アプリデータ配下に置く、エッジ自動表示の設定ファイル名。"""
PLUGIN_SETTINGS_FILE_NAME = "plugin_settings.json"
"""アプリデータ配下に置く、プラグインの有効状態・タブ順の設定ファイル名。"""

LAUNCHER_PATH = Path(sys.executable) if IS_FROZEN else _PACKAGE_DIR.parent / "edge_manager.bat"
"""スタートアップ登録で実行させる起動用ファイル。

exe化されている場合は、実行中のexe自身（置き場所を移しても、その時点の場所になる）。
それ以外は、プロジェクトルート直下に置く起動用バッチファイル。
"""


def get_app_data_dir() -> Path:
    """アプリのデータ保存先ディレクトリを返す。

    Returns:
        Windowsでは`%APPDATA%/EdgeManager`、それ以外ではホーム直下の隠しフォルダ。
    """
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / APP_DIR_NAME
    return Path.home() / f".{APP_DIR_NAME.lower()}"


def get_user_plugins_dir() -> Path:
    """ユーザーが本体を変更せずにプラグインを追加できる、アプリデータ配下の置き場を返す。

    本体が既定で探索するのはこのフォルダだけ。本体パッケージの場所を基準にしたフォルダ
    （リポジトリ直下の`plugins/`など）は、アプリとして配布した際に場所が変わるため自動では
    探索しない。それ以外の場所のプラグインは、トレイメニューから追加のプラグインフォルダとして登録する。
    """
    return get_app_data_dir() / "plugins"


def get_log_dir() -> Path:
    """ログファイルの保存先（アプリデータ配下）を返す。"""
    return get_app_data_dir() / "logs"
