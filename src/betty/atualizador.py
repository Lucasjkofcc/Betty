"""`betty atualizar`: atualiza o código da Betty com confirmação.

Só funciona num clone git limpo. Passos:
1. `git fetch` do remoto atual (nada muda ainda);
2. mostra os commits novos e os arquivos tocados;
3. pede confirmação ("s") — sem ela, nada acontece;
4. `git pull --ff-only` (nunca faz merge nem reescreve nada local) e `uv sync`.
Se houver mudanças locais não commitadas ou o histórico divergir, ele para e explica.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _git(*args, cwd: Path = REPO, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout)


def check(cwd: Path = REPO) -> dict:
    """Busca o remoto e descreve o que mudaria, sem alterar nada local."""
    if not (cwd / ".git").exists():
        return {"ok": False, "motivo": "esta instalação não é um clone git"}
    if _git("status", "--porcelain", "--untracked-files=no", cwd=cwd).stdout.strip():
        return {"ok": False, "motivo": "há mudanças locais não commitadas; faça commit ou guarde-as antes"}
    branch = _git("rev-parse", "--abbrev-ref", "HEAD", cwd=cwd).stdout.strip()
    upstream = _git("rev-parse", "--abbrev-ref", "@{u}", cwd=cwd)
    if upstream.returncode != 0:
        return {"ok": False, "motivo": f"o ramo {branch} não acompanha um remoto"}
    fetch = _git("fetch", "--quiet", cwd=cwd, timeout=120)
    if fetch.returncode != 0:
        return {"ok": False, "motivo": "não consegui buscar o remoto (sem rede ou sem acesso)"}
    ahead = _git("rev-list", "--count", "@{u}..HEAD", cwd=cwd).stdout.strip() or "0"
    log = _git("log", "--oneline", "--no-decorate", "HEAD..@{u}", cwd=cwd).stdout.strip()
    files = _git("diff", "--stat", "HEAD..@{u}", cwd=cwd).stdout.strip()
    if int(ahead):
        return {"ok": False, "motivo": f"há {ahead} commit(s) locais que o remoto não tem; atualize manualmente"}
    return {"ok": True, "ramo": branch, "commits": log.splitlines() if log else [], "arquivos": files}


def apply(cwd: Path = REPO) -> tuple[bool, str]:
    pull = _git("pull", "--ff-only", "--quiet", cwd=cwd, timeout=180)
    if pull.returncode != 0:
        return False, "o git pull --ff-only falhou: " + (pull.stderr.strip()[:300] or "erro desconhecido")
    try:
        sync = subprocess.run(["uv", "sync"], cwd=cwd, capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as error:
        return True, f"código atualizado, mas o uv sync não rodou ({type(error).__name__}); rode-o manualmente"
    if sync.returncode != 0:
        return True, "código atualizado, mas o uv sync falhou; rode-o manualmente"
    return True, "atualizado; reinicie a Betty para usar a nova versão"


def run_interactive(ask=input, out=print, cwd: Path = REPO) -> int:
    info = check(cwd)
    if not info["ok"]:
        out(f"Não vou atualizar: {info['motivo']}.")
        return 1
    if not info["commits"]:
        out("A Betty já está na versão mais recente.")
        return 0
    out(f"{len(info['commits'])} commit(s) novo(s) em {info['ramo']}:")
    for line in info["commits"][:30]:
        out(f"  {line}")
    if info["arquivos"]:
        out(info["arquivos"])
    if ask("Aplicar a atualização? [s/N] ").strip().casefold() not in {"s", "sim", "y", "yes"}:
        out("Nada foi alterado.")
        return 0
    ok, message = apply(cwd)
    out(message.capitalize() + ".")
    return 0 if ok else 1
