import unittest
from unittest.mock import patch

from betty.skills import web


class WebSearchTests(unittest.TestCase):
    def test_ddgs_failure_uses_browser_fallback(self):
        results = [
            {
                "title": "Hipopótamos",
                "url": "https://example.org/hipopotamos",
                "snippet": "Fatos sobre hipopótamos.",
            }
        ]
        with (
            patch.object(web, "_search_with_ddgs", side_effect=RuntimeError("offline")),
            patch.object(web, "_search_with_browser", return_value=results) as browser,
        ):
            found = web.search_web("hipopótamos", max_results=1)

        self.assertEqual(results, found)
        browser.assert_called_once_with("hipopótamos", 1)

    def test_ddgs_results_do_not_open_fallback_browser(self):
        results = [
            {
                "title": "Hipopótamos",
                "url": "https://example.org/hipopotamos",
                "snippet": "Fatos sobre hipopótamos.",
            }
        ]
        with (
            patch.object(web, "_search_with_ddgs", return_value=results),
            patch.object(web, "_search_with_browser") as browser,
        ):
            found = web.search_web("hipopótamos")

        self.assertEqual(results, found)
        browser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
