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

初回だけ、現在のWindowsユーザーのPython環境へビルド依存関係を導入します。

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
