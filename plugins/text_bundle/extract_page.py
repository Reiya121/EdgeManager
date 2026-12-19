"""テキスト圧縮の「解凍」画面。
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .codec import BundleDecodeError, decode_bundle
from .file_io import NotTextFileError, read_bundle_text, resolve_output_path, write_bundled_file
from .models import BundledFile, TextBundleSettings
from .widgets import TextBundleDropArea, TextBundleFolderEdit, bullet_list, format_size

logger = logging.getLogger(__name__)

_PLACEHOLDER_TEXT = "ここに圧縮したテキストのファイルをドロップ\n（またはクリップボードから読み込む）"
_CLIPBOARD_SOURCE_NAME = "クリップボード"


def _encoded_size(file: BundledFile) -> int:
    """取り出したファイルを書き出したときのおおよそのバイト数（表示用）。"""
    return len(file.text.encode(file.encoding, errors="replace")) + (3 if file.bom else 0)


class TextBundleExtractPage(QWidget):
    """圧縮したテキストを読み込み、中のファイルを指定したフォルダへ書き出す画面。

    圧縮したテキストは、ファイルのドロップか、クリップボードから読み込む。
    """

    summary_changed = Signal()
    """読み込んだファイルの件数・大きさが変わった（`summary()`の内容が変わった）。"""
    message_posted = Signal(str)
    """操作結果を一時的に知らせるメッセージ。"""
    settings_changed = Signal()
    """設定（解凍先のフォルダ）を変えたので、保存してほしい。"""

    def __init__(self, settings: TextBundleSettings, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            settings: このプラグインの設定。解凍先のフォルダを変えたら直接書き換え、`settings_changed`で知らせる。
        """
        super().__init__(parent)
        self._settings = settings
        self._files: list[BundledFile] = []

        self._list = QListWidget()
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)

        self._placeholder_label = QLabel(_PLACEHOLDER_TEXT)
        self._placeholder_label.setProperty("dim", True)
        self._placeholder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder_label.setWordWrap(True)

        drop_area = TextBundleDropArea()
        drop_area.paths_dropped.connect(self._on_paths_dropped)
        drop_layout = QVBoxLayout(drop_area)
        drop_layout.setContentsMargins(2, 2, 2, 2)
        drop_layout.addWidget(self._list, 1)
        drop_layout.addWidget(self._placeholder_label, 1)

        self._output_edit = TextBundleFolderEdit()
        self._output_edit.setPlaceholderText("解凍先のフォルダ（フォルダをドロップしても指定できる）")
        self._output_edit.setText(settings.output_dir)
        self._output_edit.editingFinished.connect(self._store_output_dir)
        self._output_edit.folder_dropped.connect(self._store_output_dir)

        browse_button = QPushButton("参照...")
        browse_button.clicked.connect(self._browse_output_dir)

        open_button = QPushButton("開く")
        open_button.setToolTip("解凍先のフォルダをエクスプローラーで開く")
        open_button.clicked.connect(self._open_output_dir)

        paste_button = QPushButton("クリップボードから読み込む")
        paste_button.clicked.connect(self._load_from_clipboard)

        self._extract_button = QPushButton("解凍")
        self._extract_button.setProperty("primary", True)
        self._extract_button.clicked.connect(self._extract)

        output_label = QLabel("出力先")
        output_label.setProperty("dim", True)
        output_row = QHBoxLayout()
        output_row.setSpacing(8)
        output_row.addWidget(output_label)
        output_row.addWidget(self._output_edit, 1)
        output_row.addWidget(browse_button)
        output_row.addWidget(open_button)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        action_row.addWidget(paste_button, 1)
        action_row.addWidget(self._extract_button, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addWidget(drop_area, 1)
        layout.addLayout(output_row)
        layout.addLayout(action_row)

        self._refresh_list()

    # ====================
    # Public
    # ====================
    def summary(self) -> str:
        """ツールバーに表示する、読み込んだファイル数と合計の大きさ。"""
        total = sum(_encoded_size(file) for file in self._files)
        return f"FILES: {len(self._files)}  SIZE: {format_size(total)}"

    def load_bundle_file(self, path: Path) -> None:
        """圧縮したテキストを保存したファイルを読み込み、中のファイルを一覧に表示する。"""
        try:
            text = read_bundle_text(path)
        except NotTextFileError as error:
            logger.warning(f"圧縮したテキストを読み込めませんでした: {path}（{error}）")
            QMessageBox.warning(self, "読み込めません", f"{path.name} を読み込めませんでした（{error}）。")
            return
        except OSError:
            logger.warning(f"圧縮したテキストを読み込めませんでした: {path}", exc_info=True)
            QMessageBox.warning(self, "読み込めません", f"{path.name} を読み込めませんでした。\n\n{path}")
            return
        self._load_text(text, path.name)

    # ====================
    # Private - 読み込み
    # ====================
    def _on_paths_dropped(self, paths: list[Path]) -> None:
        """ドロップされた、圧縮したテキストのファイルを読み込む。"""
        if len(paths) != 1 or not paths[0].is_file():
            self.message_posted.emit("圧縮したテキストのファイルを1つだけドロップしてください")
            return
        self.load_bundle_file(paths[0])

    def _load_from_clipboard(self) -> None:
        """クリップボードのテキストを、圧縮したテキストとして読み込む。"""
        text = QGuiApplication.clipboard().text()
        if not text.strip():
            self.message_posted.emit("クリップボードにテキストがありません")
            return
        self._load_text(text, _CLIPBOARD_SOURCE_NAME)

    def _load_text(self, text: str, source_name: str) -> None:
        """圧縮したテキストを解読し、中のファイルを一覧に表示する。"""
        try:
            files = decode_bundle(text)
        except BundleDecodeError as error:
            logger.warning(f"{source_name}の内容を解凍できませんでした: {error}")
            QMessageBox.warning(self, "解凍できません", f"{source_name}の内容を解凍できませんでした。\n\n{error}")
            return
        self._files = files
        self._refresh_list()
        self.message_posted.emit(f"{source_name}から{len(files)}ファイルを読み込みました")

    def _refresh_list(self) -> None:
        """`_files`の内容で一覧を作り直す。"""
        self._list.clear()
        for file in self._files:
            item = QListWidgetItem(file.path)
            bom = "（BOM付き）" if file.bom else ""
            item.setToolTip(f"{file.encoding}{bom}  {format_size(_encoded_size(file))}")
            self._list.addItem(item)

        has_files = bool(self._files)
        self._list.setVisible(has_files)
        self._placeholder_label.setVisible(not has_files)
        self._extract_button.setEnabled(has_files)
        self.summary_changed.emit()

    # ====================
    # Private - 出力先
    # ====================
    def _store_output_dir(self) -> None:
        """入力欄の出力先を、設定に反映する。"""
        value = self._output_edit.text().strip()
        if value == self._settings.output_dir:
            return
        self._settings.output_dir = value
        self.settings_changed.emit()

    def _browse_output_dir(self) -> None:
        """フォルダを選ぶダイアログで、出力先を選ばせる。"""
        start = self._output_edit.text().strip().strip('"') or str(Path.home())
        directory = QFileDialog.getExistingDirectory(self, "解凍先のフォルダを選択", start)
        if not directory:
            return
        self._output_edit.setText(str(Path(directory)))
        self._store_output_dir()

    def _open_output_dir(self) -> None:
        """出力先のフォルダを、エクスプローラーで開く。"""
        output_dir = Path(self._output_edit.text().strip().strip('"'))
        if not self._output_edit.text().strip() or not output_dir.is_dir():
            self.message_posted.emit("出力先のフォルダがありません")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(output_dir)))

    def _resolve_output_dir(self) -> Path | None:
        """解凍先のフォルダを決める。未入力ならダイアログで選ばせる。

        Returns:
            解凍先のフォルダの絶対パス。選ばなかった・不正な場合は`None`。
        """
        if not self._output_edit.text().strip():
            self._browse_output_dir()
        # エクスプローラーの「パスのコピー」は前後に`"`が付くため、取り除いてから使う
        text = self._output_edit.text().strip().strip('"')
        if not text:
            return None
        output_dir = Path(text)
        if not output_dir.is_absolute():
            QMessageBox.warning(
                self, "出力先が不正です", "出力先には、ドライブから始まるフォルダのパスを指定してください。"
            )
            return None
        self._store_output_dir()
        return output_dir

    # ====================
    # Private - 解凍
    # ====================
    def _extract(self) -> None:
        """読み込んだファイルを、出力先のフォルダへ書き出す。同じ名前のファイルがあれば扱いを尋ねる。"""
        if not self._files:
            return
        output_dir = self._resolve_output_dir()
        if output_dir is None:
            return
        try:
            targets = [(file, resolve_output_path(output_dir, file.path)) for file in self._files]
        except BundleDecodeError as error:
            # 読み込んだ時点で確かめているため通常は起きないが、不正な場所へは書き出さない
            logger.warning(f"解凍先のパスを決められませんでした: {error}")
            QMessageBox.warning(self, "解凍できません", str(error))
            return

        existing = [file.path for file, target in targets if target.exists()]
        overwrite = True
        if existing:
            choice = self._ask_overwrite(existing)
            if choice is None:
                return
            overwrite = choice

        written = 0
        kept = 0
        failures: list[str] = []
        for file, target in targets:
            if not overwrite and target.exists():
                kept += 1
                continue
            try:
                write_bundled_file(target, file)
            except (OSError, UnicodeEncodeError):
                logger.warning(f"解凍したファイルを書き込めませんでした: {target}", exc_info=True)
                failures.append(file.path)
                continue
            written += 1

        message = f"{written}ファイルを {output_dir} に解凍しました"
        if kept:
            message += f"（既存の{kept}ファイルはそのまま）"
        self.message_posted.emit(message)
        if failures:
            QMessageBox.warning(
                self, "書き込めなかったファイル", f"次のファイルを書き込めませんでした。\n\n{bullet_list(failures)}"
            )

    def _ask_overwrite(self, existing: list[str]) -> bool | None:
        """出力先に同じ名前のファイルがあるとき、上書きするかを尋ねる。

        Returns:
            上書きするなら`True`、既存のファイルを残すなら`False`、やめるなら`None`。
        """
        box = QMessageBox(
            QMessageBox.Icon.Question,
            "同じ名前のファイル",
            f"出力先に同じ名前のファイルが{len(existing)}件あります。\n\n{bullet_list(existing)}",
            QMessageBox.StandardButton.NoButton,
            self,
        )
        overwrite_button = box.addButton("上書きする", QMessageBox.ButtonRole.AcceptRole)
        keep_button = box.addButton("既存のファイルは残す", QMessageBox.ButtonRole.ActionRole)
        cancel_button = box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked == overwrite_button:
            return True
        if clicked == keep_button:
            return False
        return None
