import unittest
from unittest.mock import Mock, patch

import numpy as np

from betty.skills import stt


class StopAfterWait:
    def __init__(self):
        self.stopped = False

    def is_set(self):
        return self.stopped

    def wait(self, _timeout):
        self.stopped = True
        return True


class FakeInputStream:
    def __init__(self):
        self.read_count = 0
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.closed = True

    def read(self, _frames):
        self.read_count += 1
        return np.zeros((stt.WAKE_WORD_BLOCK_SIZE, 1), dtype=np.int16), False


class SttPauseTests(unittest.TestCase):
    def test_microphone_does_not_open_while_tts_is_active(self):
        stop = StopAfterWait()
        with (
            patch.object(stt, "_create_wake_word_recognizer", return_value=Mock()),
            patch.object(stt.sd, "InputStream") as input_stream,
        ):
            self.assertEqual(
                "",
                stt.listen_for_command(stop_event=stop, should_pause=lambda: True),
            )
        input_stream.assert_not_called()

    def test_tts_start_closes_active_capture_stream(self):
        stream = FakeInputStream()
        stop = StopAfterWait()
        pauses = iter([False, False, True, True])
        recognizer = Mock()
        with (
            patch.object(stt, "_create_wake_word_recognizer", return_value=recognizer),
            patch.object(stt.sd, "InputStream", return_value=stream),
        ):
            self.assertEqual(
                "",
                stt.listen_for_command(
                    stop_event=stop,
                    should_pause=lambda: next(pauses),
                ),
            )
        self.assertEqual(1, stream.read_count)
        self.assertTrue(stream.closed)
        recognizer.Reset.assert_called_once()


if __name__ == "__main__":
    unittest.main()


class AudioUnavailableTests(unittest.TestCase):
    def test_stt_imports_without_audio_server(self):
        import importlib
        import sys

        original_stt = sys.modules.pop("betty.skills.stt", None)
        original_sd = sys.modules.get("sounddevice")
        # None em sys.modules faz o import falhar, como sem PortAudio/servidor.
        sys.modules["sounddevice"] = None
        try:
            with patch("builtins.print"):
                fresh = importlib.import_module("betty.skills.stt")
            with self.assertRaises(fresh.sd.PortAudioError):
                fresh.sd.InputStream(samplerate=16000)
        finally:
            sys.modules.pop("betty.skills.stt", None)
            if original_stt is not None:
                sys.modules["betty.skills.stt"] = original_stt
            if original_sd is not None:
                sys.modules["sounddevice"] = original_sd
            else:
                sys.modules.pop("sounddevice", None)
