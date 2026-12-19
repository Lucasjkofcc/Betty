import unittest
from unittest.mock import patch

from betty.skills.input_activity import InputEvent
from betty.skills.typing import keymap
from betty.skills.typing.buffer import TypingBuffer
from betty.skills.typing.keymap import KeyAction, KeyTranslator
from betty.skills.typing.languagetool import corrections_from_response
from betty.skills.typing.monitor import TypingMonitor
from betty.skills.typing.password import (
    looks_like_login_identifier,
    looks_like_password,
)

# keycodes
CODES = {c: k for k, c in keymap._LETTER_ROWS.items()}
CODES.update({" ": keymap.KEY_SPACE, ",": 51, ".": 52, "ç": 39, "0": 11})
CODES.update({str(n): n + 1 for n in range(1, 10)})
SHIFT = keymap.KEY_LEFTSHIFT
DEAD_ACUTE_KEY = 26
DEAD_TILDE_KEY = 40


def press(translator, code):
    return translator.feed(code, 1)


def type_into(translator, text):
    out = []
    for char in text:
        if char.isupper():
            translator.feed(SHIFT, 1)
            out.append(press(translator, CODES[char.lower()]))
            translator.feed(SHIFT, 0)
        else:
            out.append(press(translator, CODES[char]))
    return "".join(a.text for a in out if a.kind == "text")


class KeymapTests(unittest.TestCase):
    def test_abnt2_letters_shift_and_cedilla(self):
        t = KeyTranslator("br")
        self.assertEqual(type_into(t, "Olá"[0:2]), "Ol")
        self.assertEqual(press(t, 39).text, "ç")

    def test_abnt2_dead_keys_compose_accents(self):
        t = KeyTranslator("br")
        self.assertEqual(press(t, DEAD_ACUTE_KEY).kind, "none")
        self.assertEqual(press(t, CODES["a"]).text, "á")
        press(t, DEAD_TILDE_KEY)
        self.assertEqual(press(t, CODES["o"]).text, "õ")
        t.feed(SHIFT, 1)
        press(t, DEAD_TILDE_KEY)  # Shift+~ = ^
        t.feed(SHIFT, 0)
        self.assertEqual(press(t, CODES["e"]).text, "ê")
        press(t, DEAD_ACUTE_KEY)
        self.assertEqual(press(t, keymap.KEY_SPACE).text, "´")

    def test_shift_number_and_caps_lock(self):
        t = KeyTranslator("br")
        t.feed(SHIFT, 1)
        self.assertEqual(press(t, 3).text, "@")
        t.feed(SHIFT, 0)
        press(t, keymap.KEY_CAPSLOCK)
        self.assertEqual(press(t, CODES["a"]).text, "A")

    def test_shortcuts_and_navigation_become_actions(self):
        t = KeyTranslator("br")
        self.assertEqual(press(t, keymap.KEY_ENTER).kind, "submit")
        self.assertEqual(press(t, keymap.KEY_TAB).kind, "field_change")
        t.feed(keymap.KEY_LEFTCTRL, 1)
        self.assertEqual(press(t, keymap.KEY_BACKSPACE).kind, "delete_word")
        self.assertEqual(press(t, CODES["v"]).kind, "field_change")
        t.feed(keymap.KEY_LEFTCTRL, 0)
        t.feed(keymap.KEY_LEFTMETA, 1)
        self.assertEqual(press(t, CODES["a"]).kind, "focus_change")

    def test_us_layout(self):
        t = KeyTranslator("us")
        self.assertEqual(press(t, 40).text, "'")
        self.assertEqual(press(t, 39).text, ";")


class BufferTests(unittest.TestCase):
    def test_edit_operations(self):
        b = TypingBuffer()
        b.apply(KeyAction("text", "ola mundo"))
        b.apply(KeyAction("backspace"))
        self.assertEqual(b.text, "ola mund")
        b.apply(KeyAction("left"))
        b.apply(KeyAction("left"))
        b.apply(KeyAction("text", "X"))
        self.assertEqual(b.text, "ola muXnd")
        b.apply(KeyAction("end"))
        b.apply(KeyAction("delete_word"))
        self.assertEqual(b.text, "ola ")
        self.assertFalse(b.uncertain)

    def test_backspace_past_start_marks_uncertain_and_wipe_clears(self):
        b = TypingBuffer()
        b.apply(KeyAction("backspace"))
        self.assertTrue(b.uncertain)
        b.apply(KeyAction("text", "segredo"))
        b.wipe()
        self.assertEqual(b.text, "")
        self.assertFalse(b.uncertain)


