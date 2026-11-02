"""タスクトレイのアイコン本体（OSの通知領域への登録・表示）を差し替え可能にする抽象化。

Windowsでは`QSystemTrayIcon`を使わず、Win32 APIで直接登録する（`WindowsTrayIconBackend`）。
`QSystemTrayIcon`はアイコンIDを常に0で登録するため、同じ`pythonw.exe`から起動される他のQt製
ツールと「実行ファイルのパス＋アイコンID」が一致し、Windowsに同じアイコンとして扱われてしまう
（一方を「インジケーターに隠す」と、もう一方も一緒に隠れる）。
"""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

logger = logging.getLogger(__name__)


class TrayIconBackend(QObject):
    """トレイアイコンの表示・ツールチップ・右クリックメニュー・通知を扱う共通インターフェース。"""

    activated = Signal(object)
    """アイコンが操作されたときに、`QSystemTrayIcon.ActivationReason`を伴って発火する。"""

    # ====================
    # Public
    # ====================
    def set_icon(self, icon: QIcon) -> None:
        """表示するアイコンを変更する。"""
        raise NotImplementedError

    def set_tool_tip(self, text: str) -> None:
        """カーソルを乗せたときに表示するツールチップを変更する。"""
        raise NotImplementedError

    def tool_tip(self) -> str:
        """現在のツールチップを返す。"""
        raise NotImplementedError

    def set_context_menu(self, menu: QMenu) -> None:
        """右クリックで表示するメニューを設定する。メニューの所有権は呼び出し側が持つ。"""
        raise NotImplementedError

    def show(self) -> None:
        """通知領域にアイコンを表示する。"""
        raise NotImplementedError

    def hide(self) -> None:
        """通知領域からアイコンを取り除く。"""
        raise NotImplementedError

    def show_message(self, title: str, message: str, warning: bool = False) -> None:
        """通知（バルーン／トースト）を表示する。

        Args:
            warning: Trueなら警告のアイコン、Falseならアプリのアイコンを添えて表示する。
        """
        raise NotImplementedError


class QtTrayIconBackend(TrayIconBackend):
    """`QSystemTrayIcon`による実装（Windows以外、またはWin32 APIで登録できなかった場合に使う）。"""

    def __init__(self, icon: QIcon, parent: QObject | None = None) -> None:
        """初期化。

        Args:
            icon: 表示するアイコン。通知に添えるアプリのアイコンとしても使う。
        """
        super().__init__(parent)
        self._message_icon = icon
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.activated.connect(self.activated)

    # ====================
    # Public
    # ====================
    def set_icon(self, icon: QIcon) -> None:
        """表示するアイコンを変更する。"""
        self._tray.setIcon(icon)

    def set_tool_tip(self, text: str) -> None:
        """カーソルを乗せたときに表示するツールチップを変更する。"""
        self._tray.setToolTip(text)

    def tool_tip(self) -> str:
        """現在のツールチップを返す。"""
        return self._tray.toolTip()

    def set_context_menu(self, menu: QMenu) -> None:
        """右クリックで表示するメニューを設定する。"""
        self._tray.setContextMenu(menu)

    def show(self) -> None:
        """通知領域にアイコンを表示する。"""
        self._tray.show()

    def hide(self) -> None:
        """通知領域からアイコンを取り除く。"""
        self._tray.hide()

    def show_message(self, title: str, message: str, warning: bool = False) -> None:
        """通知を表示する。"""
        if warning:
            self._tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Warning)
        else:
            self._tray.showMessage(title, message, self._message_icon)


def create_tray_icon_backend(icon: QIcon, parent: QObject | None = None) -> TrayIconBackend:
    """実行環境に合ったトレイアイコンの実装を生成する。

    Windowsでは、他のツールと区別される専用のアイコンIDで登録できるWin32 APIの実装を使う。
    その準備に失敗した場合は、`QSystemTrayIcon`による実装で代用する（区別はされないが動作はする）。
    """
    if sys.platform == "win32":
        from main.ui.windows_tray_icon import WindowsTrayIconBackend

        try:
            return WindowsTrayIconBackend(icon, parent)
        except OSError:
            logger.exception("Win32 APIでのトレイアイコンの準備に失敗したため、QSystemTrayIconで代用します。")
    return QtTrayIconBackend(icon, parent)
