"""シナリオエディタ プラグイン内の複数モジュールで共有される定数。"""

from __future__ import annotations

NODE_W: int = 140
"""ノードアイテムの幅(px)。"""

NODE_H: int = 44
"""ノードアイテムの高さ(px)。"""

MAX_UNDO_HISTORY: int = 20
"""テキスト編集のundoスタックが保持する履歴の最大件数。"""

UNDO_DEBOUNCE_MS: int = 800
"""テキスト編集のundoスナップショットを積むまでのデバウンス時間(ミリ秒)。"""

PREVIEW_DEBOUNCE_MS: int = 400
"""編集内容をプレビューに反映するまでのデバウンス時間(ミリ秒)。"""

AUTOSAVE_DEBOUNCE_MS: int = 600
"""編集内容を自動保存するまでのデバウンス時間(ミリ秒)。"""
