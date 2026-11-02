"""Win32 API（`Shell_NotifyIconW`）で通知領域にアイコンを直接登録するトレイアイコンの実装。

Windowsは、GUIDを持たない通知領域のアイコンを「アイコンを登録した実行ファイルのパス＋アイコンID」
で識別し、「インジケーターに隠す／表示する」の設定もその単位で保存する。`QSystemTrayIcon`は
アイコンIDを常に0で登録するため、同じ`pythonw.exe`から起動される他のQt製ツールと識別情報が
一致してしまい、一方を隠すともう一方も一緒に隠れる。この実装はこのアプリ専用のアイコンID
（`ICON_UID`）で登録することで、他のツールとは別のアイコンとして扱わせる。

GUIDで識別させる方法もあるが、GUIDは最初に登録した実行ファイルのパスに紐づき、別のパスの
Python（VSCodeからの起動など）で同じGUIDを使うと登録に失敗するため採用しない。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging

from PySide6.QtCore import QCoreApplication, QObject, QSize, Qt
from PySide6.QtGui import QCursor, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from main.ui.tray_icon_backend import TrayIconBackend

logger = logging.getLogger(__name__)

ICON_UID = 0x45444745
"""このアプリのアイコンID。Qt製ツールが使う0と重ならない、このアプリ固有の値（"EDGE"のASCII）。

