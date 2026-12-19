"""本体・プラグイン共通で使う「計器盤／インダストリアル」風ダークテーマの配色・スタイルシート定数。

QApplication全体に適用されるため、プラグイン側は標準のQt Widgets（QPushButton、QLineEdit、
QListWidgetなど）を使うだけでこのテーマの見た目を自動的に受け継ぐ。プラグイン固有のウィジェット
向けの指定は本体には持たず、各プラグインが`EdgeManagerPlugin.STYLESHEET`で追加する
（`set_plugin_stylesheets`）。その際は、ここで定義した配色トークンを使うこと。
"""

from __future__ import annotations

from collections.abc import Iterable
import re

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

# --- ベースカラー（グレー基調の計器盤カラー） ---
BG = "#161616"
SURFACE = "#1F1F1F"
"""ツールバー・ボタン・非選択タブなど、背景より一段浮いた面。"""
SURFACE_HOVER = "#2A2A2A"
"""`SURFACE`の面にカーソルを乗せたときの色。"""
INPUT_BG = "#111111"
"""入力欄・一覧など、背景より一段沈んだ面。"""
ROW_HOVER = "#242424"
"""一覧の行（`INPUT_BG`の上）にカーソルを乗せたときの色。"""
BORDER = "#4A4A4A"
BORDER_HOVER = "#7A7A7A"

# --- 文字色 ---
# 読みやすさの目安として、本文サイズの文字は背景とのコントラスト比4.5:1以上（WCAG AA）を確保する。
TEXT = "#D8D8D8"
TEXT_DIM = "#8A8A8A"
"""補足・非選択タブ等の控えめな文字。`SURFACE`上でも4.5:1以上になる明るさにしている。"""
TEXT_DISABLED = "#555555"
"""無効化された部品の文字（操作できないことを示すため、あえてコントラストを下げる）。"""

# --- アクセント（アンバー） ---
ACCENT = "#B07C00"
"""強調色。この色の上に`ACCENT_TEXT`を載せても4.5:1以上になる明るさにしている。"""
ACCENT_HOVER = "#C68C00"
ACCENT_PRESSED = "#9A6C00"
ACCENT_TEXT = "#161616"
"""`ACCENT`の面に載せる文字色。"""
SELECTION_BG = "#3A2E00"
"""選択中の行・メニュー項目・オン状態のトグルなどの背景（アクセントを暗く沈めた色）。"""

# --- 危険操作（削除など） ---
DANGER = "#FF3B30"
DANGER_TEXT = "#FF8A8A"
DANGER_BORDER = "#6E3B3B"
DANGER_BG_HOVER = "#3A1F1F"
DANGER_FILL_TEXT = "#FFFFFF"
"""`DANGER`の面に載せる文字色。"""

# --- フォント ---
# 欧文は等幅のConsolasで計器盤の読み取り表示のような硬質さを出し、Consolasに無い日本語は
# 読みやすいUDフォント（Windows 10以降に標準搭載）で表示する。無い環境向けに順に代替を並べる。
FONT_FAMILIES = ("Consolas", "BIZ UDGothic", "Yu Gothic UI", "Meiryo", "MS Gothic")
FONT_FAMILY = ", ".join(f'"{family}"' for family in FONT_FAMILIES) + ", monospace"
"""スタイルシートの`font-family`に指定する値。"""
_BASE_POINT_SIZE = 9

