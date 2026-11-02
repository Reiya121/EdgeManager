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

## アイコンの再生成

`main/resources/icon.svg` を変更した場合に実行します。Pillow も必要です。

```powershell
python -m pip install --user Pillow
python -m main.utility.make_icon
```
