import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from betty.skills import whatsapp


class WhatsAppTests(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.TemporaryDirectory()
        self.contacts_file = Path(self.temp_directory.name) / "whatsapp_contacts.json"

    def tearDown(self):
        self.temp_directory.cleanup()

    def test_native_contact_is_found_without_manual_registration(self):
        matches = [{"index": 0, "name": "Vovó"}]
        prepared = {
            "status": "prepared",
            "contact": "Vovó",
            "message": "Oi",
        }
        with (
            patch.object(whatsapp, "_search_native_contacts", return_value=matches),
            patch.object(
                whatsapp,
                "_prepare_native_conversation",
                return_value=prepared,
            ) as prepare,
        ):
            result = whatsapp.prepare_whatsapp_message("vovó", "Oi")

        self.assertEqual("prepared", result["status"])
        prepare.assert_called_once_with("Vovó", "Oi")

    def test_native_search_supports_the_current_whatsapp_search_input(self):
        page = {"webSocketDebuggerUrl": "ws://test"}
        with (
            patch.object(whatsapp, "_ensure_whatsapp_browser", return_value=page),
            patch.object(whatsapp, "_wait_for_search"),
            patch.object(
                whatsapp,
                "_cdp_evaluate",
                side_effect=[{"status": "searched"}, []],
            ) as evaluate,
            patch.object(whatsapp.time, "sleep"),
        ):
            matches = whatsapp._search_native_contacts("grandma")

        self.assertEqual([], matches)
        search_script = evaluate.call_args_list[0].args[1]
        self.assertIn(
            "chat-list-search-container",
            search_script,
        )
        self.assertIn('input[role="textbox"][data-tab="3"]', search_script)
        candidate_script = evaluate.call_args_list[1].args[1]
        self.assertIn("data-testid", candidate_script)
        self.assertIn("chatList.querySelectorAll", candidate_script)
        self.assertIn("role=", candidate_script)

    def test_native_contact_not_found_is_reported(self):
        with patch.object(whatsapp, "_search_native_contacts", return_value=[]):
            with self.assertRaisesRegex(whatsapp.WhatsAppError, "não encontrou"):
                whatsapp.prepare_whatsapp_message("Pessoa inexistente", "Oi")

    def test_native_ambiguous_contacts_require_clarification(self):
        matches = [
            {"index": 0, "name": "Lucas"},
            {"index": 1, "name": "Lucas Silva"},
        ]
        with patch.object(whatsapp, "_search_native_contacts", return_value=matches):
            result = whatsapp.prepare_whatsapp_message("Lucas", "Oi")

        self.assertEqual("ambiguous", result["status"])
        self.assertIn("Lucas Silva", result["contacts"])

    def test_portuguese_and_emoji_message_are_preserved(self):
        matches = [{"index": 0, "name": "Vovó"}]
        prepared = {
            "status": "prepared",
            "contact": "Vovó",
            "message": "Já estou chegando, coração! 🍰",
        }
        with (
            patch.object(whatsapp, "_search_native_contacts", return_value=matches),
            patch.object(
                whatsapp,
                "_prepare_native_conversation",
                return_value=prepared,
            ),
        ):
            result = whatsapp.prepare_whatsapp_message(
                "vovó",
                "Já estou chegando, coração! 🍰",
            )

        self.assertEqual("Já estou chegando, coração! 🍰", result["message"])

    def test_invalid_optional_phone_is_still_validated(self):
        with patch.object(whatsapp, "CONTACTS_FILE", self.contacts_file):
            with self.assertRaisesRegex(whatsapp.WhatsAppError, "8 a 15"):
                whatsapp.add_contact("João", "123")

    def test_send_requires_prepared_message_and_reports_sent(self):
        prepared = {
            "status": "prepared",
            "contact": "Vovó",
            "message": "Oi",
        }
        sent = {
            "status": "sent",
            "contact": "Vovó",
            "message": "Oi",
        }
        with patch.object(whatsapp, "_ensure_whatsapp_browser") as browser:
            browser.return_value = {"webSocketDebuggerUrl": "ws://test"}
            with patch.object(
                whatsapp,
                "_cdp_evaluate",
                side_effect=[0, {"status": "clicked"}, 1, True],
            ):
                result = whatsapp.send_whatsapp_prepared(prepared)

        self.assertEqual("sent", result["status"])

    def test_send_failure_is_reported_without_claiming_success(self):
        prepared = {
            "status": "prepared",
            "contact": "Vovó",
            "message": "Oi",
        }
        with patch.object(whatsapp, "_ensure_whatsapp_browser") as browser:
            browser.return_value = {"webSocketDebuggerUrl": "ws://test"}
            with patch.object(
                whatsapp,
                "_cdp_evaluate",
                return_value={"status": "missing-send"},
            ):
                with self.assertRaisesRegex(
                    whatsapp.WhatsAppError,
                    "botão de envio",
                ):
                    whatsapp.send_whatsapp_prepared(prepared)


if __name__ == "__main__":
    unittest.main()
