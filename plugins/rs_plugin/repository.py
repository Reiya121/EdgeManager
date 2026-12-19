"""マスタ・取引・勤怠をデータベースに読み書きするリポジトリ。"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
import json
import sqlite3
import uuid

from .calculation import total_amount
from .database import RsDatabase
from .models import (
    Attendance,
    AttendanceDraft,
    AuthState,
    InputType,
    Item,
    ItemDraft,
    ItemPrice,
    ItemSales,
    ItemTab,
    OpenAttendance,
    Period,
    Sale,
    SaleLine,
    User,
    UserDraft,
    UserSales,
)
from .sync import RsChangeRecorder

_HAS_RECORDS = (
    "(users.user_id IN (SELECT user_id FROM sales UNION SELECT user_id FROM attendance WHERE is_deleted = 0))"
)
"""ユーザーに取引か勤怠の記録があるかどうかを表すSQLの条件。"""
_VISIBLE_USER = f"(users.is_deleted = 0 OR {_HAS_RECORDS})"
"""表示するユーザーの条件。削除済みでも、別のPCで同時に記録されて記録が残っていれば、無効として表示する。"""
_VISIBLE_TAB = "(tabs.is_deleted = 0 OR tabs.tab_id IN (SELECT tab_id FROM items WHERE is_deleted = 0))"
"""表示する品目タブの条件。削除済みでも、別のPCで同時に追加されて品目が残っていれば表示する。"""


class RsRepository:
    """マスタ・取引・勤怠と、給料の計算に使う時給・特別係数の読み書き。

    どのメソッドも操作のたびに即座に保存し、失敗した場合は`sqlite3.Error`を送出する（途中までの
    変更は残らない）。名前の重複や、記録の残っているものの削除は`sqlite3.IntegrityError`になる。
    保存した変更は、共有先へ送るために未送信として記録する。削除は、行を消さずに削除済みの印を付ける。
    """

    def __init__(self, database: RsDatabase, recorder: RsChangeRecorder | None = None) -> None:
        """初期化。

        Args:
            database: `prepare`を済ませたデータベース。
            recorder: 変更を記録するもの。省略すると、PCの時計で変更番号を付ける。
        """
        self._database = database
        self._recorder = recorder or RsChangeRecorder()
        self._change_listener: Callable[[], None] | None = None

    # ====================
    # Public
    # ====================
    def set_change_listener(self, listener: Callable[[], None] | None) -> None:
        """変更を保存するたびに呼ぶ関数を設定する。共有先へ送る時期を決めるために使う。"""
        self._change_listener = listener

    def list_users(self, active_only: bool = False) -> list[User]:
        """ユーザーを登録順に返す。"""
        with self._database.connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM users WHERE {_VISIBLE_USER} ORDER BY sort_order, user_id"
            ).fetchall()
        users = [_to_user(row) for row in rows]
        return [user for user in users if user.can_login] if active_only else users

    def get_user(self, user_id: str) -> User | None:
        """IDに対応する表示対象のユーザーを返す。"""
        with self._database.connect() as connection:
            row = connection.execute(
                f"SELECT * FROM users WHERE user_id = ? AND {_VISIBLE_USER}", (user_id,)
            ).fetchone()
        return _to_user(row) if row is not None else None

    def authenticate_google(self, google_subject: str) -> User | None:
        """Google固有IDに対応するログイン可能なユーザーを返す。"""
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM users WHERE google_subject = ? AND is_deleted = 0", (google_subject,)
            ).fetchall()
        user = _to_user(rows[0]) if len(rows) == 1 else None
        return user if user is not None and user.can_login else None

    def auth_state_for_google(self, google_subject: str) -> AuthState | None:
        """Google固有IDが一意に紐づいていれば承認状態を返す。"""
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT auth_state FROM users WHERE google_subject = ? AND is_deleted = 0", (google_subject,)
            ).fetchall()
        return AuthState(rows[0]["auth_state"]) if len(rows) == 1 else None

    def request_access(self, name: str, google_subject: str, google_email: str) -> str:
        """利用申請を作成し、対象ユーザーのIDを返す。

        同名の既存ユーザーにGoogleアカウントが無ければ、そのユーザーを申請対象として引き継ぐ。
        """
        name = name.strip()
        if not name:
            raise sqlite3.IntegrityError("ユーザー名を入力してください")
        google_subject = google_subject.strip()
        google_email = google_email.strip().lower()
        if not google_subject or not google_email:
            raise sqlite3.IntegrityError("Googleアカウントを確認できません")
        with self._writing() as connection:
            if connection.execute(
                "SELECT EXISTS (SELECT 1 FROM users WHERE google_subject = ? AND is_deleted = 0)",
                (google_subject,),
            ).fetchone()[0]:
                raise sqlite3.IntegrityError("このGoogleアカウントは登録済みです")
            rows = connection.execute(
                f"SELECT * FROM users WHERE {_VISIBLE_USER} AND name = ?", (name,)
            ).fetchall()
            if len(rows) > 1:
                raise sqlite3.IntegrityError("同じ名前のユーザーが複数いるため申請できません")
            if rows:
                row = rows[0]
                if row["google_subject"] is not None:
                    message = "このユーザー名は承認待ちです" if row["auth_state"] == "pending" else "登録済みです"
                    raise sqlite3.IntegrityError(message)
                user_id = row["user_id"]
                connection.execute(
                    "UPDATE users SET auth_state = 'pending', google_subject = ?, google_email = ?,"
                    " is_active = 1, is_deleted = 0 WHERE user_id = ?",
                    (google_subject, google_email, user_id),
                )
            else:
                user_id = _new_id()
                connection.execute(
                    "INSERT INTO users"
                    " (user_id, name, rank, is_active, auth_state, google_subject, google_email, sort_order)"
                    " SELECT ?, ?, 0, 1, 'pending', ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM users",
                    (user_id, name, google_subject, google_email),
                )
            self._recorder.record(connection, "users", user_id)
        return user_id

    def approve_user(self, user_id: str) -> None:
        """承認待ちの利用申請を承認する。"""
        with self._writing() as connection:
            cursor = connection.execute(
                "UPDATE users SET auth_state = 'approved', is_active = 1"
                " WHERE user_id = ? AND auth_state = 'pending' AND google_subject IS NOT NULL AND is_deleted = 0",
                (user_id,),
            )
            if not cursor.rowcount:
                raise sqlite3.IntegrityError("承認待ちの利用申請ではありません")
            self._recorder.record(connection, "users", user_id)

    def reset_google_account(self, user_id: str) -> None:
        """Googleアカウントの紐づけを消し、同じ名前で再申請できる状態にする。"""
        with self._writing() as connection:
            connection.execute(
                "UPDATE users SET auth_state = 'approved', google_subject = NULL, google_email = NULL WHERE user_id = ?",
                (user_id,),
            )
            self._recorder.record(connection, "users", user_id)

    def has_manager_login(self) -> bool:
        """ログインできる有効な管理者が1人以上いるか返す。"""
        with self._database.connect() as connection:
            return bool(
                connection.execute(
                    "SELECT EXISTS (SELECT 1 FROM users WHERE is_deleted = 0 AND is_active = 1"
                    " AND rank >= 3 AND auth_state = 'approved' AND google_subject IS NOT NULL)"
                ).fetchone()[0]
            )

    def list_bootstrap_managers(self) -> list[User]:
        """初回管理者設定でGoogleアカウントを紐づけられる既存管理者を返す。"""
        return [user for user in self.list_users() if user.is_active and user.rank >= 3 and not user.google_subject]

    def can_bootstrap_manager(self) -> bool:
        """Google連携済みの管理者が登録されていなければ、初回設定を許可する。"""
        with self._database.connect() as connection:
            return not self._has_linked_manager(connection)

    @staticmethod
    def _has_linked_manager(connection: sqlite3.Connection) -> bool:
        return bool(
            connection.execute(
                "SELECT EXISTS (SELECT 1 FROM users WHERE rank >= 3 AND google_subject IS NOT NULL)"
            ).fetchone()[0]
        )

    def bootstrap_manager(
        self,
        google_subject: str,
        google_email: str,
        user_id: str | None = None,
        name: str = "",
    ) -> str:
        """Google連携済みの管理者が未登録の環境で、最初のGoogleアカウントを設定する。"""
        google_subject = google_subject.strip()
        google_email = google_email.strip().lower()
        if not google_subject or not google_email:
            raise sqlite3.IntegrityError("Googleアカウントを確認できません")
        with self._writing() as connection:
            if self._has_linked_manager(connection):
                raise sqlite3.IntegrityError("初回管理者設定は完了しています")
            if connection.execute(
                "SELECT EXISTS (SELECT 1 FROM users WHERE google_subject = ? AND is_deleted = 0"
                " AND (? IS NULL OR user_id != ?))",
                (google_subject, user_id, user_id),
            ).fetchone()[0]:
                raise sqlite3.IntegrityError("このGoogleアカウントは登録済みです")
            if user_id is not None:
                cursor = connection.execute(
                    "UPDATE users SET auth_state = 'approved', google_subject = ?, google_email = ?, is_deleted = 0"
                    " WHERE user_id = ? AND is_active = 1 AND rank >= 3 AND is_deleted = 0"
                    " AND google_subject IS NULL",
                    (google_subject, google_email, user_id),
                )
                if not cursor.rowcount:
                    raise sqlite3.IntegrityError("管理者ユーザーを設定できません")
                manager_id = user_id
            else:
                name = name.strip()
                if not name:
                    raise sqlite3.IntegrityError("管理者名を入力してください")
                _check_user_name(connection, name, None)
                manager_id = _new_id()
                connection.execute(
                    "INSERT INTO users"
                    " (user_id, name, rank, is_active, auth_state, google_subject, google_email, sort_order)"
                    " SELECT ?, ?, 4, 1, 'approved', ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM users",
                    (manager_id, name, google_subject, google_email),
                )
            self._recorder.record(connection, "users", manager_id)
        return manager_id

    def add_user(self, draft: UserDraft) -> str:
        """ユーザーを末尾に追加し、そのIDを返す。同じ名前のユーザーがいれば`sqlite3.IntegrityError`になる。"""
        user_id = _new_id()
        with self._writing() as connection:
            _check_user_name(connection, draft.name, None)
            connection.execute(
                "INSERT INTO users (user_id, name, rank, is_active, sort_order)"
                " SELECT ?, ?, ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM users",
                (user_id, draft.name, draft.rank, draft.is_active),
            )
            self._recorder.record(connection, "users", user_id)
        return user_id

    def update_user(self, user_id: str, draft: UserDraft) -> None:
        """ユーザーの内容を変更する。過去の取引に記録した名前は変わらない。

        削除済みのまま表示されているユーザーは、変更すると削除済みでなくなる。同じ名前のユーザーがいれば
        `sqlite3.IntegrityError`になる。
        """
        with self._writing() as connection:
            _check_user_name(connection, draft.name, user_id)
            connection.execute(
                "UPDATE users SET name = ?, rank = ?, is_active = ?, is_deleted = 0 WHERE user_id = ?",
                (draft.name, draft.rank, draft.is_active, user_id),
            )
            self._recorder.record(connection, "users", user_id)

    def delete_user(self, user_id: str) -> None:
        """ユーザーを削除する。取引か勤怠の記録があれば`sqlite3.IntegrityError`になる。"""
        with self._writing() as connection:
            has_records = connection.execute(
                f"SELECT {_HAS_RECORDS} FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()[0]
            if has_records:
                raise sqlite3.IntegrityError("取引か勤怠の記録があるユーザーは削除できません")
            connection.execute("UPDATE users SET is_deleted = 1 WHERE user_id = ?", (user_id,))
            self._recorder.record(connection, "users", user_id)

    def list_tabs(self) -> list[ItemTab]:
        """品目タブを並び順に返す。"""
        with self._database.connect() as connection:
            rows = connection.execute(f"SELECT * FROM tabs WHERE {_VISIBLE_TAB} ORDER BY sort_order, tab_id").fetchall()
        return [
            ItemTab(
                tab_id=row["tab_id"], name=row["name"], item_columns=row["item_columns"], min_rank=row["min_rank"]
            )
            for row in rows
        ]

    def add_tab(self, name: str) -> str:
        """品目タブを末尾に追加し、そのIDを返す。"""
        tab_id = _new_id()
        with self._writing() as connection:
            connection.execute(
                "INSERT INTO tabs (tab_id, name, sort_order) SELECT ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM tabs",
                (tab_id, name),
            )
            self._recorder.record(connection, "tabs", tab_id)
        return tab_id

    def rename_tab(self, tab_id: str, name: str) -> None:
        """品目タブの名称を変更する。削除済みのまま表示されているタブは、削除済みでなくなる。"""
        with self._writing() as connection:
            connection.execute("UPDATE tabs SET name = ?, is_deleted = 0 WHERE tab_id = ?", (name, tab_id))
            self._recorder.record(connection, "tabs", tab_id)

    def set_tab_columns(self, tab_id: str, item_columns: int | None) -> None:
        """品目タブの、品目を並べる列数を変更する。自動にする場合は`None`を渡す。"""
        with self._writing() as connection:
            connection.execute(
                "UPDATE tabs SET item_columns = ?, is_deleted = 0 WHERE tab_id = ?", (item_columns, tab_id)
            )
            self._recorder.record(connection, "tabs", tab_id)

    def set_tab_min_rank(self, tab_id: str, min_rank: int) -> None:
        """品目タブを表示できる最低Rankを変更する。"""
        with self._writing() as connection:
            connection.execute(
                "UPDATE tabs SET min_rank = ?, is_deleted = 0 WHERE tab_id = ?", (min_rank, tab_id)
            )
            self._recorder.record(connection, "tabs", tab_id)

    def reorder_tabs(self, tab_ids: Sequence[str]) -> None:
        """品目タブを、渡された順に並べ替える。"""
        with self._writing() as connection:
            self._reorder(connection, "tabs", "tab_id", tab_ids)

    def delete_tab(self, tab_id: str) -> None:
        """品目タブを削除する。品目が残っていれば`sqlite3.IntegrityError`になる。"""
        with self._writing() as connection:
            has_items = connection.execute(
                "SELECT EXISTS (SELECT 1 FROM items WHERE tab_id = ? AND is_deleted = 0)", (tab_id,)
            ).fetchone()[0]
            if has_items:
                raise sqlite3.IntegrityError("品目が残っている品目タブは削除できません")
            connection.execute("UPDATE tabs SET is_deleted = 1 WHERE tab_id = ?", (tab_id,))
            self._recorder.record(connection, "tabs", tab_id)

    def list_items(self, active_only: bool = False) -> list[Item]:
        """全品目タブの品目を、タブの中での並び順に返す。"""
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM items WHERE is_deleted = 0 ORDER BY sort_order, item_id"
            ).fetchall()
        items = [_to_item(row) for row in rows]
        return [item for item in items if item.is_active] if active_only else items

    def add_item(self, draft: ItemDraft) -> str:
        """品目をタブの末尾に追加し、そのIDを返す。"""
        item_id = _new_id()
        with self._writing() as connection:
            connection.execute(
                "INSERT INTO items"
                " (item_id, tab_id, name, price, price_options, input_type, max_quantity, is_active, sort_order)"
                " SELECT ?, ?, ?, ?, ?, ?, ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM items"
                " WHERE tab_id = ? AND is_deleted = 0",
                (
                    item_id,
                    draft.tab_id,
                    draft.name,
                    draft.price,
                    _encode_prices(draft.prices),
                    draft.input_type.value,
                    draft.max_quantity,
                    draft.is_active,
                    draft.tab_id,
                ),
            )
            self._recorder.record(connection, "items", item_id)
        return item_id

    def update_item(self, item_id: str, draft: ItemDraft) -> None:
        """品目の内容を変更する。別のタブへ移した場合は、移動先の末尾に並べる。"""
        with self._writing() as connection:
            connection.execute(
                "UPDATE items SET name = :name, price = :price, price_options = :price_options,"
                " input_type = :input_type, max_quantity = :max_quantity, is_active = :is_active,"
                " tab_id = :tab_id, sort_order = CASE WHEN tab_id = :tab_id THEN sort_order"
                " ELSE (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM items WHERE tab_id = :tab_id AND is_deleted = 0)"
                " END WHERE item_id = :item_id",
                {
                    "item_id": item_id,
                    "tab_id": draft.tab_id,
                    "name": draft.name,
                    "price": draft.price,
                    "price_options": _encode_prices(draft.prices),
                    "input_type": draft.input_type.value,
                    "max_quantity": draft.max_quantity,
                    "is_active": draft.is_active,
                },
            )
            self._recorder.record(connection, "items", item_id)

    def reorder_items(self, item_ids: Sequence[str]) -> None:
        """1つのタブの品目を、渡された順に並べ替える。"""
        with self._writing() as connection:
            self._reorder(connection, "items", "item_id", item_ids)

    def delete_item(self, item_id: str) -> None:
        """品目を削除する。過去の取引の内訳は、名称と単価の写しを持つため影響を受けない。"""
        with self._writing() as connection:
            connection.execute("UPDATE items SET is_deleted = 1 WHERE item_id = ?", (item_id,))
            self._recorder.record(connection, "items", item_id)

    def record_sale(
        self, user: User, lines: Sequence[SaleLine], copied_at: datetime, replaced_sale_id: str | None = None
    ) -> str:
        """取引を内訳とともに記録し、そのIDを返す。

        Args:
            replaced_sale_id: 記録し直す前の取引。指定すると、新しい記録と同時に取り消し済みにする。
        """
        sale_id = _new_id()
        timestamp = _to_text(copied_at)
        with self._writing() as connection:
            if replaced_sale_id is not None:
                cursor = connection.execute(
                    "UPDATE sales SET voided_at = ? WHERE sale_id = ? AND voided_at IS NULL",
                    (timestamp, replaced_sale_id),
                )
                if cursor.rowcount:
                    self._recorder.record(connection, "sales", replaced_sale_id)
            connection.execute(
                "INSERT INTO sales (sale_id, user_id, user_name, copied_at, total_amount) VALUES (?, ?, ?, ?, ?)",
                (sale_id, user.user_id, user.name, timestamp, total_amount(lines)),
            )
            connection.executemany(
                "INSERT INTO sale_items (sale_id, line_no, item_id, name, unit_price, quantity)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (sale_id, line_no, line.item_id, line.name, line.unit_price, line.quantity)
                    for line_no, line in enumerate(lines, start=1)
                ],
            )
            self._recorder.record(connection, "sales", sale_id)
        return sale_id

    def list_sales(self, period: Period, user_id: str | None = None) -> list[Sale]:
        """期間内の取引を、取り消し済みのものも含めて新しい順に返す。

        Args:
            user_id: 対象のユーザー。全員の取引を返す場合は`None`。
        """
        with self._database.connect() as connection:
            # 同じ秒の取引は、このPCに記録された（ほかのPCから届いた）順の、後の方を上にする
            rows = connection.execute(
                "SELECT * FROM sales WHERE copied_at >= :start AND copied_at < :end"
                " AND (:user_id IS NULL OR user_id = :user_id) ORDER BY copied_at DESC, rowid DESC",
                _to_range(period) | {"user_id": user_id},
            ).fetchall()
        return [
            Sale(
                sale_id=row["sale_id"],
                user_name=row["user_name"],
                copied_at=datetime.fromisoformat(row["copied_at"]),
                total_amount=row["total_amount"],
                is_voided=row["voided_at"] is not None,
            )
            for row in rows
        ]

    def list_sale_lines(self, sale_id: str) -> list[SaleLine]:
        """取引の内訳を、記録した順に返す。"""
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM sale_items WHERE sale_id = ? ORDER BY line_no", (sale_id,)
            ).fetchall()
        return [
            SaleLine(item_id=row["item_id"], name=row["name"], unit_price=row["unit_price"], quantity=row["quantity"])
            for row in rows
        ]

    def is_sale_voided(self, sale_id: str) -> bool:
        """取引が取り消し済みかどうかを返す。"""
        with self._database.connect() as connection:
            row = connection.execute("SELECT voided_at FROM sales WHERE sale_id = ?", (sale_id,)).fetchone()
        return row["voided_at"] is not None

    def set_sale_voided(self, sale_id: str, voided_at: datetime | None) -> None:
        """取引を取り消す。取り消しを解除する場合は`None`を渡す。"""
        with self._writing() as connection:
            connection.execute(
                "UPDATE sales SET voided_at = ? WHERE sale_id = ?",
                (None if voided_at is None else _to_text(voided_at), sale_id),
            )
            self._recorder.record(connection, "sales", sale_id)

    def summarize_sales_by_user(self, period: Period) -> list[UserSales]:
        """期間内の売上をユーザーごとに集計し、金額の多い順に返す。取り消した取引は含めない。"""
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT users.user_id, users.name, COUNT(*) AS count, SUM(sales.total_amount) AS amount"
                " FROM sales JOIN users USING (user_id)"
                " WHERE sales.copied_at >= :start AND sales.copied_at < :end AND sales.voided_at IS NULL"
                " GROUP BY users.user_id ORDER BY amount DESC, users.sort_order, users.user_id",
                _to_range(period),
            ).fetchall()
        return [
            UserSales(user_id=row["user_id"], name=row["name"], count=row["count"], amount=row["amount"])
            for row in rows
        ]

    def summarize_sales_by_item(self, period: Period) -> list[ItemSales]:
        """期間内の売上を品目ごとに集計し、金額の多い順に返す。取り消した取引は含めない。"""
        # SQLiteでは、MAXを1つだけ使った集計の他の列は、その最大の行の値になる。
        # これにより、削除済みの品目の名称には最後に記録したときのものが入る
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT sale_items.item_id, COALESCE(items.name, sale_items.name) AS item_name,"
                " tabs.name AS tab_name, MAX(sales.copied_at), SUM(sale_items.quantity) AS quantity,"
                " SUM(sale_items.unit_price * sale_items.quantity) AS amount"
                " FROM sale_items JOIN sales USING (sale_id)"
                " LEFT JOIN items ON items.item_id = sale_items.item_id AND items.is_deleted = 0"
                " LEFT JOIN tabs ON tabs.tab_id = items.tab_id"
                " WHERE sales.copied_at >= :start AND sales.copied_at < :end AND sales.voided_at IS NULL"
                " GROUP BY sale_items.item_id ORDER BY amount DESC, sale_items.item_id",
                _to_range(period),
            ).fetchall()
        return [
            ItemSales(
                item_id=row["item_id"],
                name=row["item_name"],
                tab_name=row["tab_name"],
                quantity=row["quantity"],
                amount=row["amount"],
            )
            for row in rows
        ]

    def get_open_attendance(self, user_id: str) -> OpenAttendance | None:
        """退勤を打刻していない勤務を返す。出勤中でなければ`None`。

        別々のPCで同時に出勤して2件ある場合は、出勤が新しい方を返す。
        """
        with self._database.connect() as connection:
            row = connection.execute(
                "SELECT attendance_id, clock_in_at FROM attendance WHERE user_id = ? AND clock_out_at IS NULL"
                " AND is_deleted = 0 ORDER BY clock_in_at DESC, attendance_id DESC LIMIT 1",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        return OpenAttendance(
            attendance_id=row["attendance_id"], clock_in_at=datetime.fromisoformat(row["clock_in_at"])
        )

    def clock_in(self, user_id: str, clock_in_at: datetime) -> None:
        """出勤を記録する。既に出勤中であれば`sqlite3.IntegrityError`になる。"""
        attendance_id = _new_id()
        timestamp = _to_text(clock_in_at)
        with self._writing() as connection:
            _check_no_open_attendance(connection, user_id, None)
            connection.execute(
                "INSERT INTO attendance (attendance_id, user_id, clock_in_at, updated_at) VALUES (?, ?, ?, ?)",
                (attendance_id, user_id, timestamp, timestamp),
            )
            self._recorder.record(connection, "attendance", attendance_id)

    def clock_out(self, attendance_id: str, clock_out_at: datetime, updated_at: datetime) -> None:
        """退勤を記録する。出勤より前の日時であれば`sqlite3.IntegrityError`になる。

        Args:
            updated_at: 打刻した日時。打刻忘れで退勤日時を後から入力した場合は`clock_out_at`と異なる。
        """
        with self._writing() as connection:
            connection.execute(
                "UPDATE attendance SET clock_out_at = ?, updated_at = ? WHERE attendance_id = ?",
                (_to_text(clock_out_at), _to_text(updated_at), attendance_id),
            )
            self._recorder.record(connection, "attendance", attendance_id)

    def list_attendances(self, period: Period, user_id: str | None = None) -> list[Attendance]:
        """期間内に出勤した勤務を、出勤の早い順に返す。

        Args:
            user_id: 対象のユーザー。全員の勤務を返す場合は`None`。
        """
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT attendance.*, users.name AS user_name FROM attendance JOIN users USING (user_id)"
                " WHERE attendance.is_deleted = 0 AND clock_in_at >= :start AND clock_in_at < :end"
                " AND (:user_id IS NULL OR user_id = :user_id) ORDER BY clock_in_at, attendance_id",
                _to_range(period) | {"user_id": user_id},
            ).fetchall()
        return [_to_attendance(row) for row in rows]

    def add_attendance(self, draft: AttendanceDraft, updated_at: datetime) -> str:
        """勤務を追加し、そのIDを返す。出勤中の勤務が2件になる場合は`sqlite3.IntegrityError`になる。"""
        attendance_id = _new_id()
        with self._writing() as connection:
            if draft.clock_out_at is None:
                _check_no_open_attendance(connection, draft.user_id, None)
            connection.execute(
                "INSERT INTO attendance (attendance_id, user_id, clock_in_at, clock_out_at, note, updated_at)"
                " VALUES (:attendance_id, :user_id, :clock_in_at, :clock_out_at, :note, :updated_at)",
                _to_attendance_values(draft, updated_at) | {"attendance_id": attendance_id},
            )
            self._recorder.record(connection, "attendance", attendance_id)
        return attendance_id

    def update_attendance(self, attendance_id: str, draft: AttendanceDraft, updated_at: datetime) -> None:
        """勤務の内容を変更する。出勤中の勤務が2件になる場合は`sqlite3.IntegrityError`になる。"""
        with self._writing() as connection:
            if draft.clock_out_at is None:
                _check_no_open_attendance(connection, draft.user_id, attendance_id)
            connection.execute(
                "UPDATE attendance SET user_id = :user_id, clock_in_at = :clock_in_at, clock_out_at = :clock_out_at,"
                " note = :note, updated_at = :updated_at WHERE attendance_id = :attendance_id",
                _to_attendance_values(draft, updated_at) | {"attendance_id": attendance_id},
            )
            self._recorder.record(connection, "attendance", attendance_id)

    def delete_attendance(self, attendance_id: str) -> None:
        """勤務を削除する。"""
        with self._writing() as connection:
            connection.execute("UPDATE attendance SET is_deleted = 1 WHERE attendance_id = ?", (attendance_id,))
            self._recorder.record(connection, "attendance", attendance_id)

    def get_hourly_rate(self, week_start: date) -> int:
        """`week_start`の週に適用する、全員共通の時給を返す。未設定なら0。"""
        with self._database.connect() as connection:
            return _find_hourly_rate(connection, week_start)

    def set_hourly_rate(self, week_start: date, hourly_rate: int) -> None:
        """全員共通の時給を、`week_start`の週から先に適用する。

        後の週に別の時給を設定してあれば、その週からはそちらを使う。
        """
        with self._writing() as connection:
            connection.execute("DELETE FROM hourly_rates WHERE week_start = ?", (week_start.isoformat(),))
            # 前の週と同じなら行を作らない。作ると、後で前の週の時給を変えたときに、この週から先へ引き継がれなくなる
            if _find_hourly_rate(connection, week_start) != hourly_rate:
                connection.execute(
                    "INSERT INTO hourly_rates (week_start, hourly_rate) VALUES (?, ?)",
                    (week_start.isoformat(), hourly_rate),
                )
            self._recorder.record(connection, "hourly_rates", week_start.isoformat())

    def get_special_coeff(self, week_start: date) -> Decimal:
        """`week_start`の週に適用する、全員共通の特別係数を返す。未設定なら1。"""
        with self._database.connect() as connection:
            row = connection.execute(
                "SELECT special_coeff FROM special_coeffs WHERE week_start = ?", (week_start.isoformat(),)
            ).fetchone()
        # 浮動小数点の誤差を計算に持ち込まないよう、文字列にしてから変換する
        return Decimal(1) if row is None else Decimal(str(row["special_coeff"]))

    def set_special_coeff(self, week_start: date, special_coeff: Decimal) -> None:
        """全員共通の特別係数を、`week_start`の週だけに適用する。"""
        with self._writing() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO special_coeffs (week_start, special_coeff) VALUES (?, ?)",
                (week_start.isoformat(), float(special_coeff)),
            )
            self._recorder.record(connection, "special_coeffs", week_start.isoformat())

    # ====================
    # Private
    # ====================
    @contextmanager
    def _writing(self) -> Iterator[sqlite3.Connection]:
        """変更を保存する接続を渡す。保存できたら、設定された関数に知らせる。

        確認してから書き込むまでの間に、同期の作業スレッドが書き込まないよう、初めに書き込みの権利を取る。
        """
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
        if self._change_listener is not None:
            self._change_listener()

    def _reorder(self, connection: sqlite3.Connection, table_name: str, id_column: str, ids: Sequence[str]) -> None:
        """渡された順に並び順を付け直す。並び順が変わった記録だけを変更として記録する。"""
        for sort_order, record_id in enumerate(ids):
            cursor = connection.execute(
                f"UPDATE {table_name} SET sort_order = ? WHERE {id_column} = ? AND sort_order != ?",
                (sort_order, record_id, sort_order),
            )
            if cursor.rowcount:
                self._recorder.record(connection, table_name, record_id)


def _new_id() -> str:
    """ほかのPCで作った記録と重ならない、新しい記録のIDを返す。"""
    return uuid.uuid4().hex


def _check_user_name(connection: sqlite3.Connection, name: str, user_id: str | None) -> None:
    """表示しているユーザーに同じ名前がいれば`sqlite3.IntegrityError`を送出する。

    Args:
        user_id: 変更するユーザー。追加の場合は`None`。
    """
    is_duplicated = connection.execute(
        f"SELECT EXISTS (SELECT 1 FROM users WHERE {_VISIBLE_USER} AND name = ? AND user_id IS NOT ?)",
        (name, user_id),
    ).fetchone()[0]
    if is_duplicated:
        raise sqlite3.IntegrityError(f"同じ名前のユーザーが既にいます: {name}")


def _check_no_open_attendance(connection: sqlite3.Connection, user_id: str, attendance_id: str | None) -> None:
    """ユーザーに出勤中の勤務があれば`sqlite3.IntegrityError`を送出する。

    Args:
        attendance_id: 変更する勤務。追加の場合は`None`。
    """
    is_open = connection.execute(
        "SELECT EXISTS (SELECT 1 FROM attendance WHERE user_id = ? AND clock_out_at IS NULL AND is_deleted = 0"
        " AND attendance_id IS NOT ?)",
        (user_id, attendance_id),
    ).fetchone()[0]
    if is_open:
        raise sqlite3.IntegrityError("出勤中の勤務が既にあります")


def _to_text(moment: datetime) -> str:
    """日時を、文字列のまま大小を比べられる保存用の形式にする。"""
    return moment.isoformat(timespec="seconds")


def _find_hourly_rate(connection: sqlite3.Connection, week_start: date) -> int:
    """`week_start`の週以前で、最も新しく設定された時給を返す。無ければ0。"""
    row = connection.execute(
        "SELECT hourly_rate FROM hourly_rates WHERE week_start <= ? ORDER BY week_start DESC LIMIT 1",
        (week_start.isoformat(),),
    ).fetchone()
    return 0 if row is None else row["hourly_rate"]


def _to_range(period: Period) -> dict[str, object]:
    """期間を、保存済みの日時の文字列と比べるための範囲（`start`以上`end`未満）にする。"""
    # 「2026-12-14」は「2026-12-14T00:00:00」より前に並ぶため、日付だけで比べても初日の0時から含まれる
    return {"start": period.start.isoformat(), "end": period.end.isoformat()}


def _to_attendance_values(draft: AttendanceDraft, updated_at: datetime) -> dict[str, object]:
    """勤務の内容を、データベースに保存する値にする。"""
    return {
        "user_id": draft.user_id,
        "clock_in_at": _to_text(draft.clock_in_at),
        "clock_out_at": None if draft.clock_out_at is None else _to_text(draft.clock_out_at),
        "note": draft.note,
        "updated_at": _to_text(updated_at),
    }


def _to_user(row: sqlite3.Row) -> User:
    """データベースの行をユーザーに変換する。削除済みのまま表示するユーザーは、無効として扱う。"""
    return User(
        user_id=row["user_id"],
        name=row["name"],
        rank=row["rank"],
        is_active=bool(row["is_active"]) and not row["is_deleted"],
        auth_state=AuthState(row["auth_state"]),
        google_subject=row["google_subject"] or "",
        google_email=row["google_email"] or "",
    )


def _to_attendance(row: sqlite3.Row) -> Attendance:
    """データベースの行を勤務に変換する。"""
    clock_out_at = row["clock_out_at"]
    return Attendance(
        attendance_id=row["attendance_id"],
        user_id=row["user_id"],
        user_name=row["user_name"],
        clock_in_at=datetime.fromisoformat(row["clock_in_at"]),
        clock_out_at=None if clock_out_at is None else datetime.fromisoformat(clock_out_at),
        note=row["note"],
    )


def _to_item(row: sqlite3.Row) -> Item:
    """データベースの行を品目に変換する。"""
    return Item(
        item_id=row["item_id"],
        tab_id=row["tab_id"],
        name=row["name"],
        prices=_decode_prices(row["price_options"], row["price"]),
        input_type=InputType(row["input_type"]),
        max_quantity=row["max_quantity"],
        is_active=bool(row["is_active"]),
    )


def _encode_prices(prices: Sequence[ItemPrice]) -> str:
    """価格選択肢を同期しやすいJSON文字列にする。"""
    return json.dumps(
        [{"name": option.name, "price": option.price} for option in prices],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _decode_prices(text: str, legacy_price: int) -> tuple[ItemPrice, ...]:
    """価格選択肢を復元する。旧データや壊れた値は従来の単価1件として扱う。"""
    try:
        values = json.loads(text)
        prices = tuple(
            ItemPrice(str(value["name"]), int(value["price"]))
            for value in values
            if isinstance(value, dict)
            and isinstance(value.get("name"), str)
            and isinstance(value.get("price"), int)
            and value["price"] >= 0
        )
    except (TypeError, ValueError, json.JSONDecodeError):
        prices = ()
    return prices or (ItemPrice("", legacy_price),)
