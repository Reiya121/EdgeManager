"""タブ/グループ切り替えUIと、画像貼り付け対応のプレーンテキストエディタ。"""

from __future__ import annotations

from collections.abc import Callable
from typing import cast
import uuid

from PySide6 import QtCore, QtGui, QtWidgets

from .highlighter import GraphMemoHighlighter
from .url_utils import find_url_at


class MemoTabBar(QtWidgets.QTabBar):
    """タブのダブルクリックリネームと右クリックメニューに対応したタブバー。"""

    tab_rename_requested = QtCore.Signal(int)
    tab_context_menu_requested = QtCore.Signal(int, QtCore.QPoint)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        """初期化。タブの並び替え・クローズボタン表示を有効にする。"""
        super().__init__(parent)
        self.setMovable(True)
        self.setTabsClosable(True)
        self.setExpanding(False)

    # ====================
    # Public
    # ====================
    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        """ダブルクリックされた位置がタブ上ならリネームを要求する。"""
        idx = self.tabAt(event.pos())
        if idx >= 0:
            self.tab_rename_requested.emit(idx)
        else:
            super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: QtGui.QContextMenuEvent) -> None:
        """右クリックされた位置がタブ上ならコンテキストメニュー表示を要求する。"""
        idx = self.tabAt(event.pos())
        if idx >= 0:
            self.tab_context_menu_requested.emit(idx, event.globalPos())


# ── グループ切り替えボタン ─────────────────────────────────────────────────────


class GroupTabButton(QtWidgets.QWidget):
    """スイッチャーバー用の、閉じるボタン付きグループラベル。

    配色はプラグインの`STYLESHEET`（`GroupTabButton`・`graphMemoGroup*`宛）で指定し、
    アクティブ状態は動的プロパティ`active`で、ホバー状態は`:hover`で切り替える。
    """

    clicked = QtCore.Signal()
    close_clicked = QtCore.Signal()
    rename_requested = QtCore.Signal()
    context_menu_requested = QtCore.Signal(QtCore.QPoint)
    drag_moved = QtCore.Signal(str, QtCore.QPoint)
    drag_finished = QtCore.Signal(str)

    def __init__(self, group_id: str, name: str, parent: QtWidgets.QWidget | None = None) -> None:
        """初期化。ラベルと閉じるボタンを持つ横並びレイアウトを構築する。"""
        super().__init__(parent)
        self.group_id = group_id
        self._active = False
        self._press_pos = QtCore.QPoint()
        self._dragging = False
        # QWidgetの派生クラスは、この属性が無いとスタイルシートの背景・枠線が描画されない。
        # また`:hover`の見た目をカーソルの出入りに追従させるため、ホバー属性も有効にする。
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_Hover, True)
        self.setFixedHeight(30)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)

        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(10, 0, 4, 0)
        h.setSpacing(4)

        self._lbl = QtWidgets.QLabel(name)
        self._lbl.setObjectName('graphMemoGroupLabel')
        h.addWidget(self._lbl)

        self._close_btn = QtWidgets.QPushButton('✕')
        self._close_btn.setObjectName('graphMemoGroupClose')
        self._close_btn.setFixedSize(15, 15)
        self._close_btn.clicked.connect(self.close_clicked)
        h.addWidget(self._close_btn)

        self._update_style()

    # ====================
    # Public
    # ====================
    def set_active(self, active: bool) -> None:
        """アクティブ状態を切り替え、見た目を更新する。"""
        self._active = active
        self._update_style()

    def set_close_enabled(self, enabled: bool) -> None:
        """閉じるボタンの有効/無効を切り替える。"""
        self._close_btn.setEnabled(enabled)

    def set_name(self, name: str) -> None:
        """表示ラベルの文字列を更新する。"""
        self._lbl.setText(name)

    def get_name(self) -> str:
        """表示ラベルの文字列を取得する。"""
        return self._lbl.text()

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        """左クリックでclickedを、右クリックでコンテキストメニューを発火する。"""
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._press_pos = event.pos()
            self.clicked.emit()
        elif event.button() == QtCore.Qt.MouseButton.RightButton:
            self.context_menu_requested.emit(event.globalPosition().toPoint())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        """ドラッグ開始距離を超えて移動したらdrag_movedを発火する。"""
        if not (event.buttons() & QtCore.Qt.MouseButton.LeftButton):
            super().mouseMoveEvent(event)
            return
        if not self._dragging:
            moved = (event.pos() - self._press_pos).manhattanLength()
            if moved < QtWidgets.QApplication.startDragDistance():
                super().mouseMoveEvent(event)
                return
            self._dragging = True
        self.drag_moved.emit(self.group_id, event.globalPosition().toPoint())
        event.accept()

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        """ドラッグ中に左ボタンが離されたらdrag_finishedを発火する。"""
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.drag_finished.emit(self.group_id)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        """左ボタンのダブルクリックでrename_requestedを発火する。"""
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.rename_requested.emit()
        super().mouseDoubleClickEvent(event)

    # ====================
    # Private
    # ====================
    def _update_style(self) -> None:
        """アクティブ状態を動的プロパティ`active`に反映し、スタイルシートを再適用する。

        動的プロパティによるセレクタは値を変えただけでは再評価されないため、
        自身とラベル（文字色も切り替わる）の両方をunpolish/polishし直す。
        """
        for widget in (self, self._lbl):
            widget.setProperty('active', self._active)
            widget.style().unpolish(widget)
            widget.style().polish(widget)


