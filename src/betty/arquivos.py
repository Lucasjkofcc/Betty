"""Arquivos: busca por nome e conteúdo, duplicados, espaço, downloads, compactação.

Limites de segurança:
- tudo fica restrito à pasta pessoal do usuário;
- buscas têm limite de arquivos, de tamanho e de tempo, e pulam pastas ocultas
  e de dependências (``.git``, ``node_modules``, ``.venv``...);
- organizar downloads é feito em duas fases: ``plan_downloads`` mostra o que
  mudaria e só ``apply_plan`` move, depois da confirmação do usuário. Nada é
  apagado; arquivos com o mesmo nome no destino recebem sufixo;
- extração bloqueia caminhos que escapariam da pasta de destino.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tarfile
import time
import zipfile
from collections import defaultdict
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".cache", ".local",
             ".mozilla", ".steam", "snap", ".var"}
MAX_FILES = 20_000
MAX_CONTENT_BYTES = 2 * 1024 * 1024
SEARCH_SECONDS = 20.0

CATEGORIES = {
    "Imagens": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic"},
    "Documentos": {".pdf", ".doc", ".docx", ".odt", ".txt", ".md", ".rtf", ".xls", ".xlsx",
                   ".ods", ".csv", ".ppt", ".pptx", ".odp", ".epub"},
    "Vídeos": {".mp4", ".mkv", ".webm", ".avi", ".mov"},
    "Áudio": {".mp3", ".flac", ".ogg", ".wav", ".m4a", ".opus"},
    "Compactados": {".zip", ".tar", ".gz", ".xz", ".7z", ".rar", ".bz2", ".zst"},
    "Instaladores": {".deb", ".rpm", ".appimage", ".flatpakref", ".exe", ".msi", ".sh"},
    "Código": {".py", ".js", ".ts", ".json", ".html", ".css", ".c", ".cpp", ".rs", ".go"},
}
PARTIAL = {".part", ".crdownload", ".download", ".tmp"}


class FileError(Exception):
    pass


def home() -> Path:
    return Path.home().resolve()


def safe_path(raw: str | Path, *, must_exist: bool = False) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = home() / path
    path = path.resolve()
    if path != home() and home() not in path.parents:
        raise FileError("só trabalho dentro da sua pasta pessoal")
    if must_exist and not path.exists():
        raise FileError(f"{path} não existe")
    return path


def _walk(root: Path, *, deadline: float, limit: int = MAX_FILES):
    count = 0
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in files:
            count += 1
            if count > limit or time.monotonic() > deadline:
                return
            yield Path(current) / name


def find_by_name(query: str, root: str | Path = "~", limit: int = 20) -> list[Path]:
    query = query.casefold()
    deadline = time.monotonic() + SEARCH_SECONDS
    found = []
    for path in _walk(safe_path(root, must_exist=True), deadline=deadline):
        if query in path.name.casefold():
            found.append(path)
            if len(found) >= limit:
                break
    return found


def _looks_binary(chunk: bytes) -> bool:
    return b"\0" in chunk[:4096]


def find_by_content(text: str, root: str | Path = "~/Documentos", limit: int = 20) -> list[Path]:
    """Arquivos de texto que contêm ``text`` (sem diferenciar maiúsculas)."""
    if len(text.strip()) < 3:
        raise FileError("o texto procurado precisa ter pelo menos 3 caracteres")
    needle = text.casefold()
    deadline = time.monotonic() + SEARCH_SECONDS
    found = []
    for path in _walk(safe_path(root, must_exist=True), deadline=deadline):
        try:
            if path.stat().st_size > MAX_CONTENT_BYTES:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        if _looks_binary(data):
            continue
        if needle in data.decode("utf-8", errors="ignore").casefold():
            found.append(path)
            if len(found) >= limit:
                break
    return found


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def find_duplicates(root: str | Path = "~/Downloads", min_size: int = 1024) -> list[list[Path]]:
    """Grupos de arquivos idênticos (mesmo tamanho e mesmo SHA-256)."""
    deadline = time.monotonic() + SEARCH_SECONDS * 3
    by_size: dict[int, list[Path]] = defaultdict(list)
    for path in _walk(safe_path(root, must_exist=True), deadline=deadline):
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size >= min_size and not path.is_symlink():
            by_size[size].append(path)
    groups = []
    for paths in by_size.values():
        if len(paths) < 2:
            continue
        by_hash: dict[str, list[Path]] = defaultdict(list)
        for path in paths:
            try:
                by_hash[_sha256(path)].append(path)
            except OSError:
                continue
        groups.extend(sorted(group) for group in by_hash.values() if len(group) > 1)
    return sorted(groups, key=lambda group: -group[0].stat().st_size)


def directory_sizes(root: str | Path = "~", limit: int = 10) -> list[tuple[Path, int]]:
    """Subpastas (e arquivos) que mais ocupam espaço dentro de ``root``."""
    base = safe_path(root, must_exist=True)
    deadline = time.monotonic() + SEARCH_SECONDS * 2
    totals = []
    for child in base.iterdir():
        if child.is_symlink():
            continue
        if child.is_file():
            totals.append((child, child.stat().st_size))
            continue
        total = 0
        for current, _dirs, files in os.walk(child):
            for name in files:
                try:
                    total += (Path(current) / name).lstat().st_size
                except OSError:
                    pass
            if time.monotonic() > deadline:
                break
        totals.append((child, total))
    return sorted(totals, key=lambda item: -item[1])[:limit]


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def category_for(path: Path) -> str | None:
    suffix = path.suffix.casefold()
    for category, suffixes in CATEGORIES.items():
        if suffix in suffixes:
            return category
    return None


def downloads_dir() -> Path:
    for name in ("Downloads", "Transferências"):
        candidate = home() / name
        if candidate.is_dir():
            return candidate
    return home() / "Downloads"


def plan_downloads(folder: str | Path | None = None, *, min_age_seconds: float = 300) -> list[tuple[Path, Path]]:
    """O que seria movido em Downloads → Downloads/<Categoria>/ (nada é movido aqui).

    Ignora downloads incompletos e arquivos modificados nos últimos minutos.
    """
    base = safe_path(folder or downloads_dir(), must_exist=True)
    now = time.time()
    plan = []
    for path in sorted(base.iterdir()):
        if not path.is_file() or path.name.startswith(".") or path.suffix.casefold() in PARTIAL:
            continue
        try:
            if now - path.stat().st_mtime < min_age_seconds:
                continue
        except OSError:
            continue
        category = category_for(path)
        if category:
            plan.append((path, base / category / path.name))
    return plan


def _unique(target: Path) -> Path:
    if not target.exists():
        return target
    for number in range(1, 1000):
        candidate = target.with_name(f"{target.stem} ({number}){target.suffix}")
        if not candidate.exists():
            return candidate
    raise FileError(f"nomes demais iguais a {target.name}")


def apply_plan(plan: list[tuple[Path, Path]]) -> list[Path]:
    """Move conforme o plano (só depois da confirmação). Nunca sobrescreve."""
    moved = []
    for source, target in plan:
        source, target = safe_path(source), safe_path(target)
        if not source.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        destination = _unique(target)
        shutil.move(str(source), str(destination))
        moved.append(destination)
    return moved


def create_folder(raw: str) -> Path:
    path = safe_path(raw)
    path.mkdir(parents=True, exist_ok=True)
    return path


def compress(raw: str, fmt: str = "zip") -> Path:
    source = safe_path(raw, must_exist=True)
    if fmt not in {"zip", "gztar", "xztar"}:
        raise FileError("formatos aceitos: zip, gztar, xztar")
    base = _unique(source.with_suffix("")) if source.is_file() else source
    archive = shutil.make_archive(str(base), fmt, root_dir=source.parent, base_dir=source.name)
    return Path(archive)


def extract(raw: str, destination: str | None = None) -> Path:
    archive = safe_path(raw, must_exist=True)
    stem = archive.name
    for suffix in (".tar.gz", ".tar.xz", ".tgz", ".zip", ".tar"):
        if stem.casefold().endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    target = safe_path(destination) if destination else _unique(archive.parent / stem)
    target.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as handle:
            for member in handle.namelist():
                resolved = (target / member).resolve()
                if target.resolve() not in resolved.parents and resolved != target.resolve():
                    raise FileError(f"arquivo perigoso no zip: {member}")
            handle.extractall(target)
    elif tarfile.is_tarfile(archive):
        with tarfile.open(archive) as handle:
            handle.extractall(target, filter="data")  # bloqueia ../, links absolutos e dispositivos
    else:
        raise FileError("formato não reconhecido (aceito zip e tar)")
    return target
