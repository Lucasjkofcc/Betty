"""Fluxos completos do main: comando -> handler -> resposta."""

import unittest
from unittest.mock import MagicMock, patch

try:
    from betty import main
except (ImportError, OSError) as error:  # PortAudio/OpenCV ausentes no ambiente
    main = None
    IMPORT_ERROR = error


@unittest.skipIf(main is None, "main indisponível neste ambiente (dependências de áudio)")
class CommandFlowTests(unittest.TestCase):
    def test_broken_skill_does_not_crash_the_main_loop(self):
        with (
            patch.object(main, "_processar_comando", side_effect=RuntimeError("quebrou")),
            patch.object(main, "responder") as responder,
            patch.object(main, "register_interaction", return_value=None),
            patch.object(main, "observe_interest_message"),
            patch.object(main, "log_event") as log_event,
            patch("builtins.print"),
        ):
            main.processar_comando("faça algo")
        responder.assert_called_once()
        self.assertIn("quebrou", str(log_event.call_args))
        self.assertEqual(log_event.call_args.args[0], "command_failed")
        self.assertFalse(main.task_in_progress.is_set())

    def test_remote_command_collects_replies_instead_of_speaking(self):
        def fake(comando):
            main._emit(f"eco: {comando}")

        with (
            patch.object(main, "_processar_comando", side_effect=fake),
            patch.object(main, "register_interaction", return_value=None),
            patch.object(main, "observe_interest_message"),
            patch.object(main, "speak") as speak,
        ):
            respostas = main.executar_comando_remoto("oi")
        self.assertEqual(respostas, ["eco: oi"])
        speak.assert_not_called()

    def test_typing_monitor_voice_commands(self):
        monitor = MagicMock()
        with (
            patch("betty.skills.typing.monitor.get_monitor", return_value=monitor),
            patch.object(main, "responder"),
        ):
            self.assertTrue(main._handle_session_feature_command("Betty, para de olhar o que eu digito"))
            monitor.pause.assert_called_once()
            self.assertTrue(main._handle_session_feature_command("pode olhar de novo"))
            monitor.resume.assert_called_once()

    def test_reminder_announcement_is_sent_to_discord(self):
        with (
            patch.object(main, "_notify_discord") as notify,
            patch.object(main, "responder"),
        ):
            main._announce_reminders([{"title": "dentista", "due_at": "2026-12-19T09:00"}])
        self.assertIn("dentista", notify.call_args.args[0])

    def test_feature_commands_pause_resume_and_explain(self):
        manager = MagicMock()
        manager.status.return_value = {"state": "pausada", "reason": "pausada por comando",
                                       "label": "detecção facial"}
        manager.effective_profile.return_value = "padrao"
        with (
            patch.object(main.features, "get_manager", return_value=manager),
            patch.object(main, "responder") as responder,
        ):
            self.assertTrue(main._handle_session_feature_command("pausa a detecção facial por 30 minutos"))
            manager.pause.assert_called_once_with("facial_check", minutes=30.0, reason="pausada por comando")
            self.assertTrue(main._handle_session_feature_command("retoma a autonomia"))
            manager.resume.assert_called_once_with("autonomy")
            self.assertTrue(main._handle_session_feature_command("por que a detecção facial está pausada?"))
            self.assertIn("pausada por comando", responder.call_args.args[0])
            self.assertTrue(main._handle_session_feature_command("usa o perfil econômico"))
            manager.set_profile.assert_called_once_with("economica")

    def test_pause_music_is_not_captured_by_feature_manager(self):
        with patch.object(main, "responder"):
            self.assertFalse(main._handle_feature_manager_command("pausa a musica"))

    def test_screen_comment_is_postponed_when_user_is_away_or_busy(self):
        with (
            patch.object(main, "session_screen_complaints_enabled", True),
            patch.object(main.features, "should_run", return_value=True),
            patch.object(main.features, "memory_pressure", return_value=None),
            patch("betty.skills.mouse_activity.activity_backend", return_value="evdev"),
            patch.object(main, "mouse_active_within", return_value=False),
        ):
            self.assertEqual(main._screen_monitor_skip_reason(), "usuário ausente")
        with (
            patch.object(main, "session_screen_complaints_enabled", True),
            patch.object(main.features, "should_run", return_value=True),
            patch.object(main.features, "memory_pressure", return_value="memória disponível baixa (500 MiB)"),
        ):
            self.assertIn("memória", main._screen_monitor_skip_reason())

    def test_text_input_wakes_main_loop(self):
        main._command_ready.clear()
        with patch("builtins.input", side_effect=["oi", EOFError]), patch("builtins.print"):
            main._read_text_commands()
        self.assertTrue(main._command_ready.is_set())
        self.assertEqual(main.text_commands.get_nowait(), "oi")


if __name__ == "__main__":
    unittest.main()
