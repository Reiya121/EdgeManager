"""管理者メニューの各画面で共通に使う部品。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
import logging
import sqlite3

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .calculation import format_period, period_containing
from .models import Period, PeriodUnit, User

logger = logging.getLogger(__name__)

PANEL_GAP = 6
"""左右に並べた一覧と、その間の境界線との間隔。"""

_PERIOD_LABEL_WIDTH = 180
"""期間の表示の最小の幅。期間の長さを切り替えても、隣のボタンの位置が動かないようにする。"""
_UNIT_LABELS = {PeriodUnit.DAY: "日", PeriodUnit.WEEK: "週", PeriodUnit.MONTH: "月"}
_CURRENT_PERIOD_LABELS = {PeriodUnit.DAY: "今日", PeriodUnit.WEEK: "今週", PeriodUnit.MONTH: "今月"}


class RsAdminPage(QWidget):
    """データベースの内容を表示・変更する画面の共通部分。"""

    changed = Signal()
    """変更を保存したときに発火する。"""

    # ====================
    # Public
    # ====================
    def reload(self) -> None:
        """データベースを読み直して表示する。派生クラスで実装する。"""
        raise NotImplementedError

    # ====================
    # Private
    # ====================
    def _apply(self, operation: Callable[[], object], conflict_message: str = "") -> bool:
        """変更を保存し、表示を更新して通知する。失敗した場合は理由を表示する。

        Args:
            operation: データベースを変更する処理。
            conflict_message: 名前の重複や、参照が残っている行の削除などで失敗した場合に表示する文。

        Returns:
            保存できたかどうか。
        """
        try:
            operation()
        except sqlite3.IntegrityError:
            logger.warning("登録内容の制約により、変更を保存しませんでした", exc_info=True)
            QMessageBox.warning(self, "保存できません", conflict_message or "登録内容に矛盾があるため保存できません。")
            return False
        except sqlite3.Error as e:
            logger.exception("変更を保存できませんでした")
            QMessageBox.warning(self, "保存できません", f"変更を保存できませんでした。\n{e}")
            return False
        self.reload()
        self.changed.emit()
        return True

    def _confirm_delete(self, name: str) -> bool:
        """削除してよいかを確認する。"""
        reply = QMessageBox.question(self, "削除の確認", f"「{name}」を削除しますか？")
        return reply == QMessageBox.StandardButton.Yes


class RsFormDialog(QDialog):
    """見出しの付いた入力欄を縦に並べ、「保存」「キャンセル」で閉じるダイアログの共通部分。"""

    def __init__(self, title: str, parent: QWidget) -> None:
        """初期化。入力欄は、派生クラスで`_form`に追加する。"""
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(340)

        self._form = QFormLayout()
        self._form.setSpacing(10)

        self._save_button = QPushButton("保存")
        self._save_button.setProperty("primary", True)
        self._save_button.setDefault(True)
        self._save_button.clicked.connect(self.accept)
        cancel_button = QPushButton("キャンセル")
        cancel_button.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self._save_button)
        buttons.addWidget(cancel_button)

        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.addLayout(self._form)
        layout.addLayout(buttons)


class RsPeriodBar(QWidget):
    """表示する期間を選ぶ部品（期間の長さ、前後への移動、今の期間に戻るボタン）。"""

    period_changed = Signal()
    """利用者が期間を変えたときに発火する。"""

    def __init__(self, units: Sequence[PeriodUnit], now: Callable[[], datetime], parent: QWidget | None = None) -> None:
        """初期化。先頭の長さで、今日を含む期間を選んでおく。

        Args:
            units: 選べる期間の長さ。
            now: 現在の日時を返す関数。
        """
        super().__init__(parent)
        self._units = units
        self._now = now
        # 今日を含む期間を選んでいる間は`None`にする。開いたまま日付が変わったときに、期間も進むようにするため
        self._day: date | None = None

        self._unit_combo = QComboBox()
        self._unit_combo.addItems([_UNIT_LABELS[unit] for unit in units])
        self._unit_combo.setHidden(len(units) == 1)
        # 長さを変えた結果、今日を含む期間になることがあるため、選び直したのと同じ扱いにする
        self._unit_combo.currentIndexChanged.connect(lambda: self._select(self._day))

        previous_button = QPushButton("◀")
        previous_button.setToolTip("前の期間")
        previous_button.clicked.connect(lambda: self._select(self._period().start - timedelta(days=1)))
        next_button = QPushButton("▶")
        next_button.setToolTip("次の期間")
        next_button.clicked.connect(lambda: self._select(self._period().end))

        self._label = QLabel()
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setMinimumWidth(_PERIOD_LABEL_WIDTH)

        self._current_button = QPushButton()
        self._current_button.clicked.connect(lambda: self._select(None))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        for widget in (self._unit_combo, previous_button, self._label, next_button, self._current_button):
            layout.addWidget(widget)

    # ====================
    # Public
    # ====================
    def refresh(self) -> Period:
        """今日の日付に合わせて表示を更新し、選択中の期間を返す。"""
        period = self._period()
        self._label.setText(format_period(period, self._unit()))
        self._current_button.setText(_CURRENT_PERIOD_LABELS[self._unit()])
        self._current_button.setEnabled(self._day is not None)
        return period

    # ====================
    # Private
    # ====================
    def _unit(self) -> PeriodUnit:
        """選択中の期間の長さを返す。"""
        return self._units[self._unit_combo.currentIndex()]

    def _period(self) -> Period:
        """選択中の期間を返す。"""
        return period_containing(self._day or self._now().date(), self._unit())

    def _select(self, day: date | None) -> None:
        """`day`を含む期間を選ぶ。`None`なら、今日を含む期間を選ぶ。"""
        current = period_containing(self._now().date(), self._unit())
        is_current = day is None or current.start <= day < current.end
        self._day = None if is_current else day
        self.period_changed.emit()


class RsUserFilter(QComboBox):
    """一覧に表示するユーザーを、「全員」か1人に絞り込む選択欄。"""

    # ====================
    # Public
    # ====================
    def set_users(self, users: Sequence[User]) -> None:
        """選択肢を置き換える。選択中だったユーザーが残っていれば、選択したままにする。"""
        selected_id = self.user_id()
        self.blockSignals(True)
        self.clear()
        self.addItem("全員", None)
        add_user_choices(self, users)
        self.setCurrentIndex(max(0, self.findData(selected_id)) if selected_id is not None else 0)
        self.blockSignals(False)

    def user_id(self) -> str | None:
        """選択中のユーザーのIDを返す。「全員」なら`None`。"""
        return self.currentData()


def add_user_choices(combo: QComboBox, users: Sequence[User]) -> None:
    """ユーザーを、IDを持たせた選択肢として追加する。無効なユーザーは、そうと分かるようにする。"""
    for user in users:
        combo.addItem(user.name if user.is_active else f"{user.name}（無効）", user.user_id)


def make_button_row(
    buttons: Sequence[tuple[str, Callable[[], None]]], on_delete: Callable[[], None] | None = None
) -> QHBoxLayout:
    """ボタンを左詰めで並べた行を作る。

    Args:
        buttons: (ボタンの文字, 押したときの処理)の一覧。
        on_delete: 指定すると、誤って押しにくいよう離れた右端に「削除」ボタンを置く。
    """
    row = QHBoxLayout()
    row.setSpacing(8)
    for text, on_click in buttons:
        button = QPushButton(text)
        # clickedが渡すチェック状態を、引数を取らない処理に渡さないようにする
        button.clicked.connect(lambda _checked=False, callback=on_click: callback())
        row.addWidget(button)
    row.addStretch(1)
    if on_delete is not None:
        delete_button = QPushButton("削除")
        delete_button.setProperty("danger", True)
        delete_button.clicked.connect(lambda _checked=False: on_delete())
        row.addWidget(delete_button)
    return row
