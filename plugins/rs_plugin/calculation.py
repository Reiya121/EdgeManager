"""合計額・期間の区切り・給料・表示する文字列などの計算（Qtに依存しない）"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .models import AmountDisplay, Attendance, CopyFormat, Period, PeriodUnit, SaleLine, UserWork

_WEEKDAY_NAMES = "月火水木金土日"


def total_amount(lines: Iterable[SaleLine]) -> int:
    """内訳の合計額を返す。"""
    return sum(line.amount for line in lines)


def format_yen(amount: int, display: AmountDisplay = AmountDisplay.FULL) -> str:
    """金額を表示用の文字列にする。省略表示でもコピー用の値は別に全桁で作る。"""
    if display is AmountDisplay.COMPACT:
        absolute = abs(amount)
        if absolute >= 100_000_000:
            return f"{_trim_decimal(Decimal(amount) / Decimal(100_000_000))}億円"
        if absolute >= 10_000:
            return f"{_trim_decimal(Decimal(amount) / Decimal(10_000))}万円"
    return f"{amount:,}円"


def _trim_decimal(value: Decimal) -> str:
    """小数第2位までに丸め、末尾の0を除いた桁区切り表記にする。"""
    rounded = value.quantize(Decimal("0.01"), ROUND_HALF_UP)
    return f"{rounded:,.2f}".rstrip("0").rstrip(".")


def format_copy_text(lines: Sequence[SaleLine], copy_format: CopyFormat) -> str:
    """クリップボードへコピーする文字列を作る。

    Returns:
        `AMOUNT`なら、他のアプリの数値欄へそのまま貼れるよう桁区切りの無い数字だけ。
        `DETAIL`なら、1行に1品目の内訳と合計。
    """
    total = total_amount(lines)
    if copy_format is CopyFormat.AMOUNT:
        return str(total)
    details = [
        f"{line.name} {format_yen(line.unit_price)} × {line.quantity} = {format_yen(line.amount)}" for line in lines
    ]
    return "\n".join([*details, f"合計 {format_yen(total)}"])


def format_duration(minutes: int) -> str:
    """分単位の長さを「40:30」の形（時間:分）にする。"""
    return f"{minutes // 60}:{minutes % 60:02}"


def summarize_work(attendances: Iterable[Attendance], user_ids: Sequence[str] = ()) -> list[UserWork]:
    """勤務をユーザーごとに集計する。

    Args:
        user_ids: 並べる順のユーザーのID。ここに無いユーザーは、後ろに勤務の順で並べる。
    """
    works: dict[str, UserWork] = {}
    for attendance in attendances:
        work = works.get(attendance.user_id) or UserWork(attendance.user_id, attendance.user_name, 0, 0)
        minutes = attendance.worked_minutes
        if minutes is None:
            works[attendance.user_id] = replace(work, open_count=work.open_count + 1)
        else:
            works[attendance.user_id] = replace(work, minutes=work.minutes + minutes)
    order = {user_id: index for index, user_id in enumerate(user_ids)}
    # 並べ替えは安定なため、順の無いユーザー同士は、勤務の順のままになる
    return sorted(works.values(), key=lambda work: order.get(work.user_id, len(order)))


def weekly_pay(minutes: int, hourly_rate: int, special_coeff: Decimal) -> int:
    """週の給料（出勤時間 × 時給 × 特別係数）を返す。1円未満は、最後に1回だけ四捨五入する。"""
    return int((minutes * hourly_rate * special_coeff / 60).quantize(Decimal(1), ROUND_HALF_UP))


def period_containing(day: date, unit: PeriodUnit) -> Period:
    """`day`を含む期間を返す。週は月曜から始まる。"""
    if unit is PeriodUnit.DAY:
        return Period(day, day + timedelta(days=1))
    if unit is PeriodUnit.WEEK:
        monday = day - timedelta(days=day.weekday())
        return Period(monday, monday + timedelta(days=7))
    first = day.replace(day=1)
    # 月の日数は月ごとに違うため、必ず翌月になる日数を足してから1日に戻す
    return Period(first, (first + timedelta(days=31)).replace(day=1))


def format_period(period: Period, unit: PeriodUnit) -> str:
    """期間を表示用の文字列にする。"""
    if unit is PeriodUnit.DAY:
        return f"{period.start:%Y/%m/%d}（{_WEEKDAY_NAMES[period.start.weekday()]}）"
    if unit is PeriodUnit.WEEK:
        return f"{period.start:%Y/%m/%d} 〜 {period.end - timedelta(days=1):%Y/%m/%d}"
    return f"{period.start.year}年{period.start.month}月"


def truncate_to_minute(moment: datetime) -> datetime:
    """秒以下を切り捨てる。打刻は分単位で扱う。"""
    return moment.replace(second=0, microsecond=0)
