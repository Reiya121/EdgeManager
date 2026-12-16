"""管理者メニューの「売上集計」「売上履歴」の画面"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSplitter, QVBoxLayout, QWidget

from .admin_common import PANEL_GAP, RsAdminPage, RsPeriodBar, RsUserFilter
from .calculation import format_yen
from .models import PeriodUnit, Sale
from .repository import RsRepository
from .widgets import RsCellText, RsTable, count_cell, yen_cell


class RsSalesSummaryPage(RsAdminPage):
    """週・月ごとの売上を、ユーザー別と品目別に集計する画面。"""

    def __init__(self, repository: RsRepository, now: Callable[[], datetime], parent: QWidget | None = None) -> None:
        """初期化。内容は`reload`で読み込む。"""
        super().__init__(parent)
        self._repository = repository

        self._period_bar = RsPeriodBar([PeriodUnit.WEEK, PeriodUnit.MONTH], now)
        self._period_bar.period_changed.connect(self.reload)
        self._total_label = QLabel()
        self._total_label.setObjectName("rsTotalLabel")

        top_row = QHBoxLayout()
        top_row.addWidget(self._period_bar)
        top_row.addStretch(1)
        top_row.addWidget(self._total_label)

        self._user_table = RsTable(["ユーザー", "件数", "金額"], numeric_columns=(1, 2))
        self._item_table = RsTable(["品目", "品目タブ", "数量", "金額"], numeric_columns=(2, 3))

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(_make_panel(self._user_table, right_gap=PANEL_GAP))
        splitter.addWidget(_make_panel(self._item_table, left_gap=PANEL_GAP))
        splitter.setSizes([330, 470])

        layout = QVBoxLayout(self)
        layout.addLayout(top_row)
        layout.addWidget(splitter, 1)

    # ====================
    # Public
    # ====================
    def reload(self) -> None:
        """選択中の期間の売上を集計し直して表示する。"""
        period = self._period_bar.refresh()
        user_sales = self._repository.summarize_sales_by_user(period)
        item_sales = self._repository.summarize_sales_by_item(period)

        count = sum(sales.count for sales in user_sales)
        amount = sum(sales.amount for sales in user_sales)
        self._total_label.setText(f"{count:,}件　合計 {format_yen(amount)}")
        self._user_table.set_rows(
            [
                (sales.user_id, [sales.name, count_cell(sales.count), yen_cell(sales.amount)], True)
                for sales in user_sales
            ]
        )
        self._item_table.set_rows(
            [
                (
                    sales.item_id,
                    [sales.name, sales.tab_name or "（削除済み）", count_cell(sales.quantity), yen_cell(sales.amount)],
                    True,
                )
                for sales in item_sales
            ]
        )


class RsSalesHistoryPage(RsAdminPage):
    """記録した取引と内訳を一覧し、取り消しと、取り消しの解除をする画面。"""

    def __init__(self, repository: RsRepository, now: Callable[[], datetime], parent: QWidget | None = None) -> None:
        """初期化。内容は`reload`で読み込む。"""
        super().__init__(parent)
        self._repository = repository
        self._now = now
        self._sales: list[Sale] = []

        self._period_bar = RsPeriodBar([PeriodUnit.DAY, PeriodUnit.WEEK, PeriodUnit.MONTH], now)
        self._period_bar.period_changed.connect(self.reload)
        self._user_filter = RsUserFilter()
        self._user_filter.currentIndexChanged.connect(self.reload)

        top_row = QHBoxLayout()
        top_row.addWidget(self._period_bar)
        top_row.addStretch(1)
        top_row.addWidget(self._user_filter)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._make_sale_panel())
        splitter.addWidget(self._make_detail_panel())
        splitter.setSizes([440, 360])

        layout = QVBoxLayout(self)
        layout.addLayout(top_row)
        layout.addWidget(splitter, 1)

    # ====================
    # Public
    # ====================
    def reload(self) -> None:
        """選択中の期間とユーザーの取引を読み直す。選択中だった取引が残っていれば、選択したままにする。"""
        self._user_filter.set_users(self._repository.list_users())
        self._sales = self._repository.list_sales(self._period_bar.refresh(), self._user_filter.user_id())
        self._sale_table.set_rows(
            [
                (
                    sale.sale_id,
                    [
                        RsCellText(f"{sale.copied_at:%Y/%m/%d %H:%M}", sale.copied_at),
                        sale.user_name,
                        yen_cell(sale.total_amount),
                        "取り消し" if sale.is_voided else "",
                    ],
                    not sale.is_voided,
                )
                for sale in self._sales
            ]
        )
        amounts = [sale.total_amount for sale in self._sales if not sale.is_voided]
        summary = f"{len(amounts):,}件　合計 {format_yen(sum(amounts))}"
        voided_count = len(self._sales) - len(amounts)
        if voided_count:
            summary += f"（ほかに取り消し {voided_count:,}件）"
        self._summary_label.setText(summary)
        self._show_detail()

    # ====================
    # Private
    # ====================
    def _make_sale_panel(self) -> QWidget:
        """取引の一覧と、その件数・合計の表示を作る。"""
        self._sale_table = RsTable(
            ["日時", "ユーザー", "合計", "状態"], numeric_columns=(2,), stretch_column=1, strikes_inactive=True
        )
        self._sale_table.itemSelectionChanged.connect(self._show_detail)
        self._summary_label = QLabel()

        panel = _make_panel(self._sale_table, right_gap=PANEL_GAP)
        panel.layout().addWidget(self._summary_label)
        return panel

    def _make_detail_panel(self) -> QWidget:
        """選択した取引の内訳と、取り消しのボタンを作る。"""
        self._detail_table = RsTable(["品目", "単価", "数量", "金額"], numeric_columns=(1, 2, 3))
        self._void_button = QPushButton()
        self._void_button.clicked.connect(self._toggle_voided)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(self._void_button)

        panel = _make_panel(self._detail_table, left_gap=PANEL_GAP)
        panel.layout().addLayout(button_row)
        return panel

    def _current_sale(self) -> Sale | None:
        """選択中の取引を返す。"""
        sale_id = self._sale_table.current_id()
        return next((sale for sale in self._sales if sale.sale_id == sale_id), None)

    def _show_detail(self) -> None:
        """選択中の取引の内訳を表示する。"""
        sale = self._current_sale()
        self._void_button.setEnabled(sale is not None)
        self._void_button.setText("取り消しを解除" if sale is not None and sale.is_voided else "取引を取り消す")
        lines = self._repository.list_sale_lines(sale.sale_id) if sale is not None else []
        self._detail_table.set_rows(
            [
                (
                    line_no,
                    [line.name, yen_cell(line.unit_price), count_cell(line.quantity), yen_cell(line.amount)],
                    True,
                )
                for line_no, line in enumerate(lines)
            ]
        )

    def _toggle_voided(self) -> None:
        """選択中の取引を取り消す。取り消し済みであれば解除する（元に戻せるため、確認はしない）。"""
        sale = self._current_sale()
        if sale is None:
            return
        voided_at = None if sale.is_voided else self._now()
        self._apply(lambda: self._repository.set_sale_voided(sale.sale_id, voided_at))


def _make_panel(table: RsTable, left_gap: int = 0, right_gap: int = 0) -> QWidget:
    """左右に並べる一覧の片側を作る。"""
    panel = QWidget()
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(left_gap, 0, right_gap, 0)
    layout.addWidget(table, 1)
    return panel
