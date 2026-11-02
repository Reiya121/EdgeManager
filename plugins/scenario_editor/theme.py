"""シナリオエディタ タブ固有の配色定数と、アプリケーション全体のスタイルシートへ追加する指定。

配色はedge_manager本体の計器盤風ダークテーマ（`edge_manager.ui.theme`）に合わせる。
標準のQt Widgets（ボタン・入力欄・タブ・一覧・メニュー等）は、本体がアプリケーション全体に
適用するスタイルシートによってそのまま本体と同じ見た目になるため、ここでは本体のテーマが
扱わない部品（グループ切替バー・ノードエディタ・ダイアログ内のツリー等）向けの指定
（`STYLESHEET`）と、ノードグラフの描画・構文ハイライト・Markdownのプレビュー/エクスポートで
コードから使う色だけを持つ。意味の対応する色は本体の配色トークンをそのまま使い、対応する
トークンが無い色（構文ハイライトの色相など）だけをここで定義する。

ライト/ダークのテーマ切替は持たない（常に本体のダークテーマに合わせる）。
"""

from __future__ import annotations

from PySide6 import QtWidgets

from ui import (
    ACCENT,
    ACCENT_TEXT,
    BG,
    BORDER,
    BORDER_HOVER,
    FONT_FAMILY,
    INPUT_BG,
    ROW_HOVER,
    SELECTION_BG,
    SURFACE,
    SURFACE_HOVER,
    TEXT,
    TEXT_DIM,
    TEXT_DISABLED,
)

# ── エディタ ──────────────────────────────────────────────────────────────────

EDITOR_BG_DEFAULT = INPUT_BG
"""エディタ背景色の既定値（設定で変更していない場合）。本体の入力欄と同じ、一段沈んだ面にする。"""

_LEGACY_EDITOR_BG_DEFAULTS = ('#1a1a1a', '#ffffff')
"""テーマ切替があった頃のエディタ背景色の既定値（ダーク/ライト、小文字）。

以前は保存時に常に書き出していたため、背景色を変更していない既存の保存データにもこの値が
残っている。これらは「未設定」とみなし、本体に合わせた`EDITOR_BG_DEFAULT`に置き換える
（特にライトテーマの既定値の白のままだと、本体に合わせた明るい文字色が読めなくなるため）。
"""

HTML_FONT_FAMILY = FONT_FAMILY.replace('"', "'")
"""HTMLの`style="..."`属性内に埋め込めるよう、本体のフォント指定の二重引用符を一重引用符にしたもの。"""

# ── Markdown構文の配色（エディタのハイライト・プレビュー/エクスポートのHTMLで共用） ──
# 本体のテーマには構文ごとの色相に当たるトークンが無いため、ここで定義する。
# いずれもエディタ背景（`INPUT_BG`）上で4.5:1以上のコントラスト比になる明るさにしている。

HEADING_COLORS = ('#E8A020', '#D4861A', '#B97014')
"""見出し1〜3の文字色（本体のアクセントに合わせたアンバー系で、レベルが下がるほど落ち着かせる）。"""

MD_BOLD = '#E8E8E8'
"""太字の文字色（本文`TEXT`より一段明るくして目立たせる）。"""

MD_ITALIC = '#B0B8D0'
"""斜体の文字色。"""

MD_CODE_FG = '#CE9178'
"""インラインコードの文字色（背景は`SURFACE_HOVER`）。"""

MD_QUOTE = '#7A9A7A'
"""引用ブロックの文字色。"""

MD_QUOTE_BORDER = '#3C6640'
"""プレビューの引用ブロック左端の罫線の色（装飾のため文字ほどのコントラストは要さない）。"""

MD_MARK_FG = '#FFD700'
"""ハイライト（`==text==`）の文字色。"""

MD_MARK_BG = '#3D3000'
"""ハイライト（`==text==`）の背景色。"""

MD_SMALL = '#999999'
"""小さい文字（`{small}...{/small}`）の文字色。"""

MD_TABLE_SEP = '#6F8F6F'
"""表の区切り行（`| --- |`）の文字色。"""

MD_TABLE_ROW = '#9AB09A'
"""表の行の文字色。"""

MD_RUBY = '#88BBDD'
"""ルビ（`{本文|ルビ}`）の色。"""

MD_GLOSSARY = '#4DC9B0'
"""用語集に登録された用語に引く破線の下線の色。"""

MD_LINK = '#4EA6DC'
"""URLの文字色（リンクの慣習に合わせた青）。"""

