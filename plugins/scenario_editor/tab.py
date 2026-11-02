"""シナリオエディタのメインUI。

エクスポート/インポートは export_import.ExportImportMixin、undo/redo は
undo.UndoMixin、タブ/グループ管理は tab_management.TabManagementMixin、
ノードグラフのグルーは node_graph.NodeGraphMixin、書式コマンドは
formatting.FormattingMixin にそれぞれ委譲する。起動時の読込のみ
repository.GraphMemoRepository 経由でプラグイン専用のデータディレクトリから行う。
保存は「名前を付けて保存」または「開く」で保存先ファイルを指定した後にのみ、
デバウンス付きの自動保存でそのファイルへ書き込む(保存先を指定するまでの編集は
セッション内のみで、アプリを閉じると失われる)。
"""

from __future__ import annotations

from collections.abc import Callable
import datetime
from pathlib import Path
from typing import Any
import uuid

from PySide6 import QtCore, QtGui, QtWidgets

from main.ui import ACCENT, ACCENT_TEXT, BORDER, BORDER_HOVER, FONT_FAMILY, TEXT

from .constants import AUTOSAVE_DEBOUNCE_MS, PREVIEW_DEBOUNCE_MS
from .dialogs import GlossaryManagerDialog, SnippetManagerDialog
from .editor_widgets import GroupedEditorArea, MemoEditor, SecondaryPane, TabGroupWidget
from .export_import import ExportImportMixin
from .flow_layout import FlowLayout
from .formatting import FormattingMixin
from .graph_items import JunctionItem, NodeItem, NodeScene, NodeView, TextContentNode
from .highlighter import GraphMemoHighlighter
from .markdown_render import _IMAGE_MARKER_RE, render_to_html
from .models import Document
from .node_graph import NodeGraphMixin
from .repository import GraphMemoRepository, export_document_to_file, import_document_from_file
from .tab_management import TabManagementMixin
from .theme import EDITOR_BG_DEFAULT, _dim_label, resolve_editor_bg
from .undo import UndoMixin, UndoStack

_BAR_ROW_H = 28
"""上部ツールバー・設定パネルの1行の高さ(ボタンの高さ)。ラベル・区切り線もこの高さに揃える。"""


