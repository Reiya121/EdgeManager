"""テキスト圧縮の「圧縮」画面。
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .codec import encode_bundle
from .constants import MAX_SOURCE_FILES
from .file_io import (
    NotTextFileError,
    assign_bundle_paths,
    collect_sources,
    looks_like_bundle_file,
    read_text_file,
    suggest_bundle_file_name,
    write_bundle_text,
)
from .models import BundledFile, BundleFormat, CollectResult, SourceFile, TextBundleSettings
from .widgets import TextBundleDropArea, bullet_list, format_size

logger = logging.getLogger(__name__)

_PLACEHOLDER_TEXT = "ここにファイルやフォルダをドロップ\n（py・md・qss などのテキストファイル）"
_SAVE_FILTER = "テキスト (*.txt);;すべてのファイル (*)"
_FORMAT_ITEMS: tuple[tuple[BundleFormat, str, str], ...] = (
    (
        BundleFormat.COMPRESSED,
        "圧縮（zlib + Base64）",
        "短くなり、チャット等に貼っても崩れにくい。中身は解凍するまで読めない",
    ),
    (
        BundleFormat.PLAIN,
        "プレーン（そのまま読める）",
        "ファイルの内容をそのまま並べる。人やAIがそのまま読めるが、短くはならない",
    ),
)
"""形式の選択肢（形式・表示名・説明）。"""


def _path_key(path: Path) -> str:
    """同じファイルかどうかを比べるためのキー（Windowsのパスは大文字・小文字を区別しない）。"""
    return str(path).casefold()


class TextBundleCompressPage(QWidget):
    """ドロップしたファイルを一覧にし、1つのテキストにまとめて、ファイルへ保存またはクリップボードへコピーする画面。

    ファイルの内容は、保存・コピーするときに読み直す（一覧に追加した後の編集も反映するため）。
    """

    summary_changed = Signal()
    """一覧の件数・大きさが変わった（`summary()`の内容が変わった）。"""
    message_posted = Signal(str)
    """操作結果を一時的に知らせるメッセージ。"""
    settings_changed = Signal()
    """設定（形式・保存先フォルダ）を変えたので、保存してほしい。"""
    bundle_file_dropped = Signal(object)
    """圧縮したテキストのファイル（`Path`）がドロップされ、解凍したいと選ばれた。"""

    def __init__(self, settings: TextBundleSettings, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            settings: このプラグインの設定。形式・保存先フォルダを変えたら直接書き換え、`settings_changed`で知らせる。
        """
        super().__init__(parent)
        self._settings = settings
        self._sources: list[SourceFile] = []

        self._list = QListWidget()
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._show_context_menu)
        delete_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Delete), self._list)
        delete_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete_shortcut.activated.connect(self._remove_selected)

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

        self._format_combo = QComboBox()
        for bundle_format, label, description in _FORMAT_ITEMS:
            self._format_combo.addItem(label, bundle_format.value)
            self._format_combo.setItemData(self._format_combo.count() - 1, description, Qt.ItemDataRole.ToolTipRole)
        self._format_combo.setCurrentIndex(self._format_combo.findData(settings.bundle_format.value))
        self._format_combo.currentIndexChanged.connect(self._on_format_changed)

        self._clear_button = QPushButton("クリア")
        self._clear_button.setToolTip("一覧を空にする（ファイル自体は削除しない）")
        self._clear_button.clicked.connect(self._clear)

        self._save_button = QPushButton("ファイルに保存...")
        self._save_button.clicked.connect(self._save_to_file)

        self._copy_button = QPushButton("クリップボードにコピー")
        self._copy_button.setProperty("primary", True)
        self._copy_button.clicked.connect(self._copy_to_clipboard)

        format_label = QLabel("形式")
        format_label.setProperty("dim", True)
        option_row = QHBoxLayout()
        option_row.setSpacing(8)
        option_row.addWidget(format_label)
        option_row.addWidget(self._format_combo, 1)
        option_row.addWidget(self._clear_button)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        action_row.addWidget(self._save_button, 1)
        action_row.addWidget(self._copy_button, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addWidget(drop_area, 1)
        layout.addLayout(option_row)
        layout.addLayout(action_row)

        self._refresh_list()

    # ====================
    # Public
    # ====================
    def summary(self) -> str:
        """ツールバーに表示する、一覧のファイル数と合計の大きさ。"""
        total = sum(source.size for source in self._sources)
        return f"FILES: {len(self._sources)}  SIZE: {format_size(total)}"

    def add_paths(self, paths: list[Path]) -> None:
        """ファイル・フォルダを一覧に追加する。フォルダは中のテキストファイルをすべて追加する。"""
        result = collect_sources(paths, MAX_SOURCE_FILES - len(self._sources))
        known = {_path_key(source.path) for source in self._sources}
        added = 0
        for source in result.sources:
            key = _path_key(source.path)
            if key in known:
                continue
            known.add(key)
            self._sources.append(source)
            added += 1
        for skipped in result.skipped:
            logger.info(f"圧縮の対象にしませんでした: {skipped.path}（{skipped.reason}）")

        # 圧縮したテキストの中でも、フォルダごとにまとまって並ぶようにパスの順に並べる
        self._sources.sort(key=lambda source: [part.casefold() for part in source.path.parts])
        self._refresh_list()
        self.message_posted.emit(self._describe_added(added, result))

    # ====================
    # Private - 一覧
    # ====================
    def _on_paths_dropped(self, paths: list[Path]) -> None:
        """ドロップされたものを一覧に追加する。圧縮したテキストのファイル1つなら、解凍するかを尋ねる。"""
        if len(paths) == 1 and paths[0].is_file() and looks_like_bundle_file(paths[0]):
            reply = QMessageBox.question(
                self,
                "圧縮したテキスト",
                f"{paths[0].name} は圧縮したテキストのようです。解凍しますか？\n\n"
                "「いいえ」を選ぶと、このファイル自体を圧縮の一覧に追加します。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.bundle_file_dropped.emit(paths[0])
                return
            if reply != QMessageBox.StandardButton.No:
                return
        self.add_paths(paths)

    def _refresh_list(self) -> None:
        """`_sources`の内容で一覧を作り直す。"""
        self._list.clear()
        for source, bundle_path in zip(self._sources, assign_bundle_paths(self._sources)):
            item = QListWidgetItem(bundle_path)
            item.setToolTip(f"{source.path}\n{format_size(source.size)}")
            self._list.addItem(item)

        has_sources = bool(self._sources)
        self._list.setVisible(has_sources)
        self._placeholder_label.setVisible(not has_sources)
        for button in (self._clear_button, self._save_button, self._copy_button):
            button.setEnabled(has_sources)
        self.summary_changed.emit()

    def _show_context_menu(self, pos: QPoint) -> None:
        """一覧の右クリックメニュー（選択したファイルを外す・すべて外す）。"""
        if not self._sources:
            return
        menu = QMenu(self)
        remove_action = menu.addAction("一覧から外す")
        remove_action.setEnabled(bool(self._list.selectedItems()))
        clear_action = menu.addAction("すべて外す")
        action = menu.exec(self._list.viewport().mapToGlobal(pos))
        if action == remove_action:
            self._remove_selected()
        elif action == clear_action:
            self._clear()

    def _remove_selected(self) -> None:
        """選択したファイルを一覧から外す（ファイル自体は削除しない）。"""
        rows = sorted({self._list.row(item) for item in self._list.selectedItems()}, reverse=True)
        if not rows:
            return
        for row in rows:
            del self._sources[row]
        self._refresh_list()
        self.message_posted.emit(f"{len(rows)}ファイルを一覧から外しました")

    def _clear(self) -> None:
        """一覧を空にする（ファイル自体は削除しない）。"""
        self._sources.clear()
        self._refresh_list()

    def _describe_added(self, added: int, result: CollectResult) -> str:
        """一覧に追加した結果を、ツールバーに表示する1行のメッセージにする。"""
        parts = [f"{added}ファイルを追加しました"]
        if len(result.skipped) == 1:
            skipped = result.skipped[0]
            parts.append(f"{skipped.path.name} は対象外（{skipped.reason}）")
        elif result.skipped:
            parts.append(f"{len(result.skipped)}ファイルは対象外（バイナリ等）")
        if result.limit_reached:
            parts.append(f"上限の{MAX_SOURCE_FILES}ファイルに達したため、残りは追加していません")
        return "。".join(parts)

    # ====================
    # Private - 圧縮
    # ====================
    def _on_format_changed(self, index: int) -> None:
        """選んだ形式を設定に反映する。"""
        self._settings.bundle_format = BundleFormat(self._format_combo.itemData(index))
        self.settings_changed.emit()

    def _build_bundle(self) -> tuple[str, int] | None:
        """一覧のファイルを読み直して、1つのテキストにまとめる。

        読み込めないファイルがあれば、それを除いて続けるかを尋ねる。

        Returns:
            (まとめたテキスト, まとめたファイル数)。やめた場合や、まとめるファイルが無い場合は`None`。
        """
        files: list[BundledFile] = []
        failures: list[str] = []
        for source, bundle_path in zip(self._sources, assign_bundle_paths(self._sources)):
            try:
                files.append(read_text_file(source.path, bundle_path))
            except NotTextFileError as error:
                logger.warning(f"圧縮するファイルを読み込めませんでした: {source.path}（{error}）")
                failures.append(f"{bundle_path}（{error}）")
            except OSError:
                logger.warning(f"圧縮するファイルを読み込めませんでした: {source.path}", exc_info=True)
                failures.append(f"{bundle_path}（読み込めません）")

        if failures and not files:
            QMessageBox.warning(
                self, "圧縮できません", f"どのファイルも読み込めませんでした。\n\n{bullet_list(failures)}"
            )
            return None
        if failures:
            reply = QMessageBox.question(
                self,
                "読み込めないファイル",
                f"次のファイルを読み込めませんでした。\n\n{bullet_list(failures)}\n\n"
                f"残りの{len(files)}ファイルだけで圧縮しますか？",
            )
            if reply != QMessageBox.StandardButton.Yes:
                return None
        return encode_bundle(files, self._settings.bundle_format), len(files)

    def _save_to_file(self) -> None:
        """まとめたテキストを、選んだファイルに保存する。"""
        built = self._build_bundle()
        if built is None:
            return
        text, count = built

        start_dir = Path(self._settings.save_dir) if self._settings.save_dir else Path.home()
        default_path = start_dir / suggest_bundle_file_name(self._sources)
        file_name, _selected_filter = QFileDialog.getSaveFileName(
            self, "圧縮したテキストを保存", str(default_path), _SAVE_FILTER
        )
        if not file_name:
            return
        path = Path(file_name)
        try:
            write_bundle_text(path, text)
        except OSError:
            logger.exception(f"圧縮したテキストを保存できませんでした: {path}")
            QMessageBox.warning(self, "保存できません", f"ファイルに保存できませんでした。\n\n{path}")
            return

        self._settings.save_dir = str(path.parent)
        self.settings_changed.emit()
        self.message_posted.emit(f"{count}ファイルを {path.name} に保存しました（{len(text):,}文字）")

    def _copy_to_clipboard(self) -> None:
        """まとめたテキストを、クリップボードへコピーする。"""
        built = self._build_bundle()
        if built is None:
            return
        text, count = built
        QGuiApplication.clipboard().setText(text)
        self.message_posted.emit(f"{count}ファイルをクリップボードにコピーしました（{len(text):,}文字）")
