import sys
import re
import queue
import threading
import subprocess
import tempfile
import os
from collections.abc import Iterable, Iterator
from itertools import chain

import numpy as np
import soundfile as sf
import warnings
import logging

from .media import pausar_temporario, retomar_temporario
from .tts_state import audio_queue, is_speaking, notify_speech
os.environ["PYTHONWARNINGS"] = "ignore"

VOICE = "pf_dora"
SAMPLE_RATE = 24000
logging.getLogger("huggingface_hub").setLevel(logging.ERROR)
warnings.filterwarnings("ignore")
pipeline = None
_pipeline_lock = threading.Lock()
# Interrupção da fala ("Betty, cala a boca" por texto/Discord, ou stop_speaking()).
_interrupt = threading.Event()
_current_process = None


def _voice_speed() -> float:
    try:
        from ..humor import get_mood

        return get_mood().voice_speed()
    except Exception:
        return 1.0


def stop_speaking() -> int:
    """Interrompe a fala atual e descarta as falas na fila. Retorna quantas saíram."""
    _interrupt.set()
    drained = 0
    while True:
        try:
            audio_queue.get_nowait()
        except queue.Empty:
            break
        audio_queue.task_done()
        drained += 1
    process = _current_process
    if process is not None and process.poll() is None:
        process.terminate()
    notify_speech(False)
    if sys.platform.startswith("win"):
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass
    return drained


def _get_pipeline():
    """Load Kokoro on the first speech request instead of at app startup."""
    global pipeline
    if pipeline is None:
        with _pipeline_lock:
            if pipeline is None:
                try:  # Kokoro/misaki avisam via loguru direto no terminal
                    from loguru import logger as _loguru

                    for name in ("kokoro", "misaki", "phonemizer"):
                        _loguru.disable(name)
                except ImportError:
                    pass
                from kokoro import KPipeline

                pipeline = KPipeline(
                    lang_code="p",
                    repo_id="hexgrad/Kokoro-82M",
                    device="cpu",
                )
    return pipeline


def clean_text(text: str) -> str:
    """Remove códigos ANSI e caracteres de controle."""
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def split_sentences(text: str) -> list[str]:
    """Divide o texto preservando a pontuação."""
    return [
        part.strip()
        for part in re.findall(r"[^.!?,…]+(?:\.{3}|[.!?,…]+|$)", text)
        if part.strip()
    ]


def silence(seconds: float) -> np.ndarray:
    """Gera silêncio para inserir entre frases."""
    frames = int(SAMPLE_RATE * seconds)
    return np.zeros(frames, dtype=np.float32)


def generate_audio_chunks(text: str) -> Iterator[np.ndarray]:
    """Gera os trechos de áudio do Kokoro, mantendo pausas entre frases."""
    pauses = {
        ",": 0.15,
        ".": 0.45,
        "!": 0.50,
        "?": 0.50,
        "...": 0.80,
        "…": 0.80,
    }

    for graphemes, _, audio in _get_pipeline()(text, voice=VOICE, speed=_voice_speed()):
        if _interrupt.is_set():
            return
        if hasattr(audio, "cpu"):
            audio = audio.cpu().numpy()

        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        if not audio.size:
            continue

        yield audio

        punctuation = next(
            (
                mark
                for mark in ("...", "…", ",", ".", "!", "?")
                if graphemes.endswith(mark)
            ),
            "",
        )
        pause = pauses.get(punctuation, 0.0)
        if pause:
            yield silence(pause)


def play_audio(file_path: str):
    """EU ODEIO O WINDOWS"""
    if sys.platform.startswith("win"):
        import sounddevice as sd

        audio, sample_rate = sf.read(
            file_path,
            dtype="float32",
        )

        sd.play(audio, sample_rate)
        sd.wait()

    else:
        # stderr descartado: o aplay escreve "underrun!!!" no terminal a cada engasgo
        subprocess.run(["aplay", "-q", file_path], check=True, stderr=subprocess.DEVNULL)


