"""Load the speech engine only when Betty needs to speak."""

from importlib import import_module

from .tts_state import audio_queue, is_speaking


def speak(text: str, model_path=None, output_path: str = "output.wav") -> None:
    """Defer importing audio and model dependencies until the first utterance."""
    engine = import_module(".tts", __package__)
    engine.speak(text, model_path=model_path, output_path=output_path)
