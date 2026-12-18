"""トレイメニューに項目のない設定（表示/非表示の待ち時間・端ごとのパネルサイズ）を編集するダイアログ。
"""

from __future__ import annotations

import dataclasses

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QKeySequenceEdit,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from main.core.models import MAX_HIDE_DELAY_MS, MAX_PANEL_SIZE, MAX_SHOW_DELAY_MS, Edge, EdgeModeSettings
from main.ui.edge_display_controller import MIN_PANEL_SIZE, POLL_INTERVAL_MS
from main.ui.global_hotkey import normalize_hotkey

_WINDOW_TITLE = "Edge Manager 設定"
_PANEL_SIZE_STEP_PX = 20
_PANEL_SIZE_LABELS: tuple[tuple[Edge, str], ...] = (
    ("top", "上端パネルの高さ"),
    ("left", "左端パネルの幅"),
    ("right", "右端パネルの幅"),
)
_DELAY_NOTE = (
    f"カーソル位置は{POLL_INTERVAL_MS}ms間隔で確認するため、待ち時間は{POLL_INTERVAL_MS}ms単位に切り上がります。"
)


def _make_spin_box(minimum: int, maximum: int, step: int, suffix: str) -> QSpinBox:
    """範囲・増減幅・単位を指定した数値入力欄を作る。"""
    spin_box = QSpinBox()
    spin_box.setRange(minimum, maximum)
    spin_box.setSingleStep(step)
    spin_box.setSuffix(suffix)
    return spin_box


class SettingsDialog(QDialog):
    """待ち時間・強制表示ショートカット・端ごとのパネルサイズを編集するダイアログ。

    表示位置やフルスクリーン時の動作など、トレイメニューから直接切り替えられる設定はここには並べない。
    OKで閉じた後に`result_settings()`で編集結果を取り出し、呼び出し側でコントローラーへ反映する。
    """

    def __init__(self, settings: EdgeModeSettings, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            settings: 編集前の設定。このダイアログで扱わない項目（表示位置など）は
                `result_settings()`でもそのまま引き継ぐ。
        """
        super().__init__(parent)
        self._settings = settings
        self.setWindowTitle(_WINDOW_TITLE)

        self._show_delay_spin = _make_spin_box(0, MAX_SHOW_DELAY_MS, POLL_INTERVAL_MS, " ms")
        self._show_delay_spin.setToolTip("カーソルが端に触れてから、パネルを表示するまでの時間")
        self._hide_delay_spin = _make_spin_box(0, MAX_HIDE_DELAY_MS, POLL_INTERVAL_MS, " ms")
        self._hide_delay_spin.setToolTip("カーソルがパネルの外に出てから、パネルを隠すまでの時間")
        self._panel_size_spins: dict[Edge, QSpinBox] = {
            edge: _make_spin_box(MIN_PANEL_SIZE, MAX_PANEL_SIZE, _PANEL_SIZE_STEP_PX, " px")
            for edge, _ in _PANEL_SIZE_LABELS
        }
        self._global_hotkey_edit = QKeySequenceEdit()
        self._global_hotkey_edit.setMaximumSequenceLength(1)
        # Qtの既定ではTab/Backtabを「入力確定」として扱うため、Ctrl+Tab等を記録できない。
        # すべて通常のキー入力として受け取り、確定はダイアログのOKボタンで行う。
        self._global_hotkey_edit.setFinishingKeyCombinations([])
        self._global_hotkey_edit.setClearButtonEnabled(True)
        self._global_hotkey_edit.setToolTip(
            "フルスクリーン中などでもパネルを強制表示します。空欄にすると無効になります。"
        )

        form = QFormLayout()
        form.addRow("表示までの待ち時間", self._show_delay_spin)
        form.addRow("隠すまでの猶予", self._hide_delay_spin)
        form.addRow("強制表示ショートカット", self._global_hotkey_edit)
        for edge, label in _PANEL_SIZE_LABELS:
            form.addRow(label, self._panel_size_spins[edge])

        note_label = QLabel(_DELAY_NOTE)
        note_label.setProperty("dim", True)
        note_label.setWordWrap(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.RestoreDefaults
        )
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("キャンセル")
        buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).setText("既定に戻す")
        buttons.accepted.connect(self._accept_if_valid)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(self.restore_defaults)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note_label)
        layout.addWidget(buttons)

        self._load_values(settings)

    # ====================
    # Public
    # ====================
    def result_settings(self) -> EdgeModeSettings:
        """編集前の設定に、このダイアログで編集した値を反映した設定を返す。"""
        hotkey = normalize_hotkey(
            self._global_hotkey_edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        )
        assert hotkey is not None
        return dataclasses.replace(
            self._settings,
            show_delay_ms=self._show_delay_spin.value(),
            hide_delay_ms=self._hide_delay_spin.value(),
            panel_sizes={edge: spin.value() for edge, spin in self._panel_size_spins.items()},
            global_hotkey=hotkey,
        )

    def restore_defaults(self) -> None:
        """入力欄を既定値に戻す（OKを押すまでは反映しない）。"""
        self._load_values(EdgeModeSettings())

    # ====================
    # Private
    # ====================
    def _load_values(self, settings: EdgeModeSettings) -> None:
        """設定の値を各入力欄へ表示する。"""
        self._show_delay_spin.setValue(settings.show_delay_ms)
        self._hide_delay_spin.setValue(settings.hide_delay_ms)
        self._global_hotkey_edit.setKeySequence(settings.global_hotkey)
        for edge, spin in self._panel_size_spins.items():
            spin.setValue(settings.panel_sizes[edge])

    def _accept_if_valid(self) -> None:
        """修飾キーを含む、Windowsで登録可能なキー設定の場合だけ確定する。"""
        key_sequence = self._global_hotkey_edit.keySequence()
        sequence = key_sequence.toString(QKeySequence.SequenceFormat.PortableText)
        if normalize_hotkey(sequence) is None:
            QMessageBox.warning(
                self,
                "ショートカットを確認してください",
                "強制表示ショートカットには、Ctrl・Alt・Shift・Winのいずれかを含む1組のキーを指定してください。",
            )
            return
        self.accept()
