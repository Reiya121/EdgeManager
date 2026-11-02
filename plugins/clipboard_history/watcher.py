"""システムのクリップボードを監視し、履歴に記録してよいテキストのコピーを通知する。
"""

from __future__ import annotations

from PySide6.QtCore import QMimeData, QObject, Signal
from PySide6.QtGui import QClipboard

from .constants import (
    CAN_INCLUDE_IN_HISTORY_FORMAT_NAME,
    EXCLUDE_FORMAT_NAMES,
    MAX_TEXT_LENGTH,
    WINDOWS_MIME_PREFIX,
)


def extract_recordable_text(mime_data: QMimeData | None) -> str | None:
    """クリップボードの内容から、履歴に記録するテキストを取り出す。

    Returns:
        記録するテキスト。テキストを含まない・空白だけ・長すぎる・コピー元が履歴に残さないよう
        求めている（パスワードマネージャー等）場合は`None`。
    """
    if mime_data is None or not mime_data.hasText():
        return None
    if is_excluded_from_history(mime_data):
        return None
    text = mime_data.text()
    if not text.strip() or len(text) > MAX_TEXT_LENGTH:
        return None
    return text


def is_excluded_from_history(mime_data: QMimeData) -> bool:
    """コピー元が、この内容をクリップボード履歴に残さないよう求めているかどうか。

    Windowsでは、パスワードマネージャー等がパスワードをコピーするときに、履歴ツール向けの印となる
    クリップボード形式を一緒に登録する。Qtはこれらを`application/x-qt-windows-mime;value="<形式名>"`
    という形式名で見せるため、その形式名で判定する。
    """
    for mime_format in mime_data.formats():
        name = _windows_format_name(mime_format)
        if name is None:
            continue
        if name in EXCLUDE_FORMAT_NAMES:
            return True
        if name == CAN_INCLUDE_IN_HISTORY_FORMAT_NAME and not _is_nonzero_dword(mime_data.data(mime_format).data()):
            return True
    return False


def _windows_format_name(mime_format: str) -> str | None:
    """Qtが付けたWindowsのクリップボード形式名から、元の形式名を取り出す。該当しない形式なら`None`を返す。"""
    if not mime_format.startswith(WINDOWS_MIME_PREFIX):
        return None
    return mime_format[len(WINDOWS_MIME_PREFIX) :].rstrip('"')


def _is_nonzero_dword(raw: bytes) -> bool:
    """DWORD（4バイト・リトルエンディアン）として0以外の値かどうか。読み取れない場合は記録しない側に倒してFalse。"""
    if len(raw) < 4:
        return False
    return int.from_bytes(raw[:4], "little") != 0


class ClipboardWatcher(QObject):
    """クリップボードの変更を監視し、履歴に記録してよいテキストがコピーされたら`text_copied`で通知する。

    監視対象のクリップボードは外から渡す（テストでは本物のシステムのクリップボードに触れずに済むよう、
    同じシグナル・メソッドを持つ偽物を渡す）。
    """

    text_copied = Signal(str)
    """履歴に記録してよいテキストがコピーされた。"""

    def __init__(self, clipboard: QClipboard, parent: QObject | None = None) -> None:
        """初期化。

        Args:
            clipboard: 監視するクリップボード（通常は`QGuiApplication.clipboard()`）。
        """
        super().__init__(parent)
        self._clipboard = clipboard
        self._paused = False
        clipboard.dataChanged.connect(self._on_data_changed)

    # ====================
    # Public
    # ====================
    @property
    def paused(self) -> bool:
        """記録を一時停止しているかどうか。"""
        return self._paused

    def set_paused(self, paused: bool) -> None:
        """記録を一時停止・再開する。停止中にコピーされた内容は、再開しても記録しない。"""
        self._paused = paused

    def copy_text(self, text: str) -> None:
        """テキストをクリップボードへコピーする（履歴の項目を再利用するとき用）。"""
        self._clipboard.setText(text)

    # ====================
    # Private
    # ====================
    def _on_data_changed(self) -> None:
        """クリップボードが変更されたら、記録してよいテキストであれば通知する。"""
        if self._paused:
            return
        text = extract_recordable_text(self._clipboard.mimeData())
        if text is not None:
            self.text_copied.emit(text)
