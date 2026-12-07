import time
import unittest
from unittest.mock import patch

from betty import main


class CriticalActionConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.previous_history = main.history[:]
        self.previous_pending_action = main.pending_critical_action
        self.previous_voice_mode = main.modo_voz
        self.previous_attention_enabled = main.session_attention_enabled
        self.previous_screen_enabled = main.session_screen_complaints_enabled
        main.history.clear()
        main.pending_critical_action = None
        main.modo_voz = False
        main.session_attention_enabled = True
        main.session_screen_complaints_enabled = True
        main.set_complaints_enabled(True)
        main.set_facial_check_enabled(True)

    def tearDown(self):
        main.history[:] = self.previous_history
        main.pending_critical_action = self.previous_pending_action
        main.modo_voz = self.previous_voice_mode
        main.session_attention_enabled = self.previous_attention_enabled
        main.session_screen_complaints_enabled = self.previous_screen_enabled
        main.set_complaints_enabled(True)
        main.set_facial_check_enabled(True)

    def test_session_feature_commands_disable_each_feature_independently(self):
        with (
            patch.object(main, "set_facial_check_enabled") as facial,
            patch.object(main, "set_complaints_enabled") as complaints,
            patch.object(main, "responder"),
            patch.object(main, "classify") as classify,
        ):
            main._processar_comando("desativar face check")
            facial.assert_called_once_with(False)
            self.assertTrue(main.session_attention_enabled)

            main._processar_comando("desativa reclamações")
            complaints.assert_called_once_with(False)

            main._processar_comando("desativa reclamação de tempo em tempo")
            self.assertFalse(main.session_attention_enabled)

            main._processar_comando("desativa reclamar da tela nessa sessão")
            self.assertFalse(main.session_screen_complaints_enabled)

        classify.assert_not_called()

    def test_feature_commands_accept_natural_and_english_variations(self):
        cases = (
            ("face check off", False, "facial"),
            ("pode ativar o reconhecimento facial", True, "facial"),
            ("stop complaints", False, "complaints"),
            ("complaints on", True, "complaints"),
            ("pare de reclamar da tela por favor", False, "screen"),
            ("reativa os comentários periódicos", True, "attention"),
            ("desabilita reclamações de vez em quando", False, "attention"),
        )

        with (
            patch.object(main, "set_facial_check_enabled") as facial,
            patch.object(main, "set_complaints_enabled") as complaints,
            patch.object(main, "responder"),
            patch.object(main, "classify") as classify,
        ):
            for text, enabled, feature in cases:
                with self.subTest(text=text):
                    main._processar_comando(text)
                    if feature == "facial":
                        facial.assert_called_with(enabled)
                    elif feature == "complaints":
                        complaints.assert_called_with(enabled)

        classify.assert_not_called()

    def test_close_program_command_routes_the_application_name(self):
        with (
            patch.object(main, "classify", return_value="CLOSE_PROGRAM discord"),
            patch.object(main, "close_program") as close,
            patch.object(main, "responder"),
        ):
            main._processar_comando("feche discord")

        close.assert_called_once_with("discord")

    def test_browser_search_uses_waiting_search_helper_and_reports_results(self):
        results = [
            {
                "number": 1,
                "title": "Curiosidades sobre hipopótamos",
                "url": "https://example.org/hipopotamos",
                "description": "",
            }
        ]
        with (
            patch.object(main, "classify", return_value="BROWSER_SEARCH|hipopótamos"),
            patch.object(main, "search_browser", return_value=results) as search,
            patch.object(main, "responder") as respond,
        ):
            main._processar_comando("pesquise no Firefox da Betty hipopótamos")

        search.assert_called_once_with("hipopótamos", max_results=5)
        respond.assert_called_once_with(
            "Resultados: 1. Curiosidades sobre hipopótamos — "
            "https://example.org/hipopotamos"
        )

    def test_poweroff_requires_explicit_confirmation(self):
        with (
            patch.object(main, "classify", return_value="POWEROFF"),
            patch.object(main, "responder"),
            patch.object(main, "poweroff") as poweroff,
        ):
            main._processar_comando("desligue o computador")
            poweroff.assert_not_called()
            self.assertEqual("POWEROFF", main.pending_critical_action[0])

            main._processar_comando("confirmar desligamento")

        poweroff.assert_called_once_with()
        self.assertIsNone(main.pending_critical_action)

    def test_reboot_can_be_cancelled_without_executing(self):
        with (
            patch.object(main, "classify", return_value="REBOOT"),
            patch.object(main, "responder"),
            patch.object(main, "reboot") as reboot,
        ):
            main._processar_comando("reinicie o computador")
            self.assertEqual("REBOOT", main.pending_critical_action[0])
            main._processar_comando("cancelar")

        reboot.assert_not_called()
        self.assertIsNone(main.pending_critical_action)

    def test_expired_confirmation_never_executes_poweroff(self):
        main.pending_critical_action = ("POWEROFF", time.monotonic() - 1)
        with (
            patch.object(main, "responder") as respond,
            patch.object(main, "poweroff") as poweroff,
        ):
            handled = main._handle_pending_critical_action(
                "confirmar desligamento"
            )

        self.assertTrue(handled)
        self.assertIsNone(main.pending_critical_action)
        poweroff.assert_not_called()
        self.assertIn("expirou", respond.call_args.args[0])

    def test_follow_up_context_includes_previous_assistant_reply_without_duplication(self):
        main.history[:] = [
            "Usuário: qual é a capital do Brasil?",
            "Betty: A capital é Brasília.",
        ]
        with (
            patch.object(main, "classify", return_value="UNKNOWN") as classify,
            patch.object(
                main,
                "conversar",
                return_value="A capital da Grécia é Atenas, eu diria.",
            ) as converse,
            patch.object(main, "speak"),
        ):
            main._processar_comando("e da Grécia?")

        prior_context = (
            "Usuário: qual é a capital do Brasil?\nBetty: A capital é Brasília."
        )
        classify.assert_called_once_with("e da Grécia?", prior_context)
        converse.assert_called_once_with("e da Grécia?", prior_context)
        self.assertIn("Usuário: e da Grécia?", main.history)
        self.assertIn("Betty: A capital da Grécia é Atenas, eu diria.", main.history)

    def test_ollama_failure_is_reported_without_terminating_command_processing(self):
        with (
            patch.object(main, "classify", side_effect=RuntimeError("offline")),
            patch.object(main, "responder") as respond,
        ):
            main._processar_comando("conte uma piada")

        response = respond.call_args.args[0]
        self.assertIn("Ollama", response)
        self.assertTrue(response.endswith(", eu diria."))

    def test_numeric_temperature_response_keeps_required_closing_without_personalization(self):
        with (
            patch.object(main, "classify", return_value="TEMPERATURE"),
            patch.object(main, "get_temperature", return_value=21.4),
            patch.object(main, "responder") as respond,
        ):
            main._processar_comando("temperatura")

        respond.assert_called_once_with(
            "21°C, eu diria.",
            personalizar=False,
            fala="21 graus Celsius, eu diria.",
        )

    def test_whatsapp_message_requires_confirmation_before_opening(self):
        prepared = {
            "status": "prepared",
            "contact": "Sany",
            "phone": "5511912345678",
            "message": "Estou chegando",
            "url": "https://api.whatsapp.com/send",
        }
        with (
            patch.object(main, "prepare_whatsapp_message", return_value=prepared),
            patch.object(main, "responder") as respond,
            patch.object(main, "send_whatsapp_prepared") as send,
            patch.object(
                main,
                "classify",
                return_value="WHATSAPP_PREPARE|Sany|Estou chegando",
            ),
        ):
            main._processar_comando(
                "WHATSAPP_PREPARE|Sany|Estou chegando"
            )
            send.assert_not_called()
            main._processar_comando("não")

        send.assert_not_called()
        self.assertIsNone(main.pending_whatsapp_action)

    def test_whatsapp_confirmation_opens_prepared_conversation(self):
        prepared = {
            "status": "prepared",
            "contact": "Sany",
            "phone": "5511912345678",
            "message": "Estou chegando",
            "url": "https://api.whatsapp.com/send",
        }
        with (
            patch.object(main, "prepare_whatsapp_message", return_value=prepared),
            patch.object(
                main,
                "send_whatsapp_prepared",
                return_value={"status": "sent", "contact": "Sany"},
            ) as send,
            patch.object(main, "responder"),
            patch.object(
                main,
                "classify",
                return_value="WHATSAPP_PREPARE|Sany|Estou chegando",
            ),
        ):
            main._processar_comando(
                "WHATSAPP_PREPARE|Sany|Estou chegando"
            )
            main._processar_comando("sim")

        send.assert_called_once_with(prepared)
        self.assertIsNone(main.pending_whatsapp_action)

    def test_expired_whatsapp_confirmation_does_not_open_browser(self):
        prepared = {
            "status": "prepared",
            "contact": "Sany",
            "phone": "5511912345678",
            "message": "Estou chegando",
            "url": "https://api.whatsapp.com/send",
        }
        main.pending_whatsapp_action = (
            prepared,
            time.monotonic() - 1,
        )
        with (
            patch.object(main, "open_whatsapp_url") as open_url,
            patch.object(main, "responder") as respond,
        ):
            handled = main._handle_pending_whatsapp_action("sim")

        self.assertTrue(handled)
        open_url.assert_not_called()
        self.assertIsNone(main.pending_whatsapp_action)
        self.assertIn("expirou", respond.call_args.args[0])

    def test_music_search_uses_media_module_without_model_second_call(self):
        with (
            patch.object(
                main,
                "media_play",
                return_value={"status": "search_opened", "query": "Kessoku Band"},
            ) as play,
            patch.object(main, "responder") as respond,
            patch.object(
                main,
                "classify",
                return_value="MUSIC_PLAY|Kessoku Band",
            ),
        ):
            main._processar_comando("MUSIC_PLAY|Kessoku Band")

        play.assert_called_once_with("Kessoku Band")
        respond.assert_called_once()


if __name__ == "__main__":
    unittest.main()
