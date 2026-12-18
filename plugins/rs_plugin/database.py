"""SQLiteデータベースへの接続と、テーブルの作成"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
import logging
from pathlib import Path
import sqlite3

logger = logging.getLogger(__name__)

_SCHEMA_VERSION = 8
"""テーブル構成の版。データベースの`user_version`に記録する。"""

_BUSY_TIMEOUT_SEC = 10.0
"""ほかの接続（同期の作業スレッドなど）が書き込み中のときに、終わるのを待つ時間。"""

_NEW_ID = "lower(hex(randomblob(16)))"
"""PCをまたいでも重ならない、新しい記録のIDを作るSQLの式（UUIDと同じ128ビットの乱数）。"""

_PAY_TABLES = """
-- 全員共通の時給。week_startの週から、次の行の週の前まで適用する
CREATE TABLE hourly_rates (
    week_start  TEXT    PRIMARY KEY,
    hourly_rate INTEGER NOT NULL CHECK (hourly_rate >= 0)
);

-- 全員共通の特別係数。week_startの週だけに適用し、行が無い週は1とみなす
CREATE TABLE special_coeffs (
    week_start    TEXT PRIMARY KEY,
    special_coeff REAL NOT NULL CHECK (special_coeff >= 0)
);
"""

_RECORD_TABLES = """
-- 記録のIDは、ほかのPCで作った記録と重ならないよう、ランダムな32桁の16進数にする。
-- 削除しても行は残してis_deletedを1にする（同期の途中で、ほかのPCの記録の参照先が無くならないようにするため）
CREATE TABLE users (
    user_id    TEXT    NOT NULL PRIMARY KEY,
    name       TEXT    NOT NULL,
    is_active  INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    rank       INTEGER NOT NULL DEFAULT 0 CHECK (rank BETWEEN 0 AND 4),
    auth_state TEXT    NOT NULL DEFAULT 'approved' CHECK (auth_state IN ('pending', 'approved')),
    google_subject TEXT,
    google_email TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_deleted INTEGER NOT NULL DEFAULT 0 CHECK (is_deleted IN (0, 1))
);

-- item_columnsは品目を並べる列数。NULLなら自動で決める
CREATE TABLE tabs (
    tab_id       TEXT    NOT NULL PRIMARY KEY,
    name         TEXT    NOT NULL,
    sort_order   INTEGER NOT NULL DEFAULT 0,
    item_columns INTEGER CHECK (item_columns >= 1),
    min_rank     INTEGER NOT NULL DEFAULT 0 CHECK (min_rank BETWEEN 0 AND 4),
    is_deleted   INTEGER NOT NULL DEFAULT 0 CHECK (is_deleted IN (0, 1))
);

CREATE TABLE items (
    item_id    TEXT    NOT NULL PRIMARY KEY,
    tab_id     TEXT    NOT NULL REFERENCES tabs (tab_id),
    name       TEXT    NOT NULL,
    price      INTEGER NOT NULL CHECK (price >= 0),
    price_options TEXT NOT NULL DEFAULT '[]',
    input_type TEXT    NOT NULL CHECK (input_type IN ('checkbox', 'quantity')),
    max_quantity INTEGER NOT NULL DEFAULT 999 CHECK (max_quantity BETWEEN 1 AND 999999),
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_active  INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    is_deleted INTEGER NOT NULL DEFAULT 0 CHECK (is_deleted IN (0, 1))
);

CREATE TABLE sales (
    sale_id      TEXT    NOT NULL PRIMARY KEY,
    user_id      TEXT    NOT NULL REFERENCES users (user_id),
    user_name    TEXT    NOT NULL,
    copied_at    TEXT    NOT NULL,
    total_amount INTEGER NOT NULL,
    voided_at    TEXT
);

