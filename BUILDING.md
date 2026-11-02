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

本体をビルドします。

```powershell
python -m PyInstaller --noconfirm --clean EdgeManager.spec
```

生成物は `dist\EdgeManager.exe` です。ビルド時は実行中の EdgeManager を終了してください。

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

1.version.pyを更新
```python
APP_VERSION = "1.0.1"
```

2.変更をコミット

3.本体EXEをビルドします

4.GitHubでタグを作成(v1.0.1)

5.そのタグからGitHub Releaseを作成し、exeを添付

6.ReleaseをDraftではなく公開状態へ
