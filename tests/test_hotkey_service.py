from __future__ import annotations

import ctypes
import os
import unittest
from unittest.mock import MagicMock, patch

from app.config.constants import HOTKEY_MODIFIER_SCANCODE, HOTKEY_TRIGGER_SCANCODE
from app.services.hotkey_service import (
    HC_ACTION,
    KBDLLHOOKSTRUCT,
    LLKHF_EXTENDED,
    VK_LCONTROL,
    WM_KEYDOWN,
    WM_KEYUP,
    HotkeyService,
)


@unittest.skipUnless(os.name == "nt", "Windows keyboard hook requires Windows")
class HotkeyServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = HotkeyService(
            modifier_scancode=HOTKEY_MODIFIER_SCANCODE,
            trigger_scancode=HOTKEY_TRIGGER_SCANCODE,
        )
        self.service._call_next_hook_ex = MagicMock(return_value=0)
        self.emitted_count = 0
        self.service.hotkey_pressed.connect(self._on_hotkey)

    def _on_hotkey(self) -> None:
        self.emitted_count += 1

    def _send_key(self, msg: int, scancode: int, flags: int = 0) -> int:
        event = KBDLLHOOKSTRUCT(
            vkCode=0,
            scanCode=scancode,
            flags=flags,
            time=0,
            dwExtraInfo=0,
        )
        return int(self.service._keyboard_proc(HC_ACTION, msg, ctypes.addressof(event)))

    def test_left_ctrl_scancode_resolves_to_vk_lcontrol(self) -> None:
        self.assertEqual(self.service._modifier_vk, VK_LCONTROL)

    def test_ctrl_plus_trigger_emits_once_and_suppresses_trigger(self) -> None:
        with patch.object(self.service, "_is_modifier_physically_down", return_value=True):
            self.assertEqual(self._send_key(WM_KEYDOWN, HOTKEY_MODIFIER_SCANCODE), 0)
            self.assertEqual(self._send_key(WM_KEYDOWN, HOTKEY_TRIGGER_SCANCODE), 1)
            # Key repeat while held down stays suppressed without duplicate emit.
            self.assertEqual(self._send_key(WM_KEYDOWN, HOTKEY_TRIGGER_SCANCODE), 1)
            self.assertEqual(self._send_key(WM_KEYUP, HOTKEY_TRIGGER_SCANCODE), 1)
            self.assertEqual(self._send_key(WM_KEYUP, HOTKEY_MODIFIER_SCANCODE), 0)

        self.assertEqual(self.emitted_count, 1)

    def test_sticky_modifier_after_missed_keyup_in_elevated_window_resyncs(self) -> None:
        # Modifier down was seen in a normal window, then released inside an elevated
        # window so WM_KEYUP never reached our low-level hook.
        self._send_key(WM_KEYDOWN, HOTKEY_MODIFIER_SCANCODE)
        self.assertTrue(self.service._is_modifier_pressed)

        with patch.object(self.service, "_is_modifier_physically_down", return_value=False):
            result = self._send_key(WM_KEYDOWN, HOTKEY_TRIGGER_SCANCODE)

        self.assertEqual(result, 0)
        self.assertEqual(self.emitted_count, 0)
        self.assertFalse(self.service._is_modifier_pressed)
        self.assertFalse(self.service._trigger_latched)
        self.assertFalse(self.service._suppress_trigger_key)

    def test_sticky_suppress_flag_recovers_after_missed_keyups(self) -> None:
        with patch.object(self.service, "_is_modifier_physically_down", return_value=True):
            self._send_key(WM_KEYDOWN, HOTKEY_MODIFIER_SCANCODE)
            self.assertEqual(self._send_key(WM_KEYDOWN, HOTKEY_TRIGGER_SCANCODE), 1)

        # Both Ctrl and trigger keyups were lost in an elevated window; now user types plain Q.
        with patch.object(self.service, "_is_modifier_physically_down", return_value=False):
            self.assertEqual(self._send_key(WM_KEYDOWN, HOTKEY_TRIGGER_SCANCODE), 0)
            self.assertEqual(self._send_key(WM_KEYUP, HOTKEY_TRIGGER_SCANCODE), 0)

        self.assertEqual(self.emitted_count, 1)

    def test_modifier_held_from_elevated_window_still_triggers_hotkey(self) -> None:
        # Hook missed Ctrl keydown in an elevated window, but Left Ctrl is physically down.
        self.assertFalse(self.service._is_modifier_pressed)
        with patch.object(self.service, "_is_modifier_physically_down", return_value=True):
            result = self._send_key(WM_KEYDOWN, HOTKEY_TRIGGER_SCANCODE)

        self.assertEqual(result, 1)
        self.assertEqual(self.emitted_count, 1)
        self.assertTrue(self.service._is_modifier_pressed)

    def test_right_ctrl_does_not_trigger_hotkey(self) -> None:
        with patch.object(self.service, "_is_modifier_physically_down", return_value=False):
            self._send_key(WM_KEYDOWN, HOTKEY_MODIFIER_SCANCODE, flags=LLKHF_EXTENDED)
            result = self._send_key(WM_KEYDOWN, HOTKEY_TRIGGER_SCANCODE)

        self.assertEqual(result, 0)
        self.assertEqual(self.emitted_count, 0)
        self.assertFalse(self.service._is_modifier_pressed)


if __name__ == "__main__":
    unittest.main()
