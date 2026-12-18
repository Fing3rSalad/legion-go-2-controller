import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.steam_keyboard import EV_KEY, INPUT_EVENT, KEY_F24, KeyboardShortcut, keyboard_presses


class SteamKeyboardTests(unittest.TestCase):
    def test_only_press_events_open_the_keyboard(self):
        events = [(EV_KEY, KEY_F24, 1), (EV_KEY, KEY_F24, 2), (EV_KEY, KEY_F24, 0),
                  (EV_KEY, 59, 1), (0, 0, 0), (EV_KEY, KEY_F24, 1)]
        data = b"".join(INPUT_EVENT.pack(0, 0, *event) for event in events)
        self.assertEqual(keyboard_presses(data), 2)

    def test_does_not_open_an_ambiguous_virtual_keyboard(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for number in (1, 2):
            device = root / f"input{number}"
            device.mkdir()
            (device / f"event{number}").touch()
            (device / "name").write_text("InputPlumber Keyboard\n")
        keyboard = KeyboardShortcut()
        with patch("backend.steam_keyboard.Path", return_value=root), patch("backend.steam_keyboard.os.open") as open_device:
            keyboard._open()
        open_device.assert_not_called()
        self.assertIsNone(keyboard.fd)