class PasswordHeuristicTests(unittest.TestCase):
    PASSWORDS = [
        "Abc@1234", "hunter2", "Senha2024", "xKpQrTzW", "s3nh4", "correct", "minhasenha",
        "P@ssw0rd!", "a1b2c3", "qwertyuiop", "9f8a7b6c5d4e3f2a1b", "Tr0ub4dor&3",
    ]
    SENTENCES = [
        "eu acho que isso vai dar certo",
        "amanhã eu vou para casa cedo",
        "oi tudo bem com você hoje",
        "preciso terminar o trabalho antes de sair",
    ]

    def test_passwords_stay_in_quarantine(self):
        for password in self.PASSWORDS:
            with self.subTest(password=password):
                self.assertTrue(looks_like_password(password))
                self.assertTrue(looks_like_password(password, frozenset({"correct"})))

    def test_normal_sentences_are_released(self):
        for sentence in self.SENTENCES:
            with self.subTest(sentence=sentence):
                self.assertFalse(looks_like_password(sentence))

    def test_sentence_with_password_token_is_quarantined_again(self):
        self.assertTrue(looks_like_password("minha senha é Abc@1234 ok"))
        self.assertTrue(looks_like_password("login fulano@exemplo.com agora"))

    def test_dictionary_mode_requires_real_words(self):
        words = frozenset({"cavalo", "bateria", "grampo", "casa"})
        self.assertFalse(looks_like_password("cavalo bateria", words))
        self.assertTrue(looks_like_password("zorblax quintex", words))

    def test_login_identifier(self):
        self.assertTrue(looks_like_login_identifier("fulano@exemplo.com"))
        self.assertTrue(looks_like_login_identifier("usuario_09"))
        self.assertFalse(looks_like_login_identifier("isso é uma frase"))


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def key(code, value=1, kind="keyboard"):
    return InputEvent("/dev/input/event6", kind, 1, code, value, 0.0)


class TypingMonitorTests(unittest.TestCase):
    def make(self, **kwargs):
        self.clock = FakeClock()
        self.checked = []
        self.notes = []

        def checker(text):
            self.checked.append(text)
            return corrections_from_response(
                {
                    "matches": [
                        {
                            "offset": text.find("ezemplo"),
                            "length": 7,
                            "replacements": [{"value": "exemplo"}],
                            "rule": {"issueType": "misspelling"},
                        }
                    ]
                    if "ezemplo" in text
                    else []
                },
                text,
            )

        monitor = TypingMonitor(
            layout="br",
            checker=checker,
            notifier=lambda title, body: self.notes.append(body) or True,
            sensitive=lambda: None,
            clock=self.clock,
            **kwargs,
        )
        return monitor

    def type(self, monitor, text):
        for char in text:
            if char.isupper():
                monitor.on_input(key(SHIFT, 1))
                monitor.on_input(key(CODES[char.lower()]))
                monitor.on_input(key(SHIFT, 0))
            else:
                monitor.on_input(key(CODES[char]))
        self.clock.now += 0.1

    def test_sentence_is_checked_after_pause_and_correction_notified(self):
        monitor = self.make()
        self.type(monitor, "isso e um ezemplo de frase")
        monitor.tick()
        self.assertEqual(self.checked, [])  # ainda digitando
        self.clock.now += 2
        monitor.tick()
        self.assertEqual(self.checked, ["isso e um ezemplo de frase"])
        self.assertIn("exemplo", self.notes[0])
        monitor.tick()
        self.assertEqual(len(self.checked), 1)  # não repete

    def test_password_is_never_checked_and_is_wiped_on_enter(self):
        monitor = self.make()
        self.type(monitor, "Senha2024")
        self.clock.now += 5
        monitor.tick()
        with patch("threading.Thread") as thread:
            monitor.on_input(key(keymap.KEY_ENTER))
        thread.assert_not_called()
        self.assertEqual(self.checked, [])
        self.assertEqual(monitor._segment.buffer.text, "")

    def test_field_after_login_identifier_is_forced_into_quarantine(self):
        monitor = self.make()
        self.type(monitor, "usuario")
        monitor.on_input(key(keymap.KEY_TAB))
        self.type(monitor, "cavalo bateria grampo casa")
        self.clock.now += 5
        monitor.tick()
        self.assertEqual(self.checked, [])
        monitor.on_input(key(0x110, kind="pointer"))  # clique encerra o login
        self.type(monitor, "isso e um ezemplo de frase")
        self.clock.now += 5
        monitor.tick()
        self.assertEqual(len(self.checked), 1)

    def test_pause_discards_buffer_and_ignores_input(self):
        monitor = self.make()
        self.type(monitor, "isso e um texto")
        monitor.pause()
        self.assertEqual(monitor._segment.buffer.text, "")
        self.type(monitor, "outro texto qualquer aqui")
        self.clock.now += 5
        monitor.tick()
        self.assertEqual(self.checked, [])
        monitor.resume()
        self.type(monitor, "isso e um ezemplo de frase")
        self.clock.now += 5
        monitor.tick()
        self.assertEqual(len(self.checked), 1)

    def test_without_notification_server_typed_text_is_not_printed(self):
        monitor = self.make()
        monitor.notifier = lambda title, body: False
        with patch("builtins.print") as printed:
            monitor._analyze("isso e um ezemplo de frase")
        output = " ".join(str(call.args) for call in printed.call_args_list)
        self.assertNotIn("ezemplo", output)
        self.assertIn("possível erro", output)

    def test_suggestion_is_rate_limited(self):
        calls = []
        monitor = self.make(suggester=lambda text: calls.append(text) or "Que tal um exemplo?")
        sentence = "eu preciso escrever um texto longo para o trabalho de amanha cedo"
        self.type(monitor, sentence)
        self.clock.now += 5
        monitor.tick()
        monitor.on_input(key(keymap.KEY_ENTER))
        self.type(monitor, sentence + " de novo")
        self.clock.now += 5
        monitor.tick()
        self.assertEqual(len(calls), 1)
        self.assertIn("Que tal um exemplo?", self.notes)


if __name__ == "__main__":
    unittest.main()
