# EdgeManager プラグイン開発ガイド

EdgeManager のプラグインを、本体のソースコードを読まずに実装するためのリファレンス。
本体の仕様・公開API・制約・作法を、このファイル1つにまとめている。

- 対象読者: プラグインを作る開発者と、その実装を依頼されるAI
- 対象の本体: EdgeManager 0.1.0
- サンプルコードは、すべて実際の本体で読み込み・動作を確認したもの

---

## 0. このガイドの使い方

### 0.1 AIに実装を依頼する場合

このファイルを丸ごとAIに渡し、次のように依頼する。

```text
添付の「EdgeManager プラグイン開発ガイド」に従って、EdgeManager のプラグインを作成してください。

- プラグインID（フォルダ名）: <例: quick_phrase>
- タブの表示名: <例: 定型文>
- 作りたい機能: <箇条書きで>
- 保存したいデータ: <あれば>

実装後、ガイドの「16. 実装後のチェックリスト」をすべて確認し、満たしていない項目があれば直してください。
```

### 0.2 AIが必ず守るルール（要約）

詳細は各章を参照。迷ったときはこの一覧を優先する。

**必ずすること**

1. プラグインフォルダの直下に `plugin_widget.py` を置き、その中に `EdgeManagerPlugin` を継承したクラスを **1つだけ** 定義する（[4章](#4-読み込みの仕組み)）。
2. ファイルを複数に分けるときは、フォルダ直下に `__init__.py` を置き、フォルダ内のファイル同士は **相対import**（`from .models import X`）で参照する。
3. 本体の機能は `main.core` と `main.ui` の **パッケージから** importする（`main.core.plugin` のような個別モジュールは使わない）。
4. コンストラクタは `def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:` とし、最初に `super().__init__(data_dir, parent)` を呼ぶ。
5. データは `self.data_dir` の中にだけ保存する。JSONは `read_json_*` / `write_json_*` を使う（[7章](#7-データの保存)）。
6. 遅延保存（自動保存タイマー等）をするなら `flush_pending_changes()` をオーバーライドして即座に保存する。
7. ダイアログ・メッセージボックス・メニューには必ず親ウィジェット（`self` など）を渡す（[9章](#9-パネルの性質ダイアログキーボード)）。
8. Python 3.9 で動く書き方にする。全ファイルの先頭に `from __future__ import annotations` を書く（[2章](#2-動作環境と前提)）。

**してはいけないこと**

1. `QApplication` 全体の設定（`setStyleSheet` / `setStyle` / `setFont` / `setPalette`）を変更する。
2. `STYLESHEET` に `QPushButton { ... }` のような、自プラグインに限定していないセレクタを書く（[8.4節](#84-stylesheet-の書き方)）。
3. モジュールのトップレベル（import時に実行される場所）で、スレッド開始・シグナル接続・ファイル書き込みなどの副作用を起こす。
4. 本体が使っているキー（Esc / Ctrl+Shift+P / Ctrl+1〜9）に `QShortcut` を割り当てる。
5. デーモンでないスレッドや、実行中のまま破棄されうる `QThread` を使う。
6. このガイドに書かれていない本体の内部（トレイ・パネル・タブのクラスなど）を推測して使う。

---

## 1. EdgeManager の概要

EdgeManager は、Windows のタスクトレイに常駐する PySide6 製のアプリ。マウスカーソルをモニターの端（上・左・右のうちユーザーが選んだ1つ）に運ぶとパネルがスライドして現れ、カーソルが外れると隠れる。

パネルの中身はタブになっていて、**有効化されたプラグイン1つが1タブ** になる。本体はプラグインのクラスを生成してタブに入れるだけで、タブの中身はプラグインが自由に作る。本体のコードを変更せずにプラグインを追加できる。

```
┌──────────────────────────────── モニター上端 ─┐
│ [メモ] [備忘録] [定型文]                    📌 │ ← タブ名は DISPLAY_NAME。📌（ピン留め）は本体が置く
│ ┌──────────────────────────────────────────┐ │
│ │                                          │ │
│ │   プラグインのウィジェット（自由に作る）   │ │
│ │                                          │ │
│ └──────────────────────────────────────────┘ │
├══════════════════════════════════════════════┤ ← サイズ変更つまみ（本体）
```

ユーザーはトレイアイコンの右クリックメニューで操作する。

| メニュー | 内容 |
| --- | --- |
| プラグイン → 各プラグインの表示名（チェック項目） | プラグインの有効化・無効化 |
| プラグイン → 再読み込み | プラグインのファイルを読み直す（アプリの再起動は不要） |
| Option → 追加のプラグインフォルダ → フォルダを追加... | プラグインの読み込み先フォルダを追加する |
| Option → 追加のプラグインフォルダ → (フォルダ) → 登録を解除 | 追加したフォルダの登録を外す |
| 表示位置 | パネルを出す端（上・左・右） |

---

## 2. 動作環境と前提

| 項目 | 内容 |
| --- | --- |
| OS | Windows 10 / 11 |
| Python | **3.9**（社内の実行環境は 3.9.7。`pythonw.exe` で起動される） |
| GUI | **PySide6 6.5**（社内の実行環境は 6.5.3） |
| 使えるライブラリ | Python 標準ライブラリ、PySide6、本体の公開API（[11章](#11-本体の公開api一覧)）。pip で追加するパッケージは使えない前提で作る |
| 文字コード | ソースもデータも UTF-8 |
| UIの言語 | 日本語（本体・同梱プラグインに合わせる） |

本体は将来 exe 化して配布することも想定している。その場合に使えるモジュールは同梱物次第になるため、使うモジュールは標準ライブラリと PySide6 の `QtCore` / `QtGui` / `QtWidgets` を基本にする。

### 2.1 Python 3.9 で使えない書き方

全ファイルの先頭に `from __future__ import annotations` を書けば、**型アノテーションの中では** `int | None` や `list[str]` を使える。ただし次は 3.9 では動かない。

| 使えないもの | 代わりに |
| --- | --- |
| `match` 文 | `if` / `elif` |
| 実行時に評価される場所での `X \| Y`（型エイリアス、`isinstance(x, int \| str)`、`cast()` の引数など） | `Optional[X]` / `Union[X, Y]`、`isinstance(x, (int, str))` |
| `@dataclass(slots=True)` / `@dataclass(kw_only=True)` | 使わない |
| `zip(..., strict=True)` | 長さを自分で確認する |
| `typing.TypeAlias` / `ParamSpec` / `Self` など 3.10 以降の typing | 使わない |
| 括弧で囲んだ複数の `with`（`with (open(a) as f, open(b) as g):`） | `with` を入れ子にする |

### 2.2 PySide6 の書き方

- 列挙値は完全な名前で書く（`Qt.AlignmentFlag.AlignCenter`、`QMessageBox.StandardButton.Yes`）。
- `exec_()` ではなく `exec()` を使う。
- `QAction` は `PySide6.QtGui` にある。
- Qt の仮想メソッドのオーバーライド（`showEvent` など）は Qt の名前のまま書く。

---

## 3. クイックスタート

### 3.1 最小のプラグイン

フォルダを1つ作り、`plugin_widget.py` を置くだけで動く。

```
hello/
└── plugin_widget.py
```

```python
"""最小構成のサンプルプラグイン。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from main.core import EdgeManagerPlugin


class HelloPlugin(EdgeManagerPlugin):
    """「Hello」タブに挨拶文を表示するだけのプラグイン。"""

    DISPLAY_NAME = "Hello"
    ORDER_PRIORITY = 900

    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(data_dir, parent)
        label = QLabel("Hello, Edge Manager!")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.addWidget(label)
```

### 3.2 配置して有効化する

1. 次のどちらかの方法で配置する。
   - **既定の置き場に置く**: `%APPDATA%\EdgeManager\plugins\hello\plugin_widget.py` となるようにコピーする。
   - **1ファイル版を置く**: `%APPDATA%\EdgeManager\plugins\hello.emplugin` をコピーする。
   - **任意の場所に置く**: 例えば `D:\my_plugins\hello\plugin_widget.py` に置き、トレイの「Option → 追加のプラグインフォルダ → フォルダを追加...」で **親フォルダ** `D:\my_plugins` を選ぶ。
2. トレイの「プラグイン → 再読み込み」を押す（起動前に置いた場合は不要）。
3. トレイの「プラグイン」に「Hello」が出るので、チェックを入れて有効化する。
4. カーソルを画面端に運ぶと、パネルに「Hello」タブが表示される。

---

## 4. 読み込みの仕組み

### 4.1 フォルダ構成のルール

```
<探索フォルダ>/                ← 本体が探索するフォルダ（4.3節）
├── hello/                     ← 直下のサブフォルダ1つ = プラグイン1つ。フォルダ名がプラグインID
│   └── plugin_widget.py       ← ファイル名は固定。これが無いフォルダは黙って無視される
├── packed_sample.emplugin     ← 配布用の単一ファイル。ファイル名（拡張子を除く）がプラグインID
└── quick_phrase/
    ├── __init__.py            ← ファイルを分けるなら必須（中身は docstring だけでよい）
    ├── plugin_widget.py
    ├── models.py
    └── ...
```

- 探索するのは探索フォルダの **直下のサブフォルダと `.emplugin` ファイルだけ**。さらに深い階層は探索しない。
- それ以外のファイルは無視される。
- 項目は名前順に読み込まれる。同じIDが複数ある場合は後から読み込んだものが優先される。

### 4.2 プラグインID

**フォルダ名、または `.emplugin` の拡張子を除いたファイル名がプラグインID** になる。本体はプラグインIDで次のものを管理する。

- データの保存先フォルダ（`%APPDATA%\EdgeManager\plugins\<プラグインID>\`）
- 有効・無効の状態
- タブの並び順、最後に開いていたタブ

そのため次の点に注意する。

- フォルダ名を変えると別のプラグイン扱いになり、保存データも有効状態も引き継がれない。
- フォルダ名は **半角英小文字・数字・`_` のスネークケース**（例: `quick_phrase`）にする。`.`・空白・日本語は使わない。
- 同じプラグインIDのフォルダが複数の探索フォルダにある場合は、後から探索した方が使われる（4.3節の順序）。

### 4.3 探索するフォルダ

次の順に探索する。

1. `%APPDATA%\EdgeManager\plugins\`（Windows 以外では `~/.edgemanager/plugins/`）
2. トレイの「追加のプラグインフォルダ」で登録したフォルダ（登録した順）

- 登録するのはプラグインを入れた **親フォルダ**。`plugin_widget.py` があるフォルダそのものを選ぶと、本体が案内を出して登録を断る。
- 登録したフォルダが読めない（ネットワークに繋がらない等）場合は、そのフォルダを空として扱い、失敗を通知する。その間もプラグインの有効状態は保持される。
- `.emplugin` は選択するのではなく、既定の置き場か登録済みの探索フォルダへ配置する。

### 4.4 モジュールとしての読み込まれ方

- `plugin_widget.py` はファイルパスから直接importされ、モジュール名は `edge_manager_plugin__<プラグインID>.plugin_widget` になる。
- フォルダに `__init__.py` があれば、先にそのフォルダがパッケージ `edge_manager_plugin__<プラグインID>` として登録される（`__init__.py` もこのとき実行される）。
- **`sys.path` は変更されない**。そのため:
  - フォルダ内の他のファイルは `from .models import X` のように **相対import** で参照する。これには `__init__.py` が必要（無いと読み込みに失敗する）。
  - `import models` や `from models import X` のような絶対importは使えない（別の同名モジュールを読んでしまうこともある）。
  - `plugin_widget.py` 1ファイルだけのプラグインなら `__init__.py` は不要。
- 各モジュールの `__name__` は `edge_manager_plugin__<プラグインID>.<ファイル名>` になる。ロガー名もこれになる（[10章](#10-ログとエラー)）。
- `__file__` は正しく設定される。プラグインに同梱した画像などは `Path(__file__).resolve().parent / "icons" / "add.svg"` のように参照できる。ただしプラグインのフォルダには書き込まない（読み取り専用の共有フォルダに置かれることがある）。
- `.emplugin` はプロセス専用の一時領域へ展開してから同じ仕組みで読み込まれるため、相対importや `__file__` を使う既存コードを変更する必要はない。一時領域は終了時に削除される。

### 4.5 プラグインクラスの見つけ方

本体は `plugin_widget.py` のモジュール内（importで持ち込んだ名前も含む）から、`EdgeManagerPlugin` のサブクラスを探す。複数ある場合は継承の最も深いクラスを選ぶ。

- `plugin_widget.py` にはプラグインクラスを **1つだけ** 定義する。
- 他の `EdgeManagerPlugin` サブクラスを `plugin_widget.py` にimportしない。
- クラス名は自由（慣例は `<機能名>Plugin`）。

### 4.6 読み込み・生成に失敗したとき

失敗したプラグインだけがスキップされ、本体や他のプラグインは動き続ける。

| 失敗の種類 | 本体の挙動 |
| --- | --- |
| import時の例外（構文エラー、`ImportError`、トップレベルのコードの例外） | ログに記録し、トレイに「次のプラグインを読み込めませんでした: <プラグインID>」と通知する |
| プラグインクラスが見つからない | 同上 |
| コンストラクタで例外 | ログに記録し、タブを作らない。トレイに表示名で通知する |
| `STYLESHEET` の波括弧の対応の誤り | 警告をログに記録し、そのプラグインの `STYLESHEET` だけ適用しない（通知はしない） |
| `flush_pending_changes()` で例外 | ログに記録し、他のプラグインの処理を続ける |
| スロット等で捕捉されなかった例外 | ログに記録する（アプリは動き続ける） |

### 4.7 再読み込み

トレイの「プラグイン → 再読み込み」を押すと、本体は次を行う。

1. 表示中の全プラグインの `flush_pending_changes()` を呼び、ウィジェットを破棄する。
2. 各プラグインのモジュールを `sys.modules` から取り除き、ファイルから読み直す。
3. 有効なプラグインのウィジェットを作り直す。

コードを直したら、アプリを再起動せずに再読み込みで反映できる。その代わり、モジュールのトップレベルのコードは再読み込みのたびに実行し直される。トップレベルでスレッドを開始したりアプリ全体のシグナルに接続したりすると、古いものが残ったまま増えていく。**そうした処理はすべてウィジェットのコンストラクタで行い、ウィジェットに所有させる**（[6.3節](#63-破棄と後片付け)）。

---

## 5. EdgeManagerPlugin リファレンス

```python
from main.core import EdgeManagerPlugin
```

`EdgeManagerPlugin` は `QWidget` のサブクラスで、本体での定義は次と同等。

```python
class EdgeManagerPlugin(QWidget):
    DISPLAY_NAME: str = "プラグイン"
    VERSION: str = "0.0.0"
    ORDER_PRIORITY: int = 999
    STYLESHEET: str = ""

    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._data_dir = data_dir

    @property
    def data_dir(self) -> Path:
        return self._data_dir

    def flush_pending_changes(self) -> None:
        """既定では何もしない。"""
```

### 5.1 クラス属性

本体はインスタンスを作る前にクラスから直接読むため、**必ずクラス属性として** 定義する（`__init__` の中で設定しても反映されない）。

| 属性 | 型 | 既定値 | 意味 |
| --- | --- | --- | --- |
| `DISPLAY_NAME` | `str` | `"プラグイン"` | タブとトレイメニューに表示する名前。短い日本語にする |
| `ORDER_PRIORITY` | `int` | `999` | トレイメニューとタブの既定の並び順。小さいほど先頭。同じ値ならプラグインID順 |
| `STYLESHEET` | `str` | `""` | アプリ全体のスタイルシートに追加するQSS（[8.4節](#84-stylesheet-の書き方)） |

`ORDER_PRIORITY` について:

- 同梱プラグインは メモ=10、備忘録=20、チェックリスト=30、シナリオエディタ=40、クリップボード履歴=50、モニター設定=60。新しいプラグインはこれらと重ならない値（70以降など）にする。
- ユーザーがタブをドラッグで並べ替えると、その並び順が優先される。並べ替えた後に初めて有効化したプラグインは末尾に付く。

### 5.2 コンストラクタ

```python
def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
    """初期化。"""
    super().__init__(data_dir, parent)
    ...
```

- 本体は `PluginClass(data_dir)` と **位置引数1つだけ** で呼ぶ。引数を増やす場合は必ず既定値を付ける。
- 最初に `super().__init__(data_dir, parent)` を呼ぶ。
- 自分（`self`）にレイアウトを設定し、子ウィジェットを並べる。
- 生成後に本体がタブへ入れる（親が付け替わる）。コンストラクタの中では、親やウィンドウ（`self.window()`）がまだ決まっていない前提で書く。
- **軽く保つ**。有効なプラグインは、ユーザーがパネルを開かなくても起動時に1件ずつ順番に生成される。重い処理があると他のタブの準備やUIの反応が遅れる。重い処理は後回しにする（[6.4節](#64-重い処理と非同期処理)）。
- 例外を送出すると、そのプラグインのタブは作られない（4.6節）。

### 5.3 `data_dir`

このプラグイン専用のデータ保存先フォルダ（`Path`）。詳しくは [7章](#7-データの保存)。

- **本体はこのフォルダを作らない**。`write_json_object` / `write_json_list` は書き込み時に自動で作る。それ以外の方法で書き込む場合は先に `self.data_dir.mkdir(parents=True, exist_ok=True)` を呼ぶ。

### 5.4 `flush_pending_changes()`

保留中の変更（自動保存の待機中の編集内容など）を、即座に永続化するためのメソッド。本体は次のタイミングで呼ぶ。

1. ユーザーがプラグインを無効化したとき（ウィジェットを破棄する直前）
2. 再読み込みのとき（ウィジェットを破棄する直前）
3. アプリの終了時（`QApplication.aboutToQuit`）、表示中の全プラグインに対して

書き方の決まり:

- 一定時間後にまとめて保存する（遅延保存）プラグインは、必ずオーバーライドして、保留中の内容を **同期的に** 書き出す。しないと無効化・終了と同時に失われる。
- 何度呼ばれても問題ないようにする（保留中の変更が無ければ何もしない）。
- 速く終わらせる。バックグラウンドの書き込みを待つ場合はタイムアウトを付ける。
- プラグイン側で `aboutToQuit` に保存処理を接続する必要はない。
- 強制終了やクラッシュでは呼ばれない。遅延保存の待ち時間は 0.5〜1 秒程度に留める。
- 「終了処理」用のフックではない。無効化・再読み込みではこの後ウィジェットが破棄されるが、アプリ終了時は破棄されないままプロセスが終わることがある。

### 5.5 本体が提供していないもの

次のような仕組みは **無い**。必要ならプラグインの中で完結させる。

- パネルが表示された・隠れたことの通知（[6.2節](#62-パネルの表示非表示と-showevent--hideevent)）
- プラグイン用の設定画面の枠組み（設定はタブ内のボタンから開くダイアログ等で作る）
- トレイメニューへの項目追加、トレイ通知
- 本体のインスタンス（トレイ・パネル・タブ）へのアクセス
- 他のプラグインとの通信

---

## 6. ライフサイクルとリソース管理

### 6.1 全体の流れ

```
アプリ起動
 └ トレイアイコンを表示
    └ イベントループ開始後、全探索フォルダのプラグインをimport
       └ 見つかった全プラグインの STYLESHEET をアプリ全体に適用（無効なプラグインの分も含む）
          └ 有効なプラグインを、イベントループ上で1件ずつ生成してタブに挿入
             └ 前回開いていたタブを選択
                …常駐…
ユーザーがプラグインを無効化 → flush_pending_changes() → ウィジェットを破棄（他のタブはそのまま）
ユーザーがプラグインを有効化 → 生成してタブに挿入（他のタブはそのまま）
再読み込み                   → 全タブで flush → 破棄 → 再import → 再生成
アプリ終了                   → 全タブで flush_pending_changes() → プロセス終了
```

### 6.2 パネルの表示・非表示と showEvent / hideEvent

**パネルは `hide()` されず、画面の外へスライドして隠れる。** ウィンドウとしては表示されたままなので、プラグインに届くイベントは次のとおり。

| 状況 | プラグインに届くイベント |
| --- | --- |
| 起動直後（エッジ表示が有効） | 選択中のタブのプラグインに `showEvent`（パネルは画面外にあり、ユーザーには見えていない） |
| カーソルが端に来てパネルが出る | **何も届かない** |
| パネルが隠れる | **何も届かない** |
| タブを切り替える | 新しいタブに `showEvent`、それまでのタブに `hideEvent` |
| トレイでエッジ表示を無効化 / 有効化 | `hideEvent` / `showEvent` |

- パネルが画面外にあっても `isVisible()` は `True` を返す。ユーザーが今パネルを見ているかどうかを知る方法は無い。
- 表示内容を最新に保ちたい場合は次のどれかにする。
  - タブを開いたとき（`showEvent`）に、前回の更新から一定時間経っていれば更新する。
  - ユーザーの操作（ボタン・入力）をきっかけに更新する。
  - 本当に必要な場合だけ、軽い処理を `QTimer` で定期的に行う。

```python
def showEvent(self, event: QShowEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
    """タブが開かれたとき、前回の読み込みから時間が経っていれば読み直す。"""
    super().showEvent(event)
    if self._loaded_at is None or time.monotonic() - self._loaded_at >= _STALE_AFTER_SEC:
        self._start_loading()
```

### 6.3 破棄と後片付け

無効化・再読み込みのとき、本体はウィジェットを親から切り離して `deleteLater()` する。**親子関係でつながった子の QObject（子ウィジェット、`QTimer(self)`、親を指定したヘルパー QObject）は一緒に破棄される。** 作ったものは必ずプラグインのウィジェットを親にして、ウィジェットに所有させる。

次のものは自動では片付かない。

| リソース | 対処 |
| --- | --- |
| Python のスレッド | `daemon=True` で作る。ループし続けるスレッドは、破棄時に停止を求める（下記） |
| `QThread` | 実行中のまま破棄されるとアプリ全体が落ちる。使うなら破棄前に必ず `quit()` + `wait()`。基本は Python のスレッドを使う |
| 親を持たないトップレベルのウィンドウ | 破棄時に `close()` + `deleteLater()` |
| アプリ全体のシグナルへの `lambda` / `functools.partial` の接続 | 自動で切断されない（下記） |
| ファイル・ソケット・OS のハンドル | 破棄時に閉じる |

**アプリ全体のシグナルへの接続**（`QGuiApplication.clipboard().dataChanged`、`QGuiApplication.instance().screenAdded` など）:

- プラグイン配下の QObject の **メソッド** に接続する。受け手の QObject が破棄されると自動で切断される。
- `lambda` や `functools.partial` を接続すると、プラグインが破棄された後も呼ばれ続ける。

**破棄の通知（`destroyed` シグナル）で後片付けする場合**:

- 破棄されるオブジェクト自身のメソッドを接続しても **呼ばれない**。
- モジュールのトップレベルの関数を、片付ける対象と一緒に `functools.partial` で包んで接続する。

```python
import functools


def _stop_watcher(stop_event: threading.Event, *_args: object) -> None:
    """監視スレッドに終了を求める。`destroyed`から呼ぶため、プラグインのメソッドにはしない。"""
    stop_event.set()


class FooPlugin(EdgeManagerPlugin):
    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(data_dir, parent)
        self._stop_event = threading.Event()
        threading.Thread(target=_watch, args=(self._stop_event,), daemon=True).start()
        self.destroyed.connect(functools.partial(_stop_watcher, self._stop_event))
```

アプリ終了時は、ウィジェットが破棄されないままプロセスが終わることがある。データの保存は `destroyed` ではなく `flush_pending_changes()` で行う。デーモンスレッドはプロセスと一緒に終わる。

### 6.4 重い処理と非同期処理

- **UI（ウィジェット）にはメインスレッドからしか触れない。**
- 起動時に要らない処理は、最初に `showEvent` が来たとき（タブが初めて開かれたとき）まで後回しにする。
- 時間のかかる処理（大きなファイルの読み込み、ネットワーク、外部コマンド、デバイスとの通信）は作業スレッドで行う。
- 作業スレッドで起きた捕捉されない例外は、**本体のログに残らない**（`pythonw.exe` では標準エラー出力も無い）。作業スレッドの中で捕捉してログに記録する。
- `concurrent.futures.ThreadPoolExecutor` の作業スレッドはデーモンではなく、終了時に実行中の処理を待つ。止まらない処理を投げるとアプリが終了できなくなるので注意する。

作業スレッドの結果をメインスレッドで受け取る、再利用できる部品を示す。作業スレッドは Qt のオブジェクトに一切触れず、結果をキューに入れるだけにする。プラグインのフォルダに `background.py` としてコピーして使える。

```python
"""時間のかかる処理を作業スレッドで実行し、結果をメインスレッドで受け取る仕組み。"""

from __future__ import annotations

from collections.abc import Callable
import logging
import queue
import threading
from typing import Any, Optional

from PySide6.QtCore import QObject, QTimer

logger = logging.getLogger(__name__)

_POLL_INTERVAL_MS = 50

# 型エイリアスは実行時に評価されるため、Python 3.9では`X | None`ではなく`Optional[X]`で書く
_Result = tuple[Optional[Callable[[Any], None]], Any]  # noqa: UP045
"""(完了時のコールバック, 戻り値)。失敗した場合のコールバックは`None`。"""


def _run_in_worker(
    work: Callable[[], Any], on_done: Callable[[Any], None], results: queue.SimpleQueue[_Result]
) -> None:
    """作業スレッドで`work`を実行し、結果をキューに入れる。Qtのオブジェクトには一切触れない。"""
    try:
        results.put((on_done, work()))
    except Exception:
        # 作業スレッドで起きた例外は本体のログに自動では残らないため、ここで記録する
        logger.exception("バックグラウンド処理に失敗しました")
        results.put((None, None))


class BackgroundRunner(QObject):
    """関数を作業スレッドで実行し、完了時のコールバックをメインスレッドで呼ぶ。

    作業スレッドは結果をキューに入れるだけにし、メインスレッドがタイマーでキューを確認して
    コールバックを呼ぶため、コールバックからウィジェットを安全に操作できる。親（プラグインの
    ウィジェット）と一緒に破棄されるとタイマーも止まり、実行中だった処理の結果は捨てられる。
    作業スレッドはデーモンスレッドのため、アプリの終了を妨げない。
    """

    def __init__(self, parent: QObject) -> None:
        """初期化。"""
        super().__init__(parent)
        self._results: queue.SimpleQueue[_Result] = queue.SimpleQueue()
        self._running = 0
        self._timer = QTimer(self)
        self._timer.setInterval(_POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._deliver)

    # ====================
    # Public
    # ====================
    def run(self, work: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
        """`work`を作業スレッドで実行し、その戻り値を`on_done`へメインスレッドで渡す。

        `work`が例外を送出した場合はログに記録し、`on_done`は呼ばない。`work`の中では
        ウィジェットなどQtのオブジェクトに触れないこと。
        """
        self._running += 1
        self._timer.start()
        thread = threading.Thread(target=_run_in_worker, args=(work, on_done, self._results), daemon=True)
        thread.start()

    # ====================
    # Private
    # ====================
    def _deliver(self) -> None:
        """終わった処理の結果を、メインスレッドでコールバックへ渡す。"""
        while True:
            try:
                on_done, value = self._results.get_nowait()
            except queue.Empty:
                break
            self._running -= 1
            if on_done is not None:
                on_done(value)
        if self._running == 0:
            self._timer.stop()
```

使い方:

```python
self._runner = BackgroundRunner(self)  # コンストラクタで、プラグイン配下に作る
...
self._runner.run(lambda: load_large_file(path), self._on_loaded)  # _on_loaded はメインスレッドで呼ばれる
```

---

## 7. データの保存

### 7.1 保存先

- 保存先は `self.data_dir`、つまり `%APPDATA%\EdgeManager\plugins\<プラグインID>\`（Windows 以外では `~/.edgemanager/plugins/<プラグインID>/`）。プラグインごとに分かれており、他のプラグインと混ざらない。
- **このフォルダは、既定の置き場（4.3節の1）に入れたプラグインのフォルダと同じ場所になる。** そのため:
  - データファイルに、自分のコードのファイル名（`plugin_widget.py`、`__init__.py` など）と同じ名前を使わない。データは `.json` 等の拡張子にする。
  - プラグインを更新するときは上書きコピーする。フォルダごと削除すると保存データも消える（[15章](#15-配布導入)）。
- `data_dir` 以外の場所（プラグインのフォルダ、ドキュメントフォルダ等）には保存しない。プラグインのユーザー設定も `data_dir` に保存する。

### 7.2 JSON の読み書き

```python
from main.core import read_json_list, read_json_object, write_json_list, write_json_object
```

| 関数 | 動作 |
| --- | --- |
| `read_json_object(path: Path) -> dict[str, Any]` | JSON のオブジェクトを読む。ファイルが無い・壊れている・最上位がオブジェクトでない場合は `{}` |
| `write_json_object(path: Path, data: dict[str, Any]) -> None` | JSON のオブジェクトを書く |
| `read_json_list(path: Path) -> list[dict[str, Any]]` | JSON の配列を読む。ファイルが無い・壊れている・最上位が配列でない場合は `[]`。**要素の型は確認しない**（辞書以外が入っていることもある） |
| `write_json_list(path: Path, items: list[Any]) -> None` | JSON の配列を書く |

共通の動作:

- UTF-8、`ensure_ascii=False`、`indent=2` で書く。
- 書き込み先のフォルダが無ければ作る。
- 同じフォルダの一時ファイルに書いてから置き換えるため、書き込み中に強制終了してもファイルが壊れない。
- 書き込みに失敗すると `OSError` を送出する（ディスクの空き不足・アクセス権が無い等）。必要なら捕捉してログに記録し、ユーザーに知らせる。
- 壊れた JSON（または最上位の型が違う JSON）を読んだ場合は、`<ファイル名>.corrupted-YYYYMMDDHHMMSS` に名前を変えて退避し、空として扱う。
- 他のプロセスが一時的に開いていて読めない場合は、少し待って読み直す（最大5回）。それでも読めなければ、退避はせず空として扱う。
- 書けるのは JSON にできる値（`str` / `int` / `float` / `bool` / `None` / `list` / `dict`）だけ。`datetime` は `isoformat()`、`Path` は `str()` で文字列にする。

### 7.3 推奨パターン: models と repository

同梱プラグインはすべて次の形をとっている。

- **models.py**: `@dataclass` で1件分のデータを表し、`to_dict()` と `from_dict()` を持たせる。
- **repository.py**: ファイルパスを受け取り、`load()` / `save()` で models と JSON を変換する。

壊れたデータに強くする決まり:

- `from_dict()` では、必須でない値は `data.get("key", 既定値)` で読む。必須の値が無ければ `KeyError` 等をそのまま送出させる。
- repository の `load()` は1件ずつ `try` で読み、読めない項目はログに警告を出して読み飛ばす（1件の破損で全部を失わない）。
- 後から項目を増やすときは既定値を付け、古い形式のファイルも読めるようにする。キー名は変えない。

具体例は [12章](#12-実装例-定型文プラグイン) の `models.py` / `repository.py`。

データが数MBを超えるような場合は、ファイルを分けるか、標準ライブラリの `sqlite3` で `data_dir` にデータベースを作ることを検討する。

### 7.4 自動保存（遅延保存）パターン

入力のたびに保存すると重いので、入力が止まってから少し後にまとめて保存する。その場合は `flush_pending_changes()` で保留中の内容を即座に書き出せるようにする。

```python
_AUTOSAVE_DELAY_MS = 600

# コンストラクタで
self._autosave_timer = QTimer(self)
self._autosave_timer.setSingleShot(True)
self._autosave_timer.setInterval(_AUTOSAVE_DELAY_MS)
self._autosave_timer.timeout.connect(self._save)
self._editor.textChanged.connect(self._autosave_timer.start)  # 入力のたびに待ち時間をやり直す


def flush_pending_changes(self) -> None:
    """自動保存の待機中の編集内容があれば、待たずに即座に保存する。"""
    if not self._autosave_timer.isActive():
        return
    self._autosave_timer.stop()
    self._save()
```

一覧で選択中の項目を切り替えるときなどは、切り替える前に `flush_pending_changes()` を呼んで、編集中の内容を正しい項目へ保存する。

---

## 8. 見た目（テーマ・スタイル・レイアウト）

### 8.1 本体のテーマ

本体はアプリ全体に、角の無いダークテーマ（「計器盤／インダストリアル」風）を適用している。

- Qt のスタイルは `Fusion`。
- フォントは欧文が `Consolas`、日本語が `BIZ UDGothic` など（`FONT_FAMILIES`）。スタイルシートの既定の文字サイズは 12px。
- 枠線は 2px、角丸は無し（`border-radius: 0`）。

**次の標準ウィジェットは、使うだけでテーマの見た目になる。**

`QWidget`（背景・文字色）、`QLabel`、`QPushButton`、`QLineEdit`、`QTextEdit`、`QComboBox`、`QListWidget`、`QTabWidget` / `QTabBar`、`QSplitter`、`QScrollBar`、`QMenu`、`QMenuBar`、`QToolTip`

**次のウィジェットにはテーマ独自の指定が無い**（背景色と文字色だけが付く）。見た目が浮く場合は、自分の `STYLESHEET` で配色トークンを使って指定する。

`QPlainTextEdit`、`QSpinBox` / `QDoubleSpinBox`、`QCheckBox`、`QRadioButton`、`QSlider`、`QProgressBar`、`QGroupBox`、`QToolButton`、`QTreeView` / `QTreeWidget`、`QTableView` / `QTableWidget`、`QListView`（`QListWidget` 以外）、`QDateTimeEdit` など

### 8.2 テーマが用意している目印

次のプロパティやオブジェクト名を付けるだけで、テーマに用意された見た目になる。

| 指定方法 | 見た目 | 用途 |
| --- | --- | --- |
| `label.setProperty("dim", True)` | 控えめな文字色・11px | 補足・状態表示 |
| `label.setProperty("heading", True)` | 控えめな文字色・11px・太字・字間あり | 小見出し |
| `bar.setObjectName("toolBar")`（素の `QWidget`） | 一段浮いた背景と下線 | タブ上部のツールバーの帯 |
| `button.setProperty("primary", True)` | アンバーで塗りつぶし・太字 | 主な操作（追加・保存） |
| `button.setProperty("danger", True)` | 赤い枠・赤い文字 | 削除など取り消せない操作 |
| `button.setProperty("chip", True)` + `button.setCheckable(True)` | 小さなタグ。オンでアンバー | 絞り込みのトグル、タグの選択 |
| `label.setProperty("chip", True)` | 小さなタグ（表示のみ） | タグの表示 |

- プロパティは表示する前に設定する。表示した後で値を変えた場合は、`widget.style().unpolish(widget)` → `widget.style().polish(widget)` で見た目を更新する。

### 8.3 配色トークン

```python
from main.ui import ACCENT, BG, BORDER, TEXT, TEXT_DIM  # 必要なものだけ
```

色を直接書かず、必ずこのトークンを使う。

| トークン | 値 | 用途 |
| --- | --- | --- |
| `BG` | `#161616` | 基本の背景 |
| `SURFACE` | `#1F1F1F` | ツールバー・ボタン・非選択タブなど、一段浮いた面 |
| `SURFACE_HOVER` | `#2A2A2A` | `SURFACE` の面にカーソルを乗せたとき |
| `INPUT_BG` | `#111111` | 入力欄・一覧など、一段沈んだ面 |
| `ROW_HOVER` | `#242424` | 一覧の行にカーソルを乗せたとき |
| `BORDER` | `#4A4A4A` | 枠線 |
| `BORDER_HOVER` | `#7A7A7A` | カーソルを乗せたときの枠線 |
| `TEXT` | `#D8D8D8` | 本文 |
| `TEXT_DIM` | `#8A8A8A` | 補足・控えめな文字 |
| `TEXT_DISABLED` | `#555555` | 操作できない部品の文字 |
| `ACCENT` | `#B07C00` | 強調色（アンバー） |
| `ACCENT_HOVER` | `#C68C00` | 強調色のホバー |
| `ACCENT_PRESSED` | `#9A6C00` | 強調色の押下 |
| `ACCENT_TEXT` | `#161616` | `ACCENT` の面に載せる文字 |
| `SELECTION_BG` | `#3A2E00` | 選択中の行・オン状態の背景 |
| `DANGER` | `#FF3B30` | 危険（削除など）の強調 |
| `DANGER_TEXT` | `#FF8A8A` | 危険を表す文字 |
| `DANGER_BORDER` | `#6E3B3B` | 危険を表す枠線 |
| `DANGER_BG_HOVER` | `#3A1F1F` | 危険な操作のホバー背景 |
| `DANGER_FILL_TEXT` | `#FFFFFF` | `DANGER` の面に載せる文字 |

フォント:

| トークン | 内容 |
| --- | --- |
| `FONT_FAMILIES` | フォント名のタプル（`QFont.setFamilies()` に渡す） |
| `FONT_FAMILY` | スタイルシートの `font-family` にそのまま書ける文字列 |

本文サイズの文字は、背景とのコントラスト比 4.5:1 以上を目安にする（`TEXT` / `TEXT_DIM` は満たしている）。

### 8.4 STYLESHEET の書き方

プラグイン独自のウィジェット向けの QSS は、クラス属性 `STYLESHEET` に書く。本体がアプリ全体のスタイルシートの後ろに連結する。

守ること:

1. **アプリ全体に効く。** しかも、無効化中のプラグインの `STYLESHEET` も適用される。`QPushButton { ... }` や `QWidget { ... }` のように範囲を限定しないセレクタを書くと、本体や他のプラグインの見た目まで変わってしまう。
2. **セレクタは自プラグインに限定する。** 方法は次のどれか。
   - 自プラグインのクラス名を型セレクタに使う（PySide6 では Python のクラス名でマッチする。例: `QuickPhraseEditor { ... }`）
   - 自プラグインだけが使う動的プロパティ（例: `QLabel[quickPhraseMark="true"] { ... }`）
   - 自プラグインの接頭辞を付けたオブジェクト名（例: `QWidget#quickPhrasePanel { ... }`）
3. **クラス名は他のプラグインと重ならないようにする。** 型セレクタはアプリ全体で共有される。同梱プラグインは `NoteTextEdit`、`FlowLayout`、`ClipRow` などを使っており、実際に `NoteTextEdit` は2つのプラグインで重複している。クラス名には機能名の接頭辞を付ける（例: `QuickPhraseEditor`、`QuickPhraseTab`）。
4. 色は配色トークンを f 文字列で埋め込む。f 文字列の中では QSS の波括弧を `{{` `}}` と二重にする。
5. 波括弧の対応を間違えると、そのプラグインの `STYLESHEET` 全体が適用されない（警告がログに出る）。
6. 個々のウィジェットへの `setStyleSheet()` は使ってよいが、pt 単位の `font-size` などは効かないことがある。`zoomIn()` / `zoomOut()` で拡大縮小する入力欄は、`STYLESHEET` で `font-size: 9pt;` のように pt で指定する（px だと拡大縮小が効かない）。
7. `QWidget` を直接継承した自作クラスに背景・枠線を描かせるには、`self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)` が必要。

例（`QPlainTextEdit` にテーマと同じ入力欄の見た目を付ける）:

```python
from main.ui import ACCENT, ACCENT_TEXT, BORDER, BORDER_HOVER, INPUT_BG, TEXT

STYLESHEET = f"""
/* 本体のテーマはQPlainTextEditに枠や背景を付けないため、このプラグインのクラス名に限定して指定する。 */
QuickPhraseEditor {{
    background-color: {INPUT_BG};
    border: 2px solid {BORDER};
    color: {TEXT};
    padding: 5px 8px;
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_TEXT};
}}
QuickPhraseEditor:hover {{ border-color: {BORDER_HOVER}; }}
QuickPhraseEditor:focus {{ border-color: {ACCENT}; }}
"""
```

### 8.5 見た目のよくある落とし穴

- テーマは全ての `QWidget`（`QLabel` を含む）に背景色を塗る。一覧の行（`setItemWidget` で置いた自作の行ウィジェット）の中の `QLabel` が、ホバー・選択時の行の色を隠してしまう。`MyRow QLabel { background-color: transparent; }` のように透過させる。
- テーマの `color` 指定が優先されるため、`QTabBar.setTabTextColor()` は効かない。タブを色分けしたい場合はアイコンで表す。
- `QListWidget` の各行には下線が付く。

### 8.6 レイアウトとサイズ

- パネルは **上端**（画面幅いっぱい、高さは既定 420px）か、**左端・右端**（画面の高さいっぱい、幅は既定 420px）に出る。ユーザーはつまみで 200px まで縮められる。**「横長で低い」状態と「縦長で細い」状態の両方で使える** ようにする。
- 本体はプラグインの最小サイズ要求をパネル全体に伝えない（パネルを縮められるようにするため）。収まらない部分は切れて見えなくなる。
  - 大きな `setMinimumSize()` / `setFixedSize()` を使わない。
  - `QSplitter`（`setChildrenCollapsible(False)`）、`QScrollArea`、文字の折り返し（`setWordWrap(True)`）で、狭くても使えるようにする。
- ピン留めボタンは本体がタブバーの右隣に置く。プラグイン側で場所を空ける必要はない。
- 同梱プラグインの体裁（揃えると統一感が出る）:
  - プラグインのルートのレイアウトは余白 0（`setContentsMargins(0, 0, 0, 0)`）。
  - 上部にツールバー: `objectName` が `toolBar` の `QWidget`、高さ 44px 固定、内側の余白 `(12, 0, 12, 0)`、部品の間隔 8px。主な操作ボタンは `primary`、右端に `dim` の状態表示ラベル。
  - その下の本体部分: 余白 12px、部品の間隔 8px。

---

## 9. パネルの性質・ダイアログ・キーボード

### 9.1 パネルの性質

- パネルは枠の無い、常に最前面のツールウィンドウ。
- カーソルがパネルの外に出ると、すぐに（既定では 5ms 後に）隠れる。ピン留め中は隠れない。
- 次の間は、カーソルが外に出てもパネルは隠れない。
  - ポップアップ（`QMenu`、`QComboBox` の一覧、`QCompleter` の候補など）を表示している間
  - モーダルダイアログを表示している間
  - このアプリの他のウィンドウ（プラグインが開いた非モーダルのウィンドウなど）がアクティブな間
- パネルは現れてもキーボードフォーカスを奪わない。ユーザーがパネル内をクリックするまで、キー入力は前に使っていたアプリに入る。
- パネルが隠れるとき、パネルがキー入力を受け取っていれば、表示前に使っていたアプリへフォーカスを返す。パネル内のフォーカスは外れることがある。

### 9.2 ダイアログ・メニュー・別ウィンドウ

**必ず親ウィジェットを渡す。** 親が無いと、常に最前面のパネルの裏に隠れて見つからなくなることがある。

```python
QMessageBox.question(self, "定型文を削除", "削除しますか？")
QInputDialog.getText(self, "定型文を追加", "タイトル:")
QFileDialog.getOpenFileName(self, "ファイルを開く", "", "JSON (*.json)")
QColorDialog.getColor(QColor(color), self, "色を変更")

menu = QMenu(self)
menu.addAction("削除")
menu.exec(self.mapToGlobal(pos))

dialog = MyDialog(self)  # 自作の QDialog も親を渡す
dialog.exec()
```

- `exec()` によるモーダル表示で問題ない（表示中はパネルが隠れない）。
- 非モーダルの別ウィンドウは `QDialog(self)` や `QWidget(self, Qt.WindowType.Window)` で親を付けて作り、参照を保持する。
- 自分で常に最前面のウィンドウを出すと、パネルより手前に出ることがある。パネルを前面に戻すには `self.window().raise_()` を呼ぶ。

### 9.3 キーボード

本体は次のキーを使っている。いずれもパネルがアクティブな間だけ有効。

| キー | 本体の動作 |
| --- | --- |
| `Esc` | パネルを隠す（ピン留め中でも隠す） |
| `Ctrl+Shift+P` | ピン留めを切り替える |
| `Ctrl+1` 〜 `Ctrl+9` | 1〜9番目のタブに切り替える |

- **これらのキーに `QShortcut` を割り当てない。** 同じキーのショートカットが複数あると、Qt はどれも実行しなくなる。
- プラグインの `QShortcut` は、プラグインのウィジェット（またはその子）を親にする。そうすると、**そのタブを開いていて、かつパネルがアクティブな間だけ** 有効になる。さらに範囲を絞るなら `shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)` を使う。
- Ctrl+Z / Ctrl+Y / Ctrl+C などの通常の編集キーは自由に使える。
- 入力欄などで `Esc` を自分で使いたい場合（編集の取り消し、インライン検索を閉じる等）は、そのウィジェットで `ShortcutOverride` を受け入れる。こうすると、そのウィジェットにフォーカスがある間だけ、`Esc` がパネルを隠さずにウィジェットに届く。

```python
class QuickPhraseSearchEdit(QLineEdit):
    """Escで検索語を消す検索欄。フォーカスがある間は、Escでパネルを隠さない。"""

    def event(self, event: QEvent) -> bool:
        """Escを、パネルのショートカットより先に自分で受け取る。"""
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and event.key() == Qt.Key.Key_Escape
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802  Qtのオーバーライド規約に合わせる
        """Escで検索語を消す。"""
        if event.key() == Qt.Key.Key_Escape:
            self.clear()
            return
        super().keyPressEvent(event)
```

---

## 10. ログとエラー

```python
import logging

logger = logging.getLogger(__name__)
```

- 各モジュールの先頭で、`logging.getLogger(__name__)` でロガーを作る。ロガー名は `edge_manager_plugin__<プラグインID>.<ファイル名>` になる。
- 出力先は `%APPDATA%\EdgeManager\logs\edge_manager.log`（1MB ごとに世代を分け、3世代まで残す）。INFO 以上が記録される。
- ハンドラの追加や `logging.basicConfig()` の呼び出しはしない（本体が設定済み）。
- `print()` は使わない。`pythonw.exe` で起動されるため、どこにも出力されない。
- 例外を捕捉したら、必ずログに記録するか再送出する（握りつぶさない）。スタックトレースを残すなら `logger.exception(...)` または `exc_info=True` を使う。
- スロット（ボタンのクリック処理など）で捕捉されなかった例外は、本体が「捕捉されなかった例外が発生しました。」としてログに記録し、アプリは動き続ける。
- 作業スレッドの捕捉されない例外はログに残らない（[6.4節](#64-重い処理と非同期処理)）。
- ユーザーに知らせる必要があるエラーは、タブ内の状態表示ラベルや `QMessageBox`（親を指定）で伝える。

---

## 11. 本体の公開API一覧

**import は必ずパッケージから行う。**

```python
from main.core import EdgeManagerPlugin, read_json_object, write_json_object  # 良い
from main.ui import ACCENT, TEXT                                             # 良い

from main.core.plugin import EdgeManagerPlugin   # 悪い（本体の整理で場所が変わりうる）
from main.ui.theme import ACCENT                 # 悪い
```

### 11.1 `main.core`

プラグインが使ってよいもの:

| 名前 | 種類・シグネチャ | 説明 |
| --- | --- | --- |
| `EdgeManagerPlugin` | クラス | プラグインの基底クラス（[5章](#5-edgemanagerplugin-リファレンス)） |
| `read_json_object` | `(path: Path) -> dict[str, Any]` | [7.2節](#72-json-の読み書き) |
| `write_json_object` | `(path: Path, data: dict[str, Any]) -> None` | 同上 |
| `read_json_list` | `(path: Path) -> list[dict[str, Any]]` | 同上 |
| `write_json_list` | `(path: Path, items: list[Any]) -> None` | 同上 |
| `is_foreground_fullscreen` | `(*, on_cursor_monitor: bool = False) -> bool` | 前面のウィンドウが、モニター全体を覆うフルスクリーンのアプリ（動画・ゲーム・プレゼン等）かどうか。最大化しただけのウィンドウとデスクトップは除く。`on_cursor_monitor=True` ならカーソルのあるモニターを覆っている場合だけ `True`。Windows 以外では常に `False` |
| `get_app_data_dir` | `() -> Path` | アプリのデータフォルダ（`%APPDATA%\EdgeManager`）。プラグインは通常 `self.data_dir` を使う |
| `get_user_plugins_dir` | `() -> Path` | 既定のプラグイン置き場（`%APPDATA%\EdgeManager\plugins`） |
| `APP_ICON_PATH` | `Path` | 本体のアイコン（SVG）のパス |

開発・テストでだけ使うもの（プラグインの実行時のコードからは使わない）:

| 名前 | 使い方 |
| --- | --- |
| `PluginLoader` | `PluginLoader([探索フォルダ, ...]).discover()` で `{プラグインID: DiscoveredPlugin}` を返す。読み込めなかったものは `loader.failures`（各要素は `plugin_id` と `path` を持つ）に入る |
| `DiscoveredPlugin` | `plugin_id: str`、`plugin_class: type[EdgeManagerPlugin]`、`path: Path` を持つ |
| `PluginManager` | `PluginManager(plugin_dirs=[...], data_dir=Path, settings_repository=PluginSettingsRepository(...))`。`set_enabled(id, True)` の後 `create_widget(id)` で本体と同じ方法でウィジェットを作る（データは `data_dir / "plugins" / id`） |
| `PluginSettingsRepository` | `PluginSettingsRepository(JSONファイルのパス)`。`PluginManager` に渡す |

これ以外の名前（`EdgeModeSettings`、`EdgeModeSettingsRepository`、`set_application_id`）は本体用。プラグインからは使わない。

### 11.2 `main.ui`

| 名前 | 説明 |
| --- | --- |
| 配色トークン（`BG`、`SURFACE`、`ACCENT` など全20個） | [8.3節](#83-配色トークン) |
| `FONT_FAMILIES` / `FONT_FAMILY` | 同上 |
| `apply_theme(app: QApplication) -> None` | アプリ全体にテーマを適用する。**開発用の単体起動スクリプトでだけ使う**（[13.1節](#131-単体で起動して確かめる)）。プラグインの中からは呼ばない |

`EdgePanel`、`PluginHostWidget`、`SystemTrayIcon`、`EdgeAutoHideController` は本体の内部用。プラグインからは使わない。

---

## 12. 実装例: 定型文プラグイン

よく使う文章を保存しておき、ダブルクリックでクリップボードにコピーできるプラグイン。本ガイドの推奨パターンを一通り使っている。

- 複数ファイル構成（`__init__.py` + 相対import）
- models / repository による JSON 保存と、壊れたデータの読み飛ばし
- 自動保存と `flush_pending_changes()`
- ツールバー（`toolBar` / `primary` / `danger` / `dim`）
- 親を指定したダイアログ
- 自プラグインに限定した `STYLESHEET`
- 保存失敗時のログ記録と表示

### 12.1 フォルダ構成

```
quick_phrase/
├── __init__.py
├── plugin_widget.py   … プラグインクラス（入口）
├── models.py          … データモデル
├── repository.py      … JSON への保存
├── tab.py             … 画面本体
└── widgets.py         … 部品とスタイルシート
```

データは `%APPDATA%\EdgeManager\plugins\quick_phrase\quick_phrases.json` に保存される。

### 12.2 `__init__.py`

```python
"""定型文プラグイン。"""
```

### 12.3 `plugin_widget.py`

```python
"""定型文をタブとして表示するプラグイン。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QVBoxLayout, QWidget

from main.core import EdgeManagerPlugin

from .repository import QuickPhraseRepository
from .tab import QuickPhraseTab
from .widgets import STYLESHEET as WIDGETS_STYLESHEET

_DATA_FILE_NAME = "quick_phrases.json"


class QuickPhrasePlugin(EdgeManagerPlugin):
    """「定型文」タブとして、よく使う文章を保存してすぐにコピーできるようにするプラグイン。"""

    DISPLAY_NAME = "定型文"
    ORDER_PRIORITY = 70
    STYLESHEET = WIDGETS_STYLESHEET

    def __init__(self, data_dir: Path, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(data_dir, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._tab = QuickPhraseTab(QuickPhraseRepository(data_dir / _DATA_FILE_NAME))
        layout.addWidget(self._tab)

    # ====================
    # Override
    # ====================
    def flush_pending_changes(self) -> None:
        """自動保存の待機中の編集内容があれば、即座に保存する。"""
        self._tab.flush_pending_changes()
```

### 12.4 `models.py`

```python
"""定型文のデータモデル。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import uuid


@dataclass
class QuickPhrase:
    """1件分の定型文。"""

    title: str
    body: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    # ====================
    # Public
    # ====================
    def to_dict(self) -> dict[str, Any]:
        """JSON保存用の辞書に変換する。"""
        return {"id": self.id, "title": self.title, "body": self.body}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QuickPhrase:
        """JSON辞書からインスタンスを復元する。

        Raises:
            KeyError: 必須の`id`が無い場合。
            TypeError: `data`が辞書でない場合。
        """
        return cls(id=str(data["id"]), title=str(data.get("title", "")), body=str(data.get("body", "")))
```

### 12.5 `repository.py`

```python
"""定型文をJSONファイルに永続化するリポジトリ。"""

from __future__ import annotations

import logging
from pathlib import Path

from main.core import read_json_list, write_json_list

from .models import QuickPhrase

logger = logging.getLogger(__name__)


class QuickPhraseRepository:
    """定型文の一覧をJSONファイルに永続化するリポジトリ。"""

    def __init__(self, file_path: Path) -> None:
        """初期化。

        Args:
            file_path: 保存先のJSONファイルパス。
        """
        self._file_path = file_path

    # ====================
    # Public
    # ====================
    def load(self) -> list[QuickPhrase]:
        """定型文の一覧を読み込む。ファイルが無い場合は空リストを返し、壊れた項目は読み飛ばす。"""
        phrases: list[QuickPhrase] = []
        for item in read_json_list(self._file_path):
            try:
                phrases.append(QuickPhrase.from_dict(item))
            except (KeyError, TypeError, ValueError):
                logger.warning(f"壊れた定型文をスキップしました: {item!r}", exc_info=True)
        return phrases

    def save(self, phrases: list[QuickPhrase]) -> None:
        """定型文の一覧を書き込む（保存先のフォルダが無ければ作られる）。

        Raises:
            OSError: 書き込めなかった場合（ディスクの空き不足・アクセス権が無い等）。
        """
        write_json_list(self._file_path, [phrase.to_dict() for phrase in phrases])
```

### 12.6 `widgets.py`

```python
"""定型文画面で使うウィジェット部品と、そのスタイルシート。"""

from __future__ import annotations

from PySide6.QtWidgets import QPlainTextEdit, QWidget

from main.ui import ACCENT, ACCENT_TEXT, BORDER, BORDER_HOVER, INPUT_BG, TEXT

STYLESHEET = f"""
/* 本体のテーマはQPlainTextEditに枠や背景を付けないため、このプラグインのクラス名に限定して指定する。 */
QuickPhraseEditor {{
    background-color: {INPUT_BG};
    border: 2px solid {BORDER};
    color: {TEXT};
    padding: 5px 8px;
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_TEXT};
}}
QuickPhraseEditor:hover {{ border-color: {BORDER_HOVER}; }}
QuickPhraseEditor:focus {{ border-color: {ACCENT}; }}
"""
"""このファイルのウィジェット向けに、アプリケーション全体のスタイルシートへ追加する指定。"""


class QuickPhraseEditor(QPlainTextEdit):
    """定型文の本文を編集する欄（書式を持たないプレーンテキスト）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        """初期化。"""
        super().__init__(parent)
        self.setPlaceholderText("本文を入力（一覧の項目をダブルクリックでコピー）")
```

### 12.7 `tab.py`

```python
"""定型文画面本体。"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .models import QuickPhrase
from .repository import QuickPhraseRepository
from .widgets import QuickPhraseEditor

logger = logging.getLogger(__name__)

_AUTOSAVE_DELAY_MS = 600


class QuickPhraseTab(QWidget):
    """左に定型文の一覧、右に本文の編集欄を並べた画面。

    一覧の項目をダブルクリックすると、本文をクリップボードへコピーする。本文の編集は一定時間後に
    まとめて自動保存し、保留中の内容は`flush_pending_changes()`で即座に書き出せる。
    """

    def __init__(self, repository: QuickPhraseRepository, parent: QWidget | None = None) -> None:
        """初期化。

        Args:
            repository: 定型文の永続化に使うリポジトリ。
        """
        super().__init__(parent)
        self._repository = repository
        self._phrases = repository.load()
        self._editing: QuickPhrase | None = None
        """編集欄に表示中の定型文。一覧の選択が変わった後も、保存先を取り違えないよう別に持つ。"""

        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(_AUTOSAVE_DELAY_MS)
        self._autosave_timer.timeout.connect(self._save)

        self._list = QListWidget()
        self._list.currentRowChanged.connect(self._on_current_row_changed)
        self._list.itemDoubleClicked.connect(self._copy_item)

        self._editor = QuickPhraseEditor()
        self._editor.textChanged.connect(self._autosave_timer.start)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._list)
        splitter.addWidget(self._editor)
        splitter.setStretchFactor(1, 1)

        body = QVBoxLayout()
        body.setContentsMargins(12, 12, 12, 12)
        body.addWidget(splitter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._make_toolbar())
        layout.addLayout(body, 1)

        self._populate_list(0)

    # ====================
    # Public
    # ====================
    def flush_pending_changes(self) -> None:
        """自動保存の待機中の編集内容があれば、待たずに即座に保存する。"""
        if not self._autosave_timer.isActive():
            return
        self._autosave_timer.stop()
        self._save()

    # ====================
    # Private
    # ====================
    def _make_toolbar(self) -> QWidget:
        """「＋ 追加」「削除」ボタンと状態表示を並べたツールバーを作る。"""
        bar = QWidget()
        bar.setObjectName("toolBar")
        bar.setFixedHeight(44)

        add_button = QPushButton("＋ 追加")
        add_button.setProperty("primary", True)
        add_button.clicked.connect(self._add_phrase)

        self._delete_button = QPushButton("削除")
        self._delete_button.setProperty("danger", True)
        self._delete_button.clicked.connect(self._delete_editing)

        self._status_label = QLabel()
        self._status_label.setProperty("dim", True)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)
        layout.addWidget(add_button)
        layout.addWidget(self._delete_button)
        layout.addStretch(1)
        layout.addWidget(self._status_label)
        return bar

    def _populate_list(self, row: int) -> None:
        """`_phrases`の内容で一覧を作り直し、`row`行目（範囲外なら端の行）を選択して編集欄に表示する。"""
        self._list.blockSignals(True)
        self._list.clear()
        self._list.addItems([phrase.title for phrase in self._phrases])
        if self._phrases:
            self._list.setCurrentRow(max(0, min(row, len(self._phrases) - 1)))
        self._list.blockSignals(False)
        self._show_phrase(self._list.currentRow())

    def _show_phrase(self, row: int) -> None:
        """`row`行目の定型文を編集欄に表示する。該当が無ければ編集欄を空にして編集できなくする。"""
        self._editing = self._phrases[row] if 0 <= row < len(self._phrases) else None
        self._editor.blockSignals(True)
        self._editor.setPlainText(self._editing.body if self._editing is not None else "")
        self._editor.blockSignals(False)
        self._editor.setReadOnly(self._editing is None)
        self._delete_button.setEnabled(self._editing is not None)

    def _on_current_row_changed(self, row: int) -> None:
        """選択を切り替える前の編集内容を保存してから、選択した定型文を表示する。"""
        self.flush_pending_changes()
        self._show_phrase(row)

    def _save(self) -> None:
        """編集欄の内容を編集中の定型文へ反映し、一覧全体を保存する。"""
        if self._editing is not None:
            self._editing.body = self._editor.toPlainText()
        try:
            self._repository.save(self._phrases)
        except OSError:
            logger.exception("定型文を保存できませんでした")
            self._status_label.setText("保存に失敗しました（詳細はログ）")
            return
        self._status_label.setText("保存しました")

    def _add_phrase(self) -> None:
        """タイトルを入力させて定型文を追加し、その本文の編集を始める。"""
        title, ok = QInputDialog.getText(self, "定型文を追加", "タイトル:")
        title = title.strip()
        if not ok or not title:
            return
        self.flush_pending_changes()
        self._phrases.append(QuickPhrase(title=title))
        self._save()
        self._populate_list(len(self._phrases) - 1)
        self._editor.setFocus()

    def _delete_editing(self) -> None:
        """編集中の定型文を、確認のうえ削除する。"""
        phrase = self._editing
        if phrase is None:
            return
        reply = QMessageBox.question(self, "定型文を削除", f"「{phrase.title}」を削除しますか？")
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._autosave_timer.stop()
        row = self._phrases.index(phrase)
        self._phrases.remove(phrase)
        self._editing = None
        self._save()
        self._populate_list(row)

    def _copy_item(self, item: QListWidgetItem) -> None:
        """ダブルクリックした定型文の本文を、クリップボードへコピーする。"""
        self.flush_pending_changes()
        phrase = self._phrases[self._list.row(item)]
        QGuiApplication.clipboard().setText(phrase.body)
        self._status_label.setText(f"「{phrase.title}」をコピーしました")
```

---

## 13. 開発・テストの方法

いずれも、EdgeManager 本体の `main` パッケージを import できる必要がある。リポジトリのルート（`main` フォルダがあるフォルダ）を `PYTHONPATH` に追加する。

### 13.1 単体で起動して確かめる

EdgeManager を起動せずに、1つのプラグインを本体と同じテーマの単体ウィンドウで表示する開発用スクリプト。プラグインのフォルダとは別の場所（開発用リポジトリの直下など）に置く。

```python
"""EdgeManagerを起動せずに、1つのプラグインを単体のウィンドウで表示して動作を確かめる開発用スクリプト。

使い方:
    python run_plugin.py <プラグインを入れた親フォルダ> <プラグインID> [データの保存先フォルダ]

データの保存先を省略した場合は、一時フォルダを作って使う（実際のデータには触れない）。
"""

from __future__ import annotations

import logging
from pathlib import Path
import sys
import tempfile

from PySide6.QtWidgets import QApplication

from main.core import PluginLoader
from main.ui import apply_theme


def main() -> None:
    """指定したプラグインを読み込み、本体と同じテーマで単体のウィンドウとして表示する。"""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    plugins_root = Path(sys.argv[1])
    plugin_id = sys.argv[2]

    app = QApplication(sys.argv)
    apply_theme(app)

    loader = PluginLoader([plugins_root])
    discovered = loader.discover()
    if plugin_id not in discovered:
        sys.exit(f"プラグインを読み込めませんでした: {plugin_id}（詳細は上のログを参照）")
    plugin_class = discovered[plugin_id].plugin_class
    # 本体と同じく、プラグインのSTYLESHEETをアプリ全体のスタイルシートへ連結する
    app.setStyleSheet(f"{app.styleSheet()}\n{plugin_class.STYLESHEET}")

    data_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(tempfile.mkdtemp(prefix=f"{plugin_id}_"))
    widget = plugin_class(data_dir)
    widget.setWindowTitle(f"{plugin_class.DISPLAY_NAME}  (data: {data_dir})")
    widget.resize(900, 420)
    widget.show()
    app.aboutToQuit.connect(widget.flush_pending_changes)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
```

```bat
set PYTHONPATH=<EdgeManager本体のフォルダ>;%PYTHONPATH%
python run_plugin.py plugins quick_phrase
```

`widget.resize(...)` の値を変えて、横長（上端）と縦長（左右端）の両方で崩れないことを確かめる。このスクリプトにはパネルの自動表示・非表示、タブ切り替え、本体のショートカットは無い。最終確認は本体に読み込ませて行う。

### 13.2 pytest でテストする

開発用リポジトリの構成例:

```
my_edge_plugins/
├── plugins/
│   ├── __init__.py        ← テストから plugins.quick_phrase.* として import するため
│   └── quick_phrase/
│       ├── __init__.py
│       └── ...
└── tests/
    ├── __init__.py
    ├── conftest.py
    └── test_quick_phrase.py
```

`tests/conftest.py`（QWidget を扱うテストには QApplication が1つ必要）:

```python
"""pytest共通フィクスチャ。"""

from __future__ import annotations

from collections.abc import Iterator

from PySide6.QtWidgets import QApplication
import pytest


@pytest.fixture(scope="session", autouse=True)
def qapp() -> Iterator[QApplication]:
    """QWidgetを扱うテストのために、プロセスに1つだけQApplicationを用意する。"""
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication([])
    yield app
```

`tests/test_quick_phrase.py`:

```python
"""定型文プラグインのテスト。"""

from __future__ import annotations

from pathlib import Path

from main.core import PluginLoader, PluginManager, PluginSettingsRepository
from plugins.quick_phrase.models import QuickPhrase
from plugins.quick_phrase.repository import QuickPhraseRepository
from plugins.quick_phrase.tab import QuickPhraseTab

_PLUGINS_ROOT = Path(__file__).resolve().parents[1] / "plugins"
"""テスト対象のプラグインを入れた親フォルダ。"""


class TestLoading:
    def test_discovered_by_host_loader(self) -> None:
        """本体と同じ読み込み経路で、エラーなく発見される。"""
        loader = PluginLoader([_PLUGINS_ROOT])
        discovered = loader.discover()

        assert loader.failures == []
        assert discovered["quick_phrase"].plugin_class.DISPLAY_NAME == "定型文"

    def test_constructed_by_host(self, tmp_path: Path) -> None:
        """本体と同じ方法で生成でき、専用のデータフォルダが渡される。"""
        manager = PluginManager(
            plugin_dirs=[_PLUGINS_ROOT],
            data_dir=tmp_path / "data",
            settings_repository=PluginSettingsRepository(tmp_path / "plugin_settings.json"),
        )
        manager.set_enabled("quick_phrase", True)

        widget = manager.create_widget("quick_phrase")

        assert widget is not None
        assert widget.data_dir == tmp_path / "data" / "plugins" / "quick_phrase"


class TestQuickPhraseRepository:
    def test_missing_file_returns_empty_list(self, tmp_path: Path) -> None:
        """ファイルが無ければ空リストを返す。"""
        assert QuickPhraseRepository(tmp_path / "quick_phrases.json").load() == []

    def test_save_then_load_round_trip(self, tmp_path: Path) -> None:
        """保存した内容をそのまま読み込める。"""
        repository = QuickPhraseRepository(tmp_path / "quick_phrases.json")
        phrases = [QuickPhrase(title="挨拶", body="お疲れさまです。")]

        repository.save(phrases)

        assert repository.load() == phrases


class TestQuickPhraseTab:
    def test_flush_saves_edit_waiting_for_autosave(self, tmp_path: Path) -> None:
        """自動保存を待っている編集内容は、flush_pending_changesで即座に保存される。"""
        repository = QuickPhraseRepository(tmp_path / "quick_phrases.json")
        repository.save([QuickPhrase(title="挨拶")])
        tab = QuickPhraseTab(repository)
        tab._editor.setPlainText("お疲れさまです。")  # noqa: SLF001

        tab.flush_pending_changes()

        assert repository.load()[0].body == "お疲れさまです。"
```

実行例（画面の無い環境では `QT_QPA_PLATFORM=offscreen` を付ける）:

```bat
set PYTHONPATH=<EdgeManager本体のフォルダ>;<my_edge_plugins のフォルダ>;%PYTHONPATH%
set QT_QPA_PLATFORM=offscreen
python -m pytest tests
```

- テストでは、プラグインのモジュールが `plugins.quick_phrase.*` という名前で import される（本体が読み込むときの `edge_manager_plugin__quick_phrase.*` とは別名）。モジュール名に依存するコードを書かない。
- 本体と同じ読み込み経路の確認は `PluginLoader` / `PluginManager` で行う（`TestLoading`）。

---

## 14. コーディング規約（本体に合わせる場合）

読み込みには影響しないが、本体・同梱プラグインと揃えると保守しやすい。

- 全ファイルの先頭に `from __future__ import annotations`。
- 全ての関数・メソッドに型アノテーションと、日本語の Google スタイルの docstring を付ける。`Args` / `Returns` / `Raises` は、型と名前だけでは伝わらない情報がある場合に書く。
- コメントは日本語。「何をしているか」より「なぜそうしているか」を書く。
- クラス内のメソッドは、`__init__` の後に次の見出しで分ける（該当が無い見出しは省く）。

  ```python
      # ====================
      # Public
      # ====================
      ...
      # ====================
      # Override
      # ====================
      ...
      # ====================
      # Private
      # ====================
  ```

- 非公開の名前は `_` で始める。定数は `_UPPER_SNAKE_CASE`（モジュール内専用）または `UPPER_SNAKE_CASE`。
- ネストの深い `if` は早期リターンで平らにする。
- パスは `pathlib.Path` で扱う（`os.path` は使わない）。
- ログのメッセージは f 文字列で書く（本体の慣習）。
- Qt の仮想メソッドのオーバーライドで命名規則の警告が出る場合は `# noqa: N802  Qtのオーバーライド規約に合わせる` を付ける。

ruff を使う場合の設定（本体と同じ。プラグイン内の相対importは許可する）:

```toml
[tool.ruff]
line-length = 120
target-version = "py39"

[tool.ruff.lint]
select = ["E", "W", "F", "I", "N", "UP", "B", "PTH", "ANN", "TID"]
ignore = ["ANN401"]

[tool.ruff.lint.isort]
force-sort-within-sections = true
known-first-party = ["main"]

[tool.ruff.lint.flake8-tidy-imports]
ban-relative-imports = "all"

[tool.ruff.lint.per-file-ignores]
# プラグインは独立したフォルダとして読み込まれるため、フォルダ内のファイル同士は相対importを使う
"plugins/*/*.py" = ["TID252"]
```

---

## 15. 配布・導入

**1ファイルへの梱包**（リポジトリのルートで実行）:

```powershell
python -m main.utility.pack_plugin plugins\quick_phrase
```

既定では `dist\plugins\quick_phrase.emplugin` が作られる。出力先を変える場合は第2引数に指定する。
同梱プラグインをすべて個別ファイルへ梱包する場合は `python -m main.utility.pack_plugin --all plugins` を使う。
アーカイブ直下には `plugin_widget.py`、`__init__.py`、その他のモジュールや画像が元の相対配置のまま格納される。`__pycache__`、`.git`、各種ツールのキャッシュ、`.pyc` は自動で除外される。`.emplugin` の実体はZIPだが、利用者が展開する必要はない。

**導入**（使う人の手順）:

1. GitHub Releasesで公開されているプラグインは、トレイの「プラグイン → プラグインマネージャー...」を開き、追加登録済みのダウンロード先を選んで「インストール」を押す。追加登録がない場合は既定の置き場が使われる。
   - 一覧の名称は初版のRelease本文の先頭に `表示名: 定型文` のように書くと指定でき、残りの本文が基本説明になる。マネージャーは最古バージョンの本文を説明に使うため、2版目以降は修正内容だけを書いてよい。表示名を省略した場合はプラグインIDを表示する。
   - 手動で導入する場合は、`quick_phrase.emplugin`（推奨）、または従来どおりプラグインのフォルダ `quick_phrase` を、`%APPDATA%\EdgeManager\plugins\` にコピーする。
   - または、プラグインのフォルダを入れた親フォルダ（共有フォルダでもよい）を、トレイの「Option → 追加のプラグインフォルダ → フォルダを追加...」で登録する。
2. 手動で配置した場合は、トレイの「プラグイン → 再読み込み」を押す。プラグインマネージャーからの操作は自動で再読み込みされる。
3. トレイの「プラグイン」で、表示名にチェックを入れる。

**更新**: `.emplugin` または各コードファイルを上書きし、「プラグイン → 再読み込み」を押す。`.emplugin` は保存データと別ファイルなので、差し替えてもデータは維持される。従来形式を `%APPDATA%\EdgeManager\plugins\` に置いた場合、**フォルダごと削除してから入れ直すと保存データも消える**（[7.1節](#71-保存先)）。

GitHub Releasesを使って配布・自動更新する場合は、プラグインクラスに `VERSION = "1.0.0"` のようなSemantic Versionを設定する。Release名を `Plugin <プラグインID> v1.0.0`、添付ファイル名を `<プラグインID>.emplugin` にして公開するとプラグインマネージャーの一覧に載り、既定のユーザープラグイン置き場にインストールされたものは起動時に更新される。例は `Plugin quick_phrase v1.0.0` と `quick_phrase.emplugin`。追加登録したフォルダはマネージャーで保存先に選べるが、自動更新はされない。

**削除**: プラグインマネージャーから導入した `.emplugin` は、同じ画面の「アンインストール」で削除できる。保存データは残る。手動配置したものは、トレイでチェックを外して無効化してから `.emplugin` または従来形式のフォルダを削除する。従来形式ではコードと保存データが同じフォルダにあるため、フォルダの削除でデータも消える。

**配布物に含めないもの**: `__pycache__`、テストコード、開発用スクリプト、開発中に作ったデータファイル。

---

## 16. 実装後のチェックリスト

**読み込み**

- [ ] フォルダ名（プラグインID）が半角英小文字・数字・`_` のスネークケースになっている
- [ ] フォルダ直下に `plugin_widget.py` があり、`EdgeManagerPlugin` のサブクラスが1つだけ定義されている
- [ ] プラグインクラスの `VERSION` が `1.0.0` 形式で更新されている
- [ ] 複数ファイルの場合、`__init__.py` があり、フォルダ内の参照はすべて相対import
- [ ] 配布時は `pack_plugin` で `.emplugin` を作り、それ単体を探索フォルダに置いて読み込める
- [ ] 本体からの import は `main.core` / `main.ui` からだけ
- [ ] モジュールのトップレベルに副作用（スレッド開始・シグナル接続・ファイル書き込み）が無い
- [ ] 標準ライブラリと PySide6 以外の外部パッケージを使っていない
- [ ] Python 3.9 で動く（`match` 文や、実行時に評価される `X | Y` が無い）。全ファイルに `from __future__ import annotations` がある

**プラグインクラス**

- [ ] `DISPLAY_NAME`・`ORDER_PRIORITY`（必要なら `STYLESHEET`）をクラス属性で定義している
- [ ] コンストラクタが `(self, data_dir: Path, parent: QWidget | None = None)` で、最初に `super().__init__(data_dir, parent)` を呼んでいる
- [ ] コンストラクタに重い処理が無い（必要なものは後回し・作業スレッド）

**データ**

- [ ] 保存先は `self.data_dir` の中だけで、ファイル名がコードのファイル名と重ならない
- [ ] JSON は `read_json_*` / `write_json_*` を使い、壊れた項目は読み飛ばしてログに残している
- [ ] 遅延保存をするなら `flush_pending_changes()` をオーバーライドし、同期的に保存している
- [ ] 保存の失敗（`OSError`）を捕捉してログに記録し、ユーザーに知らせている

**見た目・操作**

- [ ] 色は配色トークンを使い、直接の色コードを書いていない（データとしての色を除く）
- [ ] `STYLESHEET` のセレクタは自プラグインのクラス名・プロパティ・オブジェクト名に限定され、クラス名に機能名の接頭辞が付いている
- [ ] `QApplication` 全体のスタイル・フォント・パレットを変更していない
- [ ] 横長（上端）と縦長（左右端）の両方で使え、大きな最小サイズ・固定サイズを設定していない
- [ ] ダイアログ・メッセージボックス・メニューに親ウィジェットを渡している
- [ ] Esc / Ctrl+Shift+P / Ctrl+1〜9 にショートカットを割り当てていない
- [ ] パネルの表示・非表示の通知を前提にしていない（`showEvent` はタブを開いたときに届く）

**後片付け**

- [ ] タイマー・ヘルパーの QObject はプラグインのウィジェットを親にしている
- [ ] スレッドは `daemon=True`。ループするスレッドは `destroyed` + `functools.partial` で停止させている
- [ ] 作業スレッドの中で例外を捕捉してログに記録し、ウィジェットには触れていない
- [ ] アプリ全体のシグナルには、`lambda` ではなくプラグイン配下の QObject のメソッドを接続している
- [ ] 親を持たないウィンドウ・ファイル・ハンドルを破棄時に閉じている

**動作確認**

- [ ] `PluginLoader([親フォルダ]).discover()` で発見され、`failures` が空
- [ ] 本体で有効化 → 操作 → 無効化 → 再有効化してもデータが残っている
- [ ] 編集の直後にアプリを終了しても、編集内容が保存されている
- [ ] 「再読み込み」を繰り返しても、動作が重複したり（シグナルが二重に呼ばれる等）エラーが出たりしない
- [ ] `%APPDATA%\EdgeManager\logs\edge_manager.log` にエラーや警告が出ていない

---

## 17. トラブルシューティング

| 症状 | 主な原因と対処 |
| --- | --- |
| トレイの「プラグイン」に出てこない | 配置の階層が違う（探索フォルダ → プラグインフォルダ → `plugin_widget.py` の順か）。ファイル名の誤り。追加フォルダとしてプラグインのフォルダそのものを登録しようとしている（親フォルダを登録する）。配置後に「再読み込み」していない |
| 「次のプラグインを読み込めませんでした」と通知される | import時の例外。ログを確認する。よくある原因: `__init__.py` が無いのに相対importしている、`import models` のような絶対import、Python 3.10 以降の書き方、`EdgeManagerPlugin` のサブクラスが無い |
| 通知に表示名が出て、タブが作られない | コンストラクタで例外。ログを確認する |
| `STYLESHEET` が効かない | 波括弧の対応の誤り（ログに警告）。f 文字列で `{{` `}}` にしていない。セレクタのクラス名の誤り。表示後にプロパティを変えたのに `unpolish` / `polish` していない。`QWidget` 直系の自作クラスに `WA_StyledBackground` が無い |
| 他のプラグインや本体の見た目が変わった | `STYLESHEET` のセレクタが限定されていない。クラス名が他のプラグインと重なっている。`QApplication` 全体のスタイルを変更している |
| ダイアログが出ない・裏に隠れる | 親ウィジェットを渡していない |
| 入力中に Esc を押すとパネルが隠れる | 本体の仕様。入力欄で Esc を使いたいなら `ShortcutOverride` を受け入れる（9.3節） |
| 自分のショートカットが効かない | 本体のキーと重なっている。タブを開いていない。パネルがアクティブでない（パネル内を一度クリックする） |
| 終了・無効化で編集内容が消える | `flush_pending_changes()` を実装していない、または非同期で保存している |
| パネルを開いても表示が古い | パネルの表示は通知されない。`showEvent`（タブを開いたとき）やユーザー操作で更新する（6.2節） |
| アプリが終了できない | デーモンでないスレッド、または `ThreadPoolExecutor` に止まらない処理が残っている |
| 無効化・再読み込みでアプリが落ちる | 実行中の `QThread` が破棄された |
| 再読み込みのたびに処理が二重・三重に動く | モジュールのトップレベルでシグナル接続・スレッド開始をしている。アプリ全体のシグナルに `lambda` を接続している |
| パネルを狭くすると中身が切れる | 本体はプラグインの最小サイズを守らない。`QSplitter` / `QScrollArea` / 折り返しで狭さに対応する |
| ログに何も出ない | `print()` を使っている。作業スレッドの例外を捕捉していない |
