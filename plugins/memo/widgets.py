"""メモ本文編集用のテキストエディタ。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QTextEdit, QWidget

STYLESHEET = """
/* Ctrl+ホイールで拡大縮小する本文欄は、他の部品と違いptでサイズ指定する。
   pxで指定するとフォントのポイントサイズが無効になり、zoomIn/zoomOutが無反応になるため。 */
NoteTextEdit {
    font-size: 9pt;
}
"""
"""このファイルのウィジェット向けに、アプリケーション全体のスタイルシートへ追加する指定。"""


class NoteTextEdit(QTextEdit):
    """メモ本文編集用のテキストエディタ。

    クリップボードに書式（フォントサイズ・色等）付きのテキストがあっても、
    貼り付け時は常にプレーンテキストとして挿入し、通常のデザインに揃える。
    Ctrl+マウスホイールで表示倍率を拡大縮小できる。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。

        zoomIn/zoomOutを機能させるためのフォントサイズのpt指定は、このクラス自身に
        setStyleSheetするのではなく、`STYLESHEET`でアプリケーション全体のスタイルシートへ
        クラス名`NoteTextEdit`宛に追加している（ウィジェット単体へのsetStyleSheetでは
        font-sizeが反映されないため）。
        """
        super().__init__(parent)
        self.setAcceptRichText(False)

    # ====================
    # Override
    # ====================
    def wheelEvent(self, event: QWheelEvent) -> None:
        """Ctrl押下中はホイールで表示倍率を拡大縮小し、それ以外は通常のスクロールに任せる。"""
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoomIn(1)
            elif delta < 0:
                self.zoomOut(1)
            event.accept()
            return
        super().wheelEvent(event)