class _GroupButtonContainer(QtWidgets.QWidget):
    """`QScrollArea`(`setWidgetResizable(False)`)の内側専用コンテナ。

    このモードではスクロール領域が内側ウィジェットのサイズを管理しないため、
    ボタンの追加・削除でレイアウトが無効化されるたびに自分で`sizeHint()`に
    合わせてリサイズする必要がある。ただし`addWidget`直後に同期的に
    `sizeHint()`を読むと、追加した直後のボタンがまだQtの初期化（polish）を
    済ませておらず幅が0扱いになるため1回ずれる。Qtが実際にレイアウトを
    無効化した際に飛ばす`LayoutRequest`イベント（キュー投函され、polish等の
    後で処理される）を捕まえてリサイズすることで、タイミングのずれを避ける。
    """

    def event(self, event: QtCore.QEvent) -> bool:
        """`LayoutRequest`イベントを受けて、内容に合わせて自分をリサイズする。

        ここで即座に`resize()`すると、短時間に複数回`addWidget`された場合
        （例: 起動時に複数グループを続けて追加）、まだ内部状態が完全に
        落ち着いていない中間状態のサイズを掴んでしまうことがある。
        1サイクル遅らせることで、その時点での最終的な状態を反映させる。
        """
        if event.type() == QtCore.QEvent.Type.LayoutRequest:
            QtCore.QTimer.singleShot(0, lambda: self.resize(self.sizeHint()))
        return super().event(event)


class _GroupScrollArea(QtWidgets.QScrollArea):
    """マウスホイール（縦方向）でグループ一覧を横スクロールできるスクロール領域。"""

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        """縦方向のホイール入力を横スクロールに読み替える。"""
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta:
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - delta)
            event.accept()
        else:
            super().wheelEvent(event)


# ── タブグループウィジェット ──────────────────────────────────────────────────


