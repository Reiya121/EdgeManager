"""Windows のグローバルホットキーを Qt のイベントループで受け取る。"""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence

_HOTKEY_ID = 0xED63
_WM_HOTKEY = 0x0312
_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004
_MOD_WIN = 0x0008
_MOD_NOREPEAT = 0x4000


if sys.platform == "win32":
    from ctypes import wintypes


def _load_user32() -> ctypes.WinDLL | None:
    if sys.platform != "win32":
        return None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL
    return user32


_user32 = _load_user32()


def normalize_hotkey(sequence: str) -> str | None:
    """単一ストロークの有効なグローバルホットキーを正規化する。空文字は無効化として許可する。"""
    if not sequence.strip():
        return ""
    key_sequence = QKeySequence.fromString(sequence, QKeySequence.SequenceFormat.PortableText)
    if key_sequence.count() != 1 or _to_windows_hotkey(key_sequence) is None:
        return None
    return key_sequence.toString(QKeySequence.SequenceFormat.PortableText)


def _to_windows_hotkey(sequence: QKeySequence) -> tuple[int, int] | None:
    combination = sequence[0]
    modifiers = combination.keyboardModifiers()
    windows_modifiers = _MOD_NOREPEAT
    if modifiers & Qt.KeyboardModifier.AltModifier:
        windows_modifiers |= _MOD_ALT
    if modifiers & Qt.KeyboardModifier.ControlModifier:
        windows_modifiers |= _MOD_CONTROL
    if modifiers & Qt.KeyboardModifier.ShiftModifier:
        windows_modifiers |= _MOD_SHIFT
    if modifiers & Qt.KeyboardModifier.MetaModifier:
        windows_modifiers |= _MOD_WIN
    if windows_modifiers == _MOD_NOREPEAT:
        return None

    key = int(combination.key())
    if modifiers & Qt.KeyboardModifier.KeypadModifier and int(Qt.Key.Key_0) <= key <= int(Qt.Key.Key_9):
        virtual_key = 0x60 + key - int(Qt.Key.Key_0)  # VK_NUMPAD0〜VK_NUMPAD9
    elif int(Qt.Key.Key_0) <= key <= int(Qt.Key.Key_9) or int(Qt.Key.Key_A) <= key <= int(Qt.Key.Key_Z):
        virtual_key = key
    elif int(Qt.Key.Key_F1) <= key <= int(Qt.Key.Key_F24):
        virtual_key = 0x70 + key - int(Qt.Key.Key_F1)
    else:
        virtual_key = {
            int(Qt.Key.Key_Space): 0x20,
            int(Qt.Key.Key_Backspace): 0x08,
            int(Qt.Key.Key_Tab): 0x09,
            int(Qt.Key.Key_Backtab): 0x09,
            int(Qt.Key.Key_Clear): 0x0C,
            int(Qt.Key.Key_Return): 0x0D,
            int(Qt.Key.Key_Enter): 0x0D,
            int(Qt.Key.Key_Pause): 0x13,
            int(Qt.Key.Key_CapsLock): 0x14,
            int(Qt.Key.Key_Escape): 0x1B,
            int(Qt.Key.Key_PageUp): 0x21,
            int(Qt.Key.Key_PageDown): 0x22,
            int(Qt.Key.Key_End): 0x23,
            int(Qt.Key.Key_Home): 0x24,
            int(Qt.Key.Key_Left): 0x25,
            int(Qt.Key.Key_Up): 0x26,
            int(Qt.Key.Key_Right): 0x27,
            int(Qt.Key.Key_Down): 0x28,
            int(Qt.Key.Key_Print): 0x2C,
            int(Qt.Key.Key_Insert): 0x2D,
            int(Qt.Key.Key_Delete): 0x2E,
            int(Qt.Key.Key_Help): 0x2F,
            int(Qt.Key.Key_Asterisk): 0x6A,
            int(Qt.Key.Key_Plus): 0x6B if modifiers & Qt.KeyboardModifier.KeypadModifier else 0xBB,
            int(Qt.Key.Key_Comma): 0xBC,
            int(Qt.Key.Key_Minus): 0x6D if modifiers & Qt.KeyboardModifier.KeypadModifier else 0xBD,
            int(Qt.Key.Key_Period): 0x6E if modifiers & Qt.KeyboardModifier.KeypadModifier else 0xBE,
            int(Qt.Key.Key_Slash): 0x6F if modifiers & Qt.KeyboardModifier.KeypadModifier else 0xBF,
            int(Qt.Key.Key_Semicolon): 0xBA,
            int(Qt.Key.Key_Equal): 0xBB,
            int(Qt.Key.Key_QuoteLeft): 0xC0,
            int(Qt.Key.Key_BracketLeft): 0xDB,
            int(Qt.Key.Key_Backslash): 0xDC,
            int(Qt.Key.Key_BracketRight): 0xDD,
            int(Qt.Key.Key_Apostrophe): 0xDE,
            int(Qt.Key.Key_NumLock): 0x90,
            int(Qt.Key.Key_ScrollLock): 0x91,
            int(Qt.Key.Key_MediaNext): 0xB0,
            int(Qt.Key.Key_MediaPrevious): 0xB1,
            int(Qt.Key.Key_MediaStop): 0xB2,
            int(Qt.Key.Key_MediaPlay): 0xB3,
            int(Qt.Key.Key_VolumeMute): 0xAD,
            int(Qt.Key.Key_VolumeDown): 0xAE,
            int(Qt.Key.Key_VolumeUp): 0xAF,
        }.get(key)
    return (windows_modifiers, virtual_key) if virtual_key is not None else None


class GlobalHotkey(QAbstractNativeEventFilter):
    """1つのシステム全体ホットキーを登録し、押下時にコールバックを呼ぶ。"""

    def __init__(self, callback: Callable[[], None]) -> None:
        super().__init__()
        self._callback = callback
        self._sequence = ""
        self._registered = False
        app = QGuiApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self)
            app.aboutToQuit.connect(self.clear)

    @property
    def registered(self) -> bool:
        return self._registered

    def set_sequence(self, sequence: str) -> bool:
        """ホットキーを変更する。登録できなければ以前のキーへ戻して ``False`` を返す。"""
        normalized = normalize_hotkey(sequence)
        if normalized is None or _user32 is None:
            return False
        if normalized == self._sequence:
            return not normalized or self._registered

        previous = self._sequence
        self.clear()
        if not normalized:
            return True
        if self._register(normalized):
            return True

        if previous:
            self._register(previous)
        return False

    def clear(self) -> None:
        """現在のホットキー登録を解除する。"""
        if self._registered and _user32 is not None:
            _user32.UnregisterHotKey(None, _HOTKEY_ID)
        self._registered = False
        self._sequence = ""

    def nativeEventFilter(self, event_type: bytes, message: int) -> tuple[bool, int]:  # noqa: N802
        """Qt が受け取った Windows メッセージから ``WM_HOTKEY`` を処理する。"""
        if self._registered and sys.platform == "win32":
            native_message = wintypes.MSG.from_address(int(message))
            if native_message.message == _WM_HOTKEY and native_message.wParam == _HOTKEY_ID:
                self._callback()
                return True, 0
        return False, 0

    def _register(self, sequence: str) -> bool:
        assert _user32 is not None
        parsed = QKeySequence.fromString(sequence, QKeySequence.SequenceFormat.PortableText)
        hotkey = _to_windows_hotkey(parsed)
        if hotkey is None or not _user32.RegisterHotKey(None, _HOTKEY_ID, hotkey[0], hotkey[1]):
            return False
        self._sequence = sequence
        self._registered = True
        return True
