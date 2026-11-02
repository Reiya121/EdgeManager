"""Convert resources/icon.svg to a multi-resolution Windows icon.

Run once before building with PyInstaller:
    python -m main.utility.make_icon
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT_DIR = Path(__file__).resolve().parents[1]
SVG_FILE = ROOT_DIR / "resources" / "icon.svg"
ICO_FILE = ROOT_DIR / "resources" / "icon.ico"
TEMP_PNG = ROOT_DIR / "resources" / "_icon_512_tmp.png"


def main() -> None:
    if not SVG_FILE.is_file():
        raise FileNotFoundError(f"SVGが見つかりません: {SVG_FILE}")

    renderer = QSvgRenderer(str(SVG_FILE))
    if not renderer.isValid():
        raise RuntimeError(f"SVGを読み込めません: {SVG_FILE}")

    image = QImage(512, 512, QImage.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)

    painter = QPainter(image)
    try:
        renderer.render(painter)
    finally:
        painter.end()

    if not image.save(str(TEMP_PNG), "PNG"):
        raise RuntimeError("PNGへのレンダリングに失敗しました")

    try:
        with Image.open(TEMP_PNG) as source:
            source.convert("RGBA").save(
                ICO_FILE,
                format="ICO",
                sizes=[
                    (16, 16), (24, 24), (32, 32), (48, 48),
                    (64, 64), (128, 128), (256, 256),
                ],
            )
    finally:
        TEMP_PNG.unlink(missing_ok=True)

    print(f"Windows用アイコンを作成しました: {ICO_FILE}")


if __name__ == "__main__":
    main()
