from math import gcd
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time

import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly


class _AudioUnavailable:
    """Substituto do ``sounddevice`` quando o áudio não pode ser iniciado.

    Sem servidor de áudio (PulseAudio/PipeWire ainda não subiu, sessão sem som,
    CI) ou sem a biblioteca PortAudio, ``import sounddevice`` já lança erro e
    derrubava a importação do ``main``. Com este substituto a Betty abre
    normalmente; cada uso do microfone lança ``PortAudioError``, que os
    chamadores já tratam como microfone indisponível.
    """

    class PortAudioError(Exception):
        pass

    def __init__(self, error):
        self.error = error

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def unavailable(*_args, **_kwargs):
            raise self.PortAudioError(f"Áudio indisponível: {self.error}")

        return unavailable


try:
    import sounddevice as sd
except Exception as _audio_error:  # OSError sem PortAudio; PortAudioError sem servidor
    print(f"[Betty STT] Áudio indisponível, microfone desativado: {_audio_error}")
    sd = _AudioUnavailable(_audio_error)


SAMPLE_RATE = 16_000
WAKE_WORD_GRAMMAR = ["betty", "beti", "bete", "[unk]"]
WAKE_WORD_BLOCK_SIZE = 1_600
COMMAND_START_TIMEOUT = 4
COMMAND_MAX_DURATION = 10
COMMAND_END_SILENCE = 0.8
VAD_RMS_THRESHOLD = 120
PARAKEET_MODEL_NAME = "nvidia/parakeet-tdt-0.6b-v3"

_model = None
_wake_word_model = None
_microphone_lock = threading.Lock()


class WakeWordConfigurationError(RuntimeError):
    pass


class MicrophoneError(RuntimeError):
    pass


class TranscriptionError(RuntimeError):
    pass


def _get_input_device():
    device_name = os.getenv("BETTY_INPUT_DEVICE")
    if not device_name:
        return None

    for index, device in enumerate(sd.query_devices()):
        if (
            device["max_input_channels"] > 0
            and device_name.casefold() in device["name"].casefold()
        ):
            try:
                sd.check_input_settings(
                    device=index,
                    channels=1,
                    dtype="int16",
                    samplerate=SAMPLE_RATE,
                )
            except sd.PortAudioError:
                continue
            return index

    raise MicrophoneError(
        f"Não encontrei um microfone chamado '{device_name}' "
        f"compatível com {SAMPLE_RATE} Hz."
    )


def get_model():
    global _model
    if _model is None:
        try:
            from ..app_logging import quiet_nemo

            quiet_nemo()  # antes do asr: o import dele já imprime avisos
            import nemo.collections.asr as nemo_asr

            quiet_nemo()
        except ImportError as error:
            raise TranscriptionError(
                "A dependência NVIDIA NeMo não está instalada. Execute 'uv sync' "
                "na raiz do projeto."
            ) from error

        model_name = os.getenv("BETTY_PARAKEET_MODEL", PARAKEET_MODEL_NAME)
        try:
            _model = nemo_asr.models.ASRModel.from_pretrained(
                model_name=model_name,
                map_location="cpu",
            )
        except (OSError, RuntimeError, ValueError) as error:
            raise TranscriptionError(
                f"Não foi possível carregar o modelo Parakeet '{model_name}': {error}"
            ) from error
    return _model


def transcribe_audio(audio, sample_rate=SAMPLE_RATE):
    """Transcreve áudio mono em português usando o Parakeet local."""
    if sample_rate <= 0:
        raise ValueError("A taxa de amostragem deve ser maior que zero.")

    samples = np.asarray(audio)
    if np.issubdtype(samples.dtype, np.integer):
        samples = samples.astype(np.float32) / max(
            abs(np.iinfo(samples.dtype).min),
            np.iinfo(samples.dtype).max,
        )
    else:
        samples = samples.astype(np.float32, copy=False)

    if samples.ndim > 1:
        samples = samples.mean(axis=1)

    if samples.size == 0 or not np.any(samples):
        return ""

    if sample_rate != SAMPLE_RATE:
        divisor = gcd(sample_rate, SAMPLE_RATE)
        samples = resample_poly(
            samples,
            SAMPLE_RATE // divisor,
            sample_rate // divisor,
        ).astype(np.float32, copy=False)

    try:
        with tempfile.TemporaryDirectory(prefix="betty-parakeet-") as temp_dir:
            audio_path = Path(temp_dir) / "command.wav"
            wavfile.write(audio_path, SAMPLE_RATE, samples)
            result = get_model().transcribe([str(audio_path)], batch_size=1)
    except (OSError, RuntimeError, ValueError) as error:
        raise TranscriptionError(f"Falha ao transcrever o áudio: {error}") from error

    return result[0].text.strip()