_STYLESHEET = f"""
QWidget {{
    background-color: {BG};
    color: {TEXT};
    font-family: {FONT_FAMILY};
    font-size: 12px;
}}

QToolTip {{
    background-color: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 0px;
    padding: 4px 6px;
}}

QLabel[dim="true"] {{
    color: {TEXT_DIM};
    font-size: 11px;
}}

QLabel[heading="true"] {{
    color: {TEXT_DIM};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 1px;
}}

/* --- 上部ツールバー行 (各タブの先頭に置く帯) --- */
QWidget#toolBar {{
    background-color: {SURFACE};
    border-bottom: 2px solid {BORDER};
}}

/* --- メニューバー --- */
QMenuBar {{
    background-color: {SURFACE};
    color: {TEXT};
    border-bottom: 2px solid {BORDER};
    padding: 2px 4px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 4px 10px;
    border-radius: 0px;
}}
QMenuBar::item:selected {{ background-color: {INPUT_BG}; }}

/* --- スプリッター --- */
QSplitter::handle {{ background-color: {BORDER}; }}
QSplitter::handle:horizontal {{ width: 3px; }}
QSplitter::handle:vertical {{ height: 3px; }}
QSplitter::handle:hover {{ background-color: {ACCENT}; }}

/* --- タブ (QTabWidget と 単独QTabBar の両方に適用) --- */
QTabWidget::pane {{
    border: 2px solid {BORDER};
    border-radius: 0px;
    background-color: {BG};
    top: -2px;
}}
QTabBar::tab {{
    background-color: {SURFACE};
    border: 2px solid {BORDER};
    border-bottom: none;
    border-radius: 0px;
    color: {TEXT_DIM};
    padding: 7px 18px;
    margin-right: 2px;
    min-width: 70px;
}}
QTabBar::tab:selected {{
    background-color: {BG};
    color: {TEXT};
    border-color: {ACCENT};
    border-bottom: 2px solid {BG};
}}
QTabBar::tab:hover:!selected {{
    background-color: {SURFACE_HOVER};
    color: {TEXT};
}}
QTabBar {{
    background: transparent;
}}

/* --- 一覧 --- */
QListWidget {{
    background-color: {INPUT_BG};
    border: 2px solid {BORDER};
    border-radius: 0px;
    outline: none;
    padding: 2px;
}}
QListWidget::item {{
    border-radius: 0px;
    border-bottom: 1px solid {BORDER};
    margin: 0px;
}}
QListWidget::item:selected {{
    background-color: {SELECTION_BG};
}}
QListWidget::item:hover:!selected {{
    background-color: {ROW_HOVER};
}}

/* --- プラグインマネージャーの一覧表 --- */
QTableWidget#pluginManagerTable {{
    background-color: {INPUT_BG};
    alternate-background-color: {SURFACE};
    border: 2px solid {BORDER};
    gridline-color: {BORDER};
    outline: none;
}}
QTableWidget#pluginManagerTable::item {{
    padding: 6px;
}}
QTableWidget#pluginManagerTable::item:selected {{
    background-color: {SELECTION_BG};
}}
QTableWidget#pluginManagerTable::item:hover:!selected {{
    background-color: {ROW_HOVER};
}}
QTableWidget#pluginManagerTable QHeaderView::section {{
    background-color: {SURFACE};
    color: {TEXT};
    border: none;
    border-right: 1px solid {BORDER};
    border-bottom: 2px solid {BORDER};
    padding: 6px;
}}
QTableWidget#pluginManagerTable QTableCornerButton::section {{
    background-color: {SURFACE};
    border: none;
    border-right: 1px solid {BORDER};
    border-bottom: 2px solid {BORDER};
}}
QWidget#pluginManagerActions {{
    background-color: transparent;
}}

/* --- ボタン --- */
QPushButton {{
    background-color: {SURFACE};
    border: 2px solid {BORDER};
    border-radius: 0px;
    color: {TEXT};
    padding: 6px 16px;
}}
QPushButton:hover {{ background-color: {SURFACE_HOVER}; border-color: {BORDER_HOVER}; }}
QPushButton:pressed {{ background-color: {INPUT_BG}; }}
QPushButton:disabled {{ color: {TEXT_DISABLED}; border-color: {SURFACE}; background-color: {SURFACE}; }}

QPushButton[primary="true"] {{
    background-color: {ACCENT};
    border: 2px solid {ACCENT};
    border-radius: 0px;
    color: {ACCENT_TEXT};
    font-weight: 700;
    padding: 6px 20px;
}}
QPushButton[primary="true"]:hover {{ background-color: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton[primary="true"]:pressed {{ background-color: {ACCENT_PRESSED}; border-color: {ACCENT_PRESSED}; }}

QPushButton[danger="true"] {{
    background-color: transparent;
    border: 2px solid {DANGER_BORDER};
    border-radius: 0px;
    color: {DANGER_TEXT};
}}
QPushButton[danger="true"]:hover {{ background-color: {DANGER_BG_HOVER}; border-color: {DANGER}; }}

/* --- エッジパネル右上のピンボタン --- */
QToolButton#pinButton {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 0px;
    padding: 2px;
}}
QToolButton#pinButton:hover {{ border-color: {BORDER_HOVER}; }}
QToolButton#pinButton:checked {{ background-color: {SELECTION_BG}; border-color: {ACCENT}; }}

/* --- エッジパネル内側の辺のサイズ変更つまみ（細く目立たないため、ホバーで光らせて気付けるようにする） --- */
QWidget#resizeGrip {{ background-color: {BORDER}; }}
QWidget#resizeGrip:hover {{ background-color: {ACCENT}; }}

/* --- タグチップ (絞り込みトグル・タグ選択トグル・表示専用バッジで共用) --- */
QPushButton[chip="true"], QLabel[chip="true"] {{
    background-color: {INPUT_BG};
    border: 1px solid {BORDER};
    border-radius: 0px;
    color: {TEXT_DIM};
    padding: 3px 10px;
    font-size: 11px;
}}
QPushButton[chip="true"]:hover {{ border-color: {BORDER_HOVER}; color: {TEXT}; }}
QPushButton[chip="true"]:checked {{
    background-color: {ACCENT};
    border-color: {ACCENT};
    color: {ACCENT_TEXT};
    font-weight: 700;
}}

/* --- 入力欄 --- */
QLineEdit, QTextEdit {{
    background-color: {INPUT_BG};
    border: 2px solid {BORDER};
    border-radius: 0px;
    color: {TEXT};
    padding: 5px 8px;
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_TEXT};
}}
QLineEdit:hover, QTextEdit:hover {{ border-color: {BORDER_HOVER}; }}
QLineEdit:focus, QTextEdit:focus {{ border-color: {ACCENT}; }}

QComboBox {{
    background-color: {INPUT_BG};
    border: 2px solid {BORDER};
    border-radius: 0px;
    color: {TEXT};
    padding: 5px 8px;
}}
QComboBox:hover {{ border-color: {BORDER_HOVER}; }}
QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{
    background-color: {SURFACE};
    border: 2px solid {BORDER};
    color: {TEXT};
    selection-background-color: {SELECTION_BG};
    outline: none;
}}

/* --- スクロールバー --- */
QScrollBar:vertical {{ background: {BG}; width: 12px; border: none; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 0px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {BORDER_HOVER}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: {BG}; height: 12px; border: none; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 0px; min-width: 24px; }}
QScrollBar::handle:horizontal:hover {{ background: {BORDER_HOVER}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

/* --- トレイメニュー --- */
QMenu {{
    background-color: {SURFACE};
    border: 2px solid {BORDER};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 20px;
    border-radius: 0px;
}}
QMenu::item:selected {{ background-color: {SELECTION_BG}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
"""