class TabGroupWidget(QtWidgets.QWidget):
    """単一グループのタブを扱うQTabWidgetラッパー（ヘッダーはスイッチャーバー側が担当）。"""

    tab_activated = QtCore.Signal(str)
    tab_close_requested = QtCore.Signal(str)
    tab_rename_requested = QtCore.Signal(str)
    tab_context_menu_requested = QtCore.Signal(str, QtCore.QPoint)
    tab_order_changed = QtCore.Signal()

    def __init__(self, group_id: str, name: str, parent: QtWidgets.QWidget | None = None) -> None:
        """初期化。タブIDのリストを保持しつつ内部UIを構築する。"""
        super().__init__(parent)
        self.group_id = group_id
        self._name = name
        self._tab_ids: list[str] = []
        self._build_ui()

    # ====================
    # Public
    # ====================
    def set_name(self, name: str) -> None:
        """グループ名を更新する。"""
        self._name = name

    def add_tab(
        self, tab_id: str, name: str, editor: QtWidgets.QPlainTextEdit, activate: bool = True
    ) -> int:
        """タブを追加する。

        Args:
            tab_id: タブを一意に識別するID。
            name: タブの表示名。
            editor: タブに表示するエディタウィジェット。
            activate: Trueの場合は追加後にこのタブをカレントにする。

        Returns:
            追加されたタブのインデックス。
        """
        self._tab_ids.append(tab_id)
        if not activate:
            self.tab_widget.blockSignals(True)
        idx = self.tab_widget.addTab(editor, name)
        if not activate:
            self.tab_widget.blockSignals(False)
        if activate:
            self.tab_widget.setCurrentIndex(idx)
        return idx

    def remove_tab(self, tab_id: str) -> None:
        """指定タブIDのタブを削除する。存在しない場合は何もしない。"""
        if tab_id not in self._tab_ids:
            return
        idx = self._tab_ids.index(tab_id)
        self._tab_ids.remove(tab_id)
        self.tab_widget.removeTab(idx)

    def set_current_tab(self, tab_id: str) -> None:
        """指定タブIDのタブをカレントにする。"""
        if tab_id in self._tab_ids:
            self.tab_widget.setCurrentIndex(self._tab_ids.index(tab_id))

    def current_tab_id(self) -> str | None:
        """現在カレントのタブIDを返す。タブが無い場合はNone。"""
        idx = self.tab_widget.currentIndex()
        if 0 <= idx < len(self._tab_ids):
            return self._tab_ids[idx]
        return None

    # ====================
    # Private
    # ====================
    def _build_ui(self) -> None:
        """タブバーを差し替えたQTabWidgetを構築し、各シグナルを接続する。"""
        vbox = QtWidgets.QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        self.tab_widget = QtWidgets.QTabWidget()

        self._tab_bar = MemoTabBar()
        self._tab_bar.tab_rename_requested.connect(self._on_rename_requested)
        self._tab_bar.tabCloseRequested.connect(self._on_close_requested)
        self._tab_bar.tabMoved.connect(self._on_tab_moved)
        self._tab_bar.tab_context_menu_requested.connect(self._on_context_menu)
        self.tab_widget.setTabBar(self._tab_bar)
        self.tab_widget.currentChanged.connect(self._on_current_changed)

        vbox.addWidget(self.tab_widget, stretch=1)

    def _on_rename_requested(self, idx: int) -> None:
        """タブバーからのリネーム要求を、タブIDベースのシグナルに変換して転送する。"""
        if 0 <= idx < len(self._tab_ids):
            self.tab_rename_requested.emit(self._tab_ids[idx])

    def _on_close_requested(self, idx: int) -> None:
        """タブバーからのクローズ要求を、タブIDベースのシグナルに変換して転送する。"""
        if 0 <= idx < len(self._tab_ids):
            self.tab_close_requested.emit(self._tab_ids[idx])

    def _on_tab_moved(self, from_idx: int, to_idx: int) -> None:
        """タブバー上でのドラッグ移動に合わせて内部のタブID順序を更新する。"""
        self._tab_ids.insert(to_idx, self._tab_ids.pop(from_idx))
        self.tab_order_changed.emit()

    def _on_current_changed(self, idx: int) -> None:
        """カレントタブの変更を、タブIDベースのシグナルに変換して転送する。"""
        if 0 <= idx < len(self._tab_ids):
            self.tab_activated.emit(self._tab_ids[idx])

    def _on_context_menu(self, idx: int, global_pos: QtCore.QPoint) -> None:
        """タブバーからのコンテキストメニュー要求を、タブIDベースのシグナルに変換して転送する。"""
        if 0 <= idx < len(self._tab_ids):
            self.tab_context_menu_requested.emit(self._tab_ids[idx], global_pos)


# ── グループ化エディタエリア ──────────────────────────────────────────────────