def play_audio_stream(audio_chunks: Iterable[np.ndarray]) -> None:
    """Reproduz PCM em Linux após pré-buffer e mantém geração concorrente."""
    command = [
        "aplay",
        "-q",
        "-t",
        "raw",
        "-f",
        "S16_LE",
        "-c",
        "1",
        "-r",
        str(SAMPLE_RATE),
        "-",
    ]
    ready_chunks: queue.Queue = queue.Queue(maxsize=8)
    producer_stop = threading.Event()
    finished = object()

    def enqueue(item) -> bool:
        while not producer_stop.is_set():
            try:
                ready_chunks.put(item, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    def generate() -> None:
        try:
            for chunk in audio_chunks:
                if not enqueue(chunk):
                    return
        except Exception as error:
            enqueue(error)
        finally:
            enqueue(finished)

    producer = threading.Thread(target=generate, name="betty-tts-generator", daemon=True)
    producer.start()
    prebuffer = []
    buffered_samples = 0
    producer_finished = False
    minimum_samples = int(SAMPLE_RATE * 0.4)
    try:
        while buffered_samples < minimum_samples:
            item = ready_chunks.get()
            if item is finished:
                producer_finished = True
                break
            if isinstance(item, Exception):
                raise item
            prebuffer.append(item)
            buffered_samples += len(item)
    except BaseException:
        producer_stop.set()
        producer.join(timeout=1)
        raise

    if not prebuffer:
        producer.join(timeout=1)
        return

    process = None
    stream = None
    try:
        global _current_process
        # stderr descartado: "underrun!!!" do aplay não vai para o terminal principal
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        _current_process = process
        if process.stdin is None:
            raise RuntimeError("Não foi possível abrir o fluxo de áudio do aplay.")
        stream = process.stdin
        for audio in prebuffer:
            pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
            stream.write(pcm.tobytes())
        if not producer_finished:
            while True:
                item = ready_chunks.get()
                if item is finished:
                    break
                if isinstance(item, Exception):
                    raise item
                pcm = (np.clip(item, -1.0, 1.0) * 32767).astype("<i2")
                stream.write(pcm.tobytes())
        stream.close()
        return_code = process.wait()
    except BaseException:
        producer_stop.set()
        if process is not None and process.poll() is None:
            process.terminate()
        if stream is not None and not stream.closed:
            try:
                stream.close()
            except BrokenPipeError:
                pass
        if process is not None:
            process.wait()
        raise
    finally:
        producer_stop.set()
        producer.join(timeout=1)

    if return_code and not _interrupt.is_set():
        raise subprocess.CalledProcessError(return_code, command)


def audio_worker():
    while True:
        item = audio_queue.get()

        try:
            if item is None:
                return

            text, output_path = item
            _interrupt.clear()

            chunks = split_sentences(text)
            if not chunks:
                continue

            audio_chunks = generate_audio_chunks("\n".join(chunks))
            first_audio = next(audio_chunks, None)
            if first_audio is None:
                continue

            if sys.platform.startswith("win"):
                audio_parts = [first_audio, *audio_chunks]
                final_audio = np.concatenate(audio_parts)

                with tempfile.NamedTemporaryFile(
                    suffix=".wav",
                    delete=False,
                ) as temp:
                    temp_path = temp.name

                try:
                    sf.write(
                        temp_path,
                        final_audio,
                        SAMPLE_RATE,
                        subtype="PCM_16",
                    )
                    pausar_temporario()
                    is_speaking.set()
                    notify_speech(True)
                    try:
                        play_audio(temp_path)
                    finally:
                        retomar_temporario()
                        is_speaking.clear()
                finally:
                    if os.path.exists(temp_path):
                        os.remove(temp_path)
            else:
                pausar_temporario()
                is_speaking.set()
                notify_speech(True)
                try:
                    play_audio_stream(chain((first_audio,), audio_chunks))
                finally:
                    retomar_temporario()
                    is_speaking.clear()

        except Exception as e:
            if not _interrupt.is_set():  # interrupção pedida não é erro
                print(f"Error in audio worker: {e}")

        finally:
            is_speaking.clear()
            notify_speech(False)  # fim, interrupção ou erro: a boca nunca fica aberta
            audio_queue.task_done()


threading.Thread(
    target=audio_worker,
    daemon=True,
).start()


def speak(
    text: str,
    model_path=None,
    output_path: str = "output.wav",
):
    """Enfileira uma fala para o Kokoro."""
    text = clean_text(text)

    if not text:
        return

    # model_path permanece por compatibilidade com chamadas antigas.
    audio_queue.put((text, output_path))
