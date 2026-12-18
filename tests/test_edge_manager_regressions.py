"""Edge Manager本体で報告された操作・マルチモニター不具合の回帰テスト。"""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from main.core.models import EdgeModeSettings
from main.core.repository import EdgeModeSettingsRepository
from main.ui.edge_display_controller import EdgeAutoHideController, _is_neighbor_on_edge
from main.ui.global_hotkey import normalize_hotkey
from main.ui.settings_dialog import SettingsDialog
from main.ui.tray import _defer_until_tray_menu_closed, _prepare_attention_dialog


class GlobalHotkeyInputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_tab_can_be_entered_as_part_of_the_force_show_hotkey(self) -> None:
        dialog = SettingsDialog(EdgeModeSettings(global_hotkey=""))
        edit = dialog._global_hotkey_edit
        self.assertEqual(edit.finishingKeyCombinations(), [])

        edit.show()
        edit.setFocus()
        QTest.keyClick(edit, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
        QApplication.processEvents()

        sequence = edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        self.assertEqual(sequence, "Ctrl+Tab")
        self.assertEqual(normalize_hotkey(sequence), "Ctrl+Tab")
        dialog.close()

    def test_additional_windows_virtual_keys_are_supported(self) -> None:
        for sequence in (
            "Ctrl+CapsLock",
            "Ctrl+Print",
            "Ctrl+NumLock",
            "Ctrl+ScrollLock",
            "Ctrl+Media Play",
            "Ctrl+Volume Up",
            "Ctrl+Num+1",
            "Ctrl+;",
        ):
            with self.subTest(sequence=sequence):
                self.assertEqual(normalize_hotkey(sequence), sequence)


class MultiMonitorHideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_right_edge_of_left_monitor_is_an_internal_boundary(self) -> None:
        main = QRect(0, 0, 1920, 1080)
        sub = QRect(1920, 0, 1920, 1080)
        self.assertTrue(_is_neighbor_on_edge(main, sub, "right"))

    def test_forced_panel_on_internal_edge_is_parked_outside_all_monitors_when_hidden(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = EdgeModeSettingsRepository(Path(directory) / "edge.json")
            repository.save(EdgeModeSettings(enabled=False, edge="right", global_hotkey=""))
            content = QWidget()
            controller = EdgeAutoHideController(content, repository)
            screen = QGuiApplication.primaryScreen()
            self.assertIsNotNone(screen)
            controller._current_screen = screen
            controller._panel_visible = True
            controller._panel.setGeometry(QRect(1500, 0, 420, 1080))
            controller._panel.show()
            parked = QRect(4000, 0, 420, 1080)

            with (
                patch("main.ui.edge_display_controller._has_neighbor_screen", return_value=True),
                patch.object(controller, "_initial_off_screen_geometry", return_value=parked),
                patch.object(controller, "_release_keyboard_focus"),
            ):
                controller._hide_panel()

            self.assertFalse(controller._panel_visible)
            self.assertEqual(controller._panel.geometry(), parked)
            self.assertIsNone(controller._current_screen)
            self.assertIsNone(controller._animation)
            controller._panel.close()


class FullscreenUpdateUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_reload_work_is_deferred_until_the_tray_action_returns(self) -> None:
        completed: list[bool] = []
        _defer_until_tray_menu_closed(lambda: completed.append(True))
        self.assertEqual(completed, [])

        QApplication.processEvents()

        self.assertEqual(completed, [True])

    def test_update_dialog_is_application_modal_and_stays_on_top(self) -> None:
        dialog = QMessageBox(QMessageBox.Icon.Question, "Edge Manager", "更新しますか？")
        _prepare_attention_dialog(dialog)

        self.assertTrue(dialog.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        self.assertEqual(dialog.windowModality(), Qt.WindowModality.ApplicationModal)
        self.assertTrue(dialog.testOption(QMessageBox.Option.DontUseNativeDialog))
        dialog.close()


if __name__ == "__main__":
    unittest.main()