-- 品目を削除しても取引の内訳を残すため、item_idは外部キーにしない
CREATE TABLE sale_items (
    sale_id    TEXT    NOT NULL REFERENCES sales (sale_id) ON DELETE CASCADE,
    line_no    INTEGER NOT NULL,
    item_id    TEXT    NOT NULL,
    name       TEXT    NOT NULL,
    unit_price INTEGER NOT NULL,
    quantity   INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (sale_id, line_no)
);

-- 同期の前に2台で出勤すると出勤中の勤務が2件になりうるため、出勤中の勤務を1件に限る制約は付けない
CREATE TABLE attendance (
    attendance_id TEXT    NOT NULL PRIMARY KEY,
    user_id       TEXT    NOT NULL REFERENCES users (user_id),
    clock_in_at   TEXT    NOT NULL,
    clock_out_at  TEXT,
    note          TEXT    NOT NULL DEFAULT '',
    updated_at    TEXT    NOT NULL,
    is_deleted    INTEGER NOT NULL DEFAULT 0 CHECK (is_deleted IN (0, 1)),
    CHECK (clock_out_at IS NULL OR clock_out_at >= clock_in_at)
);
"""

_INDEXES = """
CREATE INDEX idx_sales_copied_at ON sales (copied_at);
CREATE INDEX idx_attendance_clock_in_at ON attendance (clock_in_at);
CREATE INDEX idx_attendance_open ON attendance (user_id) WHERE clock_out_at IS NULL;
"""

_SYNC_TABLES = f"""
-- 同期の状態。PCのID（pc_id）、最後に付けた変更番号の時刻（last_stamp_ms）、接続先（target）など
CREATE TABLE sync_state (
    key   TEXT NOT NULL PRIMARY KEY,
    value TEXT NOT NULL
);
INSERT INTO sync_state (key, value) VALUES ('pc_id', {_NEW_ID});

-- 記録ごとの、採用中の変更番号。これより小さい番号の変更は受け取っても無視する
CREATE TABLE sync_versions (
    table_name TEXT NOT NULL,
    record_id  TEXT NOT NULL,
    stamp      TEXT NOT NULL,
    PRIMARY KEY (table_name, record_id)
);

-- 送信までに変わった記録。内容は送るときに読む
CREATE TABLE sync_outbox (
    table_name TEXT NOT NULL,
    record_id  TEXT NOT NULL,
    PRIMARY KEY (table_name, record_id)
);

-- 共有先の、PCごとの変更の、読み終えた位置
CREATE TABLE sync_sheets (
    sheet_title   TEXT    NOT NULL PRIMARY KEY,
    read_position INTEGER NOT NULL DEFAULT 0
);
"""

_SCHEMA = f"{_RECORD_TABLES}{_INDEXES}{_PAY_TABLES}{_SYNC_TABLES}"

_MIGRATIONS = {
    # 版1は時給をユーザーごとに持っていた。全員共通に変えたため、入力済みの時給があれば週ごとに1つだけ引き継ぐ
    1: f"""{_PAY_TABLES}
INSERT INTO hourly_rates (week_start, hourly_rate)
    SELECT week_start, MAX(hourly_rate) FROM weekly_pay WHERE hourly_rate > 0 GROUP BY week_start;
DROP TABLE weekly_pay;
ALTER TABLE users DROP COLUMN hourly_rate;
""",
    # 品目を並べる列数を、品目タブごとに持つようにした
    2: "ALTER TABLE tabs ADD COLUMN item_columns INTEGER CHECK (item_columns >= 1);",
    # ユーザーにRankを持たせた。登録済みのユーザーはRank0にする
    3: "ALTER TABLE users ADD COLUMN rank INTEGER NOT NULL DEFAULT 0 CHECK (rank BETWEEN 0 AND 4);",
    # 複数のPCで共有できるよう、IDを重ならない文字列にし、削除しても行を残すようにした。
    # 古い表の名前を変えてから同じ名前の表を作り直し、古いIDと新しいIDの対応表を使って写す。
    # 品目は、削除済みで内訳にだけ残っているものにも、同じ品目には同じ新しいIDを付ける
    4: f"""
