"""クリップボード履歴プラグインで共通に使う定数。
"""

from __future__ import annotations

PINNED_FILE_NAME = "pinned_clips.json"
"""ピン留めした項目の保存先ファイル名（プラグイン専用のデータフォルダ内）。通常の履歴はファイルに保存しない。"""

MAX_UNPINNED_ENTRIES = 100
"""ピン留めしていない履歴を保持する最大件数。超えた分は古い順に捨てる。"""

MAX_TEXT_LENGTH = 100_000
"""履歴に記録するテキストの最大文字数。これより長いテキスト（巨大なログの丸ごとコピー等）は記録しない。"""

WINDOWS_MIME_PREFIX = 'application/x-qt-windows-mime;value="'
"""Qtが、対応するMIMEタイプのないWindowsのクリップボード形式を表すときに使う形式名の接頭辞。"""

EXCLUDE_FORMAT_NAMES: tuple[str, ...] = (
    "ExcludeClipboardContentFromMonitorProcessing",
    "Clipboard Viewer Ignore",
)
"""この形式が含まれていれば、履歴に記録しない。パスワードマネージャー等が、パスワードをコピーするときに付ける印。"""

CAN_INCLUDE_IN_HISTORY_FORMAT_NAME = "CanIncludeInClipboardHistory"
"""値が0なら履歴に記録しない、というWindowsのクリップボード形式。"""