def listen(filename="input.wav", duration=5, fs=SAMPLE_RATE):
    """Grava uma entrada curta e a transcreve com o Parakeet."""
    if duration <= 0:
        raise ValueError("A duração da gravação deve ser maior que zero.")
    if fs <= 0:
        raise ValueError("A taxa de amostragem deve ser maior que zero.")

    try:
        with _microphone_lock:
            recording = sd.rec(
                int(duration * fs),
                samplerate=fs,
                channels=1,
                dtype="int16",
                device=_get_input_device(),
            )
            sd.wait()
    except sd.PortAudioError as error:
        raise MicrophoneError(f"Falha ao gravar pelo microfone: {error}") from error

    wavfile.write(filename, fs, recording)
    return transcribe_audio(recording, sample_rate=fs)


def _get_wake_word_model():
    global _wake_word_model
    if _wake_word_model is not None:
        return _wake_word_model

    model_path = Path(
        os.getenv(
            "BETTY_VOSK_MODEL",
            "models/vosk-model-small-pt-0.3",
        )
    )
    if not model_path.is_absolute():
        model_path = Path(__file__).resolve().parents[3] / model_path
    if not model_path.is_dir():
        raise WakeWordConfigurationError(
            "Modelo offline do Vosk não encontrado em "
            f"'{model_path}'. Baixe e extraia vosk-model-small-pt-0.3 "
            "ou configure BETTY_VOSK_MODEL."
        )

    try:
        from vosk import Model, SetLogLevel

        SetLogLevel(-1)
        _wake_word_model = Model(str(model_path))
    except ImportError as error:
        raise WakeWordConfigurationError(
            "A dependência Vosk não está instalada. Execute 'uv sync' "
            "na raiz do projeto."
        ) from error
    except Exception as error:
        raise WakeWordConfigurationError(
            f"Não foi possível carregar o modelo local do Vosk em "
            f"'{model_path}': {error}"
        ) from error
    return _wake_word_model


def _create_wake_word_recognizer():
    import vosk

    model = _get_wake_word_model()
    try:
        return vosk.KaldiRecognizer(
            model,
            SAMPLE_RATE,
            json.dumps(WAKE_WORD_GRAMMAR),
        )
    except Exception as error:
        raise WakeWordConfigurationError(
            f"Não foi possível iniciar o reconhecedor local do Vosk: {error}"
        ) from error


def _rms(samples):
    values = samples.astype(np.float32)
    return float(np.sqrt(np.mean(values * values)))


def _capture_command(
    stream,
    wake_frame,
    stop_event=None,
    should_pause=None,
    start_timeout=None,
):
    frames = [wake_frame]
    frame_duration = WAKE_WORD_BLOCK_SIZE / SAMPLE_RATE
    frames_to_end = max(1, round(COMMAND_END_SILENCE / frame_duration))
    max_frames = round(COMMAND_MAX_DURATION * SAMPLE_RATE / WAKE_WORD_BLOCK_SIZE)
    quiet_frames = 0
    speech_detected = False

    for _ in range(round((start_timeout or COMMAND_START_TIMEOUT) / frame_duration)):
        try:
            recording, overflowed = stream.read(WAKE_WORD_BLOCK_SIZE)
        except sd.PortAudioError as error:
            raise MicrophoneError(
                f"Falha ao capturar o comando pelo microfone: {error}"
            ) from error

        if stop_event is not None and stop_event.is_set():
            return None
        if should_pause is not None and should_pause():
            return None

        if overflowed:
            print("[Betty] Aviso: o microfone perdeu um bloco de áudio.")

        frame = np.asarray(recording, dtype=np.int16).reshape(-1)
        if _rms(frame) >= VAD_RMS_THRESHOLD:
            frames.append(frame)
            speech_detected = True
            break

    if not speech_detected:
        return None

    for _ in range(max_frames):
        try:
            recording, overflowed = stream.read(WAKE_WORD_BLOCK_SIZE)
        except sd.PortAudioError as error:
            raise MicrophoneError(
                f"Falha ao capturar o comando pelo microfone: {error}"
            ) from error

        if stop_event is not None and stop_event.is_set():
            return None
        if should_pause is not None and should_pause():
            return None

        if overflowed:
            print("[Betty] Aviso: o microfone perdeu um bloco de áudio.")

        frame = np.asarray(recording, dtype=np.int16).reshape(-1)
        frames.append(frame)
        if _rms(frame) < VAD_RMS_THRESHOLD:
            if speech_detected:
                quiet_frames += 1
            if speech_detected and quiet_frames >= frames_to_end:
                break
        else:
            speech_detected = True
            quiet_frames = 0

    if not speech_detected:
        return None

    return np.concatenate(frames)


