# EdgeManager のビルド

コマンドはすべてリポジトリのルートで実行します。

## 開発環境での起動

モジュールとして起動する場合:

```powershell
python -m main
```

`main.py` を直接起動する場合:

```powershell
python main\main.py
```

## 本体 EXE

初回と `requirements-build.txt` が更新されたときは、現在のWindowsユーザーのPython環境へビルド依存関係を導入します。

```powershell
python -m pip install --user -r requirements-build.txt
```

開発中の動作確認用EXEは、次のコマンドでビルドします。

```powershell
python -m PyInstaller --noconfirm --clean EdgeManager.spec
```

生成物は `dist\EdgeManager.exe` です。ビルド時は実行中の EdgeManager を終了してください。

GitHub Releaseへ登録する配布用EXEは、公開予定のバージョンを指定してビルドします。

```powershell
python -m main.utility.build_release 1.0.1
```

指定したバージョンと `main/core/version.py` の `APP_VERSION` が異なる場合は、古い
バージョン情報を埋め込んだEXEを公開しないよう、ビルドを開始せずエラーにします。

## プラグインの1ファイル化

プラグインフォルダは、次のコマンドで配布用の `.emplugin`（ZIP形式）にできます。

```powershell
python -m main.utility.pack_plugin --all plugins
```

生成物は既定で `dist\plugins\<プラグインID>.emplugin` です。EdgeManagerは従来のフォルダ形式と `.emplugin` の両方を読み込めます。1件だけ作る場合は、例えば `python -m main.utility.pack_plugin plugins\memo` とします。

### R.S. プラグインの限定配布

作成者のPCで Google スプレッドシートへの接続を済ませてから、次のコマンドを実行します。

```powershell
python -m main.utility.pack_rs_plugin
```

`dist\rs-private\rs_plugin.emplugin` には接続先IDと OAuth クライアント情報が入ります。Git には登録せず、関係者にだけ渡してください。利用者はファイルを置いたフォルダを EdgeManager の「追加のプラグインフォルダ」に登録し、R.S. タブで「Google アカウントで接続」を押します。利用者の Google アカウントには共有シートの編集権限が必要です。OAuth の公開ステータスが「テスト中」の場合は、そのアカウントをテストユーザーにも追加します。

### プラグインのバージョンとRelease

各プラグインクラスの `VERSION` に、`1.0.0` 形式のバージョンを設定します。

```python
class MemoPlugin(EdgeManagerPlugin):
    DISPLAY_NAME = "メモ"
    VERSION = "1.0.0"
```

GitHub Releaseは次の規約で公開します。ここで使うプラグイン名は表示名ではなく、フォルダ名・ファイル名と同じプラグインIDです。

- Release名: `Plugin <プラグインID> v<バージョン>`（例: `Plugin memo v1.0.0`）
- 添付ファイル: `<プラグインID>.emplugin`（例: `memo.emplugin`）
- DraftおよびPrereleaseではなく、公開Releaseにする
- 初版のRelease本文: 先頭行に任意で `表示名: メモ` を書き、空行の後にプラグインの基本説明を書く

タグ名はGitHubリポジトリ内で一意なら任意ですが、`plugin-<プラグインID>-v<バージョン>`（例: `plugin-memo-v1.0.0`）を推奨します。

この規約に合うReleaseは「プラグイン → プラグインマネージャー...」に掲載され、最古バージョンのRelease本文が基本説明として表示されます。2版目以降の本文は修正内容だけで構いません。利用者は追加登録済みのプラグインフォルダを選んで導入できます。追加登録がない場合は、既定のユーザープラグイン置き場が使われます。

EdgeManagerは起動時にReleaseを確認し、新しいバージョンがあれば既定のユーザープラグイン置き場へ自動的にダウンロードして再読み込みします。トレイの「プラグイン → 更新を確認」から手動確認もできます。追加登録したフォルダ内のプラグインは、開発中のコードや共有フォルダを意図せず変更しないよう自動更新の対象外です（プラグインマネージャーで明示的に操作することはできます）。

## アイコンの再生成

`main/resources/icon.svg` を変更した場合に実行します。Pillow も必要です。

```powershell
python -m pip install --user Pillow
python -m main.utility.make_icon
```

## バージョンの更新手順

1. `main/core/version.py` を更新

```python
APP_VERSION = "1.0.1"
```

2. 変更をコミット

3. 公開予定バージョンを指定して本体EXEをビルド

```powershell
python -m main.utility.build_release 1.0.1
```

4. GitHubで同じバージョンのタグを作成（`v1.0.1`）

5. そのタグからGitHub Releaseを作成し、`dist/EdgeManager.exe`を添付

6. ReleaseをDraftではなく公開状態へ