class GraphMemoTab(
    ExportImportMixin,
    UndoMixin,
    TabManagementMixin,
    NodeGraphMixin,
    FormattingMixin,
    QtWidgets.QWidget,
):
    """「シナリオエディタ」プラグインのメインウィジェット。

    グループ分けされた複数のタブ(メモ)と、それらを1:1で反映するノードグラフを
    左右に並べて表示する。エクスポート/インポートは ExportImportMixin、
    undo/redo は UndoMixin、タブ/グループ管理は TabManagementMixin、
    ノードグラフのグルーは NodeGraphMixin、書式コマンドは FormattingMixin に
    それぞれ委譲する。
    """

    def __init__(self, repository: GraphMemoRepository, parent: QtWidgets.QWidget | None = None) -> None:
        """初期化。UIを構築し、リポジトリからドキュメントを読み込む。"""
        super().__init__(parent)
        self._repository = repository
        self._current_file_path: Path | None = None
        self._tabs: dict[str, dict[str, Any]] = {}  # tab_id -> {name, editor, group_id, images} の辞書
        self._dirty = False
        self._undo_stacks: dict[str, UndoStack] = {}
        self._debounce_timers: dict[str, QtCore.QTimer] = {}
        self._restoring = False
        self._node_undo_stack: list[dict[str, Any]] = []
        self._node_undo_idx: int = -1
        self._node_restoring: bool = False
        self._editor_font_family = 'Consolas'
        self._editor_bg_color = EDITOR_BG_DEFAULT
        self._preview_mode = False
        self._dual_pane_mode = False
        self._snippets: list[dict[str, str]] = []
        self._glossary: list[dict[str, str]] = []
        self._group_colors: dict[str, str] = {}
        self._node_layout = 'horizontal'
        self._preview_timer = QtCore.QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(PREVIEW_DEBOUNCE_MS)
        self._preview_timer.timeout.connect(self._refresh_preview)

        self._autosave_timer = QtCore.QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(AUTOSAVE_DEBOUNCE_MS)
        self._autosave_timer.timeout.connect(self._save_now)

        self._build_ui()
        self._load_from_data(self._repository.load().to_dict())

    # ====================
    # Public
    # ====================
    def flush_pending_changes(self) -> None:
        """未保存の変更があれば、自動保存を待たずに即座に保存する（プラグインの破棄前に呼ばれる）。

        保存先ファイルを指定していない間は、終了時と同じく何も書き込まない（`_save_now`を参照）。
        """
        self._save_now()

    # ====================
    # Override
    # ====================
    def minimumSizeHint(self) -> QtCore.QSize:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """内部レイアウトの最小サイズを親（QTabWidget/EdgePanel）へ伝播させない。

        既定では、内部の書式メニュー・ノードエディタ等から計算された最小サイズが
        QTabWidget経由でEdgePanel（edge_manager全体の表示パネル）まで伝播し、
        シナリオエディタを有効化しているだけで（このタブを開いていなくても）パネル全体が
        一定幅より細くならなくなる不具合の原因だった（`_build_ui`のSetNoConstraintと対）。
        内部はQSplitterが自然に詰まるだけで破綻しないため、小さい値を返してよい。
        """
        return QtCore.QSize(0, 0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """幅に応じた高さ要求（height-for-width）を親へ伝播させない。

        ツールバーの`FlowLayout`は`hasHeightForWidth()`をTrueで宣言しており
        （幅が狭いほど折り返し行が増えて高さが必要になるため）、これがこの
        ウィジェット自身のQVBoxLayoutにも伝わって`GraphMemoTab`全体が
        height-for-widthウィジェットになってしまう。これは`minimumSizeHint`とは
        別系統のQtのサイズ交渉APIで、ネイティブウィンドウの最小/最大サイズ
        ヒント（Windowsの`WM_GETMINMAXINFO`相当）にも伝わる。

        左右ドックで幅が狭いパネルの場合、実測で`heightForWidth(360)`が
        1039pxなど、タスクバーを除いた作業領域の高さを超える値を返すことが
        あり、これがシナリオエディタのタブを開いた（アクティブにした）ときだけ
        パネルの高さがタスクバーに被るまで強制的に伸びる不具合の原因だった。
        （`headless`なoffscreenプラットフォームではこのネイティブ伝播が
        スキップされるため、単体では再現しない点に注意。）
        """
        return False

    def heightForWidth(self, width: int) -> int:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """`hasHeightForWidth`をFalseにしたことと対になる。幅依存の高さ要求なし。"""
        return -1

    # ====================
    # Private
    # ====================
    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        """全体のレイアウト（ツールバー・エディタ・ノードエディタ）を構築する。

        配色は本体のテーマ（アプリケーション全体のスタイルシート）と、このプラグインの
        `STYLESHEET`（`theme.py`）に任せ、ウィジェット単体にはスタイルシートを設定しない
        （ユーザー設定で変わるエディタの背景色・フォントなどを除く）。
        本体の他のタブと同様、上部ツールバー行は余白なしで端まで広げ、その下の本文に余白を取る。
        """
        vbox = QtWidgets.QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)
        # QVBoxLayoutの既定(SetDefaultConstraint)は、内部レイアウトの計算結果を
        # このウィジェット自身のminimumSize()として強制してしまい、それが
        # QTabWidget(PluginHostWidget)経由でEdgePanel(edge_manager全体の表示パネル)
        # まで伝播する。シナリオエディタを有効化しているだけで、他プラグインを含めた
        # パネル全体が細く出来なくなる不具合の原因だったため、伝播を断つ。
        # (`minimumSizeHint`のオーバーライドと対になる)
        vbox.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetNoConstraint)

        vbox.addWidget(self._make_toolbar())

        self._settings_panel = self._make_settings_panel()
        self._settings_panel.setVisible(False)
        vbox.addWidget(self._settings_panel)

        # 横に並べると必要幅が大きくなるため、上下2段(上:テキスト/下:ノードエディタ)にする。
        main_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        main_splitter.setHandleWidth(4)
        self._main_splitter = main_splitter

        # 左側: グループ化エディタ（書式操作はツールバーの「書式」メニューから行う）
        self._editor_area = GroupedEditorArea()
        self._editor_area.tab_activated.connect(self._on_tab_activated)
        self._editor_area.tab_close_requested.connect(self._close_tab)
        self._editor_area.tab_rename_requested.connect(self._rename_tab_dialog)
        self._editor_area.add_tab_requested.connect(self._on_add_tab)
        self._editor_area.group_close_requested.connect(self._on_group_close)
        self._editor_area.group_context_menu_requested.connect(self._on_group_context_menu)
        self._editor_area.tab_context_menu_requested.connect(self._on_tab_context_menu)
        self._editor_area.tab_order_changed.connect(self._mark_dirty)

        left_panel = QtWidgets.QWidget()
        left_vbox = QtWidgets.QVBoxLayout(left_panel)
        left_vbox.setContentsMargins(0, 0, 0, 0)
        left_vbox.setSpacing(0)

        self._editor_preview_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self._editor_preview_splitter.setHandleWidth(4)
        self._editor_preview_splitter.addWidget(self._editor_area)
        self._right_pane_stack = QtWidgets.QStackedWidget()
        self._preview_browser = self._make_preview_browser()
        self._secondary_pane = SecondaryPane()
        self._secondary_pane.tab_count_zero.connect(self._on_secondary_pane_empty)
        self._right_pane_stack.addWidget(self._preview_browser)
        self._right_pane_stack.addWidget(self._secondary_pane)
        self._right_pane_stack.setVisible(False)
        self._editor_preview_splitter.addWidget(self._right_pane_stack)

        left_vbox.addWidget(self._editor_preview_splitter, stretch=1)
        main_splitter.addWidget(left_panel)

        # 右側: ノードエディタ
        right_group = QtWidgets.QGroupBox('ノードエディタ')
        self._right_group = right_group
        rv = QtWidgets.QVBoxLayout(right_group)
        rv.setContentsMargins(6, 6, 6, 6)
        rv.setSpacing(4)

        self._node_scene = NodeScene()
        self._node_scene.node_activated.connect(self._activate_tab)
        self._node_scene.scene_changed_signal.connect(self._mark_dirty)
        self._node_scene.scene_changed_signal.connect(self._push_node_undo)

        self._node_view = NodeView(self._node_scene)
        self._node_view.setMinimumHeight(180)
        self._node_view.node_context_menu_requested.connect(self._on_node_context_menu)
        self._node_view.canvas_add_tab_requested.connect(self._on_add_tab)
        self._node_view.scene_image_copied.connect(
            lambda: self._log('ノードエディタを画像としてコピーしました')
        )

        fit_btn = QtWidgets.QPushButton('全体表示')
        fit_btn.setProperty('compact', True)
        fit_btn.setFixedHeight(24)
        fit_btn.clicked.connect(self._fit_nodes)
        self._fit_btn = fit_btn

        arrange_btn = QtWidgets.QPushButton('⚏ 自動整列')
        arrange_btn.setProperty('compact', True)
        arrange_btn.setFixedHeight(24)
        arrange_btn.setToolTip('接続を解析してノードを自動配置')
        arrange_btn.clicked.connect(self._auto_arrange_nodes)
        self._arrange_btn = arrange_btn

        layout_btn = QtWidgets.QPushButton('⬌ 左右')
        layout_btn.setProperty('compact', True)
        layout_btn.setFixedHeight(24)
        layout_btn.setCheckable(True)
        layout_btn.setChecked(False)
        layout_btn.setToolTip('自動整列の向きを左右/上下で切替')
        layout_btn.toggled.connect(self._toggle_node_layout)
        self._node_layout_btn = layout_btn

        copy_img_btn = QtWidgets.QPushButton('🖼 画像コピー')
        copy_img_btn.setProperty('compact', True)
        copy_img_btn.setFixedHeight(24)
        copy_img_btn.setToolTip(
            'ノードエディタ全体を画像としてクリップボードにコピー（貼り付け可）'
        )
        copy_img_btn.clicked.connect(lambda: self._node_view.copy_scene_to_clipboard_image())
        self._copy_node_img_btn = copy_img_btn

        node_btn_container = QtWidgets.QWidget()
        node_btn_flow = FlowLayout(node_btn_container, spacing=4)
        # GraphMemoTab.minimumSizeHintと同じ理由（親への最小サイズ伝播防止）。
        node_btn_flow.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetNoConstraint)
        node_btn_flow.addWidget(fit_btn)
        node_btn_flow.addWidget(arrange_btn)
        node_btn_flow.addWidget(layout_btn)
        node_btn_flow.addWidget(copy_img_btn)

        # 以前は操作説明を常時表示の折り返しラベル（2〜3行分の高さ）として
        # ボタン行の下に置いていたが、ノードエディタの表示領域を圧迫するうえ、
        # パネルの最小幅を細くできるようになった（`minimumSizeHint`参照）ぶん
        # 圧迫感が目立ちやすい。ヘルプボタン1つに畳み、ツールチップで表示する。
        help_btn = QtWidgets.QPushButton('❓')
        # 固定幅に記号1文字だけを収めるため、`STYLESHEET`で左右の余白を詰めている
        help_btn.setObjectName('graphMemoHelpButton')
        help_btn.setFixedSize(28, 24)
        help_btn.setToolTip(
            '右ポート→左ポートで接続 / ダブルクリックでタブ切替 / '
            '空白ダブルクリックで中継点追加 / 右クリックでメニュー / Del で削除'
        )
        self._node_hint = help_btn
        node_btn_flow.addWidget(help_btn)

        rv.addWidget(node_btn_container)
        rv.addWidget(self._node_view, stretch=1)

        main_splitter.addWidget(right_group)
        main_splitter.setSizes([380, 320])

        # 本文(エディタ・ノードエディタ)の周囲にだけ余白を取るため、入れ子のレイアウトに載せる
        # (入れ子のレイアウトのサイズ制約は親へ伝播しないため、SetNoConstraintの設定は不要)
        body = QtWidgets.QVBoxLayout()
        body.setContentsMargins(8, 8, 8, 8)
        body.addWidget(main_splitter)
        vbox.addLayout(body, stretch=1)

        self._install_shortcuts()

    def _make_toolbar(self) -> QtWidgets.QWidget:
        """上部ツールバー（ファイル・書式・表示切替ボタン群）を構築する。

        幅が狭い場合は折り返して複数行になる(`FlowLayout`)。ボタン数を絞り込み、
        使用頻度の低い操作はメニュー（ファイル ▾ / 書式 ▾ / スニペット ▾）にまとめている。
        最も基本的な操作である「ファイル」を先頭に置き、以降は
        編集(Undo/Redo)→書式・スニペット→表示切替→状態表示・設定の順に
        区切り線でグループ分けして並べる。
        """
        bar, flow = self._make_bar_with_flow(spacing=4)
        self._toolbar = bar

        file_btn = QtWidgets.QPushButton('ファイル ▾')
        file_btn.setFixedHeight(28)
        file_btn.setToolTip('新規作成・開く・名前を付けて保存・エクスポート・インポート')
        file_btn.clicked.connect(self._show_file_menu)
        self._file_btn = file_btn
        flow.addWidget(file_btn)

        flow.addWidget(self._make_toolbar_separator())

        undo_btn = QtWidgets.QPushButton('Undo')
        undo_btn.setFixedHeight(28)
        undo_btn.setToolTip('Undo  Ctrl+Z')
        undo_btn.clicked.connect(self._undo)
        self._undo_btn = undo_btn
        flow.addWidget(undo_btn)

        redo_btn = QtWidgets.QPushButton('Redo')
        redo_btn.setFixedHeight(28)
        redo_btn.setToolTip('Redo  Ctrl+Y')
        redo_btn.clicked.connect(self._redo)
        self._redo_btn = redo_btn
        flow.addWidget(redo_btn)

        flow.addWidget(self._make_toolbar_separator())

        format_btn = QtWidgets.QPushButton('書式 ▾')
        format_btn.setFixedHeight(28)
        format_btn.setToolTip('見出し・強調・色・表などの書式操作')
        format_btn.clicked.connect(self._show_format_menu)
        self._format_btn = format_btn
        flow.addWidget(format_btn)

        snippet_btn = QtWidgets.QPushButton('スニペット ▾')
        snippet_btn.setFixedHeight(28)
        snippet_btn.setToolTip('スニペットを挿入 / 管理')
        snippet_btn.clicked.connect(self._show_snippet_menu)
        self._snippet_btn = snippet_btn
        flow.addWidget(snippet_btn)

        flow.addWidget(self._make_toolbar_separator())

        preview_btn = QtWidgets.QPushButton('◧ プレビュー')
        preview_btn.setFixedHeight(28)
        preview_btn.setCheckable(True)
        preview_btn.setChecked(False)
        preview_btn.setToolTip('プレビュー表示/非表示  Ctrl+P')
        preview_btn.toggled.connect(self._toggle_preview)
        self._preview_btn = preview_btn
        flow.addWidget(preview_btn)

        dual_pane_btn = QtWidgets.QPushButton('⊟ 2画面')
        dual_pane_btn.setFixedHeight(28)
        dual_pane_btn.setCheckable(True)
        dual_pane_btn.setChecked(False)
        dual_pane_btn.setToolTip('2画面表示  Ctrl+\\')
        dual_pane_btn.toggled.connect(self._toggle_dual_pane)
        self._dual_pane_btn = dual_pane_btn
        flow.addWidget(dual_pane_btn)

        flow.addWidget(self._make_toolbar_separator())

        settings_btn = QtWidgets.QPushButton('⚙ 設定')
        settings_btn.setFixedHeight(28)
        settings_btn.setCheckable(True)
        settings_btn.setChecked(False)
        settings_btn.toggled.connect(lambda v: self._settings_panel.setVisible(v))
        self._settings_btn = settings_btn
        flow.addWidget(settings_btn)

        self._status_lbl = self._make_bar_label('未保存')
        flow.addWidget(self._status_lbl)

        return bar

    def _make_bar_with_flow(self, spacing: int) -> tuple[QtWidgets.QWidget, FlowLayout]:
        """本体テーマの上部ツールバー行（`QWidget#toolBar`）として表示する、折り返し可能な帯を生成する。

        `FlowLayout`は自身の余白（contentsMargins）を配置に反映しないため、帯の余白は外側の
        レイアウトで取り、その内側に`FlowLayout`を載せた透明なウィジェットを置く。

        Args:
            spacing: 帯に並べる部品同士の間隔。

        Returns:
            (帯のウィジェット, 部品を追加する`FlowLayout`) のタプル。
        """
        bar = QtWidgets.QWidget()
        bar.setObjectName('toolBar')
        outer = QtWidgets.QVBoxLayout(bar)
        outer.setContentsMargins(12, 8, 12, 8)
        # GraphMemoTab.minimumSizeHintと同じ理由（親への最小サイズ伝播防止）。
        outer.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetNoConstraint)

        inner = QtWidgets.QWidget()
        # 下地の帯を透かすため、`STYLESHEET`でこのobjectName宛に背景を透明にしている
        inner.setObjectName('graphMemoBarContent')
        flow = FlowLayout(inner, spacing=spacing)
        # GraphMemoTab.minimumSizeHintと同じ理由（親への最小サイズ伝播防止）。
        flow.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetNoConstraint)
        outer.addWidget(inner)
        return bar, flow

    def _make_bar_label(self, text: str) -> QtWidgets.QLabel:
        """帯の中に置く補足用ラベルを、ボタンと同じ行の高さで上下中央揃えにして生成する。

        `FlowLayout`は部品を行の上端に揃えて並べるため、高さをボタンに合わせておかないと
        ラベルだけ上に寄って見える。
        """
        lbl = _dim_label(text)
        lbl.setFixedHeight(_BAR_ROW_H)
        lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
        return lbl

    def _make_toolbar_separator(self) -> QtWidgets.QFrame:
        """ツールバー内のボタン群を意味のまとまりで区切る縦線を生成する。"""
        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.Shape.VLine)
        # 配色はプラグインの`STYLESHEET`でこのobjectName宛に指定している
        sep.setObjectName('graphMemoSeparator')
        sep.setFixedWidth(2)
        sep.setFixedHeight(_BAR_ROW_H)
        return sep

    def _show_format_menu(self) -> None:
        """書式操作(見出し・強調・色・表など)をまとめたメニューを表示する。

        以前はこれらを常時表示のボタン列(書式バー)として並べていたが、狭い幅では
        ボタンが小さく折り返しも多くなり使いにくかったため、1つのメニューにまとめている。
        """
        menu = QtWidgets.QMenu(self)

        menu.addAction('見出し1\tCtrl+1', lambda: self._apply_heading(1))
        menu.addAction('見出し2\tCtrl+2', lambda: self._apply_heading(2))
        menu.addAction('見出し3\tCtrl+3', lambda: self._apply_heading(3))
        menu.addSeparator()
        menu.addAction('太字\tCtrl+B', lambda: self._apply_inline('**'))
        menu.addAction('斜体\tCtrl+I', lambda: self._apply_inline('*'))
        menu.addAction('取り消し線', lambda: self._apply_inline('~~'))
        menu.addAction('下線\tCtrl+U', lambda: self._apply_inline('__'))
        menu.addAction('インラインコード', lambda: self._apply_inline('`'))
        menu.addAction('ハイライト', lambda: self._apply_inline('=='))
        menu.addSeparator()
        menu.addAction('引用ブロック', self._apply_quote)
        menu.addAction('水平線', self._insert_hr)
        menu.addSeparator()
        menu.addAction('表を挿入...', self._insert_table_dialog)
        menu.addAction('段組みを挿入...', self._insert_columns_dialog)
        menu.addAction('ルビを挿入...', self._apply_ruby)
        menu.addAction('画像を挿入...', self._insert_image_dialog)
        menu.addSeparator()

        size_menu = menu.addMenu('文字サイズ')
        size_menu.addAction('大きい文字', lambda: self._apply_size('big'))
        size_menu.addAction('小さい文字', lambda: self._apply_size('small'))

        color_menu = menu.addMenu('文字色')
        color_menu.addAction('赤', lambda: self._apply_color('red'))
        color_menu.addAction('青', lambda: self._apply_color('blue'))
        color_menu.addAction('緑', lambda: self._apply_color('green'))
        color_menu.addAction('紫', lambda: self._apply_color('purple'))
        color_menu.addAction('水色', lambda: self._apply_color('cyan'))
        color_menu.addSeparator()
        color_menu.addAction('カスタム色...', self._pick_color)

        btn = self._format_btn
        menu.exec(btn.mapToGlobal(QtCore.QPoint(0, btn.height())))

    def _make_settings_panel(self) -> QtWidgets.QWidget:
        """設定パネル（エディタフォント・背景色）を構築する。

        幅が狭い場合は折り返して複数行になる(`FlowLayout`)。
        UIのテーマは本体に合わせるため、ここでは切り替えられない。
        """
        panel, flow = self._make_bar_with_flow(spacing=8)

        flow.addWidget(self._make_bar_label('フォント'))
        self._font_combo = QtWidgets.QFontComboBox()
        self._font_combo.setCurrentFont(QtGui.QFont(self._editor_font_family))
        self._font_combo.setFixedHeight(_BAR_ROW_H)
        self._font_combo.setFixedWidth(180)
        self._font_combo.currentFontChanged.connect(self._on_editor_font_changed)
        flow.addWidget(self._font_combo)

        flow.addWidget(self._make_bar_label('背景色'))
        self._bg_color_btn = QtWidgets.QPushButton()
        self._bg_color_btn.setFixedSize(32, _BAR_ROW_H)
        self._bg_color_btn.setToolTip('エディタ背景色を変更')
        self._bg_color_btn.clicked.connect(self._on_editor_bg_changed)
        self._refresh_bg_btn()
        flow.addWidget(self._bg_color_btn)

        return panel

    def _install_shortcuts(self) -> None:
        """キーボードショートカットを登録する。

        他プラグインのタブと同じウィンドウ内に共存するため、ショートカットは
        このウィジェット配下にフォーカスがある場合のみ発火するよう限定する。
        """

        def add_shortcut(seq: str, slot: Callable[[], None]) -> None:
            """このウィジェット配下にフォーカスがある場合のみ有効なショートカットを登録する。"""
            shortcut = QtGui.QShortcut(QtGui.QKeySequence(seq), self)
            shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)

        add_shortcut('Ctrl+Z', self._undo)
        add_shortcut('Ctrl+Y', self._redo)
        add_shortcut('Ctrl+Shift+Z', self._redo)
        add_shortcut('Ctrl+T', lambda: self._on_add_tab())
        add_shortcut(
            'Ctrl+W',
            lambda: self._close_tab(self._current_tab_id()) if self._current_tab_id() else None,
        )
        add_shortcut('Ctrl+1', lambda: self._apply_heading(1))
        add_shortcut('Ctrl+2', lambda: self._apply_heading(2))
        add_shortcut('Ctrl+3', lambda: self._apply_heading(3))
        add_shortcut('Ctrl+B', lambda: self._apply_inline('**'))
        add_shortcut('Ctrl+I', lambda: self._apply_inline('*'))
        add_shortcut('Ctrl+U', lambda: self._apply_inline('__'))
        add_shortcut('Ctrl+Shift+C', self._copy_current_tab_to_clipboard)
        add_shortcut('Ctrl+P', lambda: self._preview_btn.toggle())
        add_shortcut('Ctrl+\\', lambda: self._dual_pane_btn.toggle())

    def _show_file_menu(self) -> None:
        """ファイル操作(新規作成・開く・名前を付けて保存・エクスポート・インポート)をまとめたメニューを表示する。"""
        menu = QtWidgets.QMenu(self)
        menu.addAction('タブ内容をコピー\tCtrl+Shift+C', self._copy_current_tab_to_clipboard)
        menu.addSeparator()
        menu.addAction('新規作成', self._new_file)
        menu.addAction('開く...', self._open_file)
        menu.addAction('名前を付けて保存...', self._save_as)
        menu.addSeparator()
        menu.addAction('タブ内容をエクスポート...', self._export_dialog)
        menu.addAction('ファイルからインポート...', self._import_files)
        btn = self._file_btn
        menu.exec(btn.mapToGlobal(QtCore.QPoint(0, btn.height())))

    # ── Editor helpers ────────────────────────────────────────────────────────

    def _editor_stylesheet(self) -> str:
        """現在のフォント・背景色設定に応じたエディタ用スタイルシートを返す。

        背景色・フォントはユーザー設定（ドキュメントに保存される）で変わるため、アプリ全体の
        スタイルシートではなくエディタごとに設定する。文字色・選択色は本体テーマの入力欄に合わせ、
        指定フォントに無い文字（日本語など）は本体のフォントで表示する。
        """
        return (
            'QPlainTextEdit {'
            f'  background-color: {self._editor_bg_color};'
            '  border: none;'
            f'  color: {TEXT};'
            f'  font-family: "{self._editor_font_family}", {FONT_FAMILY};'
            '  font-size: 13px;'
            '  padding: 8px;'
            f'  selection-background-color: {ACCENT};'
            f'  selection-color: {ACCENT_TEXT};'
            '}'
        )

    def _apply_editor_style(self) -> None:
        """全タブのエディタ（右ペインを含む）にスタイルシートを反映する。"""
        ss = self._editor_stylesheet()
        for info in self._tabs.values():
            info['editor'].setStyleSheet(ss)
        if hasattr(self, '_secondary_pane'):
            self._secondary_pane.update_stylesheet(ss)

    def _on_editor_font_changed(self, font: QtGui.QFont) -> None:
        """フォントコンボボックスでの選択変更を受けてエディタのフォントを更新する。"""
        self._editor_font_family = font.family()
        self._apply_editor_style()
        self._mark_dirty()

    def _on_editor_bg_changed(self) -> None:
        """カラーダイアログでエディタ背景色を選択し、有効な色なら反映する。"""
        color = QtWidgets.QColorDialog.getColor(
            QtGui.QColor(self._editor_bg_color), self, 'エディタ背景色を選択'
        )
        if color.isValid():
            self._editor_bg_color = color.name()
            self._apply_editor_style()
            self._refresh_bg_btn()
            self._mark_dirty()

    def _refresh_bg_btn(self) -> None:
        """背景色選択ボタンの見た目を現在の背景色に合わせて更新する。

        ボタン自体を選択中の色で塗るため（色見本）、このボタンだけは単体にスタイルシートを設定する。
        """
        self._bg_color_btn.setStyleSheet(
            f'QPushButton {{ background-color: {self._editor_bg_color};'
            f'  border: 2px solid {BORDER}; border-radius: 0px; padding: 0px; }}'
            f'QPushButton:hover {{ border-color: {BORDER_HOVER}; }}'
        )

    def _make_editor(self, content: str = '', *, attach_highlighter: bool = True) -> MemoEditor:
        """初期テキスト・画像貼り付けハンドラを設定した新規エディタを生成する。

        Args:
            content: エディタの初期テキスト。
            attach_highlighter: Falseの場合、構文ハイライタの生成を後回しにする。
                ハイライタのアタッチはドキュメント全体を即座に再ハイライトするため、
                内容量に比例して時間がかかる。`_load_from_data`で多数のメモを一括
                復元する際、まだ表示されていないタブの起動コストを抑えるために使い、
                実際にそのタブが開かれたタイミングで`_attach_highlighter`により
                遅延生成する。
        """
        editor = MemoEditor()
        editor.setStyleSheet(self._editor_stylesheet())
        editor.setPlainText(content)
        editor.textChanged.connect(self._mark_dirty)
        editor.textChanged.connect(self._schedule_preview_refresh)
        editor.document().setUndoRedoEnabled(False)
        if attach_highlighter:
            self._attach_highlighter(editor)
        editor._image_paste_handler = self._insert_image_paste
        editor._glossary_lookup_handler = self._lookup_glossary_term
        editor.setAcceptDrops(True)
        return editor

    def _attach_highlighter(self, editor: MemoEditor) -> None:
        """エディタに構文ハイライタをアタッチし、用語集を反映する（既にあれば何もしない）。

        アタッチ時にドキュメント全体を再ハイライトするため、内容量に応じて時間がかかりうる。
        """
        if editor._highlighter is not None:
            return
        editor._highlighter = GraphMemoHighlighter(editor.document())
        editor._highlighter.set_glossary_terms(self._glossary_term_list())

    # ── Snippets ──────────────────────────────────────────────────────────────

    def _show_snippet_menu(self) -> None:
        """スニペット一覧をグループ分けしたメニューとして表示する。"""
        menu = QtWidgets.QMenu(self)
        if self._snippets:
            groups: dict[str, list[tuple[int, dict[str, str]]]] = {}
            order: list[str] = []
            for i, s in enumerate(self._snippets):
                g = s.get('group') or 'デフォルト'
                if g not in groups:
                    groups[g] = []
                    order.append(g)
                groups[g].append((i, s))

            def add_snippet_actions(
                target_menu: QtWidgets.QMenu, entries: list[tuple[int, dict[str, str]]]
            ) -> None:
                """スニペット候補をメニューにアクションとして追加する。"""
                for i, s in entries:
                    act = target_menu.addAction(s['name'] or '(名前なし)')
                    act.triggered.connect(lambda checked=False, idx=i: self._insert_snippet(idx))

            for g in order:
                add_snippet_actions(menu.addMenu(g), groups[g])
            menu.addSeparator()
        manage_act = menu.addAction('スニペット管理...')
        manage_act.triggered.connect(self._open_snippet_manager)
        menu.addSeparator()
        menu.addAction('用語集...', self._open_glossary_manager)
        btn = self._snippet_btn
        menu.exec(btn.mapToGlobal(QtCore.QPoint(0, btn.height())))

    def _insert_snippet(self, idx: int) -> None:
        """`idx` 番目のスニペットの内容を現在のエディタに挿入する。"""
        if idx < 0 or idx >= len(self._snippets):
            return
        ed = self._current_editor()
        if not ed:
            return
        cursor = ed.textCursor()
        cursor.insertText(self._snippets[idx]['content'])
        ed.setTextCursor(cursor)

    def _open_snippet_manager(self) -> None:
        """スニペット管理ダイアログを開き、編集結果を保存する。"""
        dlg = SnippetManagerDialog(self._snippets, self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self._snippets = dlg.get_snippets()
            self._mark_dirty()
            self._log(f'スニペット保存: {len(self._snippets)} 件')

    # ── Glossary ──────────────────────────────────────────────────────────────

    def _open_glossary_manager(self) -> None:
        """用語集の管理ダイアログを開き、編集結果を全タブのエディタへ反映する。"""
        dlg = GlossaryManagerDialog(self._glossary, self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self._glossary = dlg.get_glossary()
            self._refresh_glossary_highlighting()
            self._mark_dirty()
            self._log(f'用語集を更新: {len(self._glossary)} 件')

    def _glossary_term_list(self) -> list[str]:
        """用語集に登録済みの用語名の一覧を返す。"""
        return [g['term'] for g in self._glossary if g.get('term')]

    def _refresh_glossary_highlighting(self) -> None:
        """現在開いている全タブのハイライタへ、最新の用語一覧を反映する。"""
        terms = self._glossary_term_list()
        for info in self._tabs.values():
            hl = getattr(info['editor'], '_highlighter', None)
            if hl:
                hl.set_glossary_terms(terms)

    def _lookup_glossary_term(self, block_text: str, offset: int) -> tuple[str, str] | None:
        """指定行テキストの指定位置に用語集の用語が重なっていれば `(用語, 説明)` を返す。

        Args:
            block_text: 判定対象の行(ブロック)のプレーンテキスト。
            offset: 行内でのカーソル位置（文字オフセット）。

        Returns:
            該当する用語が無い場合はNone。
        """
        for entry in self._glossary:
            term = entry.get('term', '')
            if not term:
                continue
            start = 0
            while True:
                idx = block_text.find(term, start)
                if idx == -1:
                    break
                if idx <= offset < idx + len(term):
                    return term, entry.get('description', '')
                start = idx + 1
        return None

    # ── Preview ───────────────────────────────────────────────────────────────

    def _make_preview_browser(self) -> QtWidgets.QTextBrowser:
        """Markdownプレビュー表示用の `QTextBrowser` を生成する。"""
        browser = QtWidgets.QTextBrowser()
        browser.setOpenLinks(False)
        browser.anchorClicked.connect(self._on_preview_link_clicked)
        return browser

    def _on_preview_link_clicked(self, url: QtCore.QUrl) -> None:
        """プレビュー内のリンククリックを既定の外部ブラウザで開く。"""
        QtGui.QDesktopServices.openUrl(url)

    def _toggle_preview(self, enabled: bool) -> None:
        """プレビュー表示の有効/無効を切り替える（2画面モードとは排他）。"""
        self._preview_mode = enabled
        if enabled and self._dual_pane_mode:
            self._dual_pane_btn.blockSignals(True)
            self._dual_pane_btn.setChecked(False)
            self._dual_pane_btn.blockSignals(False)
            self._dual_pane_mode = False
        self._right_pane_stack.setVisible(enabled or self._dual_pane_mode)
        if enabled:
            self._right_pane_stack.setCurrentWidget(self._preview_browser)
        if enabled:
            total = self._editor_preview_splitter.width()
            self._editor_preview_splitter.setSizes([total // 2, total // 2])
            self._refresh_preview()

    def _toggle_dual_pane(self, enabled: bool) -> None:
        """2画面モードの有効/無効を切り替える（プレビュー表示とは排他）。"""
        self._dual_pane_mode = enabled
        if enabled and self._preview_mode:
            self._preview_btn.blockSignals(True)
            self._preview_btn.setChecked(False)
            self._preview_btn.blockSignals(False)
            self._preview_mode = False
        self._right_pane_stack.setVisible(enabled or self._preview_mode)
        if enabled:
            self._right_pane_stack.setCurrentWidget(self._secondary_pane)
            total = self._editor_preview_splitter.width()
            self._editor_preview_splitter.setSizes([total // 2, total // 2])

    def _schedule_preview_refresh(self) -> None:
        """プレビュー表示中であれば、デバウンス用タイマーを起動して更新を予約する。"""
        if self._preview_mode:
            self._preview_timer.start()

    def _refresh_preview(self) -> None:
        """現在のタブの内容をMarkdownとしてレンダリングし、プレビューに反映する。"""
        if not self._preview_mode:
            return
        ed = self._current_editor()
        tab_id = self._current_tab_id()
        text = ed.toPlainText() if ed else ''
        images = self._tabs.get(tab_id, {}).get('images', {}) if tab_id else {}
        self._preview_browser.setHtml(render_to_html(text, images))

    # ── Persistence ───────────────────────────────────────────────────────────

    def _build_save_data(self) -> dict[str, Any]:
        """保存用のデータ構造を構築する。

        Returns:
            groups・tabs・connections・node_positions などのキーを持つ辞書。
            `models.Document.from_dict`にそのまま渡せる。
        """
        groups_data = []
        tabs_data = []
        for group_id in self._editor_area._group_order:
            group = self._editor_area.get_group(group_id)
            if group is None:
                continue
            groups_data.append({'id': group_id, 'name': group._name})
            for tab_id in group._tab_ids:
                info = self._tabs.get(tab_id)
                if info is None:
                    continue
                content = info['editor'].toPlainText()
                used_ids = set(_IMAGE_MARKER_RE.findall(content))
                images = {k: v for k, v in info.get('images', {}).items() if k in used_ids}
                info['images'] = images
                tabs_data.append(
                    {
                        'id': tab_id,
                        'name': info['name'],
                        'content': content,
                        'group_id': group_id,
                        'images': images,
                    }
                )
        return {
            'groups': groups_data,
            'tabs': tabs_data,
            'connections': self._node_scene.get_connections(),
            'node_positions': self._node_scene.get_positions(),
            'junctions': self._node_scene.get_junction_data(),
            'text_nodes': self._node_scene.get_text_node_data(),
            'editor_font': self._editor_font_family,
            'editor_bg': self._editor_bg_color,
            'snippets': self._snippets,
            'glossary': self._glossary,
            'group_colors': self._group_colors,
            'node_layout': self._node_layout,
        }

    def _save_now(self, force: bool = False) -> None:
        """変更があれば、現在の状態を保存する。

        「名前を付けて保存」または「開く」で保存先ファイルを指定するまで(`_current_file_path`が
        未設定の間)は、自動保存は何も書き込まない。ユーザーがまだ保存を意図していない
        新規作成分を、断りなくプラグイン既定の保存先へ書き込んでしまわないようにするため
        （保存先を指定していない間の編集内容はセッション内のみで、アプリを閉じると失われる）。

        Args:
            force: Trueの場合、未変更(`_dirty`がFalse)でも保存する。「名前を付けて保存」で
                保存先を切り替えた直後など、内容は変わっていなくても新しい保存先へ
                書き出したい場合に使う。
        """
        if self._current_file_path is None:
            return
        if not self._dirty and not force:
            return
        document = Document.from_dict(self._build_save_data())
        export_document_to_file(document, self._current_file_path)
        self._dirty = False
        ts = datetime.datetime.now().strftime('%H:%M:%S')
        self._status_lbl.setText(f'{self._status_file_prefix()}保存済 {ts}')

    def _load_from_data(self, data: dict[str, Any]) -> None:
        """保存データ(dict)からタブ・グループ・ノード等の状態を復元する。

        Args:
            data: `_build_save_data`で構築された、またはそれと互換のdict。
        """
        for timer in self._debounce_timers.values():
            timer.stop()
        self._debounce_timers.clear()
        self._undo_stacks.clear()

        for tab_id in list(self._tabs.keys()):
            self._node_scene.remove_node(tab_id)
        self._node_scene.clear_junctions()
        self._node_scene.clear_text_nodes()
        self._tabs.clear()

        self._editor_area.clear_all()
        self._group_colors = dict(data.get('group_colors', {}))

        positions = data.get('node_positions', {})

        group_map: dict[str, TabGroupWidget] = {}
        for g_data in data.get('groups', []):
            gid = g_data['id']
            group = self._editor_area.add_group(gid, g_data['name'])
            group_map[gid] = group

        if not group_map:
            default_gid = str(uuid.uuid4())
            group = self._editor_area.add_group(default_gid, 'グループ 1')
            group_map[default_gid] = group

        default_gid = next(iter(group_map))

        for tab_data in data.get('tabs', []):
            tab_id = tab_data['id']
            name = tab_data['name']
            content = tab_data.get('content', '')
            gid = tab_data.get('group_id', default_gid)
            pos_raw = positions.get(tab_id)
            pos = QtCore.QPointF(*pos_raw) if pos_raw else None

            group = group_map.get(gid) or next(iter(group_map.values()))
            # 表示されていないタブのハイライタ生成（内容量に比例して重い）を後回しにし、
            # 実際に開かれたタイミングで`_on_tab_activated`が`_attach_highlighter`する。
            # 最初にアクティブになるタブだけは、この後で明示的にアタッチする。
            editor = self._make_editor(content, attach_highlighter=False)
            editor._tab_id = tab_id
            group.add_tab(tab_id, name, editor, activate=False)
            self._tabs[tab_id] = {
                'name': name,
                'editor': editor,
                'group_id': gid,
                'images': dict(tab_data.get('images', {})),
            }
            color = self._get_or_assign_group_color(gid)
            self._node_scene.add_node(tab_id, name, pos, group_color=color)
            self._setup_undo(tab_id, editor, content)

        # 中継点(junction)を復元する
        for j_data in data.get('junctions', []):
            self._node_scene.add_junction(j_data['id'], QtCore.QPointF(j_data['x'], j_data['y']))

        # テキストノードを復元する
        for tn in data.get('text_nodes', []):
            self._node_scene.add_text_node(
                tn['id'],
                tn.get('title', 'テキスト'),
                tn.get('content', ''),
                QtCore.QPointF(tn.get('x', 0), tn.get('y', 0)),
                tn.get('body_h', TextContentNode._BODY_H_DEFAULT),
            )

        # 接続(connection)を復元する
        node_map = {
            item.tab_id: item for item in self._node_scene.items() if isinstance(item, NodeItem)
        }
        junction_map = {
            item.junction_id: item
            for item in self._node_scene.items()
            if isinstance(item, JunctionItem)
        }
        text_node_map = {
            item.node_id: item
            for item in self._node_scene.items()
            if isinstance(item, TextContentNode)
        }
        for conn in data.get('connections', []):
            src = (
                node_map.get(conn['from'])
                or junction_map.get(conn['from'])
                or text_node_map.get(conn['from'])
            )
            dst = (
                node_map.get(conn['to'])
                or junction_map.get(conn['to'])
                or text_node_map.get(conn['to'])
            )
            if src and dst:
                self._node_scene._add_edge(
                    src, dst, conn.get('pins'), conn.get('label'), conn.get('label_offset')
                )

        if not self._tabs:
            self._add_tab('メモ 1')

        # 読込後、最初のグループ・タブをアクティブにする（add_tab中は信号をブロックしていたため）
        if self._editor_area._group_order:
            first_gid = self._editor_area._group_order[0]
            self._editor_area._set_active_group(first_gid)
            first_group = self._editor_area.get_group(first_gid)
            if first_group and first_group._tab_ids:
                first_tab_id = first_group._tab_ids[0]
                first_group.set_current_tab(first_tab_id)
                # タブ追加時に信号をブロックしていたため`tab_activated`が発火せず
                # `_on_tab_activated`経由のハイライタ遅延生成が効かない。最初に見える
                # タブだけは、ここで明示的にハイライタをアタッチしておく。
                first_info = self._tabs.get(first_tab_id)
                if first_info is not None:
                    self._attach_highlighter(first_info['editor'])

        # スニペットを復元する
        self._snippets = data.get('snippets', [])
        for s in self._snippets:
            s.setdefault('group', 'デフォルト')

        # 用語集を復元する(タブのエディタは生成済みのため、ハイライトを再適用する)
        self._glossary = data.get('glossary', [])
        self._refresh_glossary_highlighting()

        # ノードレイアウトを復元する
        node_layout = data.get('node_layout', 'horizontal')
        self._node_layout = node_layout
        self._node_scene.set_port_orientation(node_layout)
        if hasattr(self, '_node_layout_btn'):
            self._node_layout_btn.blockSignals(True)
            self._node_layout_btn.setChecked(node_layout == 'vertical')
            self._node_layout_btn.setText('⬍ 上下' if node_layout == 'vertical' else '⬌ 左右')
            self._node_layout_btn.blockSignals(False)

        # エディタの見た目を復元する
        # (古い保存データの`ui_theme`は廃止したため読まない。`editor_bg`は旧テーマの既定値なら
        # 本体に合わせた既定値に置き換える)
        font = data.get('editor_font', 'Consolas')
        bg = resolve_editor_bg(data.get('editor_bg'))
        self._editor_font_family = font
        self._editor_bg_color = bg
        self._apply_editor_style()
        if hasattr(self, '_font_combo'):
            self._font_combo.blockSignals(True)
            self._font_combo.setCurrentFont(QtGui.QFont(font))
            self._font_combo.blockSignals(False)
        if hasattr(self, '_bg_color_btn'):
            self._refresh_bg_btn()

        self._dirty = False
        self._status_lbl.setText(f'{self._status_file_prefix()}読込済')
        self._update_file_button_tooltip()
        QtCore.QTimer.singleShot(0, self._fit_nodes)
        QtCore.QTimer.singleShot(0, self._init_node_undo)

    # ── File management (新規作成・開く・名前を付けて保存) ────────────────────

    def _update_file_button_tooltip(self) -> None:
        """「ファイル」ボタンのツールチップに、現在開いているファイルのフルパスを表示する。"""
        base = '新規作成・開く・名前を付けて保存・エクスポート・インポート'
        if self._current_file_path is not None:
            self._file_btn.setToolTip(f'{base}\n現在のファイル: {self._current_file_path}')
        else:
            self._file_btn.setToolTip(f'{base}\n(保存先未指定・自動保存されません)')

    def _new_file(self) -> None:
        """新規のドキュメントを作成する。

        「名前を付けて保存」または「開く」で保存先を指定するまでは自動保存されない
        （セッション内のみの編集となり、アプリを閉じると失われる）。

        エディタのフォント・背景色は、現在の設定を引き継ぐ(見た目の好みは
        「新規作成」で失われない方が自然なため)。
        """
        self._flush_pending_save()
        self._current_file_path = None
        self._load_from_data(
            {
                'editor_font': self._editor_font_family,
                'editor_bg': self._editor_bg_color,
            }
        )
        self._mark_dirty()
        self._log('新規作成しました')

    def _open_file(self) -> None:
        """ファイル選択ダイアログでシナリオエディタのJSONファイルを開く。

        開いた以降は、このファイルが自動保存先になる(他のedge_managerプラグインとは異なり、
        memoTool由来の「ファイルを開く」ワークフローを使いたい場合の入口)。
        """
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, 'シナリオエディタを開く', '', 'JSON (*.json)'
        )
        if not path:
            return
        try:
            document = import_document_from_file(Path(path))
        except ValueError as error:
            QtWidgets.QMessageBox.warning(self, '読込エラー', str(error))
            return
        self._flush_pending_save()
        self._current_file_path = Path(path)
        self._load_from_data(document.to_dict())
        self._dirty = False
        self._log(f'読込: {self._current_file_path.name}')

    def _save_as(self) -> None:
        """名前を付けて保存ダイアログを表示し、選択したファイルへ保存する。

        以降はこのファイルが自動保存先になる。
        """
        default_name = self._current_file_path.name if self._current_file_path else 'graph_memo.json'
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, '名前を付けて保存', default_name, 'JSON (*.json)'
        )
        if not path:
            return
        if not path.lower().endswith('.json'):
            path += '.json'
        self._current_file_path = Path(path)
        self._update_file_button_tooltip()
        self._save_now(force=True)
        self._log(f'保存: {self._current_file_path.name}')

    def _flush_pending_save(self) -> None:
        """デバウンス中の自動保存があれば即座に確定する(保存先を切り替える前に呼ぶ)。"""
        if self._autosave_timer.isActive():
            self._autosave_timer.stop()
            self._save_now()

    # ── Dirty tracking / status ──────────────────────────────────────────────

    def _status_file_prefix(self) -> str:
        """ステータス表示に付ける、現在開いているファイル名の接頭辞(未設定なら空文字)。"""
        return f'{self._current_file_path.name} ' if self._current_file_path else ''

    def _mark_dirty(self) -> None:
        """未保存状態フラグを立て、自動保存タイマーを(再)起動する。"""
        self._dirty = True
        self._status_lbl.setText(f'{self._status_file_prefix()}未保存 *')
        self._autosave_timer.start()

    def _log(self, message: str) -> None:
        """直近の操作内容をステータスラベルに表示する。"""
        self._status_lbl.setText(message)
