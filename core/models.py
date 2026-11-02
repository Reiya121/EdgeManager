"""本体のユーザー設定を表すデータモデル。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Edge = Literal["top", "left", "right"]
"""パネルをドッキングできるモニター端。下端はタスクバーと干渉しやすいため対象外にしている。"""
EDGES: tuple[Edge, ...] = ("top", "left", "right")
"""ドッキングできるモニター端の一覧（メニュー等に並べる順）。"""
DEFAULT_EDGE: Edge = "top"

DEFAULT_PANEL_SIZE = 420
"""パネルサイズの既定値（上端なら高さ、左右端なら幅）。つまみのダブルクリックでこの値に戻す。"""
_MIN_PANEL_SIZE = 100
MAX_PANEL_SIZE = 5000

_DEFAULT_SHOW_DELAY_MS = 0
"""既定のカーソルが端に留まってからパネルを表示するまでの時間（ミリ秒）"""
MAX_SHOW_DELAY_MS = 2000
"""カーソルが端に留まってからパネルを表示するまでの時間として設定できる上限（ミリ秒）"""
_DEFAULT_HIDE_DELAY_MS = 5
"""既定のカーソルがパネルの外に出てからパネルを隠すまでの時間（ミリ秒）"""
MAX_HIDE_DELAY_MS = 2000
"""カーソルがパネルの外に出てからパネルを隠すまでの時間として設定できる上限（ミリ秒）"""
DEFAULT_GLOBAL_HOTKEY = "Ctrl+Alt+E"
"""画面端の判定を迂回してパネルを強制表示するグローバルホットキーの既定値。"""


def to_edge(value: object) -> Edge | None:
    """値がドッキングできるモニター端（`Edge`）であればそれを返し、そうでなければ`None`を返す。

    設定ファイルやメニューから受け取った文字列を、型の付いた`Edge`として扱えるようにするために使う。
    """
    return next((edge for edge in EDGES if edge == value), None)


def _default_panel_sizes() -> dict[Edge, int]:
    """すべての端を既定のパネルサイズにした辞書を返す。"""
    return dict.fromkeys(EDGES, DEFAULT_PANEL_SIZE)


def _to_clamped_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    """`value`を整数に変換して範囲内に収める。変換できない場合は`default`を返す。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(number, maximum))


@dataclass
class EdgeModeSettings:
    """エッジ自動表示のユーザー設定。

    Attributes:
        enabled: エッジ自動表示が有効かどうか。
        edge: パネルをドッキングするモニター端。
        panel_sizes: 端ごとのパネルサイズ（上端なら高さ、左右端なら幅）。高さと幅では
            適切な値が異なるため、端を切り替えても互いに影響しないよう別々に持つ。
        show_delay_ms: カーソルが端に留まってからパネルを表示するまでの時間。既定の0では端に
            触れた時点で表示する。ウィンドウのタイトルバーやブラウザのタブを操作しようとして
            端に触れただけで表示されてしまう場合に、設定ダイアログ（または設定ファイル）で値を増やして
            調整する。カーソル位置の監視間隔（80ms）単位で判定するため、実際の待ち時間はその倍数に切り上がる。
        hide_delay_ms: カーソルがパネルの外に出てからパネルを隠すまでの時間。操作中にうっかり
            はみ出しただけで隠れてしまう場合に値を増やす。`show_delay_ms`と同じく監視間隔単位で判定する。
        pause_in_fullscreen: カーソルのあるモニターでフルスクリーンのアプリが前面にある間は
            パネルを表示しないかどうか。
        restore_focus_on_hide: パネルを隠す際、パネルがキーボード入力を受け取っていれば、
            表示前の前面ウィンドウへフォーカスを戻すかどうか。
        global_hotkey: フルスクリーン抑制や画面端判定を迂回してパネルを表示するショートカット。
            空文字の場合は無効。
    """

    enabled: bool = True
    edge: Edge = DEFAULT_EDGE
    panel_sizes: dict[Edge, int] = field(default_factory=_default_panel_sizes)
    show_delay_ms: int = _DEFAULT_SHOW_DELAY_MS
    hide_delay_ms: int = _DEFAULT_HIDE_DELAY_MS
    pause_in_fullscreen: bool = True
    restore_focus_on_hide: bool = True
    global_hotkey: str = DEFAULT_GLOBAL_HOTKEY

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {
            "enabled": self.enabled,
            "edge": self.edge,
            "panel_sizes": dict(self.panel_sizes),
            "show_delay_ms": self.show_delay_ms,
            "hide_delay_ms": self.hide_delay_ms,
            "pause_in_fullscreen": self.pause_in_fullscreen,
            "restore_focus_on_hide": self.restore_focus_on_hide,
            "global_hotkey": self.global_hotkey,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EdgeModeSettings:
        """JSON辞書からインスタンスを復元する。不正な値はデフォルトにフォールバックする。"""
        global_hotkey = data.get("global_hotkey", DEFAULT_GLOBAL_HOTKEY)
        return cls(
            enabled=bool(data.get("enabled", True)),
            edge=to_edge(data.get("edge")) or DEFAULT_EDGE,
            panel_sizes=cls._panel_sizes_from_dict(data),
            show_delay_ms=_to_clamped_int(data.get("show_delay_ms"), _DEFAULT_SHOW_DELAY_MS, 0, MAX_SHOW_DELAY_MS),
            hide_delay_ms=_to_clamped_int(data.get("hide_delay_ms"), _DEFAULT_HIDE_DELAY_MS, 0, MAX_HIDE_DELAY_MS),
            pause_in_fullscreen=bool(data.get("pause_in_fullscreen", True)),
            restore_focus_on_hide=bool(data.get("restore_focus_on_hide", True)),
            global_hotkey=global_hotkey if isinstance(global_hotkey, str) else DEFAULT_GLOBAL_HOTKEY,
        )

    # ====================
    # Private
    # ====================
    @classmethod
    def _panel_sizes_from_dict(cls, data: dict[str, Any]) -> dict[Edge, int]:
        """端ごとのパネルサイズを復元する。

        端ごとに分ける前の形式（全端共通の`panel_size`）で保存されている場合は、それまでと同じ
        見た目になるよう、その値をすべての端の初期値として引き継ぐ。
        """
        fallback = _to_clamped_int(data.get("panel_size"), DEFAULT_PANEL_SIZE, _MIN_PANEL_SIZE, MAX_PANEL_SIZE)
        raw_sizes = data.get("panel_sizes")
        if not isinstance(raw_sizes, dict):
            raw_sizes = {}
        return {edge: _to_clamped_int(raw_sizes.get(edge), fallback, _MIN_PANEL_SIZE, MAX_PANEL_SIZE) for edge in EDGES}
