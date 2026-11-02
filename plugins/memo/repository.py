"""進捗メモのカテゴリ定義とページ内容をJSONファイルに永続化するリポジトリ。"""

from __future__ import annotations

from datetime import datetime
import logging
from pathlib import Path

from main.core import read_json_object, write_json_object

from .models import ProgressCategory, ProgressPage

logger = logging.getLogger(__name__)


class ProgressPageRepository:
    """進捗メモのカテゴリ定義と、カテゴリごとの進捗ページ（1カテゴリ1ページ）をJSONファイルに永続化するリポジトリ。"""

    def __init__(self, file_path: Path) -> None:
        """初期化。

        Args:
            file_path: 保存先のJSONファイルパス。
        """
        self._file_path = file_path

    # ====================
    # Public
    # ====================
    def load_categories(self) -> list[ProgressCategory]:
        """カテゴリ一覧を読み込む。データがない場合は空リストを返す（カテゴリはユーザーが自由に追加する）。"""
        raw = read_json_object(self._file_path)
        categories: list[ProgressCategory] = []
        for item in raw.get("categories", []):
            try:
                categories.append(ProgressCategory.from_dict(item))
            except (KeyError, TypeError, ValueError):
                logger.warning(f"壊れたカテゴリ定義をスキップしました: {item!r}", exc_info=True)
        return categories

    def save_categories(self, categories: list[ProgressCategory]) -> None:
        """カテゴリ一覧を保存する。削除されたカテゴリのページデータも合わせて破棄する。"""
        raw = read_json_object(self._file_path)
        raw["categories"] = [category.to_dict() for category in categories]
        valid_ids = {category.id for category in categories}
        pages = raw.get("pages", {})
        raw["pages"] = {category_id: data for category_id, data in pages.items() if category_id in valid_ids}
        write_json_object(self._file_path, raw)

    def load_pages(self, categories: list[ProgressCategory]) -> dict[str, ProgressPage]:
        """指定カテゴリ分のページを読み込む。データがない・壊れているカテゴリは空ページを返す。"""
        raw = read_json_object(self._file_path)
        raw_pages = raw.get("pages", {})
        pages: dict[str, ProgressPage] = {}
        for category in categories:
            item = raw_pages.get(category.id)
            if item is None:
                pages[category.id] = ProgressPage(category_id=category.id)
                continue
            try:
                pages[category.id] = ProgressPage.from_dict(category.id, item)
            except (TypeError, ValueError):
                logger.warning(f"壊れた進捗ページをスキップしました（カテゴリ: {category.name}）", exc_info=True)
                pages[category.id] = ProgressPage(category_id=category.id)
        return pages

    def save_page(self, page: ProgressPage) -> None:
        """1カテゴリ分のページを更新して保存する。"""
        page.updated_at = datetime.now()
        raw = read_json_object(self._file_path)
        raw.setdefault("pages", {})[page.category_id] = page.to_dict()
        write_json_object(self._file_path, raw)
