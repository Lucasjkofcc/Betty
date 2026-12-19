"""Conjuntos de imagens do avatar: descoberta, validação e fallback.

Um conjunto é uma pasta com PNGs (com transparência) nomeados por expressão:

    idle.png          boca fechada (obrigatório pelo menos o idle)
    idle_open.png     boca aberta (opcional)
    idle_blink.png    olhos fechados, para piscar (opcional)
    happy.png, happy_open.png, ... irritated.png, sleepy.png ...

Onde ficam: ``<dados>/avatar/sets/<nome>/`` ou um caminho absoluto em
``BETTY_AVATAR_ASSETS``/``betty avatar configuracao assets ...``. O conjunto
``placeholder`` é gerado automaticamente (rosto neutro provisório).

Fallback de um quadro (expressão, boca, piscada):
- piscada sem imagem → sem piscada;
- boca aberta sem ``<expr>_open`` → a expressão fica com a boca fechada (a emoção
  não é trocada por um rosto genérico); só a neutra usa ``talking.png``;
- expressão ausente ou inválida → ``idle``.

Aqui só se lê o cabeçalho dos PNGs (sem decodificar); a decodificação e o
cache de imagens ficam no renderizador, sob demanda.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

from .estado import EXPRESSIONS

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_SIDE = 4096
MAX_BYTES = 16 * 1024 * 1024
PLACEHOLDER = "placeholder"


class AssetError(Exception):
    pass


def validate_png(path: Path) -> tuple[int, int]:
    """Devolve (largura, altura) ou lança AssetError com o motivo."""
    try:
        size = path.stat().st_size
        if size > MAX_BYTES:
            raise AssetError(f"{path.name}: maior que {MAX_BYTES // 2**20} MB")
        with path.open("rb") as handle:
            head = handle.read(33)
            if head[:8] != PNG_SIGNATURE or head[12:16] != b"IHDR":
                raise AssetError(f"{path.name}: não é um PNG válido")
            width, height, _depth, color_type = struct.unpack(">IIBB", head[16:26])
            has_alpha = color_type in (4, 6)
            if not has_alpha:  # paleta/RGB podem ter transparência num chunk tRNS
                handle.seek(8)
                while True:
                    header = handle.read(8)
                    if len(header) < 8:
                        break
                    length, kind = struct.unpack(">I4s", header)
                    if kind == b"tRNS":
                        has_alpha = True
                        break
                    if kind in (b"IDAT", b"IEND"):
                        break
                    handle.seek(length + 4, 1)
    except OSError as error:
        raise AssetError(f"{path.name}: não consegui ler ({error.strerror or error})") from error
    except struct.error as error:
        raise AssetError(f"{path.name}: cabeçalho PNG corrompido") from error
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE):
        raise AssetError(f"{path.name}: tamanho inválido {width}x{height}")
    if not has_alpha:
        raise AssetError(f"{path.name}: sem transparência (apareceria um retângulo)")
    return width, height


def sets_dir() -> Path:
    from .config import avatar_dir

    path = avatar_dir() / "sets"
    path.mkdir(parents=True, exist_ok=True)
    return path


def list_sets() -> list[str]:
    names = {PLACEHOLDER}
    try:
        names.update(p.name for p in sets_dir().iterdir() if p.is_dir())
    except OSError:
        pass
    return sorted(names)


def resolve_folder(name: str) -> Path:
    """Pasta do conjunto: caminho absoluto, ou nome em ``<dados>/avatar/sets``."""
    candidate = Path(name).expanduser()
    if candidate.is_absolute():
        return candidate
    folder = sets_dir() / name
    if name == PLACEHOLDER:
        from . import placeholder

        placeholder.ensure(folder, EXPRESSIONS)
    return folder


@dataclass
class AssetSet:
    name: str
    folder: Path
    frames: dict[str, dict[str, Path]] = field(default_factory=dict)  # expr → {closed, open, blink}
    errors: list[str] = field(default_factory=list)
    size: tuple[int, int] | None = None

    @classmethod
    def load(cls, name: str) -> "AssetSet":
        folder = resolve_folder(name)
        asset_set = cls(name=name, folder=folder)
        if not folder.is_dir():
            asset_set.errors.append(f"conjunto '{name}' não encontrado em {folder}")
            return asset_set
        for expression in EXPRESSIONS:
            entry = {}
            for kind, suffix in (("closed", ""), ("open", "_open"), ("blink", "_blink")):
                path = folder / f"{expression}{suffix}.png"
                if not path.exists():
                    continue
                try:
                    size = validate_png(path)
                except AssetError as error:
                    asset_set.errors.append(str(error))
                    continue
                entry[kind] = path
                if asset_set.size is None:
                    asset_set.size = size
            if "closed" in entry:
                asset_set.frames[expression] = entry
            elif entry:
                asset_set.errors.append(f"{expression}: falta {expression}.png (boca fechada)")
        if "idle" not in asset_set.frames:
            asset_set.errors.append("falta idle.png: o avatar não tem imagem base")
        return asset_set

    @property
    def usable(self) -> bool:
        return "idle" in self.frames

    def missing(self) -> list[str]:
        return [e for e in EXPRESSIONS if e not in self.frames]

    def frame(self, expression: str, mouth_open: bool = False, blink: bool = False) -> Path | None:
        """Melhor imagem disponível para o quadro pedido (com fallback)."""
        entry = self.frames.get(expression) or self.frames.get("idle")
        if entry is None:
            return None
        if mouth_open:
            if "open" in entry:
                return entry["open"]
            if entry is self.frames.get("idle") or expression == "talking":
                talking = self.frames.get("talking", {})
                return talking.get("open") or talking.get("closed") or entry["closed"]
            return entry["closed"]  # rosto emocional sem boca aberta: mantém a emoção
        if blink and "blink" in entry:
            return entry["blink"]
        return entry["closed"]

    def describe(self) -> dict:
        return {
            "conjunto": self.name,
            "pasta": str(self.folder),
            "expressoes": sorted(self.frames),
            "ausentes": self.missing(),
            "erros": self.errors[:10],
            "tamanho": list(self.size) if self.size else None,
        }
