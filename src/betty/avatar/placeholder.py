"""Conjunto de imagens provisório: um rosto neutro, gerado em Python puro.

Não é a aparência definitiva da Betty (isso precisa de autorização/arte
própria). Serve para o avatar funcionar sem imagens versionadas no
repositório. As imagens são geradas sob demanda em
``<dados>/avatar/sets/placeholder`` e reaproveitadas depois.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

VERSION = 2
WIDTH, HEIGHT = 200, 220

OUTLINE = (40, 36, 52, 255)
FACE = (226, 220, 236, 255)
EYE = (40, 36, 52, 255)
MOUTH_IN = (120, 48, 72, 255)
BLUSH = (236, 150, 170, 255)
TEAR = (120, 180, 240, 255)
RED = (225, 90, 90, 255)


class Canvas:
    def __init__(self, width: int, height: int):
        self.w, self.h = width, height
        self.px = bytearray(width * height * 4)

    def dot(self, x: int, y: int, color) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 4
            self.px[i:i + 4] = bytes(color)

    def ellipse(self, cx, cy, rx, ry, color) -> None:
        for y in range(int(cy - ry), int(cy + ry) + 1):
            dy = (y - cy) / ry if ry else 0
            if abs(dy) > 1:
                continue
            half = rx * math.sqrt(1 - dy * dy)
            for x in range(int(cx - half), int(cx + half) + 1):
                self.dot(x, y, color)

    def stroke(self, points, width, color) -> None:
        """Linha grossa ligando os pontos (carimbando círculos)."""
        r = width / 2
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            steps = max(1, int(math.hypot(x1 - x0, y1 - y0)))
            for s in range(steps + 1):
                t = s / steps
                self.ellipse(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, r, r, color)

    def curve(self, x0, x1, y, depth, width, color) -> None:
        """Arco de x0 a x1; depth > 0 curva para baixo (sorriso visto de frente)."""
        points = []
        for s in range(13):
            t = s / 12
            points.append((x0 + (x1 - x0) * t, y + depth * math.sin(math.pi * t)))
        self.stroke(points, width, color)

    def png(self) -> bytes:
        raw = b"".join(b"\x00" + bytes(self.px[y * self.w * 4:(y + 1) * self.w * 4])
                       for y in range(self.h))

        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        header = struct.pack(">IIBBBBB", self.w, self.h, 8, 6, 0, 0, 0)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


# Sobrancelhas: (inclinação interna, altura) por expressão.
_BROWS = {
    "idle": (0, 0), "talking": (0, 0), "happy": (-3, -4), "sad": (-8, 0),
    "irritated": (6, 2), "angry": (10, 4), "furious": (14, 5), "dramatic": (-10, -6),
    "surprised": (0, -10), "thinking": (4, -2), "sleepy": (0, 3), "busy": (5, 0),
}


def draw(expression: str, mouth_open: bool = False, blink: bool = False) -> bytes:
    c = Canvas(WIDTH, HEIGHT)
    cx, cy = WIDTH / 2, 120
    face = (240, 205, 205, 255) if expression == "furious" else FACE
    c.ellipse(cx, cy, 88, 92, OUTLINE)
    c.ellipse(cx, cy, 82, 86, face)

    tilt, lift = _BROWS.get(expression, (0, 0))
    for side in (-1, 1):
        ex = cx + side * 32
        # sobrancelha: a ponta interna desce com "tilt" positivo (zangada)
        inner = (ex - side * 16, 82 + lift + tilt)
        outer = (ex + side * 16, 82 + lift - tilt / 2)
        c.stroke([inner, outer], 5, OUTLINE)
        # olhos
        if blink or expression == "sleepy":
            c.curve(ex - 12, ex + 12, 108, 3 if not blink else 0, 4, EYE)
        elif expression == "surprised":
            c.ellipse(ex, 108, 11, 13, EYE)
            c.ellipse(ex - 3, 104, 3, 3, FACE)
        elif expression == "happy":
            c.curve(ex - 12, ex + 12, 110, -8, 4, EYE)
        elif expression == "thinking":
            c.ellipse(ex + 4, 103, 7, 9, EYE)
        else:
            c.ellipse(ex, 108, 7, 10, EYE)
            c.ellipse(ex - 2, 104, 2, 2, FACE)

    if expression in ("happy", "dramatic"):
        for side in (-1, 1):
            c.ellipse(cx + side * 50, 132, 11, 6, BLUSH)
    if expression in ("sad", "dramatic"):
        c.ellipse(cx + 34, 128, 4, 7, TEAR)
    if expression == "busy":
        c.ellipse(cx + 70, 70, 6, 9, TEAR)
    if expression == "furious":
        c.stroke([(cx + 52, 56), (cx + 66, 46)], 4, RED)
        c.stroke([(cx + 56, 44), (cx + 66, 58)], 4, RED)
    if expression == "sleepy":
        c.stroke([(cx + 60, 40), (cx + 74, 40), (cx + 60, 54), (cx + 74, 54)], 3, OUTLINE)
    if expression == "thinking":
        for i, r in enumerate((4, 6, 8)):
            c.ellipse(cx + 56 + i * 9, 62 - i * 12, r, r, OUTLINE)

    my = 152
    if mouth_open:
        height = {"surprised": 14, "furious": 13, "angry": 11, "dramatic": 13}.get(expression, 10)
        c.ellipse(cx, my + 2, 15, height, OUTLINE)
        c.ellipse(cx, my + 2, 11, height - 4, MOUTH_IN)
    elif expression == "surprised":
        c.ellipse(cx, my, 8, 9, OUTLINE)
        c.ellipse(cx, my, 4, 5, MOUTH_IN)
    else:
        depth = {"happy": 9, "sad": -7, "irritated": -3, "angry": -6, "furious": -8,
                 "dramatic": -9, "sleepy": 0, "busy": -2, "thinking": 0}.get(expression, 4)
        c.curve(cx - 16, cx + 16, my, depth, 4, OUTLINE)
    return c.png()


def ensure(folder: Path, expressions) -> Path:
    """Gera (uma vez) os PNGs do conjunto provisório na pasta indicada."""
    folder.mkdir(parents=True, exist_ok=True)
    marker = folder / "VERSAO"
    current = marker.read_text().strip() if marker.exists() else ""
    regenerate = current != str(VERSION)
    for expression in expressions:
        for suffix, mouth, blink in (("", False, False), ("_open", True, False), ("_blink", False, True)):
            path = folder / f"{expression}{suffix}.png"
            if regenerate or not path.exists():
                path.write_bytes(draw(expression, mouth, blink))
    marker.write_text(str(VERSION))
    return folder
