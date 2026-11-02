"""Windowsの前面ウィンドウ（キーボード入力を受け取るウィンドウ）を取得・復元・判定するユーティリティ。
"""

from __future__ import annotations

import ctypes
import logging
import sys

logger = logging.getLogger(__name__)

_MONITOR_DEFAULTTONULL = 0
_CLASS_NAME_BUFFER_LENGTH = 256
_DESKTOP_WINDOW_CLASSES = frozenset({"Progman", "WorkerW"})
"""デスクトップ（壁紙・アイコン）のウィンドウクラス。モニター全体を覆うがフルスクリーンのアプリではない。"""


if sys.platform == "win32":
    from ctypes import wintypes

    class _MonitorInfo(ctypes.Structure):
        """Win32の`MONITORINFO`構造体。"""

        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]


def _load_user32() -> ctypes.WinDLL | None:
    """型情報を設定した専用のuser32を読み込む。Windows以外では`None`を返す。

    `ctypes.windll.user32`はプロセス全体で共有されるため、そこへ`restype`等を設定すると
    同じ関数を使う他のライブラリにも影響してしまう。専用のインスタンスを作って分離する。
    """
    if sys.platform != "win32":
        return None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    # 64bit環境でウィンドウハンドルが切り詰められないよう、HWND型を明示する。
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.IsZoomed.restype = wintypes.BOOL
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    return user32


_user32 = _load_user32()


def get_foreground_window() -> int | None:
    """現在の前面ウィンドウのハンドルを返す。取得できない場合・Windows以外では`None`。"""
    if _user32 is None:
        return None
    return _user32.GetForegroundWindow() or None


def restore_foreground_window(hwnd: int | None) -> bool:
    """指定したウィンドウを前面（キーボード入力の受け取り先）に戻す。

    Windowsは前面ウィンドウを持つプロセスにしか前面の切り替えを許さないため、
    自プロセスのウィンドウがアクティブな間に呼び出す必要がある。

    Returns:
        切り替えに成功した場合は`True`。ウィンドウが既に閉じられている場合・Windows以外では`False`。
    """
    if _user32 is None or hwnd is None:
        return False
    if not _user32.IsWindow(hwnd):
        return False
    if not _user32.SetForegroundWindow(hwnd):
        logger.debug(f"前面ウィンドウの復元に失敗しました: hwnd={hwnd}, error={ctypes.get_last_error()}")
        return False
    return True


def is_foreground_fullscreen(*, on_cursor_monitor: bool = False) -> bool:
    """前面のウィンドウが、フルスクリーン表示のアプリ（動画・ゲーム・プレゼン等）かどうか。

    ウィンドウがそのモニター全体を覆っていればフルスクリーンとみなす。ただし、最大化された
    通常のウィンドウ（タスクバーを自動的に隠す設定ではモニター全体を覆う）とデスクトップは除く。
    Windows以外では常に`False`を返す。

    Args:
        on_cursor_monitor: Trueなら、マウスカーソルのあるモニターを覆っている場合だけフルスクリーンと
            みなす（別のモニターで全画面表示しているアプリは対象外にする）。カーソルの位置を取得
            できない場合は、モニターを問わずに判定する。
    """
    if _user32 is None:
        return False
    hwnd = _user32.GetForegroundWindow()
    if not hwnd or _user32.IsZoomed(hwnd):
        return False
    if _window_class_name(hwnd) in _DESKTOP_WINDOW_CLASSES:
        return False

    window_rect = wintypes.RECT()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(window_rect)):
        return False
    monitor = _user32.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONULL)
    if not monitor:
        return False
    if on_cursor_monitor and not _is_cursor_on_monitor(monitor):
        return False
    monitor_info = _MonitorInfo()
    monitor_info.cbSize = ctypes.sizeof(_MonitorInfo)
    if not _user32.GetMonitorInfoW(monitor, ctypes.byref(monitor_info)):
        return False

    monitor_rect: wintypes.RECT = monitor_info.rcMonitor
    return (
        window_rect.left <= monitor_rect.left
        and window_rect.top <= monitor_rect.top
        and window_rect.right >= monitor_rect.right
        and window_rect.bottom >= monitor_rect.bottom
    )


def _is_cursor_on_monitor(monitor: int) -> bool:
    """マウスカーソルが指定したモニター上にあるかどうか。カーソルの位置を取得できない場合は`True`。"""
    assert _user32 is not None
    cursor = wintypes.POINT()
    if not _user32.GetCursorPos(ctypes.byref(cursor)):
        return True
    cursor_monitor: int | None = _user32.MonitorFromPoint(cursor, _MONITOR_DEFAULTTONULL)
    return cursor_monitor == monitor


def _window_class_name(hwnd: int) -> str:
    """ウィンドウクラス名を返す。取得できない場合は空文字。"""
    assert _user32 is not None
    buffer = ctypes.create_unicode_buffer(_CLASS_NAME_BUFFER_LENGTH)
    length = _user32.GetClassNameW(hwnd, buffer, _CLASS_NAME_BUFFER_LENGTH)
    return str(buffer.value) if length > 0 else ""
