"""Lightweight state shared by the voice proxy and the TTS worker."""

import queue
import threading


audio_queue = queue.Queue()
is_speaking = threading.Event()