_QSS_COMMENT_PATTERN = re.compile(r"/\*.*?\*/", re.DOTALL)
"""スタイルシートのコメント（`/* ... */`）。"""
_QSS_STRING_PATTERN = re.compile(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'")
"""スタイルシートの引用符で囲まれた文字列（エスケープされた引用符を含む）。"""


def apply_theme(app: QApplication) -> None:
    """アプリケーション全体に計器盤風ダークテーマを適用する。"""
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(list(FONT_FAMILIES))
    font.setPointSize(_BASE_POINT_SIZE)
    app.setFont(font)
    app.setStyleSheet(_STYLESHEET)


def is_valid_plugin_stylesheet(stylesheet: object) -> bool:
    """プラグインの`STYLESHEET`を、アプリ全体のスタイルシートへ連結してよいかどうか。

    Qtはアプリ全体のスタイルシートを解析できないと、解析できた部分も含めて指定の一部を捨てて
    しまうため、1つのプラグインの書き損じで本体のテーマ（ボタンの配色など）まで崩れる。
    よくある書き損じである波括弧の対応の誤り（閉じ忘れ・閉じすぎ）と、文字列以外の値を検出する。
    コメント・引用符の中の波括弧は数えない。
    """
    if not isinstance(stylesheet, str):
        return False
    depth = 0
    for char in _QSS_STRING_PATTERN.sub("", _QSS_COMMENT_PATTERN.sub("", stylesheet)):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def set_plugin_stylesheets(app: QApplication, stylesheets: Iterable[str]) -> None:
    """本体のスタイルシートに、各プラグインが追加するスタイルシートを連結して適用し直す。

    プラグイン固有のウィジェット向けの指定は、ウィジェット単体への`setStyleSheet`では
    効かない場合がある（例: ptで指定したfont-sizeが反映されず、zoomIn/zoomOutが無反応になる）
    ため、アプリケーション全体のスタイルシートへ追加する。内容が変わらない場合は、全ウィジェットの
    スタイル再計算を避けるため何もしない。
    """
    stylesheet = "\n".join([_STYLESHEET, *(sheet for sheet in stylesheets if sheet)])
    if app.styleSheet() != stylesheet:
        app.setStyleSheet(stylesheet)
