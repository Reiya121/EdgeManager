"""複数のPCでデータを共有するための、変更の記録と突き合わせ（Qtと通信に依存しない）。

各記録には「変更番号」（ミリ秒単位の時刻とPCのIDをつないだ文字列）を付け、記録ごとに番号の大きい変更を
採用する。新しく付ける番号は、それまでに付けた番号・受け取った番号のどれよりも大きくするため、受け取る
順番や回数に関係なく、すべてのPCが同じ内容になる。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum, auto
import json
import logging
from pathlib import Path
import re
import sqlite3
import time
from typing import Any

from .constants import SYNC_SHEET_PREFIX
from .database import RsDatabase

logger = logging.getLogger(__name__)


class SyncKind(Enum):
    """変更された記録の種類。ほかのPCの変更を反映した後に、どの表示を読み直すかを決める。"""

    MASTER = auto()
    """ユーザー・品目タブ・品目。"""
    SALES = auto()
    ATTENDANCE = auto()
    PAY = auto()
    """時給・特別係数。"""


class ConnectMode(Enum):
    """共有先に接続するときの、このPCのデータの扱い。"""

    RESUME = auto()
    """前に接続していた共有先に、もう一度接続する。解除している間の変更を送る。"""
    MERGE = auto()
    """このPCのデータをすべて送り、共有先のデータと合わせる。"""
    DISCARD = auto()
    """このPCのデータを（写しを残して）捨て、共有先のデータに合わせる。"""


@dataclass(frozen=True)
class SyncRow:
    """共有先の1行。1件の記録への、1回の変更を表す。"""

    stamp: str
    """変更番号。"""
    table_name: str
    record_id: str
    data: str
    """変更した後の記録の全項目（JSON）。時給・特別係数を未設定にした場合は`null`。"""

    # ====================
    # Public
    # ====================
    def to_values(self) -> list[str]:
        """共有先に書き込む、列の順の値にする。"""
        return [self.stamp, self.table_name, self.record_id, self.data]

    @classmethod
    def from_values(cls, values: Sequence[Any]) -> SyncRow | None:
        """共有先から読んだ列の値から作る。読めない行であれば`None`を返す。"""
        if len(values) != len(_ROW_COLUMNS) or not all(isinstance(value, str) for value in values):
            return None
        stamp, table_name, record_id, data = values
        spec = _TABLES.get(table_name)
        if spec is None or not _STAMP_PATTERN.fullmatch(stamp) or not _is_valid_id(spec, record_id):
            return None
        return cls(stamp, table_name, record_id, data)


@dataclass(frozen=True)
class SheetBatch:
    """共有先から読んだ、1台のPCの変更の続き。"""

    title: str
    """PCごとの変更を置くシートの名前。"""
    rows: Sequence[Sequence[Any]]
    end_position: int
    """読み終えた位置。次はここから読む。"""


@dataclass(frozen=True)
class _TableSpec:
    """共有する表の、IDの列と、同期する列。"""

    id_column: str
    kind: SyncKind
    columns: Mapping[str, tuple[type, ...]]
    """同期する列と、受け取ったときに許す値の型。"""
    is_removable: bool = False
    """行を消すことがあるかどうか。時給と特別係数は、未設定にすると行を消す。"""


class _InvalidRowError(Exception):
    """受け取った変更の内容が、表に入れられない形であることを表す。"""


_ROW_COLUMNS = ("stamp", "table_name", "record_id", "data")
_STAMP_PATTERN = re.compile(r"\d{15}-[0-9a-f]{32}")
_STAMP_MS_DIGITS = 15
_STATE_PC_ID = "pc_id"
_STATE_LAST_STAMP_MS = "last_stamp_ms"
_STATE_TARGET = "target"
_SHEET_ID_DIGITS = 8
_MISSING = object()
"""受け取った項目の一覧に、その項目が無いことを表す。"""

_TEXT = (str,)
_NULLABLE_TEXT = (str, type(None))
_INT = (int,)
_NULLABLE_INT = (int, type(None))
_NUMBER = (int, float)

# 参照される表を先に並べる。まとめて送るときに、受け取る側で参照先が先に届くようにするため
_TABLES: dict[str, _TableSpec] = {
    "users": _TableSpec(
        "user_id",
        SyncKind.MASTER,
        {
            "name": _TEXT,
            "is_active": _INT,
            "rank": _INT,
            "auth_state": _TEXT,
            "google_subject": _NULLABLE_TEXT,
            "google_email": _NULLABLE_TEXT,
            "sort_order": _INT,
            "is_deleted": _INT,
        },
    ),
    "tabs": _TableSpec(
        "tab_id",
        SyncKind.MASTER,
        {
            "name": _TEXT,
            "sort_order": _INT,
            "item_columns": _NULLABLE_INT,
            "min_rank": _INT,
            "is_deleted": _INT,
        },
    ),
    "items": _TableSpec(
        "item_id",
        SyncKind.MASTER,
        {
            "tab_id": _TEXT,
            "name": _TEXT,
            "price": _INT,
            "price_options": _TEXT,
            "input_type": _TEXT,
            "max_quantity": _INT,
            "sort_order": _INT,
            "is_active": _INT,
            "is_deleted": _INT,
        },
    ),
    "sales": _TableSpec(
        "sale_id",
        SyncKind.SALES,
        {"user_id": _TEXT, "user_name": _TEXT, "copied_at": _TEXT, "total_amount": _INT, "voided_at": _NULLABLE_TEXT},
    ),
    "attendance": _TableSpec(
        "attendance_id",
        SyncKind.ATTENDANCE,
        {
            "user_id": _TEXT,
            "clock_in_at": _TEXT,
            "clock_out_at": _NULLABLE_TEXT,
            "note": _TEXT,
            "updated_at": _TEXT,
            "is_deleted": _INT,
        },
    ),
    "hourly_rates": _TableSpec("week_start", SyncKind.PAY, {"hourly_rate": _INT}, is_removable=True),
    "special_coeffs": _TableSpec("week_start", SyncKind.PAY, {"special_coeff": _NUMBER}, is_removable=True),
}
_SALE_LINES_KEY = "lines"
"""取引の内訳を入れるキー。内訳は後から変わらないため、取引と一緒に送る。"""
_SALE_LINE_TYPES = (_INT, _TEXT, _TEXT, _INT, _INT)
"""取引の内訳1行の、(line_no, item_id, name, unit_price, quantity)の型。"""


class RsChangeRecorder:
    """画面での変更を、共有先へ送るために記録する。記録は、変更と同じトランザクションで行う。"""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        """初期化。

        Args:
            clock: 現在の時刻（秒）を返す関数。テストでPCの時計のずれを再現するために差し替える。
        """
        self._clock = clock

    # ====================
    # Public
    # ====================
    def record(self, connection: sqlite3.Connection, table_name: str, record_id: str) -> None:
        """記録に新しい変更番号を付け、未送信にする。"""
        connection.execute(
            "INSERT INTO sync_versions (table_name, record_id, stamp) VALUES (?, ?, ?)"
            " ON CONFLICT (table_name, record_id) DO UPDATE SET stamp = excluded.stamp",
            (table_name, record_id, self.next_stamp(connection)),
        )
        connection.execute(
            "INSERT OR IGNORE INTO sync_outbox (table_name, record_id) VALUES (?, ?)", (table_name, record_id)
        )

    def next_stamp(self, connection: sqlite3.Connection) -> str:
        """新しい変更番号を返す。今までに付けた番号・受け取った番号のどれよりも大きくする。"""
        now_ms = int(self._clock() * 1000)
        stamp_ms = max(now_ms, int(_get_state(connection, _STATE_LAST_STAMP_MS) or 0) + 1)
        _set_state(connection, _STATE_LAST_STAMP_MS, str(stamp_ms))
        return f"{stamp_ms:0{_STAMP_MS_DIGITS}d}-{_get_state(connection, _STATE_PC_ID)}"

    def observe(self, connection: sqlite3.Connection, stamp: str) -> None:
        """受け取った変更番号を覚える。PCの時計が遅れていても、この後に付ける番号がこれより大きくなるようにする。"""
        stamp_ms = int(stamp[:_STAMP_MS_DIGITS])
        if stamp_ms > int(_get_state(connection, _STATE_LAST_STAMP_MS) or 0):
            _set_state(connection, _STATE_LAST_STAMP_MS, str(stamp_ms))


class RsSyncEngine:
    """未送信の変更の取り出しと、共有先から受け取った変更の反映。

    どのメソッドも、失敗した場合は`sqlite3.Error`を送出する（途中までの変更は残らない）。
    """

    def __init__(self, database: RsDatabase, recorder: RsChangeRecorder) -> None:
        """初期化。

        Args:
            database: `prepare`を済ませたデータベース。
            recorder: 画面での変更を記録しているもの。変更番号を付けるために使う。
        """
        self._database = database
        self._recorder = recorder

    # ====================
    # Public
    # ====================
    def own_title(self) -> str:
        """このPCの変更を置くシートの名前を返す。"""
        with self._database.connect() as connection:
            return f"{SYNC_SHEET_PREFIX}{_get_state(connection, _STATE_PC_ID)[:_SHEET_ID_DIGITS]}"

    def target(self) -> str | None:
        """最後に接続した共有先を返す。一度も接続していなければ`None`。"""
        with self._database.connect() as connection:
            return _get_state(connection, _STATE_TARGET)

    def unsent_count(self) -> int:
        """まだ共有先へ送っていない記録の件数を返す。"""
        with self._database.connect() as connection:
            return connection.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0]

    def is_local_empty(self) -> bool:
        """このPCに、共有するデータが1件も無いかどうかを返す。"""
        with self._database.connect() as connection:
            return not any(
                connection.execute(f"SELECT EXISTS (SELECT 1 FROM {table_name})").fetchone()[0]
                for table_name in _TABLES
            )

    def start_sharing(self, target: str, mode: ConnectMode, now: datetime) -> Path | None:
        """共有先に接続するための準備をする。

        Args:
            target: 共有先を表す文字列。前と違う共有先であれば、読み終えた位置を初めからにする。
            mode: このPCのデータの扱い。
            now: 現在の日時。データを捨てる場合の、写しのファイル名に使う。

        Returns:
            データを捨てた場合は、その前に残した写しのパス。それ以外は`None`。

        Raises:
            sqlite3.Error: 写しを残せなかった場合も含む。その場合、データは捨てない。
        """
        backup_path = self._backup(now) if mode is ConnectMode.DISCARD else None
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if _get_state(connection, _STATE_TARGET) != target:
                connection.execute("DELETE FROM sync_sheets")
                _set_state(connection, _STATE_TARGET, target)
            if mode is ConnectMode.MERGE:
                self._queue_all(connection)
            elif mode is ConnectMode.DISCARD:
                _clear_records(connection)
        return backup_path

    def outgoing(self, limit: int) -> list[SyncRow]:
        """未送信の変更を、変更番号の小さい順に`limit`件まで返す。"""
        rows: list[SyncRow] = []
        with self._database.connect() as connection:
            # 変更番号と内容の組がずれないよう、読む間はほかの書き込みを待たせる
            connection.execute("BEGIN")
            entries = connection.execute(
                "SELECT table_name, record_id, stamp FROM sync_outbox JOIN sync_versions USING (table_name, record_id)"
                " ORDER BY stamp LIMIT ?",
                (limit,),
            ).fetchall()
            for entry in entries:
                data = _read_record(connection, entry["table_name"], entry["record_id"])
                text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
                rows.append(SyncRow(entry["stamp"], entry["table_name"], entry["record_id"], text))
        return rows

    def confirm_sent(self, rows: Sequence[SyncRow]) -> None:
        """送れた変更を、未送信から外す。送った後にまた変わった記録は、未送信のままにする。"""
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.executemany(
                "DELETE FROM sync_outbox WHERE table_name = :table_name AND record_id = :record_id"
                " AND EXISTS (SELECT 1 FROM sync_versions WHERE table_name = :table_name"
                " AND record_id = :record_id AND stamp = :stamp)",
                [{"table_name": row.table_name, "record_id": row.record_id, "stamp": row.stamp} for row in rows],
            )

    def positions(self) -> dict[str, int]:
        """共有先のシートごとの、読み終えた位置を返す。"""
        with self._database.connect() as connection:
            rows = connection.execute("SELECT sheet_title, read_position FROM sync_sheets").fetchall()
        return {row["sheet_title"]: row["read_position"] for row in rows}

    def apply(self, batches: Sequence[SheetBatch], target: str) -> set[SyncKind]:
        """共有先から受け取った変更を反映し、読み終えた位置を進める。

        記録ごとに、今の変更番号より大きい変更だけを採用する。読めない行は飛ばしてログに残す。

        Args:
            target: 読んだ共有先。読んでいる間に別の共有先に接続し直していれば、何もしない。

        Returns:
            内容が変わった記録の種類。
        """
        kinds: set[SyncKind] = set()
        # ほかのPCの記録は参照先より先に届くことがあるため、外部キーは確かめない。参照先が届くまでは表示しない
        with self._database.connect(foreign_keys=False) as connection:
            connection.execute("BEGIN IMMEDIATE")
            if _get_state(connection, _STATE_TARGET) != target:
                logger.info(f"接続先が変わったため、読んだ変更を反映しませんでした: {target}")
                return kinds
            last_stamp = ""
            for batch in batches:
                for values in batch.rows:
                    row = SyncRow.from_values(values)
                    if row is None:
                        logger.warning(f"共有先の読めない行を飛ばしました（{batch.title}）: {values!r}")
                        continue
                    last_stamp = max(last_stamp, row.stamp)
                    if _apply_row(connection, row):
                        kinds.add(_TABLES[row.table_name].kind)
                connection.execute(
                    "INSERT INTO sync_sheets (sheet_title, read_position) VALUES (?, ?) ON CONFLICT (sheet_title)"
                    " DO UPDATE SET read_position = MAX(read_position, excluded.read_position)",
                    (batch.title, batch.end_position),
                )
            if last_stamp:
                self._recorder.observe(connection, last_stamp)
        return kinds

    # ====================
    # Private
    # ====================
    def _queue_all(self, connection: sqlite3.Connection) -> None:
        """全ての記録を未送信にする。変更番号の無い記録（共有する前からある記録）には、番号を付ける。"""
        for table_name, spec in _TABLES.items():
            record_ids = [row[0] for row in connection.execute(f"SELECT {spec.id_column} FROM {table_name}")]
            for record_id in record_ids:
                connection.execute(
                    "INSERT OR IGNORE INTO sync_versions (table_name, record_id, stamp) VALUES (?, ?, ?)",
                    (table_name, record_id, self._recorder.next_stamp(connection)),
                )
            connection.executemany(
                "INSERT OR IGNORE INTO sync_outbox (table_name, record_id) VALUES (?, ?)",
                [(table_name, record_id) for record_id in record_ids],
            )

    def _backup(self, now: datetime) -> Path:
        """データベースのファイルを、同じフォルダに写す。"""
        source_path = self._database.file_path
        backup_path = source_path.with_name(f"{source_path.name}.bak-{now:%Y%m%d-%H%M%S}")
        with self._database.connect() as source, closing(sqlite3.connect(str(backup_path))) as destination:
            source.backup(destination)
        logger.info(f"共有先に合わせる前に、データベースの写しを残しました: {backup_path}")
        return backup_path


def _apply_row(connection: sqlite3.Connection, row: SyncRow) -> bool:
    """受け取った変更が今の記録より新しければ反映する。反映したかどうかを返す。"""
    current = connection.execute(
        "SELECT stamp FROM sync_versions WHERE table_name = ? AND record_id = ?", (row.table_name, row.record_id)
    ).fetchone()
    if current is not None and current["stamp"] >= row.stamp:
        return False
    connection.execute("SAVEPOINT apply_row")
    try:
        _write_record(connection, row)
    except (_InvalidRowError, sqlite3.IntegrityError, ValueError):
        connection.execute("ROLLBACK TO apply_row")
        connection.execute("RELEASE apply_row")
        logger.warning(f"共有先の変更を反映できないため飛ばしました: {row!r}", exc_info=True)
        return False
    connection.execute(
        "INSERT INTO sync_versions (table_name, record_id, stamp) VALUES (?, ?, ?)"
        " ON CONFLICT (table_name, record_id) DO UPDATE SET stamp = excluded.stamp",
        (row.table_name, row.record_id, row.stamp),
    )
    # このPCの未送信の変更は、より新しい変更に負けたため、送っても採用されない
    connection.execute(
        "DELETE FROM sync_outbox WHERE table_name = ? AND record_id = ?", (row.table_name, row.record_id)
    )
    connection.execute("RELEASE apply_row")
    return True


def _write_record(connection: sqlite3.Connection, row: SyncRow) -> None:
    """受け取った変更の内容で、記録を作るか書き換える。時給・特別係数が未設定なら、行を消す。

    Raises:
        _InvalidRowError: 内容が表に入れられない形の場合。
        ValueError: 内容がJSONとして読めない場合。
    """
    spec = _TABLES[row.table_name]
    data = json.loads(row.data)
    if data is None:
        if not spec.is_removable:
            raise _InvalidRowError("この表の記録は消せません")
        connection.execute(f"DELETE FROM {row.table_name} WHERE {spec.id_column} = ?", (row.record_id,))
        return
    if not isinstance(data, dict):
        raise _InvalidRowError("内容が項目の一覧になっていません")
    # 版1.1以前のPCが送った行には新しい列が無い。既定値を補い、既存の共有先をそのまま移行できるようにする。
    if row.table_name == "users":
        current = connection.execute(
            "SELECT auth_state, google_subject, google_email FROM users WHERE user_id = ?", (row.record_id,)
        ).fetchone()
        data.setdefault("auth_state", current["auth_state"] if current is not None else "approved")
        data.setdefault("google_subject", current["google_subject"] if current is not None else None)
        data.setdefault("google_email", current["google_email"] if current is not None else None)
    elif row.table_name == "tabs":
        current = connection.execute("SELECT min_rank FROM tabs WHERE tab_id = ?", (row.record_id,)).fetchone()
        data.setdefault("min_rank", current["min_rank"] if current is not None else 0)
    elif row.table_name == "items":
        current = connection.execute(
            "SELECT price_options, max_quantity FROM items WHERE item_id = ?", (row.record_id,)
        ).fetchone()
        data.setdefault("price_options", current["price_options"] if current is not None else "[]")
        data.setdefault("max_quantity", current["max_quantity"] if current is not None else 999)
    values = [_checked(data, column, types) for column, types in spec.columns.items()]
    columns = [spec.id_column, *spec.columns]
    updates = ", ".join(f"{column} = excluded.{column}" for column in spec.columns)
    connection.execute(
        f"INSERT INTO {row.table_name} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})"
        f" ON CONFLICT ({spec.id_column}) DO UPDATE SET {updates}",
        [row.record_id, *values],
    )
    if row.table_name == "sales":
        lines = data.get(_SALE_LINES_KEY)
        if not isinstance(lines, list):
            raise _InvalidRowError("取引の内訳がありません")
        connection.execute("DELETE FROM sale_items WHERE sale_id = ?", (row.record_id,))
        connection.executemany(
            "INSERT INTO sale_items (sale_id, line_no, item_id, name, unit_price, quantity) VALUES (?, ?, ?, ?, ?, ?)",
            [[row.record_id, *_checked_line(line)] for line in lines],
        )


def _checked(data: Mapping[str, Any], column: str, types: tuple[type, ...]) -> Any:  # noqa: ANN401  列ごとに型が違う
    """受け取った項目の値を、型を確かめてから返す。"""
    value = data.get(column, _MISSING)
    if value is _MISSING or not isinstance(value, types):
        raise _InvalidRowError(f"項目「{column}」が無いか、型が違います")
    return value


def _checked_line(line: Any) -> list[Any]:  # noqa: ANN401  受け取ったJSONの値は型が決まっていない
    """受け取った取引の内訳1行を、型を確かめてから返す。"""
    if not isinstance(line, list) or len(line) != len(_SALE_LINE_TYPES):
        raise _InvalidRowError("取引の内訳の形が違います")
    if not all(isinstance(value, types) for value, types in zip(line, _SALE_LINE_TYPES)):
        raise _InvalidRowError("取引の内訳の型が違います")
    return line


def _read_record(connection: sqlite3.Connection, table_name: str, record_id: str) -> dict[str, Any] | None:
    """共有先へ送る、記録の全項目を返す。行が無ければ（時給・特別係数を未設定にした場合）`None`。"""
    spec = _TABLES[table_name]
    row = connection.execute(f"SELECT * FROM {table_name} WHERE {spec.id_column} = ?", (record_id,)).fetchone()
    if row is None:
        return None
    data = {column: row[column] for column in spec.columns}
    if table_name == "sales":
        lines = connection.execute(
            "SELECT line_no, item_id, name, unit_price, quantity FROM sale_items WHERE sale_id = ? ORDER BY line_no",
            (record_id,),
        ).fetchall()
        data[_SALE_LINES_KEY] = [list(line) for line in lines]
    return data


def _clear_records(connection: sqlite3.Connection) -> None:
    """共有する記録と、その変更番号・未送信・読み終えた位置を消す。PCのIDと、付けた番号の最大値は残す。"""
    connection.execute("DELETE FROM sale_items")
    for table_name in reversed(_TABLES):
        connection.execute(f"DELETE FROM {table_name}")
    for table_name in ("sync_versions", "sync_outbox", "sync_sheets"):
        connection.execute(f"DELETE FROM {table_name}")


def _is_valid_id(spec: _TableSpec, record_id: str) -> bool:
    """記録のIDとして使える文字列かどうかを返す。時給・特別係数は、週の初日の日付をIDにする。"""
    if not spec.is_removable:
        return bool(record_id)
    try:
        date.fromisoformat(record_id)
    except ValueError:
        return False
    return True


def _get_state(connection: sqlite3.Connection, key: str) -> str | None:
    """同期の状態の値を返す。無ければ`None`。"""
    row = connection.execute("SELECT value FROM sync_state WHERE key = ?", (key,)).fetchone()
    return None if row is None else row["value"]


def _set_state(connection: sqlite3.Connection, key: str, value: str) -> None:
    """同期の状態の値を保存する。"""
    connection.execute(
        "INSERT INTO sync_state (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
