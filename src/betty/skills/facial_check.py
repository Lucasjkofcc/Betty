import time
import subprocess as sp
import threading
import sys
from pathlib import Path

import os

import cv2

from .media import pausar_temporario

# Medido (YuNet 320x240, regime estável, Ryzen 5 5500): com o pool padrão do
# OpenCV (uma thread por núcleo) cada detecção custava 27–31 ms de CPU, por
# espera ativa das threads; com 1 thread, ~4,2 ms, com latência de ~4 ms. Mesma
# detecção, ~7x menos CPU (de ~14% para ~2% de um núcleo a 5 detecções/s).
# BETTY_OPENCV_THREADS permite outro valor (0 = padrão do OpenCV).
try:
    _opencv_threads = int(os.environ.get("BETTY_OPENCV_THREADS", "1"))
except ValueError:
    _opencv_threads = 1
if _opencv_threads > 0:
    try:
        cv2.setNumThreads(_opencv_threads)
    except Exception:
        pass


MODEL_PATH = (
    Path(__file__).resolve().parents[3] / "models" / "face_detection_yunet_2023mar.onnx"
)

RESOLUCAO = (320, 240)
INTERVALO = 0.2  # Cerca de 5 detecções por segundo (perfil padrão)
INTERVALO_BLOQUEADO = 1.0  # tela já bloqueada: basta checar a volta devagar
ATIVIDADE_RECENTE = 2.0  # teclado/mouse em uso = usuário presente


def _intervalo_atual(bloqueado: bool) -> float:
    from .. import features

    intervalo = features.interval("facial_check", INTERVALO) or INTERVALO
    return max(intervalo, INTERVALO_BLOQUEADO) if bloqueado else intervalo


def _usuario_digitando() -> bool:
    """True se houve teclado/mouse há pouco (só com o leitor evdev ativo)."""
    try:
        from .input_activity import get_reader

        reader = get_reader()
        last = reader.last_activity if reader.is_running() else None
    except Exception:
        return False
    return last is not None and time.time() - last <= ATIVIDADE_RECENTE


def _pode_rodar() -> bool:
    from .. import features

    return features.should_run("facial_check")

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

    try:
        sp.Popen(
            ["playerctl", "--all-players", "pause"],
            stdout=sp.DEVNULL,
            stderr=sp.DEVNULL,
        )
    except FileNotFoundError:
        print("[Betty] playerctl não encontrado; mídia não pausada.")
    lock_screen()


def lock_screen() -> bool:
    """Bloqueia a sessão sem depender do compositor: logind primeiro, hyprlock depois."""
    try:
        result = sp.run(
            ["loginctl", "lock-session"],
            stdout=sp.DEVNULL,
            stderr=sp.DEVNULL,
            timeout=5,
        )
        if result.returncode == 0:
            return True
    except (FileNotFoundError, sp.TimeoutExpired):
        pass
    try:
        sp.Popen(["hyprlock"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        return True
    except FileNotFoundError:
        print("[Betty] Não encontrei como bloquear a tela (loginctl/hyprlock).")
        return False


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
        if not _pode_rodar():
            # Pausada/desativada pelo gerenciador: câmera fica liberada.
            time.sleep(5)
            continue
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

            verificado_em = 0.0
            while _is_facial_check_enabled():
                inicio = time.monotonic()
                intervalo = _intervalo_atual(bloqueado)

                if inicio - verificado_em >= 5:
                    verificado_em = inicio
                    if not _pode_rodar():
                        break

                if not mostrar_deteccao.is_set() and _usuario_digitando():
                    # Alguém está usando o teclado/mouse: não há por que procurar rosto.
                    ultimo_rosto = time.monotonic()
                    bloqueado = False
                    time.sleep(intervalo)
                    continue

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

                restante = intervalo - (time.monotonic() - inicio)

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
