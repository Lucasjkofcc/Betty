import subprocess
import unittest
from unittest.mock import patch

import numpy as np

from betty.skills import tts


class FakeAudioStream:
    def __init__(self):
        self.data = bytearray()
        self.closed = False

    def write(self, data):
        self.data.extend(data)

    def close(self):
        self.closed = True


class FakeAudioPlayer:
    def __init__(self, return_code=0):
        self.stdin = FakeAudioStream()
        self.return_code = return_code

    def wait(self):
        return self.return_code

    def poll(self):
        return self.return_code

    def terminate(self):
        self.return_code = -15


class FakeAudioQueue:
    def __init__(self, items):
        self.items = iter(items)
        self.completed = 0

    def get(self):
        return next(self.items)

    def task_done(self):
        self.completed += 1


class TtsTests(unittest.TestCase):
    def test_audio_chunks_share_one_pipeline_call_and_keep_pauses(self):
        first_audio = np.array([0.25], dtype=np.float32)
        second_audio = np.array([0.5], dtype=np.float32)
        with patch.object(
            tts,
            "pipeline",
            return_value=iter(
                [
                    ("Oi,", [], first_audio),
                    ("tudo bem?", [], second_audio),
                ]
            ),
        ) as pipeline:
            chunks = list(tts.generate_audio_chunks("Oi,\ntudo bem?"))

        pipeline.assert_called_once_with(
            "Oi,\ntudo bem?",
            voice=tts.VOICE,
            speed=1,
        )
        self.assertTrue(np.array_equal(chunks[0], first_audio))
        self.assertEqual(len(chunks[1]), int(tts.SAMPLE_RATE * 0.15))
        self.assertTrue(np.array_equal(chunks[2], second_audio))
        self.assertEqual(len(chunks[3]), int(tts.SAMPLE_RATE * 0.50))

    def test_audio_stream_writes_mono_pcm_and_checks_player_exit(self):
        player = FakeAudioPlayer()
        audio = np.array([0.5, -0.5], dtype=np.float32)
        with patch.object(
            tts.subprocess,
            "Popen",
            return_value=player,
        ) as popen:
            tts.play_audio_stream([audio])

        command = popen.call_args.args[0]
        self.assertEqual(command[-1], "-")
        self.assertEqual(
            bytes(player.stdin.data),
            np.array([16383, -16383], dtype="<i2").tobytes(),
        )
        self.assertTrue(player.stdin.closed)

        player = FakeAudioPlayer(return_code=1)
        with (
            patch.object(tts.subprocess, "Popen", return_value=player),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            tts.play_audio_stream([audio])

    def test_linux_worker_starts_playback_before_generating_the_next_chunk(self):
        events = []
        first_audio = np.array([0.25], dtype=np.float32)
        later_audio = np.array([0.5], dtype=np.float32)
        audio_queue = FakeAudioQueue([("Olá. Tudo bem?", "output.wav"), None])

        def generate_chunks(_text):
            events.append("first chunk ready")
            yield first_audio
            events.append("next chunk ready")
            yield later_audio

        def play_stream(chunks):
            events.append("playback started")
            list(chunks)

        with (
            patch.object(tts, "audio_queue", audio_queue),
            patch.object(tts.sys, "platform", "linux"),
            patch.object(tts, "split_sentences", return_value=["Olá.", "Tudo bem?"]),
            patch.object(tts, "generate_audio_chunks", side_effect=generate_chunks),
            patch.object(
                tts,
                "pausar_temporario",
                side_effect=lambda: events.append("music paused"),
            ),
            patch.object(
                tts,
                "retomar_temporario",
                side_effect=lambda: events.append("music resumed"),
            ),
            patch.object(tts, "play_audio_stream", side_effect=play_stream),
        ):
            tts.audio_worker()

        self.assertEqual(
            events,
            [
                "first chunk ready",
                "music paused",
                "playback started",
                "next chunk ready",
                "music resumed",
            ],
        )
        self.assertEqual(audio_queue.completed, 2)
        self.assertFalse(tts.is_speaking.is_set())

    def test_linux_playback_prebuffers_before_starting_the_player(self):
        events = []
        samples = np.zeros(int(tts.SAMPLE_RATE * 0.25), dtype=np.float32)
        player = FakeAudioPlayer()

        def generate():
            events.append("first chunk generated")
            yield samples
            events.append("second chunk generated")
            yield samples

        def start_player(*args, **kwargs):
            events.append("playback started")
            return player

        with patch.object(tts.subprocess, "Popen", side_effect=start_player):
            tts.play_audio_stream(generate())

        self.assertEqual(
            events[:3],
            [
                "first chunk generated",
                "second chunk generated",
                "playback started",
            ],
        )


if __name__ == "__main__":
    unittest.main()
