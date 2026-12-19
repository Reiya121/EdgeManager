"""キャラクターDB編集プラグインで共通に使う定数と、編集画面に並べる項目の定義。

項目の表示名や並びを変えたいときは、このファイルの`BASIC_FIELDS`・`ENTRY_LISTS`などを直す。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

# ====================
# 保存先・タイミング
# ====================
SETTINGS_FILE_NAME = "character_db_settings.json"
"""設定の保存先ファイル名（プラグイン専用のデータフォルダ内）。"""

DRAFT_FILE_NAME = "character_db_draft.json"
"""保存していない編集内容（下書き）の保存先ファイル名。アプリを終了しても編集内容を失わないようにする。"""

DRAFT_SAVE_DELAY_MS = 600
"""編集が止まってから下書きを保存するまでの時間。"""

MESSAGE_DURATION_MS = 4000
"""操作結果のメッセージをツールバーに表示しておく時間。過ぎるとファイルの状態の表示に戻る。"""

# ====================
# ファイルの形式
# ====================
PREFERRED_ARRAY_NAME = "characters"
"""ファイルに配列の宣言が複数あるとき、優先して編集する変数名。"""

DEFAULT_INDENT = "  "
"""インデントを判別できないときに使う、1段分のインデント。"""

NEW_FILE_PREFIX = "// Character Database\nconst characters = "
"""新規作成したファイルで、キャラクターの配列の前に書く内容。"""

NEW_FILE_SUFFIX = ";\n"
"""新規作成したファイルで、キャラクターの配列の後に書く内容。"""

DEFAULT_FILE_NAME = "characters.js"
"""保存先を選ぶダイアログで、最初に入れておくファイル名。"""

SOURCE_FILE_FILTER = "JavaScript (*.js *.mjs *.cjs *.ts);;すべてのファイル (*)"
"""ファイルを開く・保存するダイアログの絞り込み。"""

# ====================
# 画面
# ====================
VERTICAL_LAYOUT_MAX_WIDTH = 600
"""タブの幅がこれより狭いとき、一覧を上・編集欄を下に並べる（左右の端に出した縦長のパネル向け）。"""

LIST_PANEL_WIDTH = 270
"""横に並べるときの、キャラクター一覧の初期の幅。"""

FIELD_CELL_MIN_WIDTH = 210
"""基本情報の欄1つ分の最小幅。タブの幅に応じて、1行に並べる欄の数を決める。"""

MAX_FIELD_COLUMNS = 4
"""基本情報の欄を1行に並べる最大数。"""


class FieldKind(Enum):
    """編集欄の種類。"""

    TEXT = "text"
    """1行の文字列。"""
    CHOICE = "choice"
    """1行の文字列。他のキャラクターで使われている値から選ぶこともできる。"""
    NUMBER_OR_TEXT = "number_or_text"
    """数値か文字列。数字だけを入力すると数値として書き出す（元が文字列だった項目は文字列のまま）。"""
    MULTILINE = "multiline"
    """複数行の文字列。改行はファイルに`\\n`として書き出す。"""


@dataclass(frozen=True)
class FieldSpec:
    """編集欄1つ分の定義。"""

    key: str
    """ファイルでのキー名。"""
    label: str
    """画面に表示する名前。"""
    kind: FieldKind = FieldKind.TEXT
    placeholder: str = ""
    """空欄のときに薄く表示する入力例。"""


@dataclass(frozen=True)
class EntryListSpec:
    """所属・能力・武器のような、同じ形の項目を並べた一覧の定義。"""

    key: str
    """ファイルでのキー名（値は配列）。"""
    label: str
    """画面に表示する名前。"""
    fields: tuple[FieldSpec, ...]
    """1件分の項目。1行の欄は見出しの行に横に並べ、複数行の欄はその下に並べる。"""


BASIC_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("id", "ID", placeholder="例: char01"),
    FieldSpec("name", "名前"),
    FieldSpec("nameEn", "名前（英字）"),
    FieldSpec("birthDate", "誕生日", placeholder="例: 1月1日"),
    FieldSpec("age", "年齢", FieldKind.NUMBER_OR_TEXT),
    FieldSpec("height", "身長", placeholder="例: 160cm"),
    FieldSpec("weight", "体重", placeholder="例: 50kg"),
    FieldSpec("bloodType", "血液型", FieldKind.CHOICE),
    FieldSpec("role", "流派", FieldKind.CHOICE),
    FieldSpec("publicFace", "表の顔"),
    FieldSpec("belief", "信念", FieldKind.CHOICE),
    FieldSpec("artist", "イラスト", FieldKind.CHOICE),
)
"""基本情報として、幅に応じて複数列に並べる欄。"""

QUOTE_FIELD = FieldSpec("quote", "台詞", placeholder="「〜」")
IMAGE_URL_FIELD = FieldSpec("imageUrl", "画像URL")
DESCRIPTION_FIELD = FieldSpec("description", "説明", FieldKind.MULTILINE)

SCALAR_FIELDS: tuple[FieldSpec, ...] = (*BASIC_FIELDS, QUOTE_FIELD, IMAGE_URL_FIELD, DESCRIPTION_FIELD)
"""1つの値（文字列・数値）を持つ欄のすべて。"""

ENTRY_LISTS: tuple[EntryListSpec, ...] = (
    EntryListSpec(
        "organizations",
        "所属",
        (FieldSpec("name", "組織名", FieldKind.CHOICE), FieldSpec("role", "立場", FieldKind.CHOICE)),
    ),
    EntryListSpec(
        "abilities",
        "能力",
        (FieldSpec("name", "能力名"), FieldSpec("description", "説明", FieldKind.MULTILINE)),
    ),
    EntryListSpec(
        "weapons",
        "武器",
        (FieldSpec("name", "武器名"), FieldSpec("description", "説明", FieldKind.MULTILINE)),
    ),
)
"""所属・能力・武器の一覧。"""

CHARACTER_KEY_ORDER: tuple[str, ...] = (
    "id",
    "name",
    "nameEn",
    "birthDate",
    "age",
    "height",
    "weight",
    "bloodType",
    "role",
    "organizations",
    "quote",
    "publicFace",
    "belief",
    "artist",
    "description",
    "abilities",
    "weapons",
    "imageUrl",
)
"""新しく作るキャラクターの項目の並び。既存のキャラクターに無い項目を足すときも、この並びの位置に入れる。"""

LIST_KEYS = frozenset(spec.key for spec in ENTRY_LISTS)
"""値が配列になる項目のキー。"""

KNOWN_KEYS = frozenset(CHARACTER_KEY_ORDER)
"""専用の編集欄がある項目のキー。これ以外の項目は「その他の項目」に並べる。"""
