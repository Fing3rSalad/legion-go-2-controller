import unittest

from backend import button_keys
from backend.game_profiles import profile


class ButtonActionTests(unittest.TestCase):
    def test_generates_keyboard_mouse_and_steam_events(self):
        expected = {
            "Enter": [{"keyboard": "KeyEnter"}],
            "MouseMiddle": [{"mouse": {"button": "Middle"}}],
            "SteamKeyboard": [{"keyboard": "KeyF24"}],
        }
        for action, events in expected.items():
            with self.subTest(action=action):
                self.assertEqual(button_keys.target_events(action), events)

    def test_unassigned_right_button_keeps_its_default(self):
        self.assertEqual(button_keys.configured_keys({"m1": "F1", "m2": "default"}), {"m1": "F1"})

    def test_game_profile_accepts_both_right_buttons_and_mouse_clicks(self):
        settings = {"mode": "right", "controller": "ds5-edge",
                    "buttons": {"m1": "MouseLeft", "m2": "MouseRight", "page": "Insert"}}
        self.assertEqual(profile(settings, button_keys), settings)

    def test_removed_screenshot_action_preserves_other_game_settings(self):
        mappings = {"m1": "SteamScreenshot", "m2": "SteamKeyboard", "page": "F12"}
        expected = {"m2": "SteamKeyboard", "page": "F12"}
        settings = {"mode": "left", "controller": "ds5-edge", "enabled": False, "buttons": mappings}
        self.assertEqual(button_keys.configured_keys(mappings), expected)
        self.assertEqual(profile(settings, button_keys), {**settings, "buttons": expected})