値を変えると、Windowsに保存された「表示する／隠す」の設定が引き継がれなくなるため変更しないこと。
"""

_WINDOW_CLASS_NAME = "EdgeManagerTrayIconWindow"
_CALLBACK_MESSAGE = 0x8000 + 1  # WM_APP + 1
_TOOLTIP_MAX_LENGTH = 127
_INFO_TITLE_MAX_LENGTH = 63
_INFO_MAX_LENGTH = 255

# Shell_NotifyIconWの操作・フラグ
_NIM_ADD = 0x0
_NIM_MODIFY = 0x1
_NIM_DELETE = 0x2
_NIM_SETVERSION = 0x4
_NIF_MESSAGE = 0x1
_NIF_ICON = 0x2
_NIF_TIP = 0x4
_NIF_INFO = 0x10
_NIF_SHOWTIP = 0x80
_NIIF_WARNING = 0x2
_NIIF_USER = 0x4
_NIIF_LARGE_ICON = 0x20
_NOTIFYICON_VERSION_4 = 4

# NOTIFYICON_VERSION_4で、コールバックメッセージのlParamの下位ワードに入るイベント
_NIN_SELECT = 0x0400  # WM_USER + 0
_NIN_KEYSELECT = 0x0401  # WM_USER + 1
_WM_LBUTTONDBLCLK = 0x0203
_WM_MBUTTONUP = 0x0208
_WM_CONTEXTMENU = 0x007B

_SM_CXICON = 11
_SM_CXSMICON = 49
_ERROR_CLASS_ALREADY_EXISTS = 1410

_LRESULT = ctypes.c_ssize_t
_WNDPROC = ctypes.WINFUNCTYPE(_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _WndClassExW(ctypes.Structure):
    """Win32の`WNDCLASSEXW`構造体。"""

    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class _Guid(ctypes.Structure):
    """Win32の`GUID`構造体（この実装では使わないが、`NOTIFYICONDATAW`の配置を合わせるために必要）。"""

    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]


class _NotifyIconDataW(ctypes.Structure):
    """Win32の`NOTIFYICONDATAW`構造体（Windows Vista以降の完全版）。"""

    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", _Guid),
        ("hBalloonIcon", wintypes.HICON),
    ]


def _load_libraries() -> tuple[ctypes.WinDLL, ctypes.WinDLL, ctypes.WinDLL]:
    """型情報を設定した専用のuser32・shell32・kernel32を読み込む。

    `ctypes.windll`の各DLLはプロセス全体で共有されるため、そこへ`restype`等を設定すると同じ関数を
    使う他のライブラリにも影響してしまう。専用のインスタンスを作って分離する。
    """
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WndClassExW)]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = _LRESULT
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype = wintypes.UINT
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = _LRESULT
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_NotifyIconDataW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    return user32, shell32, kernel32


_user32, _shell32, _kernel32 = _load_libraries()

_instances: dict[int, WindowsTrayIconBackend] = {}
"""メッセージ受信用ウィンドウのハンドル → そのウィンドウを持つインスタンス。"""


def _handle_window_message(hwnd: int, message: int, wparam: int, lparam: int) -> int:
    """メッセージ受信用ウィンドウのウィンドウプロシージャ。対応するインスタンスへ振り分ける。

    Qtのイベントループが同じスレッドのウィンドウ宛てのメッセージもまとめて配送するため、
    別途メッセージループを回す必要はない。
    """
    instance = _instances.get(hwnd)
    if instance is not None:
        try:
            if instance._handle_message(message, lparam):  # noqa: SLF001  同じモジュール内の連携
                return 0
        except Exception:
            # Win32のコールバック内で例外を送出するとctypesが握りつぶすため、ここで記録する
            logger.exception("トレイアイコンのメッセージ処理中にエラーが発生しました。")
    return int(_user32.DefWindowProcW(hwnd, message, wparam, lparam))


_window_proc = _WNDPROC(_handle_window_message)
"""Win32へ渡すウィンドウプロシージャ。ガベージコレクションで解放されないよう、モジュールで保持し続ける。"""


def _ensure_window_class(instance_handle: int) -> None:
    """メッセージ受信用ウィンドウのクラスを登録する（プロセス内で一度だけ）。

    Raises:
        OSError: ウィンドウクラスを登録できなかった場合。
    """
    window_class = _WndClassExW()
    window_class.cbSize = ctypes.sizeof(_WndClassExW)
    window_class.lpfnWndProc = _window_proc
    window_class.hInstance = instance_handle
    window_class.lpszClassName = _WINDOW_CLASS_NAME
    if not _user32.RegisterClassExW(ctypes.byref(window_class)):
        error = ctypes.get_last_error()
        if error != _ERROR_CLASS_ALREADY_EXISTS:
            raise ctypes.WinError(error)


class WindowsTrayIconBackend(TrayIconBackend):
    """このアプリ専用のアイコンIDで、通知領域へアイコンを直接登録する。

    Explorerが再起動した（通知領域が作り直された）場合は、`TaskbarCreated`メッセージを受けて
    表示中のアイコンを登録し直す。
    """

    def __init__(self, icon: QIcon, parent: QObject | None = None) -> None:
        """初期化。アイコンはまだ表示しない（`show()`で表示する）。

        Args:
            icon: 表示するアイコン。通知に添えるアプリのアイコンとしても使う。

        Raises:
            OSError: メッセージ受信用ウィンドウを作成できなかった場合。
        """
        super().__init__(parent)
        instance_handle = _kernel32.GetModuleHandleW(None)
        _ensure_window_class(instance_handle)
        # 表示はしない通常のトップレベルウィンドウとして作る。メッセージ専用ウィンドウ（HWND_MESSAGE）は
        # ブロードキャストされる`TaskbarCreated`を受け取れないため使わない。
        hwnd = _user32.CreateWindowExW(
            0, _WINDOW_CLASS_NAME, _WINDOW_CLASS_NAME, 0, 0, 0, 0, 0, None, None, instance_handle, None
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self._hwnd: int = hwnd
        _instances[hwnd] = self

        self._taskbar_created_message = _user32.RegisterWindowMessageW("TaskbarCreated")
        self._hicon: int | None = None
        self._balloon_hicon = self._create_hicon(icon, _user32.GetSystemMetrics(_SM_CXICON))
        self._tool_tip = ""
        self._menu: QMenu | None = None
        self._visible = False
        self._ignore_next_select = False
        self._disposed = False
        self.set_icon(icon)

        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.dispose)

    # ====================
    # Public
    # ====================
    @property
    def is_visible(self) -> bool:
        """通知領域にアイコンが登録されているかどうか。"""
        return self._visible

    def set_icon(self, icon: QIcon) -> None:
        """表示するアイコンを変更する。"""
        old_hicon = self._hicon
        self._hicon = self._create_hicon(icon, _user32.GetSystemMetrics(_SM_CXSMICON))
        if self._visible:
            self._notify(_NIM_MODIFY, _NIF_ICON)
        # 通知領域には登録時点のアイコンの複製が渡るため、差し替え後は古いものを破棄してよい。
        if old_hicon:
            _user32.DestroyIcon(old_hicon)

    def set_tool_tip(self, text: str) -> None:
        """カーソルを乗せたときに表示するツールチップを変更する。"""
        self._tool_tip = text
        if self._visible:
            self._notify(_NIM_MODIFY, _NIF_TIP | _NIF_SHOWTIP)

    def tool_tip(self) -> str:
        """現在のツールチップを返す。"""
        return self._tool_tip

    def set_context_menu(self, menu: QMenu) -> None:
        """右クリックで表示するメニューを設定する。"""
        self._menu = menu

    def show(self) -> None:
        """通知領域にアイコンを登録する。Explorerがまだ起動していない等で失敗した場合も、
        通知領域が作られた時点（`TaskbarCreated`）で登録し直す。"""
        self._visible = True
        self._add_icon()

    def hide(self) -> None:
        """通知領域からアイコンを取り除く。"""
        if not self._visible:
            return
        self._visible = False
        self._notify(_NIM_DELETE, 0)

    def show_message(self, title: str, message: str, warning: bool = False) -> None:
        """通知を表示する。"""
        data = self._make_data(_NIF_INFO)
        data.szInfoTitle = title[:_INFO_TITLE_MAX_LENGTH]
        data.szInfo = message[:_INFO_MAX_LENGTH]
        if warning:
            data.dwInfoFlags = _NIIF_WARNING
        else:
            data.dwInfoFlags = _NIIF_USER | _NIIF_LARGE_ICON
            data.hBalloonIcon = self._balloon_hicon
        self._call_shell(_NIM_MODIFY, data)

    def dispose(self) -> None:
        """アイコンを取り除き、メッセージ受信用ウィンドウとアイコンのリソースを解放する（終了時に呼ぶ）。"""
        if self._disposed:
            return
        self._disposed = True
        self.hide()
        _instances.pop(self._hwnd, None)
        _user32.DestroyWindow(self._hwnd)
        for hicon in (self._hicon, self._balloon_hicon):
            if hicon:
                _user32.DestroyIcon(hicon)
        self._hicon = None
        self._balloon_hicon = None

    # ====================
    # Private
    # ====================
    def _handle_message(self, message: int, lparam: int) -> bool:
        """メッセージ受信用ウィンドウに届いたメッセージを処理する。

        Returns:
            処理した場合は`True`（既定の処理は行わない）。
        """
        if message == self._taskbar_created_message:
            if self._visible:
                self._add_icon()
            return True
        if message != _CALLBACK_MESSAGE:
            return False

        event = lparam & 0xFFFF
        if event in (_NIN_SELECT, _NIN_KEYSELECT):
            # ダブルクリックでは、WM_LBUTTONDBLCLKの後にもう一度NIN_SELECTが届く。
            # QSystemTrayIconと同じく、それはクリックとして扱わない。
            if self._ignore_next_select:
                self._ignore_next_select = False
            else:
                self.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
        elif event == _WM_LBUTTONDBLCLK:
            self._ignore_next_select = True
            self.activated.emit(QSystemTrayIcon.ActivationReason.DoubleClick)
        elif event == _WM_MBUTTONUP:
            self.activated.emit(QSystemTrayIcon.ActivationReason.MiddleClick)
        elif event == _WM_CONTEXTMENU:
            self.activated.emit(QSystemTrayIcon.ActivationReason.Context)
            self._show_context_menu()
        return True

    def _show_context_menu(self) -> None:
        """右クリックメニューをカーソル位置に表示する。"""
        if self._menu is None:
            return
        # 自分のプロセスを前面にしておかないと、メニューの外をクリックしてもメニューが閉じない。
        _user32.SetForegroundWindow(self._hwnd)
        self._menu.popup(QCursor.pos())
        self._menu.activateWindow()

    def _add_icon(self) -> None:
        """通知領域へアイコンを登録し、新しい形式（NOTIFYICON_VERSION_4）のイベント通知を要求する。"""
        if not self._notify(_NIM_ADD, _NIF_MESSAGE | _NIF_ICON | _NIF_TIP | _NIF_SHOWTIP):
            logger.warning("通知領域へのアイコンの登録に失敗しました（通知領域の準備後に再試行します）。")
            return
        data = self._make_data(0)
        data.uVersion = _NOTIFYICON_VERSION_4
        self._call_shell(_NIM_SETVERSION, data)

    def _notify(self, operation: int, flags: int) -> bool:
        """現在のアイコン・ツールチップで`Shell_NotifyIconW`を呼び出す。"""
        data = self._make_data(flags)
        data.uCallbackMessage = _CALLBACK_MESSAGE
        data.hIcon = self._hicon
        data.szTip = self._tool_tip[:_TOOLTIP_MAX_LENGTH]
        return self._call_shell(operation, data)

    def _make_data(self, flags: int) -> _NotifyIconDataW:
        """このアイコンを指す`NOTIFYICONDATAW`を作る。"""
        data = _NotifyIconDataW()
        data.cbSize = ctypes.sizeof(_NotifyIconDataW)
        data.hWnd = self._hwnd
        data.uID = ICON_UID
        data.uFlags = flags
        return data

    def _call_shell(self, operation: int, data: _NotifyIconDataW) -> bool:
        """`Shell_NotifyIconW`を呼び出し、失敗した場合はログに記録する。"""
        if _shell32.Shell_NotifyIconW(operation, ctypes.byref(data)):
            return True
        logger.debug(f"Shell_NotifyIconWが失敗しました: operation={operation}, error={ctypes.get_last_error()}")
        return False

    def _create_hicon(self, icon: QIcon, size: int) -> int | None:
        """`QIcon`から、指定したピクセルサイズのWin32アイコン（HICON）を作る。"""
        if icon.isNull():
            return None
        image = icon.pixmap(QSize(size, size)).toImage()
        if image.width() != size or image.height() != size:
            # 高DPI環境ではピクセル比の分だけ大きく描画されるため、要求したサイズへ合わせる。
            image = image.scaled(
                size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        hicon = int(image.toHICON())
        return hicon or None
