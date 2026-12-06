import tempfile
import unittest
from unittest.mock import Mock, patch

from betty.skills import browser


class FakeDriver:
    def __init__(self):
        self.current_window_handle = "handle"
        self.window_handles = ["handle"]
        self.current_url = "https://example.com"
        self.title = "Example"
        self.service = Mock(process=123)
        self.quit = Mock()
        self.get = Mock()
        self.back = Mock()
        self.forward = Mock()
        self.refresh = Mock()
        self.execute_script = Mock(return_value="complete")
        self.switch_to = Mock()
        self.switch_to.new_window = Mock()


class ClosedDriver:
    @property
    def current_window_handle(self):
        raise browser.WebDriverException("closed")


class BrowserControllerTests(unittest.TestCase):
    def setUp(self):
        self.temp_profile = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temp_profile.cleanup()

    def test_start_reuses_single_session(self):
        controller = browser.BrowserController(profile=self.temp_profile.name)
        fake = FakeDriver()
        with patch.object(browser.webdriver, "Firefox", return_value=fake) as firefox:
            self.assertTrue(controller.start())
            self.assertTrue(controller.start())
            self.assertEqual(firefox.call_count, 1)
            self.assertIs(controller.driver, fake)

    def test_close_only_quits_managed_driver(self):
        controller = browser.BrowserController(profile=self.temp_profile.name)
        fake = FakeDriver()
        controller.driver = fake
        self.assertTrue(controller.close())
        fake.quit.assert_called_once()
        self.assertIsNone(controller.driver)

    def test_session_loss_is_detected_and_restarted(self):
        controller = browser.BrowserController(profile=self.temp_profile.name)
        controller.driver = ClosedDriver()
        self.assertFalse(controller._session_alive())
        self.assertIsNone(controller.driver)

    def test_open_and_navigation(self):
        controller = browser.BrowserController(profile=self.temp_profile.name)
        fake = FakeDriver()
        with (
            patch.object(browser, "webdriver") as selenium,
            patch.object(controller, "_session_alive", return_value=True),
        ):
            controller.driver = fake
            self.assertTrue(controller.open("https://example.com"))
            fake.get.assert_called_with("https://example.com")
            self.assertTrue(controller.back())
            self.assertTrue(controller.forward())
            self.assertTrue(controller.refresh())

    def test_plain_search_query_opens_mojeek(self):
        controller = browser.BrowserController(profile=self.temp_profile.name)
        self.assertEqual(
            "https://www.mojeek.com/search?q=curiosidades+sobre+hipop%C3%B3tamos",
            controller._normalize_url("curiosidades sobre hipopótamos"),
        )

    def test_search_uses_mojeek_instead_of_google(self):
        controller = browser.BrowserController(profile=self.temp_profile.name)
        expected = [{"title": "Hipopótamos", "url": "https://example.org", "description": ""}]
        wait = Mock()
        with (
            patch.object(controller, "open", return_value=True) as open_page,
            patch.object(controller, "_wait", return_value=wait),
            patch.object(controller, "search_results", return_value=expected),
        ):
            results = controller.search("curiosidades sobre hipopótamos")

        self.assertEqual(expected, results)
        open_page.assert_called_once_with(
            "https://www.mojeek.com/search?q=curiosidades+sobre+hipop%C3%B3tamos"
        )
        wait.until.assert_called_once()

    def test_search_results_extracts_mojeek_title_and_snippet(self):
        controller = browser.BrowserController(profile=self.temp_profile.name)
        link = Mock()
        link.get_attribute.return_value = "https://example.org/hipopotamos"
        link.text = "Curiosidades sobre hipopótamos"
        snippet = Mock()
        snippet.text = "O hipopótamo passa grande parte do dia na água."
        item = Mock()
        item.find_element.return_value = link
        item.find_elements.return_value = [snippet]
        driver = Mock()
        driver.find_elements.return_value = [item]
        controller.driver = driver

        with patch.object(controller, "_session_alive", return_value=True):
            results = controller.search_results(limit=5)

        self.assertEqual(
            [
                {
                    "number": 1,
                    "title": "Curiosidades sobre hipopótamos",
                    "url": "https://example.org/hipopotamos",
                    "description": "O hipopótamo passa grande parte do dia na água.",
                }
            ],
            results,
        )

    def test_profile_arguments_are_isolated(self):
        controller = browser.BrowserController(profile="/tmp/betty-profile")
        options = controller._new_options()
        args = options.arguments
        self.assertIn("-no-remote", args)
        self.assertIn("-profile", args)
        self.assertIn("/tmp/betty-profile", args)

    def test_sensitive_actions_require_confirmation_and_captcha_is_detected(self):
        self.assertEqual(
            "confirmation_required",
            browser.classify_browser_action("enviar", "formulário com endereço"),
        )
        self.assertEqual(
            "confirmation_required",
            browser.classify_browser_action("Comprar", "checkout"),
        )
        self.assertEqual(
            "common",
            browser.classify_browser_action("Abrir", "nova página"),
        )
        self.assertTrue(browser.detect_captcha("A página exige reCAPTCHA"))
        self.assertFalse(browser.detect_captcha("Página normal"))

    def test_profile_environment_override_is_honored(self):
        with unittest.mock.patch.dict(
            "os.environ",
            {"BETTY_FIREFOX_PROFILE": "/tmp/exclusive-betty-profile"},
            clear=True,
        ):
            profile = browser._profile_path()
        self.assertEqual("/tmp/exclusive-betty-profile", profile)


if __name__ == "__main__":
    unittest.main()