COLOR_TAG_COLORS: dict[str, tuple[str, str]] = {
    'red': ('#E06060', '#2A1010'),
    'blue': ('#6699DD', '#0D1E33'),
    'green': ('#55BB77', '#0D2618'),
    'purple': ('#AA77DD', '#1E0D33'),
    'cyan': ('#55BBCC', '#0D2530'),
}
"""プリセットのカラータグ（`[red]...[/red]`等）ごとの (文字色, 背景色)。"""

# ── ノードグラフ ──────────────────────────────────────────────────────────────

# グラフ等で使う識別用カラーパレット（グループごとに順番に割り当てる。ユーザーが個別に
# 変更した色はドキュメントの`group_colors`に保存される）
_GROUP_COLORS = [
    '#0078D4',
    '#E06060',
    '#55BB77',
    '#E8A020',
    '#AA77DD',
    '#55BBCC',
    '#E07C00',
    '#88BBDD',
]

STYLESHEET = f"""
/* --- ツールバー等のボタン群を意味のまとまりで区切る縦線 --- */
QFrame#graphMemoSeparator {{
    background-color: {BORDER};
    border: none;
}}

/* --- ツールバー・設定パネルの帯の内側でボタン等を並べる領域（下地の帯を透かす） --- */
QWidget#graphMemoBarContent {{
    background: transparent;
}}
/* 帯の上のラベルは、既定の`QWidget`の背景色で塗られて帯の中に暗い四角が浮かないよう透明にする */
GraphMemoTab QWidget#toolBar QLabel {{
    background: transparent;
}}

/* --- 高さを詰めて並べる小さなボタン（ノードエディタ・グループ切替バー） --- */
GraphMemoTab QPushButton[compact="true"] {{
    padding: 2px 8px;
}}
/* 固定幅に記号1文字だけを収めるヘルプボタン */
QPushButton#graphMemoHelpButton {{
    padding: 0px;
}}

/* --- オン/オフを切り替えるボタン（プレビュー・2画面・設定・整列の向き）のオン状態 --- */
GraphMemoTab QPushButton:checked {{
    background-color: {SELECTION_BG};
    border-color: {ACCENT};
}}

/* --- グループ切替バー（スクロール領域は下地の帯を透かす） --- */
QScrollArea#graphMemoGroupScroll, QWidget#graphMemoGroupScrollViewport, QWidget#graphMemoGroupButtons {{
    background: transparent;
    border: none;
}}
GroupTabButton {{
    background-color: transparent;
    border: none;
    border-bottom: 2px solid transparent;
}}
GroupTabButton:hover {{
    background-color: {SURFACE_HOVER};
}}
GroupTabButton[active="true"] {{
    background-color: {BG};
    border-bottom: 2px solid {ACCENT};
}}
QLabel#graphMemoGroupLabel {{
    background: transparent;
    border: none;
    color: {TEXT_DIM};
    font-size: 11px;
}}
QLabel#graphMemoGroupLabel[active="true"] {{
    color: {TEXT};
}}
QPushButton#graphMemoGroupClose {{
    background: transparent;
    border: none;
    color: {TEXT_DIM};
    font-size: 9px;
    padding: 0px;
}}
QPushButton#graphMemoGroupClose:hover {{
    color: {TEXT};
}}
QPushButton#graphMemoGroupClose:disabled {{
    color: {TEXT_DISABLED};
}}
QPushButton#graphMemoGroupScrollButton {{
    background: transparent;
    border: none;
    color: {TEXT_DIM};
    font-size: 11px;
    padding: 0px;
}}
QPushButton#graphMemoGroupScrollButton:hover:enabled {{
    background-color: {SURFACE_HOVER};
    color: {TEXT};
}}
QPushButton#graphMemoGroupScrollButton:disabled {{
    color: {TEXT_DISABLED};
}}

/* --- ノードエディタ --- */
GraphMemoTab NodeView {{
    background-color: {INPUT_BG};
    border: none;
}}
/* テキストノード内のエディタ（QGraphicsProxyWidget経由でシーンに埋め込むため、
   ウィジェットの親子関係上はGraphMemoTabの配下にならない。objectNameで限定する） */
QPlainTextEdit#graphMemoTextNodeEditor {{
    background-color: {INPUT_BG};
    border: none;
    color: {TEXT};
    font-size: 12px;
    padding: 5px;
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_TEXT};
}}

/* --- 本体のテーマが扱わない標準部品（ノードエディタ枠・ダイアログ内の部品） --- */
GraphMemoTab QGroupBox {{
    border: 2px solid {BORDER};
    border-radius: 0px;
    color: {TEXT_DIM};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 1px;
    margin-top: 18px;
    padding-top: 4px;
}}
GraphMemoTab QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 8px;
    /* 既定の位置では日本語の字面の上端が欠けるため、少し下げる */
    top: 3px;
    padding: 0px 4px;
}}
GraphMemoTab QGroupBox:disabled {{
    color: {TEXT_DISABLED};
}}

GraphMemoTab QDialog QPlainTextEdit {{
    background-color: {INPUT_BG};
    border: 2px solid {BORDER};
    border-radius: 0px;
    color: {TEXT};
    padding: 5px 8px;
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_TEXT};
}}
GraphMemoTab QDialog QPlainTextEdit:hover {{
    border-color: {BORDER_HOVER};
}}
GraphMemoTab QDialog QPlainTextEdit:focus {{
    border-color: {ACCENT};
}}
GraphMemoTab QDialog QPlainTextEdit:disabled {{
    color: {TEXT_DISABLED};
}}
/* 数値入力欄は、枠線を指定すると増減ボタンの矢印が描画されなくなる（画像を使えないため）。
   枠はスタイル（Fusion）の描画に任せ、色だけを合わせる（選択色はフォーカス枠の色にも使われる） */
GraphMemoTab QDialog QSpinBox {{
    background-color: {INPUT_BG};
    color: {TEXT};
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_TEXT};
}}

GraphMemoTab QDialog QTreeWidget {{
    background-color: {INPUT_BG};
    border: 2px solid {BORDER};
    border-radius: 0px;
    outline: none;
    padding: 2px;
}}
GraphMemoTab QDialog QTreeWidget::item {{
    padding: 3px 6px;
}}
GraphMemoTab QDialog QTreeWidget::item:selected {{
    background-color: {SELECTION_BG};
    color: {TEXT};
}}
GraphMemoTab QDialog QTreeWidget::item:hover:!selected {{
    background-color: {ROW_HOVER};
}}

GraphMemoTab QDialog QCheckBox, GraphMemoTab QDialog QRadioButton {{
    background: transparent;
    spacing: 6px;
}}
GraphMemoTab QDialog QCheckBox:disabled, GraphMemoTab QDialog QRadioButton:disabled {{
    color: {TEXT_DISABLED};
}}
GraphMemoTab QDialog QCheckBox::indicator, GraphMemoTab QDialog QRadioButton::indicator {{
    width: 10px;
    height: 10px;
    background-color: {INPUT_BG};
    border: 2px solid {BORDER};
    border-radius: 0px;
}}
/* ラジオボタンは複数選択のチェックボックスと見分けられるよう、あえて丸のままにする */
GraphMemoTab QDialog QRadioButton::indicator {{
    border-radius: 7px;
}}
GraphMemoTab QDialog QCheckBox::indicator:hover, GraphMemoTab QDialog QRadioButton::indicator:hover {{
    border-color: {BORDER_HOVER};
}}
GraphMemoTab QDialog QCheckBox::indicator:checked, GraphMemoTab QDialog QRadioButton::indicator:checked {{
    background-color: {ACCENT};
    border-color: {ACCENT};
}}
GraphMemoTab QDialog QCheckBox::indicator:disabled, GraphMemoTab QDialog QRadioButton::indicator:disabled {{
    background-color: {SURFACE};
    border-color: {SURFACE};
}}
"""
"""このプラグイン固有のウィジェット向けに、アプリケーション全体のスタイルシートへ追加する指定。

セレクタは、このプラグインのクラス名（`GraphMemoTab`・`GroupTabButton`・`NodeView`）の配下か、
`graphMemo`で始まるobjectNameに限定し、他のプラグインの見た目には影響させない。
ダイアログ類はいずれも`GraphMemoTab`を親にして生成するため、`GraphMemoTab QDialog ...`で届く。
"""


def resolve_editor_bg(value: object) -> str:
    """保存データのエディタ背景色を、実際に使う色に解決する。

    Args:
        value: 保存データの`editor_bg`の値（未保存の場合はNone）。

    Returns:
        未設定・文字列以外、または旧テーマの既定値のままの場合は`EDITOR_BG_DEFAULT`。
        それ以外（ユーザーが選んだ色）はそのまま返す。
    """
    if not isinstance(value, str) or not value:
        return EDITOR_BG_DEFAULT
    if value.lower() in _LEGACY_EDITOR_BG_DEFAULTS:
        return EDITOR_BG_DEFAULT
    return value


def _dim_label(text: str) -> QtWidgets.QLabel:
    """本体テーマの補足用（`dim`）スタイルを適用したラベルを生成する。"""
    lbl = QtWidgets.QLabel(text)
    lbl.setProperty('dim', True)
    return lbl
