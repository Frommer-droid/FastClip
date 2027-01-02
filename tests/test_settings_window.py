from __future__ import annotations

import unittest

from PySide6.QtWidgets import QApplication

from app.ui.settings_window import SettingsWindow


class SettingsWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.window = SettingsWindow()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.hide)

    def test_autostart_state_controls_elevated_checkbox_without_signals(self) -> None:
        main_events: list[bool] = []
        elevated_events: list[bool] = []
        self.window.autostart_changed.connect(main_events.append)
        self.window.elevated_autostart_changed.connect(elevated_events.append)

        self.window.set_autostart_state(enabled=False, elevated=True)
        self.assertFalse(self.window._autostart_checkbox.isChecked())
        self.assertFalse(self.window._elevated_autostart_checkbox.isEnabled())
        self.assertFalse(self.window._elevated_autostart_checkbox.isChecked())

        self.window.set_autostart_state(enabled=True, elevated=False)
        self.assertTrue(self.window._autostart_checkbox.isChecked())
        self.assertTrue(self.window._elevated_autostart_checkbox.isEnabled())
        self.assertFalse(self.window._elevated_autostart_checkbox.isChecked())

        self.window.set_autostart_state(enabled=True, elevated=True)
        self.assertTrue(self.window._autostart_checkbox.isChecked())
        self.assertTrue(self.window._elevated_autostart_checkbox.isEnabled())
        self.assertTrue(self.window._elevated_autostart_checkbox.isChecked())

        self.assertEqual(main_events, [])
        self.assertEqual(elevated_events, [])

    def test_running_as_admin_updates_status_and_relaunch_button(self) -> None:
        relaunch_clicks: list[bool] = []
        self.window.relaunch_as_admin_requested.connect(
            lambda: relaunch_clicks.append(True)
        )

        self.window.set_running_as_admin(False)
        self.assertFalse(self.window._relaunch_admin_button.isHidden())
        self.assertEqual(
            self.window._privilege_status_label.property("elevated"), "false"
        )
        self.assertIn("UIPI", self.window._privilege_status_label.text())

        self.window._relaunch_admin_button.click()
        self.assertEqual(relaunch_clicks, [True])

        self.window.set_running_as_admin(True)
        self.assertTrue(self.window._relaunch_admin_button.isHidden())
        self.assertEqual(
            self.window._privilege_status_label.property("elevated"), "true"
        )
        self.assertIn("правами администратора", self.window._privilege_status_label.text())


if __name__ == "__main__":
    unittest.main()
