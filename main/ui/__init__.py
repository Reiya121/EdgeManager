"""トレイアイコン・エッジパネル・プラグインホストなど、本体のUIをまとめたパッケージ。

テーマの配色・フォント定数はプラグインからも使うため、ここから公開する。プラグインは
`main.ui.theme`のような個別モジュールではなく、`main.ui`からimportすること
（本体側のフォルダ構成を変えても、プラグイン側を直さずに済むようにするため）。
"""

from __future__ import annotations

from main.ui.edge_display_controller import EdgeAutoHideController
from main.ui.edge_panel import EdgePanel
from main.ui.plugin_host import PluginHostWidget
from main.ui.theme import (
    ACCENT,
    ACCENT_HOVER,
    ACCENT_PRESSED,
    ACCENT_TEXT,
    BG,
    BORDER,
    BORDER_HOVER,
    DANGER,
    DANGER_BG_HOVER,
    DANGER_BORDER,
    DANGER_FILL_TEXT,
    DANGER_TEXT,
    FONT_FAMILIES,
    FONT_FAMILY,
    INPUT_BG,
    ROW_HOVER,
    SELECTION_BG,
    SURFACE,
    SURFACE_HOVER,
    TEXT,
    TEXT_DIM,
    TEXT_DISABLED,
    apply_theme,
)
from main.ui.tray import SystemTrayIcon

__all__ = [
    "ACCENT",
    "ACCENT_HOVER",
    "ACCENT_PRESSED",
    "ACCENT_TEXT",
    "BG",
    "BORDER",
    "BORDER_HOVER",
    "DANGER",
    "DANGER_BG_HOVER",
    "DANGER_BORDER",
    "DANGER_FILL_TEXT",
    "DANGER_TEXT",
    "FONT_FAMILIES",
    "FONT_FAMILY",
    "INPUT_BG",
    "ROW_HOVER",
    "SELECTION_BG",
    "SURFACE",
    "SURFACE_HOVER",
    "TEXT",
    "TEXT_DIM",
    "TEXT_DISABLED",
    "EdgeAutoHideController",
    "EdgePanel",
    "PluginHostWidget",
    "SystemTrayIcon",
    "apply_theme",
]
