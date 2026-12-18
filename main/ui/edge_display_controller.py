"""マウスカーソルをモニター端に運ぶとパネルが一時的に表示される、エッジ自動表示の制御。
"""

from __future__ import annotations

import time

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEventLoop,
    QObject,
    QPoint,
    QPropertyAnimation,
    QRect,
    Qt,
    QTimer,
)
from PySide6.QtGui import QCursor, QGuiApplication, QScreen
from PySide6.QtWidgets import QApplication, QWidget

from main.core.foreground_window import (
    get_foreground_window,
    is_foreground_fullscreen,
    restore_foreground_window,
)
from main.core.models import DEFAULT_PANEL_SIZE, Edge, EdgeModeSettings, to_edge
from main.core.repository import EdgeModeSettingsRepository
from main.core.windows_taskbar import get_auto_hide_taskbar_margins
from main.ui.edge_panel import EdgePanel
from main.ui.global_hotkey import GlobalHotkey, normalize_hotkey

POLL_INTERVAL_MS = 80
"""カーソル位置を確認する間隔。表示・非表示の待ち時間は、この間隔単位で判定される。"""
_EDGE_MARGIN_PX = 2
MIN_PANEL_SIZE = 200
"""パネルサイズの下限（上端なら高さ、左右端なら幅）。これより小さいとタブや操作部品が収まらない。"""
_MAX_PANEL_SIZE_RATIO = 0.9
_SLIDE_DURATION_MS = 180


def _ranges_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    """区間[a_start, a_end)と[b_start, b_end)が重なるかどうか。"""
    return a_start < b_end and b_start < a_end


def _has_neighbor_screen(screen: QScreen, edge: Edge) -> bool:
    """指定した端の外側に、隣接する別モニターがあるかどうか。

    マルチモニター環境で、モニター同士が接する内側の境界（例: 左モニターの右端）を
    トリガー対象から除外するために使う。
    """
    geom = screen.geometry()
    return any(
        _is_neighbor_on_edge(geom, other.geometry(), edge) for other in QGuiApplication.screens() if other is not screen
    )


def _is_neighbor_on_edge(geom: QRect, other_geom: QRect, edge: Edge) -> bool:
    """`other_geom`が`geom`の指定した端の外側に接して（重なる範囲を持って）並んでいるかどうか。"""
    if edge == "top":
        return other_geom.bottom() <= geom.top() and _ranges_overlap(
            other_geom.left(), other_geom.right(), geom.left(), geom.right()
        )
    if edge == "left":
        return other_geom.right() <= geom.left() and _ranges_overlap(
            other_geom.top(), other_geom.bottom(), geom.top(), geom.bottom()
        )
    # "right"
    return other_geom.left() >= geom.right() and _ranges_overlap(
        other_geom.top(), other_geom.bottom(), geom.top(), geom.bottom()
    )