_FILLERS = {"ah", "ahn", "hm", "hmm", "hum", "humm", "eh", "e", "uh", "ã", "aham", "ue", "an", "mm"}


def is_noise(text: str) -> bool:
    """Transcrição que é só ruído/hesitação ("hum", "ah", uma letra solta)."""
    words = re.sub(r"[^\w\s]", " ", (text or "").casefold()).split()
    if not words or len("".join(words)) < 3:
        return True
    return all(word in _FILLERS for word in words)


def listen_followup(window=6.0, stop_event=None, should_pause=None):
    """Escuta uma continuação da conversa SEM palavra de ativação.

    Só espera fala por ``window`` segundos; silêncio ou ruído devolvem "".
    """
    if window <= 0:
        return ""
    try:
        with _microphone_lock:
            with sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="int16",
                blocksize=WAKE_WORD_BLOCK_SIZE,
                device=_get_input_device(),
            ) as stream:
                audio = _capture_command(
                    stream,
                    np.zeros(0, dtype=np.int16),
                    stop_event=stop_event,
                    should_pause=should_pause,
                    start_timeout=window,
                )
    except sd.PortAudioError as error:
        raise MicrophoneError(f"Não foi possível acessar o microfone: {error}") from error
    if audio is None or not len(audio):
        return ""
    try:
        text = _remove_wake_word(transcribe_audio(audio, sample_rate=SAMPLE_RATE))
    except TranscriptionError as error:
        print(f"[Betty] {error}")
        return ""
    return "" if is_noise(text) else text


def _remove_wake_word(text):
    return re.sub(
        r"^\s*(?:betty|beti|bety|bete|batch)\b[\s,.:;!?-]*",
        "",
        text,
        count=1,
        flags=re.IGNORECASE,
    ).strip()


def listen_for_command(stop_event=None, should_pause=None):
    """Aguarda Betty localmente e transcreve apenas o comando com o Parakeet."""
    recognizer = _create_wake_word_recognizer()
    command_audio = None

    print(
        '[Betty] Aguardando a palavra de ativação "Betty" '
        "com reconhecimento local..."
    )
    while True:
        if stop_event is not None and stop_event.is_set():
            return ""
        if should_pause is not None and should_pause():
            if stop_event is not None:
                stop_event.wait(0.05)
            else:
                time.sleep(0.05)
            continue
        try:
            with _microphone_lock:
                with sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="int16",
                    blocksize=WAKE_WORD_BLOCK_SIZE,
                    device=_get_input_device(),
                ) as stream:
                    restart_stream = False
                    while True:
                        if stop_event is not None and stop_event.is_set():
                            return ""
                        if should_pause is not None and should_pause():
                            recognizer.Reset()
                            restart_stream = True
                            break
                        recording, overflowed = stream.read(WAKE_WORD_BLOCK_SIZE)
                        if overflowed:
                            print("[Betty] Aviso: o microfone perdeu um bloco de áudio.")

                        frame = np.asarray(recording, dtype=np.int16).reshape(-1)
                        if should_pause is not None and should_pause():
                            recognizer.Reset()
                            restart_stream = True
                            break

                        try:
                            if recognizer.AcceptWaveform(frame.tobytes()):
                                result = json.loads(recognizer.Result())
                                detected_text = result.get("text", "")
                            else:
                                partial = json.loads(recognizer.PartialResult())
                                detected_text = partial.get("partial", "")
                        except Exception as error:
                            raise WakeWordConfigurationError(
                                f"Falha no reconhecimento local do wake word: {error}"
                            ) from error

                        if _contains_wake_word(detected_text):
                            print("[Betty] Palavra de ativação detectada.")
                            command_audio = _capture_command(
                                stream,
                                frame,
                                stop_event=stop_event,
                                should_pause=should_pause,
                            )
                            break
                    if command_audio is not None:
                        break
                    if restart_stream:
                        continue
        except sd.PortAudioError as error:
            raise MicrophoneError(
                f"Não foi possível acessar o microfone: {error}"
            ) from error
        if command_audio is not None:
            break

    if command_audio is None:
        return ""

    try:
        text = transcribe_audio(
            command_audio,
            sample_rate=SAMPLE_RATE,
        )
    except TranscriptionError as error:
        print(f"[Betty] {error}")
        return ""
    text = _remove_wake_word(text)
    if not text:
        print("[Betty] Não consegui transcrever o comando após a ativação.")
    elif is_noise(text):
        print("[Betty] Ignorei o que parecia ruído, não um comando.")
        return ""
    return text


def _contains_wake_word(text):
    match = re.match(r"\s*([a-z]+)", text.casefold())
    return match is not None and match.group(1) in {
        "betty",
        "beti",
        "bety",
        "bete",
    }
