"""R.S.プラグインで共通に使う定数"""

from __future__ import annotations

from datetime import timedelta

PLUGIN_NAME = "R.S.プラグイン"
"""タブやウィンドウの見出しに表示する名前。"""

DATABASE_FILE_NAME = "rs_plugin.db"
"""マスタ・取引・勤怠を保存するSQLiteデータベースのファイル名（プラグイン専用のデータフォルダ内）。"""
SETTINGS_FILE_NAME = "settings.json"
"""設定と、管理者メニューの非表示フラグを保存するファイル名（プラグイン専用のデータフォルダ内）。"""
SYNC_CONFIG_FILE_NAME = "sync.json"
"""共有の接続設定を保存するファイル名（プラグイン専用のデータフォルダ内）。ほかのPCとは共有しない。"""

DEFAULT_MAX_QUANTITY = 999
"""品目を追加したときの数量上限。"""
MAX_QUANTITY = 999_999
"""1品目に設定できる数量上限。単価との積がSQLiteの整数範囲に収まる値にする。"""
MAX_AMOUNT_DIGITS = 12
"""単価として入力できる最大桁数。1000億（100,000,000,000）以上を扱える。"""

MAX_RANK = 4
"""ユーザーのRankの上限（下限は0）。"""
ADMIN_MIN_RANK = 3
"""管理者メニューを開けるRankの下限。"""

MAX_ITEM_COLUMNS = 10
"""品目を並べる列数として選べる上限。"""

FORGOTTEN_CLOCK_OUT_AFTER = timedelta(hours=16)
"""出勤からこれ以上経って退勤を押した場合は、打刻忘れとみなして退勤日時を入力してもらう。"""

SYNC_FORMAT_VERSION = 1
"""共有先に書き込む変更の形式の版。これより新しい版の共有先には接続しない。"""
SYNC_SHEET_PREFIX = "PC_"
"""共有先で、PCごとの変更を置くシートの名前の先頭。後ろにPCのIDの先頭8文字を付ける。"""
SYNC_INTERVAL = timedelta(seconds=30)
"""共有先と同期する間隔。"""
SYNC_DELAY_AFTER_CHANGE = timedelta(seconds=2)
"""画面で変更してから同期するまでの待ち時間。続けて操作した分を、まとめて送るため。"""
SYNC_MAX_INTERVAL = timedelta(minutes=5)
"""同期に失敗し続けたときに延ばす、間隔の上限。"""
SYNC_READ_LIMIT = 5000
"""1回の同期で受け取る変更の上限（行数）。続きがあれば、すぐに次を受け取る。"""
SYNC_SEND_LIMIT = 500
"""1回の同期で送る変更の上限（件数）。続きがあれば、すぐに次を送る。"""
SYNC_STALE_AFTER = timedelta(minutes=5)
"""最後に同期できてからこれ以上経ち、未送信の変更があれば、ユーザー画面に知らせる。"""
