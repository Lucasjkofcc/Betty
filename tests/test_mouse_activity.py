import struct
import threading
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from betty.skills import input_activity, mouse_activity


def _stop_after_first_wait(stop):
    return patch.object(stop, "wait", side_effect=lambda _interval: stop.set())


class MouseActivityTests(unittest.TestCase):
    def setUp(self):
        mouse_activity._last_movement = None
        mouse_activity._last_position = None

    def test_linux_falls_back_to_hyprctl_and_reports_missing_binary(self):
        stop = threading.Event()
        with (
            patch.object(mouse_activity.sys, "platform", "linux"),
            patch.object(mouse_activity, "_start_evdev", return_value=(None, "sem permissão")),
            patch.object(
                mouse_activity.subprocess,
                "run",
                side_effect=FileNotFoundError("hyprctl"),
            ),
            patch.dict("sys.modules", {"pyautogui": None}),
            _stop_after_first_wait(stop),
            patch("builtins.print") as print_message,
        ):
            mouse_activity.monitor_mouse_activity(stop)

        messages = [call.args[0] for call in print_message.call_args_list]
        self.assertIn("via hyprctl", messages[0])
        self.assertIn("sem permissão", messages[0])
        self.assertIn("hyprctl não encontrado", messages[1])
        self.assertEqual(mouse_activity.activity_backend(), "hyprctl")

    def test_evdev_backend_is_preferred_and_needs_no_wm(self):
        stop = threading.Event()
        reader = MagicMock()
        reader.last_activity = datetime.now().timestamp()
        reader.is_running.return_value = True
        with (
            patch.object(mouse_activity.sys, "platform", "linux"),
            patch.object(mouse_activity, "_start_evdev", return_value=(reader, None)),
            patch.object(mouse_activity.subprocess, "run") as run,
            _stop_after_first_wait(stop),
            patch("builtins.print"),
        ):
            mouse_activity.monitor_mouse_activity(stop)

        run.assert_not_called()
        self.assertEqual(mouse_activity.activity_backend(), "evdev")
        self.assertTrue(mouse_activity.mouse_active_within(60))

    def test_logind_used_when_idle_hint_is_published(self):
        stop = threading.Event()
        since = int((datetime.now() - timedelta(minutes=10)).timestamp() * 1_000_000)
        completed = MagicMock(stdout=f"IdleHint=yes\nIdleSinceHint={since}\n")
        with (
            patch.object(mouse_activity.sys, "platform", "linux"),
            patch.object(mouse_activity, "_start_evdev", return_value=(None, "x")),
            patch.object(mouse_activity.subprocess, "run", return_value=completed),
            _stop_after_first_wait(stop),
            patch("builtins.print"),
        ):
            mouse_activity.monitor_mouse_activity(stop)

        self.assertEqual(mouse_activity.activity_backend(), "logind")
        self.assertFalse(mouse_activity.mouse_active_within(5 * 60))
        self.assertTrue(mouse_activity.mouse_active_within(11 * 60))


class InputDeviceTests(unittest.TestCase):
    def test_classifies_keyboard_and_mouse_from_sysfs_capabilities(self):
        keyboard = {"ev": "120013", "key": "fffffffffffffffe", "rel": "0"}
        mouse = {"ev": "17", "key": "1f0000 0 0 0 0", "rel": "1943"}
        speaker = {"ev": "21", "key": "0", "rel": "0"}
        self.assertEqual(input_activity.classify_device(keyboard), "keyboard")
        self.assertEqual(input_activity.classify_device(mouse), "pointer")
        self.assertIsNone(input_activity.classify_device(speaker))

    def test_parses_raw_input_events(self):
        data = struct.pack("llHHi", 1, 2, 1, 30, 1) + struct.pack("llHHi", 1, 2, 0, 0, 0)
        self.assertEqual(input_activity.parse_events(data), [(1, 30, 1), (0, 0, 0)])

    def test_reader_records_time_but_not_keys_and_isolates_listener_errors(self):
        reader = input_activity.InputActivityReader()
        received = []
        reader.add_listener(lambda event: (_ for _ in ()).throw(RuntimeError("x")))
        reader.add_listener(received.append)
        with patch("builtins.print"):
            reader._dispatch(input_activity.InputEvent("/dev/x", "keyboard", 1, 30, 1, 0.0))
        self.assertEqual(len(received), 1)


if __name__ == "__main__":
    unittest.main()
