import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from betty import humor
from betty.commands import normalize, voz
from betty.humor import Mood


class MoodTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = [1000.0]
        self.mood = Mood(Path(self.tmp.name) / "humor.json", clock=lambda: self.now[0])

    def tearDown(self):
        self.tmp.cleanup()

    def test_triggers_change_state(self):
        self.assertEqual(self.mood.state, "normal")
        self.assertEqual(self.mood.observe_user(normalize("Obrigado, Betty!")), "animada")
        self.assertEqual(self.mood.observe_user(normalize("sua inútil")), "sentida")
        for _ in range(3):
            self.mood.observe_user("que horas sao")
        self.assertEqual(self.mood.state, "dramatica")
        self.mood.ignored()
        self.assertEqual(self.mood.state, "irritada")

    def test_mood_decays_and_persists(self):
        self.mood.set("irritada", "teste")
        again = Mood(self.mood.path, clock=lambda: self.now[0])
        self.assertEqual(again.state, "irritada")
        self.now[0] += humor.DECAY_SECONDS + 1
        self.assertEqual(again.state, "normal")

    def test_prompt_hint_is_honest_and_voice_speed_changes(self):
        self.assertEqual(self.mood.prompt_hint(), "")
        self.mood.set("sentida")
        self.assertIn("nunca diga que sente emoções", self.mood.prompt_hint())
        self.assertLess(self.mood.voice_speed(), 1.0)
        with self.assertRaises(ValueError):
            self.mood.set("furiosa")

    def test_response_budget_adapts_length(self):
        short, _ = humor.response_budget("oi")
        long, _ = humor.response_budget("explica como funciona a diferenca entre tcp e udp")
        normal, _ = humor.response_budget("qual filme eu poderia ver hoje a noite com amigos")
        self.assertLess(short, normal)
        self.assertLess(normal, long)

    def test_persona_reminder_only_in_long_conversations(self):
        self.assertEqual(humor.persona_reminder(3), "")
        self.assertIn("Betty", humor.persona_reminder(12))

    def test_conversation_memory_keeps_only_keywords(self):
        store = MagicMock()
        with patch("betty.memory_store._store", store):
            humor.remember_conversation("Eu queria conversar sobre astronomia, telescópios e Saturno hoje")
        texto = store.remember.call_args.args[1]
        self.assertTrue(texto.startswith("Conversamos sobre"))
        self.assertNotIn("Eu queria", texto)
        self.assertEqual(store.remember.call_args.kwargs["ttl"], 30 * 86400)

    def test_conversation_memory_noop_when_store_closed(self):
        with patch("betty.memory_store._store", None):
            humor.remember_conversation("astronomia telescópios Saturno")  # não abre o banco


class VoiceCommandTests(unittest.TestCase):
    def fake(self):
        return SimpleNamespace(responder=MagicMock(), stop_speaking=MagicMock(return_value=2),
                               silent_mode=False, conversation_window=6.0)

    def test_stop_speaking(self):
        b = self.fake()
        self.assertTrue(voz.handle_text(b, "cala a boca", "cala a boca"))
        b.stop_speaking.assert_called_once()

    def test_silent_mode_on_and_off(self):
        b = self.fake()
        self.assertTrue(voz.handle_text(b, "modo silencioso", "modo silencioso"))
        self.assertTrue(b.silent_mode)
        self.assertTrue(voz.handle_text(b, "sai do modo silencioso", "sai do modo silencioso"))
        self.assertFalse(b.silent_mode)

    def test_continuous_conversation_toggle(self):
        b = self.fake()
        voz.handle_text(b, "", "desliga a conversa continua")
        self.assertEqual(b.conversation_window, 0.0)
        voz.handle_text(b, "", "liga a conversa continua")
        self.assertGreater(b.conversation_window, 0)

    def test_away_mode_phrases(self):
        b = self.fake()
        with patch("betty.contexto.set_away") as set_away:
            voz.handle_text(b, "", "estou saindo")
            voz.handle_text(b, "", "voltei")
        self.assertEqual([c.args[0] for c in set_away.call_args_list], [True, False])

    def test_unrelated_text_passes_through(self):
        self.assertFalse(voz.handle_text(self.fake(), "que horas são", "que horas sao"))


class NoiseFilterTests(unittest.TestCase):
    def test_is_noise(self):
        from betty.skills.stt import is_noise

        for text in ("", "hum", "ah... hmm", "é", "a"):
            self.assertTrue(is_noise(text), text)
        for text in ("que horas são", "abre o firefox", "sim"):
            self.assertFalse(is_noise(text), text)


if __name__ == "__main__":
    unittest.main()
