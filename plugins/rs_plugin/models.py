"""R.S.プラグインのデータモデル（Qtに依存しない）"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum, auto

from .constants import ADMIN_MIN_RANK


class InputType(str, Enum):
    """品目の入力形式。値はデータベースに保存する文字列。"""

    CHECKBOX = "checkbox"
    QUANTITY = "quantity"


class CopyFormat(str, Enum):
    """合計額をコピーするときの形式。値は設定ファイルに保存する文字列。"""

    AMOUNT = "amount"
    DETAIL = "detail"


class AmountDisplay(str, Enum):
    """画面上の金額の表示形式。コピーする値には影響しない。"""

    FULL = "full"
    COMPACT = "compact"


class AuthState(str, Enum):
    """ユーザーアカウントの管理者承認状態。"""

    PENDING = "pending"
    APPROVED = "approved"


class PeriodUnit(Enum):
    """集計や一覧に表示する期間の長さ。"""

    DAY = auto()
    WEEK = auto()
    MONTH = auto()


@dataclass(frozen=True)
class Period:
    """集計や一覧に表示する期間。"""

    start: date
    """初日。"""
    end: date
    """最終日の翌日（期間には含まない）。"""


@dataclass(frozen=True)
class UserDraft:
    """登録・編集するユーザーの内容。"""

    name: str
    rank: int
    is_active: bool

    # ====================
    # Public
    # ====================
    @property
    def can_manage(self) -> bool:
        """管理者メニューを開けるかどうか。無効なユーザーは選択できないため、Rankに関わらず開けない。"""
        return self.is_active and self.rank >= ADMIN_MIN_RANK


@dataclass(frozen=True)
class User(UserDraft):
    """登録済みのユーザー。"""

    user_id: str
    auth_state: AuthState
    google_subject: str
    google_email: str

    @property
    def can_login(self) -> bool:
        """承認済みのGoogleアカウントでログインできるかどうか。"""
        return self.is_active and self.auth_state is AuthState.APPROVED and bool(self.google_subject)

    @property
    def can_manage(self) -> bool:
        """ログイン後に管理者メニューを開けるかどうか。"""
        return self.can_login and self.rank >= ADMIN_MIN_RANK


@dataclass(frozen=True)
class ItemTab:
    """品目をまとめるタブ。"""

    tab_id: str
    name: str
    item_columns: int | None
    """品目を並べる列数。`None`なら、パネルの幅と品目の数に合わせて自動で決める。"""
    min_rank: int
    """このタブを表示できる最低Rank。"""


@dataclass(frozen=True)
class ItemPrice:
    """品目で選択できる項目名と価格。"""

    name: str
    price: int


@dataclass(frozen=True)
class ItemDraft:
    """登録・編集する品目の内容。"""

    tab_id: str
    name: str
    prices: tuple[ItemPrice, ...]
    """選択できる価格。最低1件を持つ。"""
    input_type: InputType
    max_quantity: int
    is_active: bool

    @property
    def price(self) -> int:
        """既定（先頭）の単価。単一価格だった旧形式との互換用でもある。"""
        return self.prices[0].price


@dataclass(frozen=True)
class Item(ItemDraft):
    """登録済みの品目。"""

    item_id: str


@dataclass(frozen=True)
class SaleLine:
    """取引の内訳1行分。品目を後から変更しても変わらないよう、名称と単価の写しを持つ。"""

    item_id: str
    name: str
    unit_price: int
    quantity: int

    # ====================
    # Public
    # ====================
    @property
    def amount(self) -> int:
        """この行の金額（単価 × 数量）。"""
        return self.unit_price * self.quantity


@dataclass(frozen=True)
class Sale:
    """記録済みの取引。"""

    sale_id: str
    user_name: str
    """記録した時点のユーザーの名前。"""
    copied_at: datetime
    total_amount: int
    is_voided: bool
    """取り消し済みかどうか。取り消した取引は集計に含めない。"""


@dataclass(frozen=True)
class UserSales:
    """ユーザー1人分の売上の集計。"""

    user_id: str
    name: str
    count: int
    amount: int


@dataclass(frozen=True)
class ItemSales:
    """品目1つ分の売上の集計。"""

    item_id: str
    name: str
    """現在の品目名。品目が削除済みなら、最後に記録したときの名称。"""
    tab_name: str | None
    """現在の品目タブの名称。品目が削除済みなら`None`。"""
    quantity: int
    amount: int


@dataclass(frozen=True)
class AttendanceDraft:
    """登録・編集する勤務の内容。"""

    user_id: str
    clock_in_at: datetime
    clock_out_at: datetime | None
    """退勤日時。退勤を打刻していなければ`None`。"""
    note: str

    # ====================
    # Public
    # ====================
    @property
    def worked_minutes(self) -> int | None:
        """出勤時間（分）。退勤を打刻していなければ`None`。"""
        if self.clock_out_at is None:
            return None
        return int((self.clock_out_at - self.clock_in_at).total_seconds()) // 60


@dataclass(frozen=True)
class Attendance(AttendanceDraft):
    """登録済みの勤務。"""

    attendance_id: str
    user_name: str


@dataclass(frozen=True)
class UserWork:
    """ユーザー1人分の出勤時間の集計。"""

    user_id: str
    name: str
    minutes: int
    """出勤時間の合計（分）。退勤を打刻していない勤務は含まない。"""
    open_count: int
    """退勤を打刻していない勤務の件数。"""


@dataclass(frozen=True)
class OpenAttendance:
    """退勤を打刻していない勤務。"""

    attendance_id: str
    clock_in_at: datetime
