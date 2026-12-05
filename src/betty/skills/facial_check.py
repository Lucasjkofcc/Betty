import time
import subprocess as sp
import threading
import sys
from pathlib import Path

import cv2

from .media import pausar_temporario


MODEL_PATH = (
    Path(__file__).resolve().parents[3] / "models" / "face_detection_yunet_2023mar.onnx"
)

RESOLUCAO = (320, 240)
INTERVALO = 0.2  # Cerca de 5 detecções por segundo

# Estado compartilhado: desativar aguarda a liberação da câmera pelo worker.
mostrar_deteccao = threading.Event()
_facial_check_condition = threading.Condition()
_facial_check_enabled = True
_facial_check_active_count = 0


def set_facial_check_enabled(enabled):
    global _facial_check_enabled

    with _facial_check_condition:
        _facial_check_enabled = bool(enabled)
        _facial_check_condition.notify_all()

        while not _facial_check_enabled and _facial_check_active_count:
            _facial_check_condition.wait()


def _is_facial_check_enabled() -> bool:
    with _facial_check_condition:
        return _facial_check_enabled


def pausar_e_bloquear():
    if sys.platform.startswith("win"):
        import ctypes

        try:
            if not pausar_temporario(wait=True):
                print("[Betty] Não foi possível pausar o Spotify antes de bloquear.")

            WM_APPCOMMAND = 0x319
            APPCOMMAND_MEDIA_PAUSE = 47
            HWND_BROADCAST = 0xFFFF

            ctypes.windll.user32.SendMessageW(
                HWND_BROADCAST,
                WM_APPCOMMAND,
                0,
                APPCOMMAND_MEDIA_PAUSE << 16,
            )
        finally:
            if not ctypes.windll.user32.LockWorkStation():
                raise ctypes.WinError()
        return

    sp.Popen(
        ["playerctl", "--all-players", "pause"],
        stdout=sp.DEVNULL,
        stderr=sp.DEVNULL,
    )
    sp.Popen(
        ["hyprlock"],
        stdout=sp.DEVNULL,
        stderr=sp.DEVNULL,
    )


def has_camera() -> bool:
    global _facial_check_active_count

    with _facial_check_condition:
        if not _facial_check_enabled:
            return False
        _facial_check_active_count += 1

    cap = None
    try:
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_SILENT)
        cap = cv2.VideoCapture(0)
        return cap.isOpened()
    except cv2.error as error:
        print(f"[Betty] Não foi possível verificar a câmera: {error}")
        return False
    finally:
        if cap is not None:
            cap.release()
        with _facial_check_condition:
            _facial_check_active_count -= 1
            _facial_check_condition.notify_all()


def facial_check():
    global _facial_check_active_count

    tempo_delay = 20
    ultimo_rosto = time.monotonic()
    bloqueado = False

    while True:
        with _facial_check_condition:
            while not _facial_check_enabled:
                _facial_check_condition.wait()
            _facial_check_active_count += 1

        cap = None
        janela_aberta = False

        try:
            cap = cv2.VideoCapture(0)

            if not cap.isOpened():
                print("[Betty] Câmera indisponível; detecção facial desativada.")
                return

            cap.set(cv2.CAP_PROP_FRAME_WIDTH, RESOLUCAO[0])
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, RESOLUCAO[1])
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            if not _is_facial_check_enabled():
                continue

            detector = cv2.FaceDetectorYN.create(
                model=str(MODEL_PATH),
                config="",
                input_size=RESOLUCAO,
                score_threshold=0.6,
                nms_threshold=0.3,
                top_k=500,
            )

            if not _is_facial_check_enabled():
                continue

            while _is_facial_check_enabled():
                inicio = time.monotonic()

                ret, frame = cap.read()
                if not _is_facial_check_enabled():
                    break

                if not ret:
                    time.sleep(0.2)
                    continue

                if frame.shape[1::-1] != RESOLUCAO:
                    frame = cv2.resize(frame, RESOLUCAO)

                _, faces = detector.detect(frame)

                tem_rosto = faces is not None and len(faces) > 0

                if tem_rosto:
                    ultimo_rosto = time.monotonic()
                    bloqueado = False

                elif time.monotonic() - ultimo_rosto >= tempo_delay and not bloqueado:
                    pausar_e_bloquear()
                    bloqueado = True

                if mostrar_deteccao.is_set():
                    if tem_rosto:
                        for face in faces:
                            x, y, w, h = map(int, face[:4])
                            cv2.rectangle(
                                frame,
                                (x, y),
                                (x + w, y + h),
                                (0, 255, 0),
                                2,
                            )

                    cv2.imshow("Deteccao facial", frame)
                    janela_aberta = True

                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        mostrar_deteccao.clear()
                        cv2.destroyAllWindows()
                        janela_aberta = False

                restante = INTERVALO - (time.monotonic() - inicio)

                if restante > 0:
                    time.sleep(restante)

        finally:
            if cap is not None:
                cap.release()
            if janela_aberta:
                cv2.destroyAllWindows()

            with _facial_check_condition:
                _facial_check_active_count -= 1
                _facial_check_condition.notify_all()

            ultimo_rosto = time.monotonic()
            bloqueado = False


if __name__ == "__main__":
    facial_check()
