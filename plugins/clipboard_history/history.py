"""クリップボード履歴の一覧を管理する、Qtに依存しないロジック。
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from .constants import MAX_UNPINNED_ENTRIES
from .models import ClipEntry


class ClipHistory:
    """コピーされたテキストの履歴を、新しい順に保持する。

    同じテキストは1件にまとめ、再びコピーされたら先頭へ移す。ピン留めしていない項目は
    `max_unpinned`件を超えると古い順に捨てるが、ピン留めした項目は件数に関わらず残す。
    """

    def __init__(self, entries: Iterable[ClipEntry] = (), max_unpinned: int = MAX_UNPINNED_ENTRIES) -> None:
        """初期化。

        Args:
            entries: 初期状態の履歴（新しい順）。起動時に復元したピン留め項目を渡す。
            max_unpinned: ピン留めしていない項目を保持する最大件数。
        """
        self._entries: list[ClipEntry] = list(entries)
        self._max_unpinned = max_unpinned
        self._trim()

    # ====================
    # Public
    # ====================
    def add(self, text: str) -> ClipEntry:
        """コピーされたテキストを履歴の先頭に追加する。

        Returns:
            追加した項目。同じテキストが既にあった場合は、新規に作らずその項目を先頭へ移して返す
            （ピン留めの状態は保つ）。
        """
        existing = next((entry for entry in self._entries if entry.text == text), None)
        if existing is not None:
            self._entries.remove(existing)
            existing.copied_at = datetime.now()
            self._entries.insert(0, existing)
            return existing

        entry = ClipEntry(text=text)
        self._entries.insert(0, entry)
        self._trim()
        return entry

    def find(self, entry_id: str) -> ClipEntry | None:
        """指定idの項目を返す。存在しない場合は`None`を返す。"""
        return next((entry for entry in self._entries if entry.id == entry_id), None)

    def toggle_pin(self, entry_id: str) -> ClipEntry | None:
        """指定idの項目のピン留めを切り替える。

        Returns:
            切り替えた項目。指定idの項目が存在しない場合は`None`。
        """
        entry = self.find(entry_id)
        if entry is None:
            return None
        entry.pinned = not entry.pinned
        # ピン留めを外した結果、ピン留めしていない項目が上限を超えることがあるため整理する。
        self._trim()
        return entry

    def remove(self, entry_id: str) -> ClipEntry | None:
        """指定idの項目を削除する。

        Returns:
            削除した項目。指定idの項目が存在しない場合は`None`。
        """
        entry = self.find(entry_id)
        if entry is not None:
            self._entries.remove(entry)
        return entry

    def clear_unpinned(self) -> None:
        """ピン留めしていない項目をすべて削除する。"""
        self._entries = self.pinned_entries()

    def pinned_entries(self) -> list[ClipEntry]:
        """ピン留めした項目を新しい順に返す。"""
        return [entry for entry in self._entries if entry.pinned]

    def visible_entries(self, query: str = "") -> list[ClipEntry]:
        """一覧に表示する項目を返す。

        Args:
            query: 絞り込みに使う文字列。空白だけ・空の場合は絞り込まない。大文字小文字は区別しない。

        Returns:
            ピン留めした項目を先に、その後にピン留めしていない項目を、それぞれ新しい順に並べた一覧。
        """
        needle = query.strip().casefold()
        matched = [entry for entry in self._entries if needle in entry.text.casefold()]
        return [entry for entry in matched if entry.pinned] + [entry for entry in matched if not entry.pinned]

    # ====================
    # Override
    # ====================
    def __len__(self) -> int:
        """履歴の件数（ピン留めを含む）を返す。"""
        return len(self._entries)

    # ====================
    # Private
    # ====================
    def _trim(self) -> None:
        """ピン留めしていない項目が上限を超えていれば、古い順に捨てる。"""
        unpinned_count = 0
        kept: list[ClipEntry] = []
        for entry in self._entries:
            if not entry.pinned:
                unpinned_count += 1
                if unpinned_count > self._max_unpinned:
                    continue
            kept.append(entry)
        self._entries = kept
