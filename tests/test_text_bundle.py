from __future__ import annotations

import codecs
from pathlib import Path
import tempfile
import unittest

from main.core import PluginLoader
from plugins.text_bundle.codec import decode_bundle, encode_bundle
from plugins.text_bundle.file_io import read_text_file, write_bundled_file
from plugins.text_bundle.models import BundledFile, BundleFormat


class TextBundleCodecTest(unittest.TestCase):
    def test_both_formats_preserve_content_and_metadata(self) -> None:
        files = [
            BundledFile(path="src/main.py", text='print("hello")\r\n', encoding="utf-8"),
            BundledFile(path="docs/説明.txt", text="1行目\n2行目", encoding="cp932"),
            BundledFile(path="config/settings.ini", text="enabled=true\r", bom=True),
        ]

        for bundle_format in BundleFormat:
            with self.subTest(bundle_format=bundle_format):
                encoded = encode_bundle(files, bundle_format)
                self.assertEqual(decode_bundle(encoded), files)

    def test_file_io_preserves_utf8_bom(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            source = root / "source.txt"
            target = root / "output" / "source.txt"
            source.write_bytes(codecs.BOM_UTF8 + "本文\r\n".encode("utf-8"))

            bundled = read_text_file(source, "source.txt")
            self.assertEqual(bundled, BundledFile("source.txt", "本文\r\n", "utf-8", True))

            write_bundled_file(target, bundled)
            self.assertEqual(target.read_bytes(), source.read_bytes())


class TextBundleCompatibilityTest(unittest.TestCase):
    def test_current_plugin_loader_discovers_text_bundle(self) -> None:
        repository = Path(__file__).resolve().parents[1]
        loader = PluginLoader([repository / "plugins"])

        discovered = loader.discover()

        self.assertIn("text_bundle", discovered)
        self.assertFalse([failure for failure in loader.failures if failure.plugin_id == "text_bundle"])
        plugin_class = discovered["text_bundle"].plugin_class
        self.assertEqual(plugin_class.DISPLAY_NAME, "テキスト圧縮")
        self.assertEqual(plugin_class.VERSION, "1.0.0")


if __name__ == "__main__":
    unittest.main()
