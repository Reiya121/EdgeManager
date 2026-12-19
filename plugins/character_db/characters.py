"""キャラクター1件分（ファイルでのオブジェクト1つ）を扱う関数。

キャラクターは、ファイルの項目の並びと未知の項目をそのまま保つため、専用のクラスにせず辞書のまま扱う。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
import copy
import re
from typing import Any

from .constants import CHARACTER_KEY_ORDER, LIST_KEYS
from .js_literal import JsSpecial, is_scalar

Character = dict[str, Any]
"""キャラクター1件分。"""

_ID_NUMBER = re.compile(r"^(.*?)(\d+)$")
"""`char01`のような、末尾に番号の付いたID。"""
_NUMBER_TEXT = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?")
"""数値として書き出してよい入力（`007`のように先頭に0が付くものは、文字列のままにする）。"""
_DEFAULT_ID_PREFIX = "char"
_DEFAULT_ID_WIDTH = 2


def display_text(value: Any) -> str:
    """項目の値を、編集欄に表示する文字列にする。"""
    if value is None or isinstance(value, JsSpecial):
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def text_of(entry: Character, key: str) -> str:
    """項目の値を文字列で返す。無い・文字列以外の場合は空文字列。"""
    value = entry.get(key)
    return value if isinstance(value, str) else ""


def entry_label(entry: Character) -> str:
    """一覧に表示する「ID 名前」。"""
    entry_id = display_text(entry.get("id")) or "(IDなし)"
    name = display_text(entry.get("name")) or "(名前なし)"
    return f"{entry_id}  {name}"


def coerce_input(text: str, number_preferred: bool) -> str | int | float:
    """編集欄の入力を、ファイルに書き出す値にする。

    Args:
        number_preferred: 数字だけの入力を数値として書き出すか。元の値が数値だった項目でTrueにする。
    """
    if not number_preferred or not _NUMBER_TEXT.fullmatch(text):
        return text
    return float(text) if "." in text else int(text)


def is_number(value: Any) -> bool:
    """数値（boolを除く）か。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def set_ordered(mapping: dict[str, Any], key: str, value: Any, order: Sequence[str]) -> None:
    """項目に値を入れる。無かった項目は、決まった並び（`order`）での位置に入れる。

    既にある項目の並びは変えない。`order`に無い項目は末尾に足す。辞書は作り直さずに書き換える
    （画面が同じ辞書を参照し続けられるようにするため）。
    """
    if key in mapping or key not in order:
        mapping[key] = value
        return
    rank = order.index(key)
    items = list(mapping.items())
    insert_at = next(
        (index for index, (existing, _) in enumerate(items) if existing in order and order.index(existing) > rank),
        len(items),
    )
    items.insert(insert_at, (key, value))
    mapping.clear()
    mapping.update(items)


def new_character(entries: Sequence[Character]) -> Character:
    """新しいキャラクターを作る。IDは既存のIDの続き番号、画像URLは他のキャラクターと同じ形式にする。"""
    entry: Character = {key: [] if key in LIST_KEYS else "" for key in CHARACTER_KEY_ORDER}
    entry["id"] = next_character_id(entries)
    entry["name"] = "新規キャラクター"
    entry["imageUrl"] = image_url_for(entry["id"], entries)
    return entry


def duplicate_character(source: Character, entries: Sequence[Character]) -> Character:
    """キャラクターを複製する。IDは新しく振り、画像URLの中のIDも新しいIDに置き換える。"""
    entry = copy.deepcopy(source)
    old_id = text_of(source, "id")
    new_id = next_character_id(entries)
    set_ordered(entry, "id", new_id, CHARACTER_KEY_ORDER)
    image_url = text_of(source, "imageUrl")
    if old_id and _contains_id(image_url, old_id):
        entry["imageUrl"] = _replace_id(image_url, old_id, new_id)
    name = text_of(source, "name")
    if name:
        entry["name"] = f"{name}（コピー）"
    return entry


def next_character_id(entries: Sequence[Character]) -> str:
    """まだ使われていない、既存のIDの続き番号のIDを返す（例: `char12`まであれば`char13`）。

    IDの番号より前の部分が何種類かある場合は、最も多く使われているものに合わせる。
    """
    prefix_counts: Counter[str] = Counter()
    max_numbers: dict[str, int] = {}
    widths: dict[str, int] = {}
    for entry in entries:
        match = _ID_NUMBER.match(text_of(entry, "id"))
        if match is None:
            continue
        prefix, digits = match.groups()
        prefix_counts[prefix] += 1
        max_numbers[prefix] = max(max_numbers.get(prefix, 0), int(digits))
        widths[prefix] = max(widths.get(prefix, 0), len(digits))

    if prefix_counts:
        prefix = prefix_counts.most_common(1)[0][0]
        number, width = max_numbers[prefix] + 1, widths[prefix]
    else:
        prefix, number, width = _DEFAULT_ID_PREFIX, 1, _DEFAULT_ID_WIDTH
    existing = {text_of(entry, "id") for entry in entries}
    while f"{prefix}{number:0{width}d}" in existing:
        number += 1
    return f"{prefix}{number:0{width}d}"