class GroupedEditorArea(QtWidgets.QWidget):
    """
    スイッチャー形式のグループUI:
      [グループ1] [グループ2] ... | + グループ  + タブ
      ─────────────────────────────────────────────────
      <アクティブグループのQTabWidget>
    """

    tab_activated = QtCore.Signal(str)
    tab_close_requested = QtCore.Signal(str)
    tab_rename_requested = QtCore.Signal(str)
    add_tab_requested = QtCore.Signal(str)  # グループID
    group_close_requested = QtCore.Signal(str)  # グループID
    group_context_menu_requested = QtCore.Signal(str, QtCore.QPoint)  # グループID, 座標
    tab_context_menu_requested = QtCore.Signal(str, QtCore.QPoint)
    tab_order_changed = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        """初期化。スイッチャーバーとスタック表示エリアを構築する。"""
        super().__init__(parent)
        self._groups: dict[str, TabGroupWidget] = {}
        self._group_order: list[str] = []
        self._active_group_id: str | None = None
        self._group_btns: dict[str, GroupTabButton] = {}

        vbox = QtWidgets.QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        # ── スイッチャーバー ──────────────────────────────────────────────────
        switcher_bar = QtWidgets.QWidget()
        # 本体テーマの上部ツールバー行と同じ帯（`QWidget#toolBar`）にする
        switcher_bar.setObjectName('toolBar')
        switcher_bar.setFixedHeight(32)
        self._switcher_bar = switcher_bar
        bar_h = QtWidgets.QHBoxLayout(switcher_bar)
        bar_h.setContentsMargins(4, 1, 4, 0)
        bar_h.setSpacing(1)

        # グループボタンはここに挿入される。タブと同様、グループ数が多く
        # 収まりきらない場合は矢印ボタンで横スクロールできるようにする
        # （QScrollAreaでラップし、ボタン自体の折り返し・切れを防ぐ）。
        self._group_btn_container = _GroupButtonContainer()
        self._group_btn_container.setObjectName('graphMemoGroupButtons')
        self._btn_layout = QtWidgets.QHBoxLayout(self._group_btn_container)
        self._btn_layout.setContentsMargins(0, 0, 0, 0)
        self._btn_layout.setSpacing(1)

        group_scroll = _GroupScrollArea()
        group_scroll.setWidget(self._group_btn_container)
        group_scroll.setWidgetResizable(False)
        group_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        group_scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        group_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        group_scroll.setFixedHeight(30)
        # 下地の帯を透かすため、スクロール領域・ビューポートは`STYLESHEET`で透明にしている
        group_scroll.setObjectName('graphMemoGroupScroll')
        group_scroll.viewport().setObjectName('graphMemoGroupScrollViewport')
        self._group_scroll = group_scroll
        self._group_scroll.horizontalScrollBar().rangeChanged.connect(
            self._update_group_scroll_buttons
        )
        self._group_scroll.horizontalScrollBar().valueChanged.connect(
            self._update_group_scroll_buttons
        )

        scroll_left_btn = QtWidgets.QPushButton('‹')
        scroll_left_btn.setObjectName('graphMemoGroupScrollButton')
        scroll_left_btn.setFixedSize(14, 30)
        scroll_left_btn.setAutoRepeat(True)
        scroll_left_btn.clicked.connect(lambda: self._scroll_group_bar(-1))
        self._group_scroll_left_btn = scroll_left_btn

        scroll_right_btn = QtWidgets.QPushButton('›')
        scroll_right_btn.setObjectName('graphMemoGroupScrollButton')
        scroll_right_btn.setFixedSize(14, 30)
        scroll_right_btn.setAutoRepeat(True)
        scroll_right_btn.clicked.connect(lambda: self._scroll_group_bar(1))
        self._group_scroll_right_btn = scroll_right_btn

        bar_h.addWidget(scroll_left_btn)
        bar_h.addWidget(group_scroll, stretch=1)
        bar_h.addWidget(scroll_right_btn)
        self._update_group_scroll_buttons()

        # 区切り線
        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.Shape.VLine)
        sep.setObjectName('graphMemoSeparator')
        sep.setFixedWidth(2)
        bar_h.addSpacing(4)
        bar_h.addWidget(sep)
        bar_h.addSpacing(4)

        add_grp_btn = QtWidgets.QPushButton('+ グループ')
        add_grp_btn.setProperty('compact', True)
        add_grp_btn.setFixedHeight(24)
        add_grp_btn.clicked.connect(self._on_add_group_clicked)
        self._add_group_btn = add_grp_btn
        bar_h.addWidget(add_grp_btn)

        add_tab_btn = QtWidgets.QPushButton('+ タブ')
        add_tab_btn.setProperty('compact', True)
        add_tab_btn.setFixedHeight(24)
        add_tab_btn.clicked.connect(
            lambda: self.add_tab_requested.emit(self._active_group_id or '')
        )
        self._add_tab_btn = add_tab_btn
        bar_h.addWidget(add_tab_btn)

        vbox.addWidget(switcher_bar)

        # ── スタック表示エリア ──────────────────────────────────────────────
        self._stack = QtWidgets.QStackedWidget()
        vbox.addWidget(self._stack, stretch=1)

    # ====================
    # Public
    # ====================
    def add_group(self, group_id: str, name: str) -> TabGroupWidget:
        """グループを追加し、対応するスイッチャーボタンとタブ領域を生成する。

        Returns:
            生成された `TabGroupWidget`。
        """
        btn = GroupTabButton(group_id, name)
        btn.clicked.connect(lambda gid=group_id: self._set_active_group(gid))
        btn.close_clicked.connect(lambda gid=group_id: self.group_close_requested.emit(gid))
        btn.rename_requested.connect(lambda gid=group_id: self._on_group_rename(gid))
        btn.drag_moved.connect(self._on_group_drag_moved)
        btn.context_menu_requested.connect(
            lambda pos, gid=group_id: self.group_context_menu_requested.emit(gid, pos)
        )
        self._group_btns[group_id] = btn
        self._btn_layout.addWidget(btn)
        # コンテナのリサイズは`_GroupButtonContainer`がLayoutRequestイベントを
        # 受けて非同期に行うため、ensureWidgetVisibleも1イベントループ分遅らせて
        # 呼ぶ（今すぐ呼ぶとコンテナがまだ古い幅のままで正しくスクロールしない）。
        QtCore.QTimer.singleShot(0, lambda: self._group_scroll.ensureWidgetVisible(btn))

        group = TabGroupWidget(group_id, name)
        group.tab_activated.connect(lambda tid, gid=group_id: self._on_tab_activated(tid, gid))
        group.tab_close_requested.connect(self.tab_close_requested)
        group.tab_rename_requested.connect(self.tab_rename_requested)
        group.tab_context_menu_requested.connect(self.tab_context_menu_requested)
        group.tab_order_changed.connect(self.tab_order_changed)

        self._groups[group_id] = group
        self._group_order.append(group_id)
        self._stack.addWidget(group)

        self._update_close_buttons()

        if self._active_group_id is None:
            self._set_active_group(group_id)

        return group

    def remove_group(self, group_id: str) -> None:
        """グループを削除する。削除対象がアクティブだった場合は別グループに切り替える。"""
        btn = self._group_btns.pop(group_id, None)
        if btn:
            btn.setParent(None)

        group = self._groups.pop(group_id, None)
        if group:
            self._stack.removeWidget(group)
            group.setParent(None)

        if group_id in self._group_order:
            self._group_order.remove(group_id)

        self._resize_group_btn_container()
        self._update_close_buttons()

        if self._active_group_id == group_id:
            new_id = self._group_order[0] if self._group_order else None
            if new_id:
                self._set_active_group(new_id)
            else:
                self._active_group_id = None

    def clear_all(self) -> None:
        """全グループ・全タブ・全ボタンを破棄し、内部状態を初期化する。"""
        for gid in list(self._group_order):
            btn = self._group_btns.pop(gid, None)
            if btn:
                btn.setParent(None)
            group = self._groups.pop(gid, None)
            if group:
                while group.tab_widget.count() > 0:
                    group.tab_widget.removeTab(0)
                group._tab_ids.clear()
                self._stack.removeWidget(group)
                group.setParent(None)
        self._groups.clear()
        self._group_order.clear()
        self._group_btns.clear()
        self._active_group_id = None
        self._resize_group_btn_container()

    def get_group(self, group_id: str) -> TabGroupWidget | None:
        """指定IDのグループを取得する。存在しない場合はNone。"""
        return self._groups.get(group_id)

    def get_active_group(self) -> TabGroupWidget | None:
        """現在アクティブなグループを取得する。存在しない場合はNone。"""
        if self._active_group_id:
            return self._groups.get(self._active_group_id)
        return None

    # ====================
    # Private
    # ====================
    def _set_active_group(self, group_id: str) -> None:
        """指定グループをアクティブにし、表示スタックとボタンの見た目を切り替える。"""
        self._active_group_id = group_id
        group = self._groups.get(group_id)
        if group:
            self._stack.setCurrentWidget(group)
        for gid, btn in self._group_btns.items():
            btn.set_active(gid == group_id)
        active_btn = self._group_btns.get(group_id)
        if active_btn:
            self._group_scroll.ensureWidgetVisible(active_btn)

    def _resize_group_btn_container(self) -> None:
        """グループボタンの追加・削除・並び替え後に、コンテナ幅を内容に合わせて更新する。

        `QScrollArea.setWidgetResizable(False)`の内側ウィジェットは、
        `setWidget()`で最初に設定された時にしか自動でsizeHint()へ調整されない
        ため、以後のボタン追加・削除では明示的に呼び直す必要がある
        （呼ばないとスクロール領域の幅が古いままになり、スクロールバーの
        範囲が正しく更新されない）。
        """
        self._group_btn_container.resize(self._group_btn_container.sizeHint())

    def _update_group_scroll_buttons(self) -> None:
        """グループ一覧が横に収まりきっているかに応じて、左右の矢印ボタンの有効/表示を切り替える。"""
        scrollbar = self._group_scroll.horizontalScrollBar()
        overflowing = scrollbar.maximum() > scrollbar.minimum()
        self._group_scroll_left_btn.setVisible(overflowing)
        self._group_scroll_right_btn.setVisible(overflowing)
        self._group_scroll_left_btn.setEnabled(scrollbar.value() > scrollbar.minimum())
        self._group_scroll_right_btn.setEnabled(scrollbar.value() < scrollbar.maximum())

    def _scroll_group_bar(self, direction: int) -> None:
        """グループ一覧を左(-1)/右(+1)へ、タブ1つ分程度スクロールする。"""
        scrollbar = self._group_scroll.horizontalScrollBar()
        scrollbar.setValue(scrollbar.value() + direction * 80)
        self._update_group_scroll_buttons()

    def _update_close_buttons(self) -> None:
        """グループが2つ以上ある場合のみ各グループの閉じるボタンを有効化する。"""
        enabled = len(self._groups) > 1
        for btn in self._group_btns.values():
            btn.set_close_enabled(enabled)

    def _on_tab_activated(self, tab_id: str, group_id: str) -> None:
        """タブがアクティブ化されたグループを現在のアクティブグループとして記録する。"""
        self._active_group_id = group_id
        self.tab_activated.emit(tab_id)

    def _on_add_group_clicked(self) -> None:
        """「+ グループ」ボタン押下時にグループ名を入力させ、新規グループを追加する。"""
        name, ok = QtWidgets.QInputDialog.getText(
            self, 'グループ追加', 'グループ名:', text=f'グループ {len(self._groups) + 1}'
        )
        if ok and name.strip():
            group_id = str(uuid.uuid4())
            self.add_group(group_id, name.strip())
            self._set_active_group(group_id)

    def _on_group_rename(self, group_id: str) -> None:
        """グループ名変更ダイアログを表示し、確定した名前をグループとボタンに反映する。"""
        btn = self._group_btns.get(group_id)
        group = self._groups.get(group_id)
        if not btn or not group:
            return
        name, ok = QtWidgets.QInputDialog.getText(
            self, 'グループ名変更', 'グループ名:', text=group._name
        )
        if ok and name.strip():
            group.set_name(name.strip())
            btn.set_name(name.strip())

    def _on_group_drag_moved(self, group_id: str, global_pos: QtCore.QPoint) -> None:
        """グループボタンのドラッグ位置に応じて、グループの並び順を入れ替える。"""
        if group_id not in self._group_order or len(self._group_order) < 2:
            return
        # ボタンは_group_btn_container（スクロール領域の内側）の子なので、
        # 座標もそれ基準でマッピングする（switcher_bar基準だとスクロール分だけずれる）。
        local_x = self._group_btn_container.mapFromGlobal(global_pos).x()
        others = [gid for gid in self._group_order if gid != group_id]
        to_idx = len(others)
        for i, gid in enumerate(others):
            btn = self._group_btns.get(gid)
            if btn and local_x < btn.geometry().center().x():
                to_idx = i
                break

        from_idx = self._group_order.index(group_id)
        if to_idx == from_idx:
            return
        self._group_order.pop(from_idx)
        self._group_order.insert(to_idx, group_id)
        self._rebuild_group_button_order()
        self.tab_order_changed.emit()

    def _rebuild_group_button_order(self) -> None:
        """`_group_order` の順序に合わせてボタンレイアウトを再構築する。"""
        for i in reversed(range(self._btn_layout.count())):
            item = self._btn_layout.takeAt(i)
            widget = item.widget()
            if widget:
                widget.setParent(None)

        for gid in self._group_order:
            btn = self._group_btns.get(gid)
            if btn:
                self._btn_layout.addWidget(btn)
        self._resize_group_btn_container()


