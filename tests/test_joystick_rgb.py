import unittest
from unittest.mock import patch

from backend.joystick_rgb import JoystickRgb, Reading, WAKE_SETTLE_SECONDS, WAKE_WINDOW_SECONDS


class JoystickRgbTests(unittest.TestCase):
    def setUp(self):
        self.device = 10
        self.get_device = self.enterContext(patch.object(JoystickRgb, "_device", side_effect=lambda: self.device))
        self.snapshot = self.enterContext(patch.object(JoystickRgb, "_snapshot", return_value=self.reading(60)))
        self.rgb = JoystickRgb()
        self.rgb.offset = 0
        self.rgb.steam_supported = True
        self.snapshot.reset_mock()

    @staticmethod
    def reading(brightness):
        return Reading({"enabled": "true", "brightness": str(brightness)}, 100, (255, 255, 255), "1")

    def test_steady_state_never_queries_the_hardware(self):
        for n in range(30):
            self.rgb.check_resume(n, 0)
        self.snapshot.assert_not_called()

    def test_resume_restores_brightness_and_stops_reading_after_the_window(self):
        self.snapshot.return_value = self.reading(0)
        with patch.object(self.rgb, "_write") as write, patch.object(self.rgb, "_read", return_value="60"):
            self.rgb.check_resume(10, 1)
            self.rgb.check_resume(10 + WAKE_SETTLE_SECONDS, 1)
            write.assert_called_once_with("brightness", "60")
        self.snapshot.reset_mock()
        self.rgb.check_resume(11 + WAKE_WINDOW_SECONDS, 1)
        self.snapshot.assert_not_called()

    def test_controller_reenumeration_starts_recovery_even_without_suspend(self):
        self.device = None
        self.rgb.check_resume(1, 0)
        self.snapshot.assert_not_called()
        self.device = 20
        self.rgb.check_resume(2, 0)
        self.snapshot.assert_called_once()

    def test_desktop_transition_uses_the_last_steam_brightness(self):
        self.rgb.steam_session = True
        self.rgb.steam_brightness = (80, 1)
        self.snapshot.return_value = self.reading(0)
        with patch.object(self.rgb, "_write") as write, patch.object(self.rgb, "_read", return_value="80"):
            self.rgb.check_resume(11, 0)
            self.rgb.check_resume(11 + WAKE_SETTLE_SECONDS, 0)
            write.assert_called_once_with("brightness", "80")