ALTER TABLE sale_items RENAME TO v4_sale_items;
ALTER TABLE sales RENAME TO v4_sales;
ALTER TABLE attendance RENAME TO v4_attendance;
ALTER TABLE items RENAME TO v4_items;
ALTER TABLE tabs RENAME TO v4_tabs;
ALTER TABLE users RENAME TO v4_users;
DROP INDEX idx_sales_copied_at;
DROP INDEX idx_attendance_clock_in_at;
DROP INDEX idx_attendance_open;

CREATE TEMP TABLE user_ids AS SELECT user_id AS old_id, {_NEW_ID} AS new_id FROM v4_users;
CREATE TEMP TABLE tab_ids AS SELECT tab_id AS old_id, {_NEW_ID} AS new_id FROM v4_tabs;
CREATE TEMP TABLE item_ids AS
    SELECT old_id, {_NEW_ID} AS new_id
    FROM (SELECT item_id AS old_id FROM v4_items UNION SELECT item_id FROM v4_sale_items);
CREATE TEMP TABLE sale_ids AS SELECT sale_id AS old_id, {_NEW_ID} AS new_id FROM v4_sales;

{_RECORD_TABLES}
INSERT INTO users (user_id, name, is_active, rank, sort_order)
    SELECT user_ids.new_id, name, is_active, rank, user_id FROM v4_users JOIN user_ids ON old_id = user_id;
INSERT INTO tabs (tab_id, name, sort_order, item_columns)
    SELECT tab_ids.new_id, name, sort_order, item_columns FROM v4_tabs JOIN tab_ids ON old_id = tab_id;
INSERT INTO items (item_id, tab_id, name, price, input_type, sort_order, is_active)
    SELECT item_ids.new_id, tab_ids.new_id, name, price, input_type, sort_order, is_active
    FROM v4_items JOIN item_ids ON item_ids.old_id = item_id JOIN tab_ids ON tab_ids.old_id = tab_id;
INSERT INTO sales (sale_id, user_id, user_name, copied_at, total_amount, voided_at)
    SELECT sale_ids.new_id, user_ids.new_id, user_name, copied_at, total_amount, voided_at
    FROM v4_sales JOIN sale_ids ON sale_ids.old_id = sale_id JOIN user_ids ON user_ids.old_id = user_id;
INSERT INTO sale_items (sale_id, line_no, item_id, name, unit_price, quantity)
    SELECT sale_ids.new_id, line_no, item_ids.new_id, name, unit_price, quantity
    FROM v4_sale_items JOIN sale_ids ON sale_ids.old_id = sale_id JOIN item_ids ON item_ids.old_id = item_id;
INSERT INTO attendance (attendance_id, user_id, clock_in_at, clock_out_at, note, updated_at)
    SELECT {_NEW_ID}, user_ids.new_id, clock_in_at, clock_out_at, note, updated_at
    FROM v4_attendance JOIN user_ids ON old_id = user_id;

DROP TABLE v4_sale_items;
DROP TABLE v4_sales;
DROP TABLE v4_attendance;
DROP TABLE v4_items;
DROP TABLE v4_tabs;
DROP TABLE v4_users;
DROP TABLE temp.user_ids;
DROP TABLE temp.tab_ids;
DROP TABLE temp.item_ids;
DROP TABLE temp.sale_ids;
{_INDEXES}{_SYNC_TABLES}""",
    # タブごとの最低Rank、品目ごとの数量上限、複数の価格選択肢を持てるようにした
    5: """
ALTER TABLE tabs ADD COLUMN min_rank INTEGER NOT NULL DEFAULT 0 CHECK (min_rank BETWEEN 0 AND 4);
ALTER TABLE items ADD COLUMN price_options TEXT NOT NULL DEFAULT '[]';
ALTER TABLE items ADD COLUMN max_quantity INTEGER NOT NULL DEFAULT 999 CHECK (max_quantity BETWEEN 1 AND 999999);
""",
    # ユーザーを自由選択せず、PINログインと管理者承認を必須にした
    6: """
