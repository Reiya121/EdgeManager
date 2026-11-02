"""Windows の自動非表示タスクバーが占有する領域を取得するユーティリティ。"""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class TaskbarMargins:
    """モニターの各辺で、自動非表示タスクバー用に空ける幅（ピクセル）。"""

    left: int = 0
    top: int = 0
    right: int = 0
    bottom: int = 0


_ABM_GETSTATE = 0x00000004
_ABS_AUTOHIDE = 0x0000001
_MIN_VISIBLE_TASKBAR_THICKNESS = 8


if sys.platform == "win32":
    from ctypes import wintypes

    class _AppBarData(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uCallbackMessage", wintypes.UINT),
            ("uEdge", wintypes.UINT),
            ("rc", wintypes.RECT),
            ("lParam", wintypes.LPARAM),
        ]


def _load_apis() -> tuple[ctypes.WinDLL | None, ctypes.WinDLL | None]:
    if sys.platform != "win32":
        return None, None

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(_AppBarData)]
    shell32.SHAppBarMessage.restype = ctypes.c_size_t
    return user32, shell32


_user32, _shell32 = _load_apis()


def get_auto_hide_taskbar_margins(screen_rect: tuple[int, int, int, int]) -> TaskbarMargins:
    """指定モニターにある自動非表示タスクバーの占有幅を返す。

    ``screen_rect`` は Win32 と同じく right/bottom を含まない ``(left, top, right, bottom)``。
    取得できない場合や Windows 以外では、すべて 0 を返す。
    """
    if _user32 is None or _shell32 is None or not _is_auto_hide_enabled():
        return TaskbarMargins()

    return _margins_from_taskbar_rects(screen_rect, _taskbar_window_rects())


def _is_auto_hide_enabled() -> bool:
    assert _shell32 is not None
    data = _AppBarData()
    data.cbSize = ctypes.sizeof(_AppBarData)
    return bool(_shell32.SHAppBarMessage(_ABM_GETSTATE, ctypes.byref(data)) & _ABS_AUTOHIDE)


def _taskbar_window_rects() -> list[tuple[int, int, int, int]]:
    """プライマリおよびセカンダリタスクバーのウィンドウ矩形を列挙する。"""
    assert _user32 is not None
    handles: list[int] = []
    primary = _user32.FindWindowW("Shell_TrayWnd", None)
    if primary:
        handles.append(primary)

    previous = None
    while True:
        hwnd = _user32.FindWindowExW(None, previous, "Shell_SecondaryTrayWnd", None)
        if not hwnd:
            break
        handles.append(hwnd)
        previous = hwnd

    rects: list[tuple[int, int, int, int]] = []
    for hwnd in handles:
        rect = wintypes.RECT()
        if _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            rects.append((rect.left, rect.top, rect.right, rect.bottom))
    return rects


def _margins_from_taskbar_rects(
    screen: tuple[int, int, int, int], taskbars: list[tuple[int, int, int, int]]
) -> TaskbarMargins:
    """タスクバー矩形を、対象モニターの各辺の余白へ変換する。"""
    screen_left, screen_top, screen_right, screen_bottom = screen
    screen_width = screen_right - screen_left
    screen_height = screen_bottom - screen_top
    margins = [0, 0, 0, 0]  # left, top, right, bottom

    for left, top, right, bottom in taskbars:
        width = right - left
        height = bottom - top
        if width <= 0 or height <= 0:
            continue

        if width >= height:
            overlap = min(right, screen_right) - max(left, screen_left)
            visible_depth = min(bottom, screen_bottom) - max(top, screen_top)
            if overlap <= 0 or visible_depth <= 0 or height > screen_height // 2:
                continue
            top_distance = abs(top - screen_top)
            bottom_distance = abs(bottom - screen_bottom)
            edge_index = 1 if top_distance <= bottom_distance else 3
            distance = min(top_distance, bottom_distance)
            thickness = height
        else:
            overlap = min(bottom, screen_bottom) - max(top, screen_top)
            visible_depth = min(right, screen_right) - max(left, screen_left)
            if overlap <= 0 or visible_depth <= 0 or width > screen_width // 2:
                continue
            left_distance = abs(left - screen_left)
            right_distance = abs(right - screen_right)
            edge_index = 0 if left_distance <= right_distance else 2
            distance = min(left_distance, right_distance)
            thickness = width

        # 自動非表示中もタスクバーの数ピクセルだけは画面内に残る。その細い部分は
        # 余白にせず、通常の厚みの半分以上が画面内へ展開された時だけ全幅を予約する。
        if (
            thickness >= _MIN_VISIBLE_TASKBAR_THICKNESS
            and visible_depth * 2 >= thickness
            and distance <= thickness + 2
        ):
            margins[edge_index] = max(margins[edge_index], thickness)

    return TaskbarMargins(*margins)
