"""Windowsへのサインイン時にアプリを自動で起動するための登録（スタートアップ登録）。

現在のユーザーの`Run`レジストリキーへ起動用ファイル（開発時はバッチファイル、exe化した場合はexe自身）を
登録する。管理者権限は不要で、他のユーザーには影響しない。
"""

from __future__ import annotations

import logging
from pathlib import Path
import sys

logger = logging.getLogger(__name__)

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
"""サインイン時に起動するプログラムを登録する、現在のユーザー用のレジストリキー。"""
VALUE_NAME = "EdgeManager"
"""`Run`キーに登録する値の名前。"""


class AutostartRegistration:
    """起動用ファイルを、サインイン時の自動起動として登録・解除する。"""

    def __init__(self, launcher_path: Path, key_path: str = RUN_KEY_PATH, value_name: str = VALUE_NAME) -> None:
        """初期化。

        Args:
            launcher_path: サインイン時に実行する起動用ファイル（`edge_manager.bat`、exe化した場合はexe自身）。
            key_path: 登録先の`HKEY_CURRENT_USER`配下のキー。テストで実際の`Run`キーを
                書き換えないよう差し替えるために使う。
            value_name: 登録する値の名前。
        """
        self._launcher_path = launcher_path
        self._key_path = key_path
        self._value_name = value_name

    # ====================
    # Public
    # ====================
    def is_available(self) -> bool:
        """この環境でスタートアップ登録を使えるかどうか（Windowsで、起動用ファイルが存在する場合のみ）。"""
        return sys.platform == "win32" and self._launcher_path.is_file()

    def is_enabled(self) -> bool:
        """このアプリの起動用ファイルが、自動起動として登録されているかどうか。

        別の場所の起動用ファイルが登録されている（プロジェクトやexeを移動した等）場合は、
        サインイン時にこのアプリは起動しないため`False`とする。登録し直せば上書きされる。
        """
        if not self.is_available():
            return False
        return self._read_registered_command() == self._command()

    def set_enabled(self, enabled: bool) -> bool:
        """自動起動の登録・解除を行う。

        Returns:
            成功した場合は`True`。この環境では使えない・レジストリへの書き込みに失敗した場合は`False`。
        """
        if not self.is_available():
            return False
        import winreg

        try:
            if enabled:
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self._key_path) as key:
                    winreg.SetValueEx(key, self._value_name, 0, winreg.REG_SZ, self._command())
            else:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._key_path, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, self._value_name)
        except FileNotFoundError:
            # 解除しようとした値（またはキー）が元々存在しない場合は、解除済みとみなす
            return not enabled
        except OSError:
            logger.exception(f"スタートアップ登録の{'登録' if enabled else '解除'}に失敗しました。")
            return False
        return True

    def follow_moved_launcher(self) -> None:
        """登録されている起動用ファイルが移動されて元の場所に無い場合、今の場所で登録し直す。

        元の場所に起動用ファイルが残っている場合（開発用のバッチファイルや、別の場所にコピーした
        exeが登録されている場合）は、サインイン時にそちらが起動するため登録を奪わない。
        未登録の場合は、ユーザーが自動起動を望んでいないため何もしない。
        """
        if not self.is_available():
            return
        registered_command = self._read_registered_command()
        if registered_command is None or registered_command == self._command():
            return
        if Path(registered_command.strip('"')).exists():
            return
        if self.set_enabled(True):
            logger.info(
                "起動用ファイルの移動に合わせてスタートアップ登録を更新しました: "
                f"{registered_command} -> {self._command()}"
            )

    # ====================
    # Private
    # ====================
    def _read_registered_command(self) -> str | None:
        """`Run`キーに登録されているコマンドラインを返す。未登録・読み取れない場合は`None`。"""
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._key_path) as key:
                value, _value_type = winreg.QueryValueEx(key, self._value_name)
        except FileNotFoundError:
            return None
        except OSError:
            logger.warning("スタートアップ登録の状態を読み取れませんでした。", exc_info=True)
            return None
        return value if isinstance(value, str) else None

    def _command(self) -> str:
        """`Run`キーに登録するコマンドライン（パスに空白を含んでも動くよう引用符で囲む）。"""
        return f'"{self._launcher_path}"'