ALTER TABLE users ADD COLUMN auth_state TEXT NOT NULL DEFAULT 'approved'
    CHECK (auth_state IN ('pending', 'approved'));
ALTER TABLE users ADD COLUMN pin_salt TEXT;
ALTER TABLE users ADD COLUMN pin_hash TEXT;
""",
    # PINを廃止し、管理者が承認したGoogleアカウントで本人確認する
    7: """
ALTER TABLE users ADD COLUMN google_subject TEXT;
ALTER TABLE users ADD COLUMN google_email TEXT;
UPDATE users SET pin_salt = NULL, pin_hash = NULL;
""",
}
"""古い版のデータベースを、1つ次の版にするSQL。キーは変更前の版。"""


class RsDatabaseError(Exception):
    """データベースを使える状態にできなかったことを表す。メッセージはそのまま画面に表示できる。"""


class RsDatabase:
    """SQLiteデータベースへの接続を、操作ごとに開いて閉じる。

    接続を開いたままにすると、プラグインの再読み込みや無効化の後もファイルを掴み続けるため、
    使い終わるたびに閉じる。
    """

    def __init__(self, file_path: Path) -> None:
        """初期化。使う前に`prepare`を呼ぶこと。

        Args:
            file_path: データベースファイルのパス。
        """
        self._file_path = file_path

    # ====================
    # Public
    # ====================
    @property
    def file_path(self) -> Path:
        """データベースファイルのパス。"""
        return self._file_path

    def prepare(self) -> None:
        """データベースを使える状態にする。初回はテーブルを作り、古い版であれば今の版に移行する。

        壊れている・対応していない版の場合は、復旧できるようファイルに変更を加えない。

        Raises:
            RsDatabaseError: 開けない・壊れている・対応していない版の場合。
        """
        try:
            self._file_path.parent.mkdir(parents=True, exist_ok=True)
            with self.connect() as connection:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                has_tables = connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] > 0
                if version == 0 and not has_tables:
                    _execute_atomically(connection, _SCHEMA, _SCHEMA_VERSION)
                    return
                while version in _MIGRATIONS:
                    _execute_atomically(connection, _MIGRATIONS[version], version + 1)
                    version += 1
                    logger.info(f"データベースを版{version}に移行しました: {self._file_path}")
                if version == _SCHEMA_VERSION:
                    return
        except (OSError, sqlite3.Error) as e:
            raise RsDatabaseError(f"データベースを開けませんでした。\n{self._file_path}\n{e}") from e
        raise RsDatabaseError(
            f"対応していない形式のデータベースです（版: {version}、対応している版: {_SCHEMA_VERSION}）。\n"
            f"{self._file_path}"
        )

    @contextmanager
    def connect(self, foreign_keys: bool = True) -> Iterator[sqlite3.Connection]:
        """接続を開いて渡し、正常に終われば確定、例外が起きれば取り消してから閉じる。

        Args:
            foreign_keys: 外部キーの制約を確かめるかどうか。ほかのPCの変更は、参照先より先に届くことが
                あるため、同期で反映するときだけ`False`にする。

        Raises:
            sqlite3.Error: 接続・操作に失敗した場合。
        """
        with closing(sqlite3.connect(str(self._file_path), timeout=_BUSY_TIMEOUT_SEC)) as connection:
            connection.row_factory = sqlite3.Row
            # トランザクションの中では切り替えられないため、始まる前に設定する
            connection.execute(f"PRAGMA foreign_keys = {'ON' if foreign_keys else 'OFF'}")
            # sqlite3の接続を`with`に渡すとトランザクションだけが管理され、接続は閉じられない（閉じるのは`closing`）
            with connection:
                yield connection


def _execute_atomically(connection: sqlite3.Connection, script: str, version: int) -> None:
    """テーブルの作成・変更と版の記録を、途中で失敗しても一部だけが残らないよう1つのトランザクションで行う。"""
    connection.executescript(f"BEGIN;{script}PRAGMA user_version = {version};COMMIT;")