def image_url_for(entry_id: str, entries: Iterable[Character], exclude: Character | None = None) -> str:
    """他のキャラクターの画像URLの形式から、`entry_id`の画像URLを作る。

    画像URLの中にそのキャラクター自身のIDが含まれている（`.../char11.png`のような）キャラクターを後ろから
    探し、そのIDを`entry_id`に置き換える。見つからなければ空文字列。

    Args:
        exclude: 形式の手本にしないキャラクター（画像URLを作り直す対象のキャラクター自身）。
    """
    if not entry_id:
        return ""
    for entry in reversed(list(entries)):
        if entry is exclude:
            continue
        other_id = text_of(entry, "id")
        image_url = text_of(entry, "imageUrl")
        if other_id and _contains_id(image_url, other_id):
            return _replace_id(image_url, other_id, entry_id)
    return ""


def collect_choices(entries: Iterable[Character], key: str) -> list[str]:
    """項目に使われている値の一覧（空を除く）を、多く使われている順に返す。"""
    return _by_frequency(text_of(entry, key) for entry in entries)


def collect_nested_choices(entries: Iterable[Character], list_key: str, key: str) -> list[str]:
    """所属などの一覧の中の項目に使われている値の一覧（空を除く）を、多く使われている順に返す。"""
    values: list[str] = []
    for entry in entries:
        items = entry.get(list_key)
        if not isinstance(items, list):
            continue
        values.extend(item[key] for item in items if isinstance(item, dict) and isinstance(item.get(key), str))
    return _by_frequency(values)


def matches_keyword(entry: Character, keyword: str) -> bool:
    """キャラクターのいずれかの値（所属・能力・武器の中も含む）にキーワードが含まれるか。

    大文字・小文字は区別しない。キーワードが空（空白のみを含む）の場合は常にTrue。
    """
    keyword = keyword.strip().lower()
    if not keyword:
        return True
    return any(keyword in text.lower() for text in _iter_texts(entry))


def find_warnings(entries: Sequence[Character]) -> list[list[str]]:
    """キャラクターごとに、見直した方がよさそうな箇所の説明を返す（`entries`と同じ並び）。

    - IDが空・他のキャラクターと重複している
    - 名前が空
    - 画像URLが別のキャラクターのIDを指している（画像URLにIDを含める形式が多数派の場合だけ調べる）
    - 説明が他のキャラクターと全く同じ（複製したまま書き換え忘れている可能性）
    """
    ids = [display_text(entry.get("id")).strip() for entry in entries]
    id_counts = Counter(entry_id for entry_id in ids if entry_id)
    descriptions: dict[str, list[int]] = {}
    for index, entry in enumerate(entries):
        description = text_of(entry, "description").strip()
        if description:
            descriptions.setdefault(description, []).append(index)
    check_image_url = _image_url_contains_id_mostly(entries)

    warnings: list[list[str]] = []
    for index, entry in enumerate(entries):
        messages: list[str] = []
        entry_id = ids[index]
        if not entry_id:
            messages.append("IDが空です")
        elif id_counts[entry_id] > 1:
            messages.append(f"ID「{entry_id}」が他のキャラクターと重複しています")
        if not display_text(entry.get("name")).strip():
            messages.append("名前が空です")
        image_url = text_of(entry, "imageUrl")
        if check_image_url and entry_id and image_url and not _contains_id(image_url, entry_id):
            owner = next(
                (other for other, other_id in zip(entries, ids) if other_id and _contains_id(image_url, other_id)),
                None,
            )
            if owner is not None:
                messages.append(f"画像URLが「{entry_label(owner)}」の画像を指しています")
            else:
                messages.append("画像URLにIDが含まれていません")
        same = [other for other in descriptions.get(text_of(entry, "description").strip(), []) if other != index]
        if same:
            names = "」「".join(entry_label(entries[other]) for other in same)
            messages.append(f"説明が「{names}」と同じです")
        warnings.append(messages)
    return warnings


def _contains_id(text: str, entry_id: str) -> bool:
    """`text`の中に、前後が英数字でない形で`entry_id`が含まれるか（`char1`が`char11`に一致しないように）。"""
    return bool(entry_id) and re.search(_id_pattern(entry_id), text) is not None


def _replace_id(text: str, old_id: str, new_id: str) -> str:
    """`text`の中の`old_id`を`new_id`に置き換える（前後が英数字でないものだけ）。"""
    return re.sub(_id_pattern(old_id), lambda _match: new_id, text)


def _id_pattern(entry_id: str) -> str:
    """前後が英数字でない`entry_id`に一致する正規表現。"""
    return rf"(?<![A-Za-z0-9]){re.escape(entry_id)}(?![A-Za-z0-9])"


def _image_url_contains_id_mostly(entries: Sequence[Character]) -> bool:
    """IDと画像URLの両方があるキャラクターの過半数で、画像URLにIDが含まれているか。"""
    pairs = [(text_of(entry, "id"), text_of(entry, "imageUrl")) for entry in entries]
    pairs = [(entry_id, url) for entry_id, url in pairs if entry_id and url]
    if not pairs:
        return False
    return sum(_contains_id(url, entry_id) for entry_id, url in pairs) * 2 > len(pairs)


def _by_frequency(values: Iterable[str]) -> list[str]:
    """空を除いた値を、多く使われている順（同数なら最初に出てきた順）に返す。"""
    counts = Counter(value for value in values if value.strip())
    return sorted(counts, key=lambda value: -counts[value])


def _iter_texts(value: Any) -> Iterable[str]:
    """値に含まれる文字列・数値を、配列・オブジェクトの中までたどって返す。"""
    if isinstance(value, dict):
        for item in value.values():
            yield from _iter_texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_texts(item)
    elif is_scalar(value):
        yield display_text(value)
