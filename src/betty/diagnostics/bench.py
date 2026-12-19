"""Microbenchmarks curtos de componentes pesados, sem câmera/microfone reais.

Cada um roda poucos segundos, mede o tempo de CPU do próprio processo e
calcula o custo por segundo de operação contínua. Se a biblioteca não estiver
instalada, o resultado diz isso em vez de inventar números.
"""

from __future__ import annotations

import os
import resource
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def bench_yunet(seconds: float = 4.0, threads: int | None = 1) -> dict:
    """Detector facial YuNet a 320x240, como o facial_check (5 detecções/s)."""
    try:
        import cv2
        import numpy as np
    except ImportError as error:
        return {"status": "indisponível", "detail": f"{error.name} não instalado"}
    if threads:
        cv2.setNumThreads(threads)
    model = ROOT / "models" / "face_detection_yunet_2023mar.onnx"
    if not model.exists():
        return {"status": "indisponível", "detail": "modelo YuNet ausente"}
    rss_before = _rss_mb()
    detector = cv2.FaceDetectorYN.create(str(model), "", (320, 240), 0.6, 0.3, 500)
    rng = np.random.default_rng(0)
    frame = rng.integers(0, 255, (240, 320, 3), dtype=np.uint8)
    for _ in range(15):  # aquecimento: as primeiras detecções do OpenCV 5 são bem mais caras
        detector.detect(frame)
        time.sleep(0.2)
    count = 0
    cpu0, wall0 = time.process_time(), time.monotonic()
    while time.monotonic() - wall0 < seconds:
        detector.detect(frame)
        count += 1
        time.sleep(0.2)  # mesmo ritmo do facial_check
    cpu = time.process_time() - cpu0
    wall = time.monotonic() - wall0
    per_frame_ms = 1000 * cpu / count
    return {
        "status": "ok",
        "detections": count,
        "cpu_ms_per_detection": round(per_frame_ms, 2),
        "cpu_percent_at_5fps": round(100 * cpu / wall, 2),
        "cpu_percent_at_1fps": round(per_frame_ms / 10, 2),
        "rss_delta_mb": round(_rss_mb() - rss_before, 1),
        "opencv_threads": cv2.getNumThreads(),
        "note": "não inclui captura da câmera (driver V4L2), que tem custo próprio",
    }


def bench_vosk(seconds: float = 4.0) -> dict:
    """Reconhecedor de palavra de ativação (Vosk) recebendo áudio em tempo real."""
    try:
        import numpy as np
        from vosk import KaldiRecognizer, Model, SetLogLevel
    except ImportError as error:
        return {"status": "indisponível", "detail": f"{error.name} não instalado"}
    model_dir = ROOT / "models" / "vosk-model-small-pt-0.3"
    if not model_dir.exists():
        return {"status": "indisponível", "detail": "modelo Vosk ausente"}
    SetLogLevel(-1)
    rss_before = _rss_mb()
    load0 = time.monotonic()
    model = Model(str(model_dir))
    load_seconds = time.monotonic() - load0
    recognizer = KaldiRecognizer(model, 16000, '["betty", "[unk]"]')
    rng = np.random.default_rng(0)
    block = 4000  # 0,25 s a 16 kHz
    audio_seconds = 0.0
    cpu0, wall0 = time.process_time(), time.monotonic()
    while time.monotonic() - wall0 < seconds:
        noise = (rng.normal(0, 300, block)).astype(np.int16)
        recognizer.AcceptWaveform(noise.tobytes())
        audio_seconds += block / 16000
        time.sleep(block / 16000)  # ritmo do microfone
    cpu = time.process_time() - cpu0
    return {
        "status": "ok",
        "model_load_seconds": round(load_seconds, 2),
        "cpu_percent_continuous": round(100 * cpu / audio_seconds, 2),
        "rss_delta_mb": round(_rss_mb() - rss_before, 1),
        "note": "ruído sintético; fala real pode custar um pouco mais",
    }


def bench_firefox(seconds: float = 12.0) -> dict:
    """Firefox headless com perfil temporário em about:blank (sem Selenium)."""
    binary = shutil.which("firefox")
    if not binary:
        return {"status": "indisponível", "detail": "firefox não encontrado"}
    from . import sampler

    with tempfile.TemporaryDirectory(prefix="betty-ff-bench-") as profile:
        process = subprocess.Popen(
            [binary, "--headless", "--no-remote", "--profile", profile, "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={**os.environ, "MOZ_HEADLESS": "1"},
        )
        try:
            time.sleep(4)  # inicialização
            pids = [process.pid] + sampler.children(process.pid)
            first = {p: sampler.sample_process(p) for p in pids}
            time.sleep(seconds - 4)
            pids = [process.pid] + sampler.children(process.pid)
            samples = {p: sampler.sample_process(p) for p in pids}
            pss = sum((s.pss_bytes or s.rss_bytes) for s in samples.values() if s)
            ticks = sum(
                s.cpu_ticks - (first[p].cpu_ticks if first.get(p) else 0)
                for p, s in samples.items() if s
            )
            return {
                "status": "ok",
                "processes": len([s for s in samples.values() if s]),
                "pss_total_mb": round(pss / 2**20, 1),
                "idle_cpu_percent": round(100 * ticks / sampler.CLK_TCK / (seconds - 4), 2),
                "note": "about:blank; páginas reais e Selenium aumentam o consumo",
            }
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()


BENCHES = {"yunet": bench_yunet, "vosk": bench_vosk, "firefox": bench_firefox}