# ── エディタウィジェット ──────────────────────────────────────────────────────

_IMAGE_FILE_EXTS = ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp')


class MemoEditor(QtWidgets.QPlainTextEdit):
    """画像のペースト・ドラッグ&ドロップに対応したプレーンテキストエディタ。"""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        """初期化。URLホバー時のカーソル切り替えのためマウス追跡を有効にする。"""
        super().__init__(parent)
        self.setMouseTracking(True)
        # ホスト側(GraphMemoTab)がタブ紐付け・画像貼り付け・用語集検索のために
        # 生成後に設定する属性。未設定の間はNoneのまま。
        self._tab_id: str | None = None
        self._highlighter: GraphMemoHighlighter | None = None
        self._image_paste_handler: Callable[[MemoEditor, QtGui.QImage], None] | None = None
        self._glossary_lookup_handler: Callable[[str, int], tuple[str, str] | None] | None = None

    # ====================
    # Public
    # ====================
    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        """URL上にカーソルがある場合はポインタ形状を指差しに切り替える。"""
        url = find_url_at(*self._cursor_word_at(event.pos()))
        cursor = QtCore.Qt.CursorShape.PointingHandCursor if url else QtCore.Qt.CursorShape.IBeamCursor
        self.viewport().setCursor(cursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        """Ctrl+左クリックがURL上であれば、通常の編集操作の代わりにブラウザで開く。"""
        ctrl_click = (
            event.button() == QtCore.Qt.MouseButton.LeftButton
            and event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier
        )
        if ctrl_click:
            url = find_url_at(*self._cursor_word_at(event.pos()))
            if url:
                QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
                return
        super().mousePressEvent(event)

    def event(self, event: QtCore.QEvent) -> bool:
        """Ctrl+Z/Ctrl+Yの委譲と、用語集の用語にホバーした際のツールチップ表示を行う。"""
        if event.type() == QtCore.QEvent.Type.ShortcutOverride:
            key_event = cast(QtGui.QKeyEvent, event)
            mods = key_event.modifiers()
            key = key_event.key()
            ctrl = bool(mods & QtCore.Qt.KeyboardModifier.ControlModifier)
            shift = bool(mods & QtCore.Qt.KeyboardModifier.ShiftModifier)
            alt = bool(mods & QtCore.Qt.KeyboardModifier.AltModifier)
            if ctrl and not alt:
                if not shift and key in (QtCore.Qt.Key.Key_Z, QtCore.Qt.Key.Key_Y):
                    event.ignore()
                    return False
                if shift and key == QtCore.Qt.Key.Key_Z:
                    event.ignore()
                    return False
        elif event.type() == QtCore.QEvent.Type.ToolTip:
            self._show_glossary_tooltip(cast(QtGui.QHelpEvent, event))
            return True
        return super().event(event)

    def insertFromMimeData(self, source: QtCore.QMimeData) -> None:
        """クリップボードの画像データまたはローカル画像ファイルを画像ペーストハンドラに渡す。"""
        handler = getattr(self, '_image_paste_handler', None)
        if handler and source.hasImage():
            image = QtGui.QImage(source.imageData())
            if not image.isNull():
                handler(self, image)
                return
        if handler and self._image_urls(source):
            image = QtGui.QImage(self._image_urls(source)[0].toLocalFile())
            if not image.isNull():
                handler(self, image)
                return
        super().insertFromMimeData(source)

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        """画像データまたは画像ファイルのドラッグならドロップを許可する。"""
        md = event.mimeData()
        if md.hasImage() or self._image_urls(md):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QtGui.QDragMoveEvent) -> None:
        """画像データまたは画像ファイルのドラッグならドロップを許可する。"""
        md = event.mimeData()
        if md.hasImage() or self._image_urls(md):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        """ドロップされた画像データまたは画像ファイルを画像ペーストハンドラに渡す。"""
        handler = getattr(self, '_image_paste_handler', None)
        md = event.mimeData()
        if handler:
            drop_pos = event.position().toPoint() if hasattr(event, 'position') else event.pos()
            if md.hasImage():
                image = QtGui.QImage(md.imageData())
                if not image.isNull():
                    self.setTextCursor(self.cursorForPosition(drop_pos))
                    handler(self, image)
                    event.acceptProposedAction()
                    return
            urls = self._image_urls(md)
            if urls:
                image = QtGui.QImage(urls[0].toLocalFile())
                if not image.isNull():
                    self.setTextCursor(self.cursorForPosition(drop_pos))
                    handler(self, image)
                    event.acceptProposedAction()
                    return
        super().dropEvent(event)

    # ====================
    # Private
    # ====================
    def _show_glossary_tooltip(self, event: QtGui.QHelpEvent) -> None:
        """カーソル位置の単語について、用語集の説明かURLの操作方法をツールチップ表示する。"""
        text, col = self._cursor_word_at(event.pos())

        handler = getattr(self, '_glossary_lookup_handler', None)
        result = handler(text, col) if handler else None
        if result:
            _term, description = result
            QtWidgets.QToolTip.showText(event.globalPos(), description, self)
            return

        url = find_url_at(text, col)
        if url:
            QtWidgets.QToolTip.showText(event.globalPos(), f'Ctrl+クリックで開く: {url}', self)
            return

        QtWidgets.QToolTip.hideText()

    def _cursor_word_at(self, pos: QtCore.QPoint) -> tuple[str, int]:
        """ビューポート上の座標から、そのカーソル位置の行テキストと行内文字位置を返す。"""
        cursor = self.cursorForPosition(pos)
        block = cursor.block()
        return block.text(), cursor.positionInBlock()

    @staticmethod
    def _image_urls(mime_data: QtCore.QMimeData) -> list[QtCore.QUrl]:
        """MIMEデータの中から、拡張子が画像であるローカルファイルURLのみを抽出する。"""
        if not mime_data.hasUrls():
            return []
        return [
            u
            for u in mime_data.urls()
            if u.isLocalFile() and u.toLocalFile().lower().endswith(_IMAGE_FILE_EXTS)
        ]


