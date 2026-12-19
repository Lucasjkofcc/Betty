"""Lightweight state shared by the voice proxy and the TTS worker."""

import queue
import threading


audio_queue = queue.Queue()
is_speaking = threading.Event()


# Ouvintes do início/fim da fala (ex.: o avatar abre e fecha a boca).
_speech_listeners: list = []
_speech_lock = threading.Lock()


def add_speech_listener(callback) -> None:
    with _speech_lock:
        if callback not in _speech_listeners:
            _speech_listeners.append(callback)


def remove_speech_listener(callback) -> None:
    with _speech_lock:
        if callback in _speech_listeners:
            _speech_listeners.remove(callback)


def notify_speech(active: bool) -> None:
    """Avisa os ouvintes; um ouvinte com erro nunca atrapalha a fala."""
    with _speech_lock:
        listeners = list(_speech_listeners)
    for callback in listeners:
        try:
            callback(active)
        except Exception:
            pass
