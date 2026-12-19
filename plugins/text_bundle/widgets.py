"""テキスト圧縮の画面で使うウィジェット部品と、そのスタイルシート。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMimeData, QSize, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QFrame, QLabel, QLineEdit, QSizePolicy, QWidget

from main.ui import ACCENT, BORDER, INPUT_BG, SELECTION_BG, TEXT

from .constants import MAX_LISTED_NAMES

STYLESHEET = f"""
TextBundleDropArea {{
    background-color: {INPUT_BG};
    border: 2px dashed {BORDER};
}}
TextBundleDropArea[dropActive="true"] {{
    background-color: {SELECTION_BG};
    border: 2px dashed {ACCENT};
}}
/* 一覧はドロップ枠の中に置くため、一覧自身の枠と背景は消して、枠の線と色（ドラッグ中の強調）を見せる。 */
TextBundleDropArea QListWidget {{
    background-color: transparent;
    border: none;
}}
TextBundleDropArea QLabel {{
    background-color: transparent;
}}
/* ツールバーの状態表示は帯の幅いっぱいに広がるため、背景を透過させて帯の色と下線を隠さないようにする。 */
TextBundleElidedLabel {{
    background-color: transparent;
}}
/* 本体のテーマはQPushButtonのオン状態に見た目を付けないため、ツールバーの「圧縮」「解凍」の切り替えに付ける。 */
QPushButton[textBundleMode="true"] {{
    padding: 4px 16px;
}}
QPushButton[textBundleMode="true"]:checked {{
    background-color: {SELECTION_BG};
    border-color: {ACCENT};
    color: {TEXT};
    font-weight: 700;
}}
"""
"""このプラグインのウィジェット向けに、アプリケーション全体のスタイルシートへ追加する指定。"""


def local_paths_from_mime(mime: QMimeData) -> list[Path]:
    """ドラッグ中のデータから、ローカルのファイル・フォルダのパスを取り出す。"""
    if not mime.hasUrls():
        return []
    return [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]


def format_size(size: int) -> str:
    """バイト数を、ツールバーや一覧に表示する短い文字列にする。"""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def bullet_list(names: list[str]) -> str:
    """ダイアログに並べて見せるファイル名の一覧。多すぎる分は件数だけにする。"""
    lines = [f"・{name}" for name in names[:MAX_LISTED_NAMES]]
    if len(names) > MAX_LISTED_NAMES:
        lines.append(f"…ほか{len(names) - MAX_LISTED_NAMES}件")
    return "\n".join(lines)


def _accept_as_copy(event: QDropEvent) -> bool:
    """ドロップを「コピー」として受け付ける。コピーできないドラッグなら受け付けない。

    エクスプローラーからのドラッグを「移動」として受け付けると、ドロップ後にエクスプローラーが元の
    ファイルを削除することがあるため、ドラッグ元が何を提案していても必ずコピーにする。
    """
    if not event.possibleActions() & Qt.DropAction.CopyAction:
        event.ignore()
        return False
    event.setDropAction(Qt.DropAction.CopyAction)
    event.accept()
    return True


class TextBundleDropArea(QFrame):
    """ファイル・フォルダのドロップを受け付ける枠。ドラッグ中は枠を強調表示する。

    中に置いた一覧やラベルはドロップを受け付けないため、その上でのドロップもこの枠が受け取る。
    """

    paths_dropped = Signal(list)
    """ドロップされたファイル・フォルダの絶対パス（`list[Path]`）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setProperty("dropActive", False)

    # ====================
    # Override
    # ====================
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """ローカルのファイル・フォルダのドラッグなら受け付けて、枠を強調する。"""
        if not local_paths_from_mime(event.mimeData()):
            event.ignore()
            return
        if _accept_as_copy(event):
            self._set_drop_active(True)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """枠の中を動いている間も、コピーとして受け付け続ける。"""
        _accept_as_copy(event)

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """枠の外へ出たら、強調をやめる。"""
        self._set_drop_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """ドロップされたファイル・フォルダのパスを知らせる。"""
        self._set_drop_active(False)
        paths = local_paths_from_mime(event.mimeData())
        if not paths or not _accept_as_copy(event):
            event.ignore()
            return
        self.paths_dropped.emit(paths)

    # ====================
    # Private
    # ====================
    def _set_drop_active(self, active: bool) -> None:
        """ドラッグ中の強調表示を切り替える（表示後にプロパティを変えたため、スタイルを当て直す）。"""
        if self.property("dropActive") == active:
            return
        self.setProperty("dropActive", active)
        self.style().unpolish(self)
        self.style().polish(self)


class TextBundleFolderEdit(QLineEdit):
    """フォルダのパスを入力する欄。フォルダをドロップすると、そのパスが入る。"""

    folder_dropped = Signal()
    """フォルダがドロップされ、入力内容が変わった。"""

    # ====================
    # Override
    # ====================
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """フォルダ1つのドラッグなら受け付ける。ファイルのURLを文字として入れてしまわないよう、それ以外は断る。"""
        if not event.mimeData().hasUrls():
            super().dragEnterEvent(event)
            return
        if self._dropped_folder(event.mimeData()) is None:
            event.ignore()
            return
        _accept_as_copy(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """フォルダ1つのドラッグなら、欄の中を動いている間も受け付け続ける。"""
        if not event.mimeData().hasUrls():
            super().dragMoveEvent(event)
            return
        if self._dropped_folder(event.mimeData()) is None:
            event.ignore()
            return
        _accept_as_copy(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """ドロップされたフォルダのパスを入力欄に入れる。"""
        if not event.mimeData().hasUrls():
            super().dropEvent(event)
            return
        folder = self._dropped_folder(event.mimeData())
        if folder is None or not _accept_as_copy(event):
            event.ignore()
            return
        self.setText(str(folder))
        self.folder_dropped.emit()

    # ====================
    # Private
    # ====================
    def _dropped_folder(self, mime: QMimeData) -> Path | None:
        """ドラッグ中のデータがフォルダ1つなら、そのパスを返す。"""
        paths = local_paths_from_mime(mime)
        if len(paths) != 1 or not paths[0].is_dir():
            return None
        return paths[0]


class TextBundleElidedLabel(QLabel):
    """幅に収まらない文字列を、末尾を「…」で省略して1行で表示するラベル。

    通常のQLabelは文字列の長さに応じて最小幅が広がるため、長いメッセージ（パスを含む等）を入れると
    パネルを狭くしたときにツールバーがはみ出す。幅は親のレイアウトに任せ、描画時に収まる長さへ省略する。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    # ====================
    # Override
    # ====================
    def minimumSizeHint(self) -> QSize:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """文字列の長さに関わらず、横方向の最小幅を0にする。"""
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, event: QPaintEvent) -> None:
        """幅に収まるよう末尾を省略した文字列を描画する。"""
        painter = QPainter(self)
        rect = self.contentsRect()
        elided = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, int(self.alignment() | Qt.AlignmentFlag.AlignVCenter), elided)
