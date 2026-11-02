"""Windowsのタスクバー用アプリケーションID(AppUserModelID)を設定するユーティリティ。
"""

from __future__ import annotations

import ctypes
import logging

logger = logging.getLogger(__name__)

APP_USER_MODEL_ID = "RAB.EdgeManager"


def set_application_id() -> None:
    """タスクバー上で他のツールとアイコンがまとめられないよう、専用のAppUserModelIDを設定する。

    `pythonw.exe`のように複数のツールが同じ実行ファイルから起動される環境では、
    これを設定しない場合Windowsのタスクバー上で別ツールと同じグループに
    まとめられてしまうことがある。`QtWidgets.QApplication(sys.argv)`の実行前に
    呼び出す必要がある。
    """
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except AttributeError:
        # Windows以外、またはAPIが存在しない環境では何もしない
        logger.debug("SetCurrentProcessExplicitAppUserModelID is not available.")