class EdgeAutoHideController(QObject):
    """エッジ自動表示の状態管理。

    起動時に一度だけ渡された中身（content）を専用パネル（EdgePanel）に格納する。カーソルが
    選択中のモニター端（上・左・右のいずれか一つ）に到達し、そのまま設定した時間
    （`EdgeModeSettings.show_delay_ms`）留まったタイミングで、上端なら横いっぱい、
    左右端なら縦いっぱいにパネルを表示する。カーソルのあるモニターでフルスクリーンの
    アプリが前面にある間は表示しない（`EdgeModeSettings.pause_in_fullscreen`）。ただし、マルチモニター環境で
    他のモニターと接している内側の境界は対象外とする。カーソルがパネルの外に出て
    `EdgeModeSettings.hide_delay_ms`経過すると再び隠す。ただし、パネル右上のピンボタンでピン留めしている間や、
    パネルから開いたメニュー・ダイアログを表示している間は、カーソルが外に出ても隠さない。
    パネルがアクティブな間はEscキーでも隠せる（ピン留め中でも隠す）。
    隠す際にパネルがキーボード入力を受け取っていた場合は、表示前の前面ウィンドウへ返す
    （`EdgeModeSettings.restore_focus_on_hide`）。

    `set_active(False)`で一時停止すると、カーソル監視を止めてパネルも隠したままにする
    （全画面のアプリを使う間だけ止めたい、といった用途を想定）。

    有効状態・表示位置・端ごとのパネルサイズなどはユーザー設定として永続化され、次回起動時に復元される。
    """

    def __init__(self, content: QWidget, settings_repository: EdgeModeSettingsRepository) -> None:
        """初期化。

        Args:
            content: パネルに表示する中身（通常はプラグインをまとめたホストウィジェット）。
            settings_repository: 有効状態・表示位置・パネルサイズを永続化するリポジトリ。
        """
        super().__init__(content)
        self._settings_repository = settings_repository

        settings = settings_repository.load()
        self._edge = settings.edge
        self._panel_sizes = dict(settings.panel_sizes)
        self._show_delay_ms = settings.show_delay_ms
        self._hide_delay_ms = settings.hide_delay_ms
        self._pause_in_fullscreen = settings.pause_in_fullscreen
        self._restore_focus_on_hide = settings.restore_focus_on_hide
        self._global_hotkey_sequence = normalize_hotkey(settings.global_hotkey) or ""

        self._panel = EdgePanel()
        self._panel.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        )
        self._panel.set_dock_edge(self._edge)
        self._panel.set_content(content)
        self._panel.resize_dragged.connect(self._on_panel_resize_dragged)
        self._panel.resize_finished.connect(self._on_panel_resize_finished)
        self._panel.resize_reset_requested.connect(self._on_panel_resize_reset_requested)
        self._panel.hide_requested.connect(self._on_hide_requested)

        self._timer = QTimer(self)
        self._timer.setInterval(POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._on_tick)

        self._active = False
        self._panel_visible = False
        self._current_screen: QScreen | None = None
        self._shown_target_geometry: QRect | None = None
        """表示中パネルの最終位置。自動非表示タスクバーの展開状態の変化検出にも使う。"""
        self._animation: QPropertyAnimation | None = None
        self._cursor_left_at: float | None = None
        """カーソルがパネルの外に出た時刻（`time.monotonic()`）。パネル内にある間は`None`。"""
        self._cursor_at_edge_since: float | None = None
        """パネルが隠れている間に、カーソルが端に到達した時刻（`time.monotonic()`）。端にない間は`None`。"""
        self._suppressed_until_edge_left = False
        """Trueの間は、カーソルが一度端から離れるまでパネルを再表示しない（Escで隠した直後用）。"""
        self._previous_foreground_window: int | None = None
        """パネルを表示する直前の前面ウィンドウ。隠すときにキーボードフォーカスを返す先。"""
        self._hotkey_opened_at: float | None = None
        """グローバルホットキーで表示した時刻。フォーカスが移るまで短時間表示を維持する。"""

        self._global_hotkey = GlobalHotkey(self.show_from_hotkey)
        self._global_hotkey.set_sequence(self._global_hotkey_sequence)

        # 隠したパネルは、ウィンドウ自体は表示したまま直前のモニターの端のすぐ外に置いている。
        # モニターの接続・取り外し、解像度・拡大率の変更でその位置が画面内になると、隠したはずの
        # パネルが見えたままになるため、構成が変わったら全モニターの外側へ隠し直す。取り外された
        # モニターを`_current_screen`として持ち続けないよう、表示先のモニターも未確定に戻す。
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.screenAdded.connect(self._on_screen_added)
            app.screenRemoved.connect(self._park_panel_off_screen)
        for screen in QGuiApplication.screens():
            screen.geometryChanged.connect(self._park_panel_off_screen)
            screen.availableGeometryChanged.connect(self._park_panel_off_screen)

        self.set_active(settings.enabled)

    # ====================
    # Public
    # ====================
    @property
    def active(self) -> bool:
        """エッジ自動表示が有効かどうか。"""
        return self._active

    @property
    def edge(self) -> Edge:
        """監視対象のモニター端（"top" / "left" / "right"）。"""
        return self._edge

    @property
    def pause_in_fullscreen(self) -> bool:
        """フルスクリーンのアプリが前面にある間はパネルを表示しないかどうか。"""
        return self._pause_in_fullscreen

    @property
    def restore_focus_on_hide(self) -> bool:
        """パネルを隠す際、表示前の前面ウィンドウへキーボードフォーカスを戻すかどうか。"""
        return self._restore_focus_on_hide

    @property
    def global_hotkey(self) -> str:
        """画面端判定を迂回してパネルを強制表示するグローバルホットキー。"""
        return self._global_hotkey_sequence

    @property
    def global_hotkey_registered(self) -> bool:
        """設定されたグローバルホットキーがWindowsへ登録済みかどうか。"""
        return not self._global_hotkey_sequence or self._global_hotkey.registered

    @property
    def settings(self) -> EdgeModeSettings:
        """現在の設定（有効状態・表示位置・端ごとのパネルサイズ・表示/非表示の待ち時間など）。"""
        return EdgeModeSettings(
            enabled=self._active,
            edge=self._edge,
            panel_sizes=dict(self._panel_sizes),
            show_delay_ms=self._show_delay_ms,
            hide_delay_ms=self._hide_delay_ms,
            pause_in_fullscreen=self._pause_in_fullscreen,
            restore_focus_on_hide=self._restore_focus_on_hide,
            global_hotkey=self._global_hotkey_sequence,
        )

    def set_show_delay_ms(self, delay_ms: int) -> None:
        """カーソルが端に留まってからパネルを表示するまでの時間を変更する。"""
        delay_ms = max(0, delay_ms)
        if delay_ms == self._show_delay_ms:
            return
        self._show_delay_ms = delay_ms
        self._save_settings()

    def set_hide_delay_ms(self, delay_ms: int) -> None:
        """カーソルがパネルの外に出てからパネルを隠すまでの時間を変更する。"""
        delay_ms = max(0, delay_ms)
        if delay_ms == self._hide_delay_ms:
            return
        self._hide_delay_ms = delay_ms
        self._save_settings()

    def set_panel_sizes(self, sizes: dict[Edge, int]) -> None:
        """端ごとのパネルサイズを変更する。

        Args:
            sizes: 端ごとのパネルサイズ（上端なら高さ、左右端なら幅）。含まれていない端は変更しない。
                `MIN_PANEL_SIZE`未満の値は`MIN_PANEL_SIZE`に切り上げる。画面に収まらない値もそのまま
                保存し、表示の際に表示先の画面に合わせて切り詰める（`_displayed_panel_size`）。
                パネルを表示中の場合は、現在の端のサイズを即座に反映する。
        """
        new_sizes = dict(self._panel_sizes)
        for edge, size in sizes.items():
            new_sizes[edge] = max(MIN_PANEL_SIZE, size)
        if new_sizes == self._panel_sizes:
            return
        self._panel_sizes = new_sizes
        if self._panel_visible:
            self._apply_geometry()
        self._save_settings()

    def set_pause_in_fullscreen(self, pause: bool) -> None:
        """フルスクリーンのアプリが前面にある間はパネルを表示しないかどうかを切り替える。"""
        if pause == self._pause_in_fullscreen:
            return
        self._pause_in_fullscreen = pause
        self._save_settings()

    def set_restore_focus_on_hide(self, restore: bool) -> None:
        """パネルを隠す際、表示前の前面ウィンドウへキーボードフォーカスを戻すかどうかを切り替える。"""
        if restore == self._restore_focus_on_hide:
            return
        self._restore_focus_on_hide = restore
        self._save_settings()

    def set_global_hotkey(self, sequence: str) -> bool:
        """強制表示ホットキーを変更する。他アプリと競合する場合は変更せず ``False`` を返す。"""
        normalized = normalize_hotkey(sequence)
        if normalized is None:
            return False
        if normalized == self._global_hotkey_sequence:
            return self.global_hotkey_registered
        if not self._global_hotkey.set_sequence(normalized):
            return False
        self._global_hotkey_sequence = normalized
        self._save_settings()
        return True

    def show_from_hotkey(self) -> None:
        """フルスクリーン抑制や画面端判定を迂回し、カーソルのある画面へパネルを表示する。"""
        if not self._active:
            return
        pos = QCursor.pos()
        if QGuiApplication.screenAt(pos) is None:
            return
        self._show_panel(pos)
        self._hotkey_opened_at = time.monotonic()
        self._panel.raise_()
        self._panel.activateWindow()

    def set_edge(self, edge: Edge) -> None:
        """監視対象のモニター端を切り替える。"""
        # 型の上ではEdgeに限られるが、設定ファイル由来の値などが渡っても状態を壊さないよう実行時にも確かめる。
        if to_edge(edge) is None:
            raise ValueError(f"unsupported edge: {edge!r}")
        if edge == self._edge:
            return
        self._edge = edge
        self._panel.set_dock_edge(edge)
        # 直前まで表示していたモニターは、新しい端にとっても有効なトリガー位置とは限らない
        # （例: 2画面構成で"left"→"right"に変えた場合、直前のモニターの新しい端側は
        # 隣接モニターとの境界であり、実際には画面外にならない）。特定のモニターを
        # 前提にできないため、_enable()と同じ「全モニターの外側」へ即座に隠す。
        self._park_panel_off_screen()
        self._save_settings()

    def set_active(self, active: bool) -> None:
        """エッジ自動表示を有効/無効化する。"""
        if active == self._active:
            return
        self._active = active
        if active:
            self._enable()
        else:
            self._disable()
        self._save_settings()

    # ====================
    # Private
    # ====================
    def _enable(self) -> None:
        """監視を開始する。

        パネルはこの時点で画面外に置いた状態で一度だけ表示しておく（ネイティブウィンドウを
        あらかじめ生成しておく）。トリガーの度にshow()/hide()し直すと、Windows上ではウィンドウ
        生成が間に合わず、一瞬背後の画面が透けて見えることがあるため。

        この時点ではまだカーソルがどのモニターにあるか（＝実際にどのモニターへドックするか）が
        分からないため、`_current_screen`は未確定のままにし、位置は全モニターの外側（どの画面
        とも重ならない位置）に置く。特定モニターを決め打ちして画面外座標を計算すると、
        マルチモニター環境では別モニターの実座標と重なってそこに映り込んでしまうことがある。
        """
        self._panel_visible = False
        self._shown_target_geometry = None
        self._hotkey_opened_at = None
        self._current_screen = None
        self._panel.setGeometry(self._initial_off_screen_geometry())
        self._panel.show()
        self._panel.raise_()

        self._timer.start()

    def _disable(self) -> None:
        """監視を止め、パネルを隠す。"""
        self._timer.stop()
        self._stop_animation()
        self._panel_visible = False
        self._shown_target_geometry = None
        self._hotkey_opened_at = None
        self._panel.set_pinned(False)
        self._panel.hide()

    def _park_panel_off_screen(self) -> None:
        """パネルをアニメーションなしで全モニターの外側へ隠し、表示先のモニターを未確定に戻す。

        表示中のパネルも即座に隠すため、ピン留めも解除する（隠れたままピン留め状態が残らないように）。
        次にカーソルが有効な端に来た時点で、`_show_panel`が改めてモニターを判定・プライミングする。
        """
        self._panel_visible = False
        self._shown_target_geometry = None
        self._hotkey_opened_at = None
        self._cursor_left_at = None
        self._panel.set_pinned(False)
        self._stop_animation()
        if self._panel.isVisible():
            self._release_keyboard_focus()
            self._panel.setGeometry(self._initial_off_screen_geometry())
        self._current_screen = None

    def _on_screen_added(self, screen: QScreen) -> None:
        """モニターが接続されたら、その解像度などの変更も監視したうえで、パネルを隠し直す。"""
        screen.geometryChanged.connect(self._park_panel_off_screen)
        screen.availableGeometryChanged.connect(self._park_panel_off_screen)
        self._park_panel_off_screen()

    @property
    def _panel_size(self) -> int:
        """現在のドック端でのパネルサイズ（上端なら高さ、左右端なら幅）。"""
        return self._panel_sizes[self._edge]

    @_panel_size.setter
    def _panel_size(self, size: int) -> None:
        """現在のドック端でのパネルサイズを更新する。"""
        self._panel_sizes[self._edge] = size

    def _displayed_panel_size(self) -> int:
        """現在のドック端のパネルサイズを、表示先の画面に収まるよう切り詰めた値。

        保存されたサイズは、より大きいモニターで広げた値や設定ダイアログで入力した値の場合があり、
        そのまま使うと画面からはみ出して、サイズ変更のつまみが画面外に出てしまう。保存値自体は
        変えないため、大きいモニターで表示したときは元のサイズに戻る。
        """
        return max(MIN_PANEL_SIZE, min(self._panel_size, self._max_panel_size()))

    def _prime_paint(self, target_rect: QRect) -> None:
        """パネルを一瞬だけ実座標(`target_rect`)へ出して描画を確定させ、即座に画面外へ戻す。

        Windows上のフレームレスウィンドウは、画面外（どのモニターとも重ならない座標）に
        置かれている間は実際には合成（コンポジット）されないため、`show()`や`repaint()`、
        イベントループの処理を挟んでもオフスクリーンのままでは描画が確定しない。
        新しいサイズ・位置で初めてスライド表示する直前にこの状態のままにしておくと、
        画面内へ移動した最初のフレームだけ背後が透けて見えてしまう（実際にスクリーン
        ショットを撮って確認済み）。これを避けるため、一度だけ実座標へ出して
        `processEvents`で描画を確定させてから、スライド開始位置（画面外）へ戻す。
        """
        off_screen_rect = self._off_screen_geometry(target_rect)
        self._panel.setGeometry(target_rect)
        self._panel.raise_()
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        self._panel.setGeometry(off_screen_rect)

    def _save_settings(self) -> None:
        """現在の設定（`settings`）を保存する。"""
        self._settings_repository.save(self.settings)

    def _on_tick(self) -> None:
        """ポーリングタイマー: カーソル位置に応じてパネルの表示/非表示を切り替える。"""
        pos = QCursor.pos()
        if not self._panel_visible:
            self._update_edge_dwell(pos)
            return

        self._refresh_geometry_for_taskbar()

        if self._should_keep_visible(pos):
            self._cursor_left_at = None
            return
        now = time.monotonic()
        if self._cursor_left_at is None:
            self._cursor_left_at = now
        if (now - self._cursor_left_at) * 1000 >= self._hide_delay_ms:
            self._hide_panel()

    def _update_edge_dwell(self, pos: QPoint) -> None:
        """カーソルが端に`show_delay_ms`留まったら、パネルを表示する。

        端に触れた瞬間に表示すると、最大化したウィンドウのタイトルバーやブラウザのタブを
        操作しようとしてカーソルが端に触れただけでパネルが出てしまうため、少し待つ。
        """
        if not self._is_at_edge(pos):
            self._cursor_at_edge_since = None
            self._suppressed_until_edge_left = False
            return
        if self._suppressed_until_edge_left:
            return

        now = time.monotonic()
        if self._cursor_at_edge_since is None:
            self._cursor_at_edge_since = now
        if (now - self._cursor_at_edge_since) * 1000 < self._show_delay_ms:
            return
        self._cursor_at_edge_since = None
        # カーソルのあるモニターで、動画・ゲーム・プレゼン等をフルスクリーンで使っている間は、
        # 端に触れても邪魔をしない（別のモニターで全画面表示しているだけなら表示する）。
        if self._pause_in_fullscreen and is_foreground_fullscreen(on_cursor_monitor=True):
            return
        self._show_panel(pos)

    def _should_keep_visible(self, pos: QPoint) -> bool:
        """表示中のパネルを、カーソル位置に関わらず表示したままにすべきかどうか。

        パネルから開いた右クリックメニュー・コンボボックスの一覧・ダイアログは、パネルの外へ
        はみ出して表示されうる。`exec()`で開かれたダイアログの間もポーリングは動き続けるため、
        これらを考慮しないと、ダイアログへカーソルを動かしただけで親のパネルが隠れてしまう。
        """
        if self._hotkey_opened_at is not None:
            if self._panel.isActiveWindow() or time.monotonic() - self._hotkey_opened_at < 0.75:
                return True
            self._hotkey_opened_at = None
        if self._panel.is_pinned() or self._keep_visible_area().contains(pos):
            return True
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return True
        # このアプリのウィンドウはパネルだけなので、それ以外がアクティブならプラグインが開いたウィンドウ。
        active_window = QApplication.activeWindow()
        return active_window is not None and active_window is not self._panel

    def _keep_visible_area(self) -> QRect:
        """カーソルがある間はパネルを表示したままにする領域（パネルと、画面の物理的な端との隙間）。

        パネルは作業領域（タスクバー等を除いた領域）に置くため、ドック先と同じ辺にタスクバーがあると、
        端に触れたカーソルはタスクバーの上、つまりパネルの外にある。隙間を含めないと、表示した直後に
        隠れてはまた表示される、を繰り返してしまう。
        """
        area = self._panel.frameGeometry()
        if self._current_screen is None:
            return area
        screen_geom = self._current_screen.geometry()
        if self._edge == "top":
            area.setTop(min(area.top(), screen_geom.top()))
        elif self._edge == "left":
            area.setLeft(min(area.left(), screen_geom.left()))
        else:  # "right"
            area.setRight(max(area.right(), screen_geom.right()))
        return area

    def _remember_foreground_window(self) -> None:
        """パネルを表示する直前の前面ウィンドウを、隠すときにフォーカスを返す先として覚えておく。"""
        hwnd = get_foreground_window()
        if hwnd is not None and hwnd != int(self._panel.winId()):
            self._previous_foreground_window = hwnd

    def _release_keyboard_focus(self) -> None:
        """パネルがキーボード入力を受け取っている状態なら、表示前の前面ウィンドウへ返す。

        パネルは`hide()`せず画面外へ移動させて隠すため、そのままではウィンドウとしてアクティブな
        まま残り、続けて入力した文字が見えないパネル内の入力欄へ入ってしまう。
        `restore_focus_on_hide`がオフの場合は、フォーカスに一切触れない。
        """
        if not self._restore_focus_on_hide or not self._panel.isActiveWindow():
            return
        if restore_foreground_window(self._previous_foreground_window):
            return
        # 戻し先が既に閉じられている等で戻せない場合は、せめて入力欄からフォーカスを外し、
        # 打鍵が見えない入力欄へ入らないようにする。
        focus_widget = self._panel.focusWidget()
        if focus_widget is not None:
            focus_widget.clearFocus()

    def _is_at_edge(self, pos: QPoint) -> bool:
        """カーソル位置が監視対象のモニター端付近（かつ他モニターと接していない外側）かどうか。

        トリガー軸（例: 左右端なら横方向）は物理モニター境界で判定しつつ、直交軸
        （左右端なら縦方向）はタスクバー等を除いた作業領域内に限定する。パネル自体も
        作業領域いっぱいに表示されるため、これを合わせないとタスクバー上でカーソルが
        パネルの外（作業領域外）になり、表示/非表示を繰り返してしまう。
        """
        screen = QGuiApplication.screenAt(pos)
        if screen is None:
            return False
        geom = screen.geometry()
        available = self._available_geometry(screen)

        if self._edge == "top":
            at_edge = pos.y() <= geom.top() + _EDGE_MARGIN_PX and available.left() <= pos.x() <= available.right()
        elif self._edge == "left":
            at_edge = pos.x() <= geom.left() + _EDGE_MARGIN_PX and available.top() <= pos.y() <= available.bottom()
        else:  # "right"
            at_edge = pos.x() >= geom.right() - _EDGE_MARGIN_PX and available.top() <= pos.y() <= available.bottom()

        return at_edge and not _has_neighbor_screen(screen, self._edge)

    def _show_panel(self, pos: QPoint) -> None:
        """監視中の端いっぱいにパネルをスライドさせながら表示する。"""
        screen = QGuiApplication.screenAt(pos)
        if screen is None:
            return

        self._remember_foreground_window()
        screen_changed = screen is not self._current_screen
        self._current_screen = screen
        target_rect = self._compute_target_geometry()
        self._shown_target_geometry = target_rect
        if screen_changed:
            # 別モニターに切り替わった場合（起動直後の初回表示を含む）、見えていない間に
            # 新しいモニターの実座標で描画を確定させてから画面外位置へ合わせる。
            self._stop_animation()
            self._prime_paint(target_rect)

        self._panel_visible = True
        self._cursor_left_at = None
        self._animate_geometry(target_rect)

    def _hide_panel(self, animate: bool = True) -> None:
        """パネルを画面外へ戻す（ウィンドウ自体は表示したままにする）。

        Args:
            animate: Trueなら端の外へスライドアウトさせる。設定変更直後など位置の
                整合性が取れない場合はFalseにして即座に画面外へ移す。
        """
        self._panel_visible = False
        self._shown_target_geometry = None
        self._hotkey_opened_at = None
        self._cursor_left_at = None
        if not self._panel.isVisible():
            return
        self._release_keyboard_focus()

        # 強制表示は、通常の端監視では対象外となるモニター間の内側境界にも表示できる。
        # その境界から設定方向へスライドアウトすると隣のモニター内へ移動してしまい、内部状態だけ
        # 非表示のまま実ウィンドウが残る。内側境界の場合はアニメーションせず全画面の外へ退避する。
        if self._current_screen is not None and _has_neighbor_screen(self._current_screen, self._edge):
            self._stop_animation()
            self._panel.setGeometry(self._initial_off_screen_geometry())
            self._current_screen = None
            return

        off_screen_rect = self._off_screen_geometry(self._panel.geometry())
        if not animate:
            self._stop_animation()
            self._panel.setGeometry(off_screen_rect)
            return

        self._animate_geometry(off_screen_rect)

    def _compute_target_geometry(self) -> QRect:
        """現在のドック端・パネルサイズから、表示すべき最終的な矩形を計算する。"""
        screen = self._current_screen
        if screen is None:
            return QRect()
        geom = self._available_geometry(screen)  # タスクバー等に被らない作業領域を基準に配置する。
        size = self._displayed_panel_size()

        if self._edge == "top":
            return QRect(geom.left(), geom.top(), geom.width(), size)
        if self._edge == "left":
            return QRect(geom.left(), geom.top(), size, geom.height())
        return QRect(geom.right() - size + 1, geom.top(), size, geom.height())  # "right"

    @staticmethod
    def _available_geometry(screen: QScreen) -> QRect:
        """固定・自動非表示のどちらのタスクバーにも重ならない作業領域を返す。"""
        screen_geom = screen.geometry()
        available = screen.availableGeometry()
        margins = get_auto_hide_taskbar_margins(
            (screen_geom.left(), screen_geom.top(), screen_geom.right() + 1, screen_geom.bottom() + 1)
        )

        left = max(available.left(), screen_geom.left() + margins.left)
        top = max(available.top(), screen_geom.top() + margins.top)
        right = min(available.right(), screen_geom.right() - margins.right)
        bottom = min(available.bottom(), screen_geom.bottom() - margins.bottom)
        if right < left or bottom < top:
            return available
        return QRect(left, top, right - left + 1, bottom - top + 1)

    def _off_screen_geometry(self, rect: QRect) -> QRect:
        """指定した矩形と同じサイズで、現在のドック端の外側（隠れた位置）に置いた矩形を返す。

        表示先のモニターが確定していれば、作業領域ではなくモニターの物理的な端の外側に置く。
        ドック先と同じ辺にタスクバーがある場合、作業領域の外へ出しただけでは、タスクバーの幅だけ
        パネルが画面内に残ってタスクバーを覆ってしまうため。
        """
        bounds = self._current_screen.geometry() if self._current_screen is not None else rect
        if self._edge == "top":
            return QRect(rect.left(), bounds.top() - rect.height(), rect.width(), rect.height())
        if self._edge == "left":
            return QRect(bounds.left() - rect.width(), rect.top(), rect.width(), rect.height())
        return QRect(bounds.right() + 1, rect.top(), rect.width(), rect.height())  # "right"

    def _initial_off_screen_geometry(self) -> QRect:
        """有効化直後のプリウォーム表示用に、どのモニターとも重ならない画面外座標を返す。

        まだカーソルが動いておらず対象モニターが未確定のため、特定の1画面を基準にせず、
        全モニターを囲む矩形のさらに外側に置くことで、どんな配置のマルチモニター環境でも
        実在の画面と重ならないようにする。
        """
        screens = QGuiApplication.screens()
        if not screens:
            return QRect(-self._panel_size, -self._panel_size, self._panel_size, self._panel_size)

        union_rect = screens[0].geometry()
        for screen in screens[1:]:
            union_rect = union_rect.united(screen.geometry())

        if self._edge == "top":
            return QRect(union_rect.left(), union_rect.top() - self._panel_size, union_rect.width(), self._panel_size)
        if self._edge == "left":
            return QRect(union_rect.left() - self._panel_size, union_rect.top(), self._panel_size, union_rect.height())
        return QRect(union_rect.right() + 1, union_rect.top(), self._panel_size, union_rect.height())  # "right"

    def _animate_geometry(self, target_rect: QRect) -> None:
        """パネルの矩形を現在位置から`target_rect`へスライドさせる。"""
        self._stop_animation()

        animation = QPropertyAnimation(self._panel, b"geometry", self)
        animation.setDuration(_SLIDE_DURATION_MS)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.setStartValue(self._panel.geometry())
        animation.setEndValue(target_rect)
        animation.finished.connect(self._on_animation_finished)

        self._animation = animation
        animation.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    def _on_animation_finished(self) -> None:
        """アニメーション完了時に参照をクリアする。"""
        self._animation = None

    def _stop_animation(self) -> None:
        """進行中のスライドアニメーションがあれば中断する。"""
        if self._animation is not None:
            animation = self._animation
            self._animation = None
            animation.stop()

    def _apply_geometry(self) -> None:
        """現在のドック端・パネルサイズを、アニメーションなしで即座に反映する（ドラッグ中の追従用）。

        表示先のモニターが未確定の場合は、置く位置を決められないため何もしない。
        """
        if self._current_screen is None:
            return
        self._stop_animation()
        target_rect = self._compute_target_geometry()
        self._shown_target_geometry = target_rect
        self._panel.setGeometry(target_rect)

    def _refresh_geometry_for_taskbar(self) -> None:
        """自動非表示タスクバーの展開・格納に合わせて、表示中パネルの領域を更新する。"""
        if self._current_screen is None:
            return
        target_rect = self._compute_target_geometry()
        if target_rect == self._shown_target_geometry:
            return
        self._shown_target_geometry = target_rect
        self._animate_geometry(target_rect)

    def _on_panel_resize_dragged(self, delta: int) -> None:
        """つまみのドラッグ量に応じてパネルサイズを更新し、その場で即座に反映する。

        画面に合わせて切り詰めて表示している場合は、保存値ではなく実際の表示サイズを起点にする
        （保存値を起点にすると、切り詰められた分をドラッグし終えるまで大きさが変わらない）。
        """
        # 表示先のモニターが未確定の間（モニター構成の変更直後など）は、上限を決められないため無視する。
        if self._current_screen is None:
            return
        if self._edge == "right":
            delta = -delta
        self._panel_size = max(MIN_PANEL_SIZE, min(self._displayed_panel_size() + delta, self._max_panel_size()))
        self._apply_geometry()

    def _on_panel_resize_finished(self) -> None:
        """ドラッグ終了時に、確定したパネルサイズを保存する。"""
        self._save_settings()

    def _on_panel_resize_reset_requested(self) -> None:
        """つまみのダブルクリックで、現在の端のパネルサイズを既定値に戻して保存する。

        画面に収まらない場合の切り詰めは、表示の際に`_displayed_panel_size`で行う。
        """
        self._panel_size = DEFAULT_PANEL_SIZE
        self._apply_geometry()
        self._save_settings()

    def _on_hide_requested(self) -> None:
        """ショートカットで隠すよう求められたら、ピン留め中でも隠す。

        カーソルが端に残ったままだと直後に再表示されてしまうため、一度端から離れるまでは再表示しない。
        """
        if not self._panel_visible:
            return
        self._panel.set_pinned(False)
        self._suppressed_until_edge_left = True
        self._hide_panel()

    def _max_panel_size(self) -> int:
        """現在表示中の画面から見た、パネルサイズの上限を返す。"""
        if self._current_screen is None:
            return MIN_PANEL_SIZE
        geom = self._available_geometry(self._current_screen)
        dimension = geom.height() if self._edge == "top" else geom.width()
        return max(MIN_PANEL_SIZE, int(dimension * _MAX_PANEL_SIZE_RATIO))
