import unittest
from unittest.mock import patch

from betty.skills.application_index import create_application
from betty.skills.program import (
    _normalize_personal_site,
    _request_application_close,
    close_program,
    open_personal_site,
    open_program,
)


class FakeIndex:
    def __init__(self, initial=(), targeted=()):
        self.initial = list(initial)
        self.targeted = list(targeted)
        self.searches = []
        self.targeted_searches = []
        self.removed = []

    def search(self, query):
        self.searches.append(query)
        return self.initial

    def discover_targeted(self, query):
        self.targeted_searches.append(query)
        return self.targeted

    def remove(self, app_id):
        self.removed.append(app_id)


def app(name, command, platform="windows"):
    return create_application(
        name=name,
        aliases=(),
        command=(command,),
        launch_kind="exec",
        platform=platform,
        source="test",
        source_key=command,
    )


class OpenProgramTests(unittest.TestCase):
    def test_missing_index_entry_runs_targeted_discovery(self):
        application = app("Sample App", r"C:\Apps\sample.exe")
        index = FakeIndex(targeted=[application])
        with (
            patch("betty.skills.program.get_application_index", return_value=index),
            patch("betty.skills.program._application_is_available", return_value=True),
            patch("betty.skills.program._launch_application") as launch,
        ):
            result = open_program("Sample App")

        self.assertIn("Abrindo", result)
        self.assertEqual(["Sample App"], index.targeted_searches)
        launch.assert_called_once_with(application, [])

    def test_whatsapp_opens_web_in_the_default_browser(self):
        index = FakeIndex()
        with (
            patch("betty.skills.program.get_application_index", return_value=index),
            patch("betty.skills.program.webbrowser.open", return_value=True) as browser_open,
        ):
            result = open_program("WhatsApp")

        self.assertIn("WhatsApp Web", result)
        browser_open.assert_called_once_with("https://web.whatsapp.com", new=2)
        self.assertEqual([], index.searches)

    def test_personal_whatsapp_site_uses_the_default_browser(self):
        with patch("betty.skills.program.webbrowser.open", return_value=True) as browser_open:
            result = open_personal_site("whatsapp")

        self.assertIn("WhatsApp Web", result)
        browser_open.assert_called_once_with("https://web.whatsapp.com", new=2)

    def test_multiple_matches_launch_the_first_application(self):
        first = app("Firefox", r"C:\Apps\Firefox.exe")
        index = FakeIndex(
            initial=[
                first,
                app("Firefox", r"C:\Program Files\Firefox\firefox.exe"),
                app("Firefox", r"C:\Users\Lucas\Firefox\firefox.exe"),
            ]
        )
        with (
            patch("betty.skills.program.get_application_index", return_value=index),
            patch("betty.skills.program._application_is_available", return_value=True),
            patch("betty.skills.program._launch_application") as launch,
        ):
            result = open_program("firefox")

        self.assertIn("Abrindo", result)
        launch.assert_called_once_with(first, [])

    def test_close_program_uses_the_first_matching_application(self):
        first = app("Discord", r"C:\Apps\Discord.exe")
        index = FakeIndex(initial=[
            first,
            app("Discord", r"C:\Other\Discord.exe"),
        ])
        with (
            patch("betty.skills.program.get_application_index", return_value=index),
            patch("betty.skills.program._request_application_close", return_value=True) as close,
        ):
            result = close_program("Discord")

        self.assertIn("Fechei Discord", result)
        close.assert_called_once_with(first)

    def test_close_windows_application_requests_a_normal_window_close(self):
        discord = app("Discord", r"C:\Apps\Discord.exe")
        with (
            patch("betty.skills.program.shutil.which", return_value=r"C:\Windows\powershell.exe"),
            patch(
                "betty.skills.program.subprocess.run",
                return_value=type("Result", (), {"returncode": 0})(),
            ) as run,
        ):
            self.assertTrue(_request_application_close(discord))

        script = run.call_args.args[0][-1]
        self.assertIn("CloseMainWindow()", script)
        self.assertNotIn("taskkill", script)

    def test_close_linux_application_sends_term_to_its_process(self):
        spotify = app("Spotify", "/usr/bin/spotify", platform="linux")
        with (
            patch(
                "betty.skills.program.shutil.which",
                side_effect=lambda name: "/usr/bin/pkill" if name == "pkill" else None,
            ),
            patch(
                "betty.skills.program.subprocess.run",
                return_value=type("Result", (), {"returncode": 0})(),
            ) as run,
        ):
            self.assertTrue(_request_application_close(spotify))

        self.assertEqual(
            ["/usr/bin/pkill", "-TERM", "-x", "-i", "spotify"],
            run.call_args.args[0],
        )

    def test_personal_site_uses_indexed_firefox_without_betty_profile(self):
        firefox = app("Firefox", r"C:\\Apps\\firefox.exe")
        index = FakeIndex(initial=[firefox])
        with (
            patch("betty.skills.program.get_application_index", return_value=index),
            patch("betty.skills.program._application_is_available", return_value=True),
            patch("betty.skills.program._launch_application") as launch,
        ):
            result = open_personal_site("youtube")

        self.assertIn("youtube.com", result)
        launch.assert_called_once_with(firefox, ["https://www.youtube.com"])

    def test_personal_site_accepts_generic_domain(self):
        self.assertEqual(
            "https://example.com",
            _normalize_personal_site("example.com"),
        )


if __name__ == "__main__":
    unittest.main()