# ── セカンダリペイン ─────────────────────────────────────────────────────────


class SecondaryPane(QtWidgets.QWidget):
    """右ペイン: 任意タブを共有ドキュメントビューで表示する。"""

    tab_count_zero = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        """初期化。表示中のタブビューを空の状態で内部UIを構築する。"""
        super().__init__(parent)
        self._views: dict[str, MemoEditor] = {}
        self._build_ui()

    # ====================
    # Public
    # ====================
    def open_tab(
        self, tab_id: str, name: str, document: QtGui.QTextDocument, stylesheet: str
    ) -> None:
        """指定タブのドキュメントを右ペインで開く。既に開いていればそのタブに切り替える。"""
        if tab_id in self._views:
            ed = self._views[tab_id]
            for i in range(self._tab_widget.count()):
                if self._tab_widget.widget(i) is ed:
                    self._tab_widget.setCurrentIndex(i)
            return
        editor = MemoEditor()
        editor.setDocument(document)
        editor.setStyleSheet(stylesheet)
        self._views[tab_id] = editor
        self._tab_widget.setCurrentIndex(self._tab_widget.addTab(editor, name))
        self._sync_ui()

    def close_tab(self, tab_id: str) -> None:
        """指定タブのビューを右ペインから閉じる。開いていない場合は何もしない。"""
        ed = self._views.pop(tab_id, None)
        if not ed:
            return
        for i in range(self._tab_widget.count()):
            if self._tab_widget.widget(i) is ed:
                self._tab_widget.removeTab(i)
                break
        self._sync_ui()

    def rename_tab(self, tab_id: str, new_name: str) -> None:
        """右ペインに表示中の該当タブのタイトルを更新する。"""
        ed = self._views.get(tab_id)
        if not ed:
            return
        for i in range(self._tab_widget.count()):
            if self._tab_widget.widget(i) is ed:
                self._tab_widget.setTabText(i, new_name)
                break

    def update_stylesheet(self, stylesheet: str) -> None:
        """右ペインに表示中の全ビューへスタイルシートを再適用する。"""
        for ed in self._views.values():
            ed.setStyleSheet(stylesheet)

    # ====================
    # Private
    # ====================
    def _build_ui(self) -> None:
        """ヘッダー・タブウィジェット・プレースホルダを縦に並べて構築する。"""
        vbox = QtWidgets.QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        hdr = QtWidgets.QWidget()
        # 本体テーマの上部ツールバー行と同じ帯（`QWidget#toolBar`）にする
        hdr.setObjectName('toolBar')
        hdr.setFixedHeight(24)
        hh = QtWidgets.QHBoxLayout(hdr)
        hh.setContentsMargins(8, 2, 8, 2)
        lbl = QtWidgets.QLabel('右ペイン')
        lbl.setProperty('heading', True)
        hh.addWidget(lbl)
        hh.addStretch()
        vbox.addWidget(hdr)

        self._tab_widget = QtWidgets.QTabWidget()
        self._tab_widget.setTabsClosable(True)
        self._tab_widget.tabCloseRequested.connect(self._on_close)
        vbox.addWidget(self._tab_widget, stretch=1)

        self._placeholder = QtWidgets.QLabel('タブを右クリック →「右ペインで開く」')
        self._placeholder.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setProperty('dim', True)
        vbox.addWidget(self._placeholder, stretch=1)
        self._sync_ui()

    def _on_close(self, idx: int) -> None:
        """タブのクローズボタン押下時に、対応するビューを内部辞書とタブから取り除く。"""
        widget = self._tab_widget.widget(idx)
        for tid, ed in list(self._views.items()):
            if ed is widget:
                del self._views[tid]
                break
        self._tab_widget.removeTab(idx)
        self._sync_ui()

    def _sync_ui(self) -> None:
        """タブの有無に応じてタブウィジェットとプレースホルダの表示を切り替える。"""
        has = self._tab_widget.count() > 0
        self._tab_widget.setVisible(has)
        self._placeholder.setVisible(not has)
        if not has:
            self.tab_count_zero.emit()
