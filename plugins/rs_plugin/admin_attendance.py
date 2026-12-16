"""管理者メニューの「勤怠記録」「勤怠まとめ」の画面"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime, time

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .admin_common import (
    RsAdminPage,
    RsFormDialog,
    RsPeriodBar,
    RsUserFilter,
    add_user_choices,
    make_button_row,
)
from .calculation import format_duration, format_yen, summarize_work, weekly_pay
from .constants import MAX_AMOUNT_DIGITS
from .models import Attendance, AttendanceDraft, Period, PeriodUnit, User, UserWork
from .repository import RsRepository
from .widgets import RsCellText, RsCheckBox, RsCoefficientEdit, RsDateTimeEdit, RsNumberEdit, RsTable, yen_cell

_DEFAULT_CLOCK_IN = time(9, 0)
_DEFAULT_CLOCK_OUT = time(18, 0)
_RATE_EDIT_WIDTH = 100
_COEFFICIENT_EDIT_WIDTH = 80
_COPY_COLUMN = 3
"""勤怠まとめの表で、給料をコピーするボタンを置く列。"""


class RsAttendanceDialog(RsFormDialog):
    """勤務を追加・編集するダイアログ。"""

    def __init__(
        self,
        users: Sequence[User],
        attendance: Attendance | None,
        user_id: str | None,
        day: date,
        parent: QWidget,
    ) -> None:
        """初期化。

        Args:
            attendance: 編集する勤務。追加の場合は`None`。
            user_id: 追加の場合に、初めに選んでおくユーザー。選ばせる場合は`None`。
            day: 追加の場合に、初めに入れておく日付。
        """
        super().__init__("勤務を追加" if attendance is None else "勤務を編集", parent)
        self._user_combo = QComboBox()
        self._user_combo.setPlaceholderText("ユーザーを選択")
        add_user_choices(self._user_combo, users)
        self._clock_in_edit = RsDateTimeEdit()
        self._clock_out_check = RsCheckBox("退勤済み")
        self._clock_out_edit = RsDateTimeEdit()
        self._duration_label = QLabel()
        self._note_edit = QLineEdit()

        if attendance is None:
            self._user_combo.setCurrentIndex(self._user_combo.findData(user_id) if user_id is not None else -1)
            self._clock_in_edit.set_value(datetime.combine(day, _DEFAULT_CLOCK_IN))
            self._clock_out_edit.set_value(datetime.combine(day, _DEFAULT_CLOCK_OUT))
            self._clock_out_check.setChecked(True)
        else:
            self._user_combo.setCurrentIndex(self._user_combo.findData(attendance.user_id))
            self._clock_in_edit.set_value(attendance.clock_in_at)
            self._clock_out_edit.set_value(attendance.clock_out_at or attendance.clock_in_at)
            self._clock_out_check.setChecked(attendance.clock_out_at is not None)
            self._note_edit.setText(attendance.note)

        clock_out_row = QHBoxLayout()
        clock_out_row.setSpacing(8)
        clock_out_row.addWidget(self._clock_out_edit, 1)
        clock_out_row.addWidget(self._clock_out_check)

        self._form.addRow("ユーザー", self._user_combo)
        self._form.addRow("出勤", self._clock_in_edit)
        self._form.addRow("退勤", clock_out_row)
        self._form.addRow("出勤時間", self._duration_label)
        self._form.addRow("メモ", self._note_edit)

        self._clock_in_date = self._clock_in_edit.date()
        if attendance is None:
            self._clock_in_edit.dateTimeChanged.connect(self._follow_clock_in_date)
        self._user_combo.currentIndexChanged.connect(self._update_state)
        self._clock_in_edit.dateTimeChanged.connect(self._update_state)
        self._clock_out_edit.dateTimeChanged.connect(self._update_state)
        self._clock_out_check.toggled.connect(self._update_state)
        self._update_state()

    # ====================
    # Public
    # ====================
    def draft(self) -> AttendanceDraft:
        """入力された内容を返す。ユーザーを選ぶまでは保存できないため、閉じた後はユーザーが必ず入っている。"""
        return AttendanceDraft(
            user_id=self._user_combo.currentData(),
            clock_in_at=self._clock_in_edit.value(),
            clock_out_at=self._clock_out_edit.value() if self._clock_out_check.isChecked() else None,
            note=self._note_edit.text().strip(),
        )

    # ====================
    # Private
    # ====================
    def _follow_clock_in_date(self) -> None:
        """出勤の日付を変えた分だけ、退勤の日付も動かす。追加のときに、日付を2回入力しなくて済むようにする。"""
        clock_in_date = self._clock_in_edit.date()
        days = self._clock_in_date.daysTo(clock_in_date)
        self._clock_in_date = clock_in_date
        self._clock_out_edit.setDateTime(self._clock_out_edit.dateTime().addDays(days))

    def _update_state(self) -> None:
        """出勤時間の表示と、保存できるかどうかを、入力に合わせて更新する。"""
        self._clock_out_edit.setEnabled(self._clock_out_check.isChecked())
        minutes = self.draft().worked_minutes
        is_valid = minutes is None or minutes > 0
        if minutes is None:
            self._duration_label.setText("出勤中（退勤は未打刻）")
        else:
            # 日付の入力間違いに気付けるよう、入力のたびに長さを見せる
            self._duration_label.setText(format_duration(minutes) if is_valid else "退勤は出勤より後にしてください")
        self._save_button.setEnabled(is_valid and self._user_combo.currentIndex() >= 0)


class RsAttendancePage(RsAdminPage):
    """打刻された勤務を一覧し、追加・編集・削除する画面。"""

    def __init__(self, repository: RsRepository, now: Callable[[], datetime], parent: QWidget | None = None) -> None:
        """初期化。内容は`reload`で読み込む。"""
        super().__init__(parent)
        self._repository = repository
        self._now = now
        self._users: list[User] = []
        self._attendances: list[Attendance] = []

        self._period_bar = RsPeriodBar([PeriodUnit.WEEK, PeriodUnit.MONTH], now)
        self._period_bar.period_changed.connect(self.reload)
        self._user_filter = RsUserFilter()
        self._user_filter.currentIndexChanged.connect(self.reload)

        top_row = QHBoxLayout()
        top_row.addWidget(self._period_bar)
        top_row.addStretch(1)
        top_row.addWidget(self._user_filter)

        self._table = RsTable(["ユーザー", "出勤", "退勤", "出勤時間", "メモ"], numeric_columns=(3,), stretch_column=4)
        self._table.cellDoubleClicked.connect(self._edit)
        self._summary_label = QLabel()

        layout = QVBoxLayout(self)
        layout.addLayout(top_row)
        layout.addLayout(make_button_row([("＋ 追加", self._add), ("編集", self._edit)], on_delete=self._delete))
        layout.addWidget(self._table, 1)
        layout.addWidget(self._summary_label)

    # ====================
    # Public
    # ====================
    def reload(self) -> None:
        """選択中の期間とユーザーの勤務を読み直す。選択中だった勤務が残っていれば、選択したままにする。"""
        self._users = self._repository.list_users()
        self._user_filter.set_users(self._users)
        self._attendances = self._repository.list_attendances(self._period_bar.refresh(), self._user_filter.user_id())
        self._table.set_rows([(item.attendance_id, _to_cells(item), True) for item in self._attendances])
        self._summary_label.setText(_summarize(summarize_work(self._attendances)))

    # ====================
    # Private
    # ====================
    def _current(self) -> Attendance | None:
        """選択中の勤務を返す。"""
        attendance_id = self._table.current_id()
        return next((item for item in self._attendances if item.attendance_id == attendance_id), None)

    def _add(self) -> None:
        """勤務を追加する。"""
        draft = self._ask(None)
        if draft is not None:
            self._save(draft, lambda: self._repository.add_attendance(draft, self._now()))

    def _edit(self) -> None:
        """選択中の勤務を編集する。"""
        attendance = self._current()
        if attendance is None:
            return
        draft = self._ask(attendance)
        if draft is not None:
            self._save(draft, lambda: self._repository.update_attendance(attendance.attendance_id, draft, self._now()))

    def _delete(self) -> None:
        """選択中の勤務を、確認のうえ削除する。"""
        attendance = self._current()
        if attendance is None:
            return
        if self._confirm_delete(f"{attendance.user_name}　{attendance.clock_in_at:%Y/%m/%d %H:%M} の勤務"):
            self._apply(lambda: self._repository.delete_attendance(attendance.attendance_id))

    def _ask(self, attendance: Attendance | None) -> AttendanceDraft | None:
        """勤務の内容を入力させる。キャンセルされた場合は`None`を返す。"""
        day = _default_day(self._period_bar.refresh(), self._now().date())
        dialog = RsAttendanceDialog(self._users, attendance, self._user_filter.user_id(), day, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        dialog.deleteLater()
        return dialog.draft() if accepted else None

    def _save(self, draft: AttendanceDraft, operation: Callable[[], object]) -> None:
        """勤務の追加・編集を保存する。"""
        is_active = any(user.user_id == draft.user_id and user.is_active for user in self._users)
        if draft.clock_out_at is None and not is_active:
            # 無効なユーザーはユーザー画面で選べず、退勤を打刻できなくなる
            QMessageBox.warning(
                self, "保存できません", "無効なユーザーは出勤中にできません。退勤日時を入力してください。"
            )
            return
        self._apply(
            operation,
            "このユーザーには、退勤を打刻していない勤務が既にあります。\n先にそちらの退勤を入力してください。",
        )


class RsAttendanceSummaryPage(RsAdminPage):
    """週ごとの出勤時間と給料をユーザー別に表示し、全員共通の時給と特別係数を変更する画面。"""

    def __init__(self, repository: RsRepository, now: Callable[[], datetime], parent: QWidget | None = None) -> None:
        """初期化。内容は`reload`で読み込む。"""
        super().__init__(parent)
        self._repository = repository
        self._pays: dict[str, tuple[str, int]] = {}
        """ユーザーのIDごとの、名前と給料。"""

        self._period_bar = RsPeriodBar([PeriodUnit.WEEK], now)
        self._period_bar.period_changed.connect(self.reload)
        self._total_label = QLabel()
        self._total_label.setObjectName("rsTotalLabel")

        top_row = QHBoxLayout()
        top_row.addWidget(self._period_bar)
        top_row.addStretch(1)
        top_row.addWidget(self._total_label)

        self._table = RsTable(["ユーザー", "出勤時間", "給料", "", "備考"], numeric_columns=(1, 2))
        self._table.rows_arranged.connect(self._place_copy_buttons)
        self._summary_label = QLabel()
        self._copy_label = QLabel()

        bottom_row = QHBoxLayout()
        bottom_row.addWidget(self._summary_label)
        bottom_row.addStretch(1)
        bottom_row.addWidget(self._copy_label)

        layout = QVBoxLayout(self)
        layout.addLayout(top_row)
        layout.addLayout(self._make_rate_row())
        layout.addWidget(self._table, 1)
        layout.addLayout(bottom_row)

    # ====================
    # Public
    # ====================
    def reload(self) -> None:
        """選択中の週の勤務・時給・特別係数を読み直し、給料を計算して表示する。"""
        period = self._period_bar.refresh()
        hourly_rate = self._repository.get_hourly_rate(period.start)
        special_coeff = self._repository.get_special_coeff(period.start)
        # 入力のたびに保存してここへ来るため、「1.」のような入力途中の表記は、値が同じなら書き換えない
        if self._rate_edit.value() != hourly_rate:
            self._rate_edit.set_value(hourly_rate)
        if self._coefficient_edit.value() != special_coeff:
            self._coefficient_edit.set_value(special_coeff)

        user_ids = [user.user_id for user in self._repository.list_users()]
        works = summarize_work(self._repository.list_attendances(period), user_ids)
        pays = [weekly_pay(work.minutes, hourly_rate, special_coeff) for work in works]
        self._pays = {work.user_id: (work.name, pay) for work, pay in zip(works, pays)}
        self._table.set_rows(
            [
                (
                    work.user_id,
                    [
                        work.name,
                        RsCellText(format_duration(work.minutes), work.minutes),
                        yen_cell(pay),
                        "",
                        RsCellText(f"退勤未打刻 {work.open_count:,}件" if work.open_count else "", work.open_count),
                    ],
                    True,
                )
                for work, pay in zip(works, pays)
            ]
        )
        self._total_label.setText(f"給料の合計 {format_yen(sum(pays))}" if hourly_rate else "時給未入力")
        self._summary_label.setText(_summarize(works))
        # 金額が変わった後も、前にコピーした金額が今の給料に見えないようにする
        self._copy_label.clear()

    # ====================
    # Private
    # ====================
    def _make_rate_row(self) -> QHBoxLayout:
        """全員共通の時給と特別係数の入力欄を並べた行を作る。"""
        self._rate_edit = RsNumberEdit(MAX_AMOUNT_DIGITS)
        self._rate_edit.setFixedWidth(_RATE_EDIT_WIDTH)
        self._coefficient_edit = RsCoefficientEdit()
        self._coefficient_edit.setFixedWidth(_COEFFICIENT_EDIT_WIDTH)
        # 確定の操作をせずにウィンドウを閉じても失われないよう、入力のたびに保存する
        self._rate_edit.textEdited.connect(self._save_hourly_rate)
        self._coefficient_edit.textEdited.connect(self._save_special_coeff)

        note = QLabel("全員に適用します。時給はこの週から先ずっと、特別係数はこの週だけです。")
        note.setProperty("dim", True)

        row = QHBoxLayout()
        row.setSpacing(8)
        for widget in (QLabel("時給（円）"), self._rate_edit, QLabel("特別係数"), self._coefficient_edit, note):
            row.addWidget(widget)
        row.addStretch(1)
        return row

    def _place_copy_buttons(self, user_ids: list[str]) -> None:
        """表の各行に、その行のユーザーの給料をコピーするボタンを置く。

        Args:
            user_ids: 上の行から順の、ユーザーのID。
        """
        for row, user_id in enumerate(user_ids):
            self._table.setCellWidget(row, _COPY_COLUMN, self._make_copy_button(*self._pays[user_id]))

    def _make_copy_button(self, user_name: str, pay: int) -> QPushButton:
        """1人分の給料をコピーするボタンを作る。"""
        button = QPushButton("コピー")
        button.setToolTip(f"{user_name}の給料を、数字だけでコピーする")
        # 時給を入力する前の0円を、誤って貼り付けないようにする
        button.setEnabled(pay > 0)
        button.clicked.connect(lambda: self._copy_pay(user_name, pay))
        return button

    def _copy_pay(self, user_name: str, pay: int) -> None:
        """給料を、他のアプリの数値欄へそのまま貼れるよう、桁区切りの無い数字だけでコピーする。"""
        QGuiApplication.clipboard().setText(str(pay))
        self._copy_label.setText(f"{user_name}の給料 {format_yen(pay)}をコピーしました")

    def _save_hourly_rate(self) -> None:
        """入力された時給を、選択中の週から先に適用する。"""
        week_start = self._period_bar.refresh().start
        if not self._apply(lambda: self._repository.set_hourly_rate(week_start, self._rate_edit.value())):
            self.reload()

    def _save_special_coeff(self) -> None:
        """入力された特別係数を、選択中の週に適用する。"""
        week_start = self._period_bar.refresh().start
        if not self._apply(lambda: self._repository.set_special_coeff(week_start, self._coefficient_edit.value())):
            self.reload()


def _summarize(works: Sequence[UserWork]) -> str:
    """出勤時間の合計と、合計に含まれていない勤務の件数を、表示用の文字列にする。"""
    summary = f"出勤時間の合計 {format_duration(sum(work.minutes for work in works))}"
    open_count = sum(work.open_count for work in works)
    return f"{summary}（ほかに退勤未打刻 {open_count:,}件）" if open_count else summary


def _to_cells(attendance: Attendance) -> list[str | RsCellText]:
    """勤務を、表の各列の内容にする。"""
    clock_in_at, clock_out_at = attendance.clock_in_at, attendance.clock_out_at
    minutes = attendance.worked_minutes
    if clock_out_at is None or minutes is None:
        # まだ退勤していない勤務は、どの退勤よりも後、どの出勤時間よりも短いものとして並べる
        clock_out_cell, duration_cell = RsCellText("未打刻", datetime.max), RsCellText("", -1)
    else:
        is_same_day = clock_out_at.date() == clock_in_at.date()
        clock_out_cell = RsCellText(clock_out_at.strftime("%H:%M" if is_same_day else "%m/%d %H:%M"), clock_out_at)
        duration_cell = RsCellText(format_duration(minutes), minutes)
    clock_in_cell = RsCellText(f"{clock_in_at:%Y/%m/%d %H:%M}", clock_in_at)
    return [attendance.user_name, clock_in_cell, clock_out_cell, duration_cell, attendance.note]


def _default_day(period: Period, today: date) -> date:
    """勤務を追加するときに、初めに入れておく日付を返す。表示中の期間に今日が無ければ、期間の初日にする。"""
    return today if period.start <= today < period.end else period.start
