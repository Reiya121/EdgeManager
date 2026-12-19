from __future__ import annotations

import codecs
from pathlib import Path
import tempfile
import unittest

from main.core import PluginLoader
from plugins.character_db.characters import duplicate_character, new_character
from plugins.character_db.document import decode_document
from plugins.character_db.js_literal import JsSpecial
from plugins.character_db.source_file import write_atomically


class CharacterDocumentTest(unittest.TestCase):
    def test_javascript_document_round_trip_preserves_wrapper_and_file_format(self) -> None:
        source_text = (
            "// character data\r\n"
            "const ignored = [1, 2];\r\n"
            "const characters = [\r\n"
            "  { id: 'char01', name: \"アリス\", tags: ['hero'], enabled: true, note: undefined },\r\n"
            "];\r\n"
            "export { characters };\r\n"
        )
        source = codecs.BOM_UTF8 + source_text.encode("utf-8")

        document = decode_document(source)

        self.assertTrue(document.bom)
        self.assertEqual(document.newline, "\r\n")
        self.assertEqual(document.entries[0]["id"], "char01")
        self.assertEqual(document.entries[0]["name"], "アリス")
        self.assertIs(document.entries[0]["note"], JsSpecial.UNDEFINED)

        document.entries[0]["name"] = "アリス改"
        encoded = document.encode()
        restored = decode_document(encoded)
        self.assertEqual(restored.entries, document.entries)
        self.assertIn("const ignored = [1, 2];", restored.prefix)
        self.assertIn("export { characters };", restored.suffix)
        self.assertTrue(encoded.startswith(codecs.BOM_UTF8))
        self.assertIn(b"\r\n", encoded)

    def test_character_creation_and_duplication_assign_unique_ids(self) -> None:
        entries = [
            {"id": "char01", "name": "Alice", "imageUrl": "/images/char01.png"},
            {"id": "char02", "name": "Bob", "imageUrl": "/images/char02.png"},
        ]

        created = new_character(entries)
        duplicated = duplicate_character(entries[0], entries)

        self.assertEqual(created["id"], "char03")
        self.assertEqual(duplicated["id"], "char03")
        self.assertEqual(duplicated["name"], "Alice（コピー）")
        self.assertEqual(duplicated["imageUrl"], "/images/char03.png")

    def test_atomic_write_replaces_the_destination(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            path = Path(temporary_dir) / "characters.js"
            path.write_bytes(b"old")

            write_atomically(path, b"new")

            self.assertEqual(path.read_bytes(), b"new")
            self.assertEqual(list(path.parent.glob(".*.tmp")), [])


class CharacterDbCompatibilityTest(unittest.TestCase):
    def test_current_plugin_loader_discovers_character_db(self) -> None:
        repository = Path(__file__).resolve().parents[1]
        loader = PluginLoader([repository / "plugins"])

        discovered = loader.discover()

        self.assertIn("character_db", discovered)
        self.assertFalse([failure for failure in loader.failures if failure.plugin_id == "character_db"])
        plugin_class = discovered["character_db"].plugin_class
        self.assertEqual(plugin_class.DISPLAY_NAME, "キャラDB")
        self.assertEqual(plugin_class.VERSION, "1.0.0")


if __name__ == "__main__":
    unittest.main()
