import unittest
from unittest.mock import patch

from betty.skills.application_index import create_application
from betty.skills.program import (
    WHATSAPP_URL,
    _normalize_personal_site,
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


def app(name, command):
    return create_application(
        name=name,
        aliases=(),
        command=(command,),
        launch_kind="exec",
        platform="windows",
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

    def test_whatsapp_launches_firefox_with_web_url(self):
        firefox = app("Firefox", r"C:\Apps\firefox.exe")
        index = FakeIndex(initial=[firefox])
        with (
            patch("betty.skills.program.get_application_index", return_value=index),
            patch("betty.skills.program._application_is_available", return_value=True),
            patch("betty.skills.program._launch_application") as launch,
        ):
            result = open_program("WhatsApp")

        self.assertIn("Abrindo", result)
        self.assertEqual(["firefox"], index.searches)
        launch.assert_called_once_with(firefox, [WHATSAPP_URL])

    def test_ambiguous_search_does_not_launch_an_application(self):
        index = FakeIndex(
            initial=[
                app("Chat Personal", r"C:\Apps\chat.exe"),
                app("Chat Work", r"C:\Apps\chat-work.exe"),
            ]
        )
        with (
            patch("betty.skills.program.get_application_index", return_value=index),
            patch("betty.skills.program._launch_application") as launch,
        ):
            result = open_program("chat")

        self.assertIn("mais de um aplicativo", result)
        launch.assert_not_called()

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
