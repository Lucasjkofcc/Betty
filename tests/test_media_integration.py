import unittest
from unittest.mock import patch

from betty.skills import media


class MediaIntegrationTests(unittest.TestCase):
    def test_linux_status_returns_track_and_player_state(self):
        responses = {
            ("playerctl", "metadata", "title"): "Never Gonna Give You Up",
            ("playerctl", "metadata", "artist"): "Rick Astley",
            ("playerctl", "status"): "Playing",
        }

        def fake_run(args, **kwargs):
            key = tuple(args)
            value = responses.get(key)
            if value is None:
                return type("Result", (), {"returncode": 1, "stdout": ""})()
            return type("Result", (), {"returncode": 0, "stdout": value})()

        with (
            patch.object(media.sys, "platform", "linux"),
            patch.object(media.sp, "run", side_effect=fake_run),
        ):
            result = media.media_status()

        self.assertEqual("playing", result["status"])
        self.assertEqual("Never Gonna Give You Up - Rick Astley", result["track"])

    def test_linux_search_opens_spotify_uri_without_choosing_a_result(self):
        with (
            patch.object(media.sys, "platform", "linux"),
            patch.object(media.sp, "Popen") as popen,
        ):
            result = media.media_play("Kessoku Band")

        self.assertEqual("search_opened", result["status"])
        command = popen.call_args.args[0]
        self.assertEqual("xdg-open", command[0])
        self.assertIn("spotify:search:", command[1])

    def test_linux_controls_report_unavailable_player(self):
        with (
            patch.object(media.sys, "platform", "linux"),
            patch.object(media, "_linux_media_result", return_value=None),
        ):
            self.assertEqual("unavailable", media.media_pause()["status"])
            self.assertEqual("unavailable", media.media_next()["status"])

    def test_windows_status_uses_spotify_sm_tc_state(self):
        fake_state = type(
            "State",
            (),
            {
                "title": "Never Gonna Give You Up",
                "artist": "Rick Astley",
                "status": 3,
            },
        )()
        fake_client = type(
            "Client",
            (),
            {
                "start": lambda self: None,
                "close": lambda self: None,
                "latest_state": lambda self: fake_state,
            },
        )()

        with (
            patch.object(media.sys, "platform", "win32"),
            patch.object(media, "_windows_spotify_client", return_value=fake_client),
        ):
            result = media.media_status()

        self.assertEqual("playing", result["status"])
        self.assertEqual("Never Gonna Give You Up - Rick Astley", result["track"])


if __name__ == "__main__":
    unittest.main()
