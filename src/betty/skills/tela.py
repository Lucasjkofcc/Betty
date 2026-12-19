import os
import subprocess
import sys
import tempfile

import ollama


def screenshot():
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as image:
        path = image.name

    try:
        if sys.platform.startswith("win"):
            import mss

            with mss.MSS() as capture:
                capture.shot(output=path)
        else:
            subprocess.run(["grim", path], check=True)
    except Exception:
        os.remove(path)
        raise

    return path


def ocr():
    path = screenshot()

    try:
        result = subprocess.run(
            ["tesseract", path, "stdout", "-l", "por"],
            capture_output=True,
            text=True,
            check=True,
            encoding="utf-8",
            errors="replace",
        )
        return result.stdout.strip()
    finally:
        if os.path.exists(path):
            os.remove(path)


def analyze_screen():
    path = screenshot()

    try:
        result = ollama.chat(
            model="moondream:latest",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Describe objectively what is visible in the "
                        "screenshot. Identify apps, games and activities. "
                        "Do not invent details."
                    ),
                    "images": [path],
                }
            ],
        )
        return result.message.content.strip()
    finally:
        # Espera o moondream sair da RAM antes de devolver: em seguida o Qwen
        # costuma ser chamado para comentar a tela, e com o Popen assíncrono os
        # dois modelos chegavam a ficar carregados ao mesmo tempo.
        try:
            subprocess.run(
                ["ollama", "stop", "moondream:latest"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            pass
        if os.path.exists(path):
            os.remove(path)


def analyze_image(path, pergunta=""):
    """Descreve uma imagem local com o moondream (usado por anexos do Discord)."""
    pedido = "Describe objectively what is in this image. Do not invent details."
    if pergunta:
        pedido += f" The user asks (answer only if visible): {pergunta[:300]}"
    try:
        result = ollama.chat(
            model="moondream:latest",
            messages=[{"role": "user", "content": pedido, "images": [str(path)]}],
        )
        return result.message.content.strip()
    finally:
        try:
            subprocess.run(
                ["ollama", "stop", "moondream:latest"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            pass
