import threading
import unittest
from unittest.mock import patch

from betty.skills import mouse_activity


class MouseActivityTests(unittest.TestCase):
    def test_linux_missing_hyprctl_is_reported_without_importing_pyautogui(self):
        stop = threading.Event()
        with (
            patch.object(mouse_activity.sys, "platform", "linux"),
            patch.object(
                mouse_activity.subprocess,
                "run",
                side_effect=FileNotFoundError("hyprctl"),
            ),
            patch.dict("sys.modules", {"pyautogui": None}),
            patch.object(stop, "wait", side_effect=lambda _interval: stop.set()),
            patch("builtins.print") as print_message,
        ):
            mouse_activity.monitor_mouse_activity(stop)

        print_message.assert_called_once()
        self.assertIn("hyprctl não encontrado", print_message.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
