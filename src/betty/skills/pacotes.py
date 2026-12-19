"""Atualizar o sistema e instalar pacotes com o gerenciador da distro.

Detecta sozinho: apt (Debian/Ubuntu/Pop!_OS/Mint), dnf/yum (Fedora/RHEL),
pacman (Arch/Manjaro), zypper (openSUSE), apk (Alpine), xbps (Void),
emerge (Gentoo), pkg (Termux), winget (Windows) e brew (macOS); Flatpak entra
na atualização quando existe.

Permissão (a Betty nunca pede a senha do sudo no terminal):
1. já é root → roda direto;
2. ``sudo -n`` funciona (regra NOPASSWD que o usuário criou, ou senha do sudo
   ainda em cache) → ``sudo -n apt update`` etc.;
3. ``pkexec`` (polkit) numa sessão gráfica → o próprio sistema mostra a
   janela de autenticação, uma vez para todos os passos;
4. nada disso → a Betty explica e mostra o comando para o usuário rodar.

Toda execução passa antes por uma confirmação falada/digitada (veja
``commands/pacotes.py``). Nomes de pacote são validados e vão como
argumentos separados (nunca por shell, exceto dentro do pkexec, com quoting).
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field

from .registry import CONFIRM, skill

PACKAGE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9+._:@/-]{0,99}$")
MAX_PACKAGES = 10
STEP_TIMEOUT = 2 * 60 * 60

# gerenciador: (executável, precisa de root, passos de atualização, prefixo de instalação, consulta)
MANAGERS = {
    "apt": ("apt-get", True,
            [["apt", "update"], ["apt", "upgrade", "-y"]],
            ["apt", "install", "-y"], ["apt-cache", "policy"]),
    "dnf": ("dnf", True, [["dnf", "upgrade", "--refresh", "-y"]], ["dnf", "install", "-y"],
            ["dnf", "info", "-q"]),
    "yum": ("yum", True, [["yum", "update", "-y"]], ["yum", "install", "-y"], ["yum", "info", "-q"]),
    "pacman": ("pacman", True, [["pacman", "-Syu", "--noconfirm"]],
               ["pacman", "-S", "--needed", "--noconfirm"], ["pacman", "-Si"]),
    "zypper": ("zypper", True,
               [["zypper", "--non-interactive", "refresh"], ["zypper", "--non-interactive", "update"]],
               ["zypper", "--non-interactive", "install"], ["zypper", "info"]),
    "apk": ("apk", True, [["apk", "update"], ["apk", "upgrade"]], ["apk", "add"], ["apk", "info", "-e"]),
    "xbps": ("xbps-install", True, [["xbps-install", "-Syu", "-y"]], ["xbps-install", "-Sy", "-y"],
             ["xbps-query", "-R"]),
    "emerge": ("emerge", True, [["emerge", "--sync"], ["emerge", "-uDN", "@world"]],
               ["emerge", "--noreplace"], ["emerge", "-s"]),
    "pkg": ("pkg", False, [["pkg", "update", "-y"], ["pkg", "upgrade", "-y"]], ["pkg", "install", "-y"],
            ["pkg", "show"]),
    "winget": ("winget", False,
               [["winget", "upgrade", "--all", "--silent", "--accept-source-agreements",
                 "--accept-package-agreements"]],
               ["winget", "install", "--silent", "--accept-source-agreements",
                "--accept-package-agreements"], ["winget", "show"]),
    "brew": ("brew", False, [["brew", "update"], ["brew", "upgrade"]], ["brew", "install"],
             ["brew", "info"]),
}
_LINUX_ORDER = ("apt", "dnf", "yum", "pacman", "zypper", "apk", "xbps", "emerge")


class PackageError(RuntimeError):
    pass


def detect_manager(*, platform=None, which=shutil.which, environ=None) -> str | None:
    platform = platform or sys.platform
    env = os.environ if environ is None else environ
    if platform.startswith("win"):
        return "winget" if which("winget") else None
    if platform == "darwin":
        return "brew" if which("brew") else None
    if "TERMUX_VERSION" in env or (env.get("PREFIX", "").startswith("/data/data/com.termux")):
        return "pkg" if which("pkg") else None
    for name in _LINUX_ORDER:
        if which(MANAGERS[name][0]):
            return name
    return None


def valid_packages(names) -> list[str]:
    packages = [str(n).strip() for n in names if str(n).strip()]
    if not packages:
        raise PackageError("nenhum pacote informado")
    if len(packages) > MAX_PACKAGES:
        raise PackageError(f"no máximo {MAX_PACKAGES} pacotes por vez")
    for name in packages:
        if not PACKAGE_NAME.match(name) or name.startswith("-"):
            raise PackageError(f"nome de pacote inválido: {name!r}")
    return packages


@dataclass
class Plan:
    kind: str                     # "atualizar" | "instalar"
    manager: str
    steps: list[list[str]]        # comandos sem elevação
    packages: list[str] = field(default_factory=list)
    elevation: str = "nenhuma"    # nenhuma | root | sudo | pkexec | indisponivel

    def display(self) -> str:
        """Como o usuário escreveria (ex.: sudo apt update && sudo apt upgrade -y)."""
        prefix = {"sudo": "sudo ", "pkexec": "sudo ", "indisponivel": "sudo "}.get(self.elevation, "")
        return " && ".join(prefix + shlex.join(step) for step in self.steps)


def update_steps(manager: str, *, which=shutil.which) -> list[list[str]]:
    steps = [list(s) for s in MANAGERS[manager][2]]
    return steps


def flatpak_step(which=shutil.which) -> list[str] | None:
    return ["flatpak", "update", "-y", "--noninteractive"] if which("flatpak") else None


def elevation_method(manager: str, *, geteuid=getattr(os, "geteuid", lambda: 1000), which=shutil.which,
                     run=subprocess.run, environ=None) -> str:
    if not MANAGERS[manager][1]:
        return "nenhuma"
    if geteuid() == 0:
        return "root"
    env = os.environ if environ is None else environ
    if which("sudo"):
        try:
            # -n: nunca pergunta senha; só passa com NOPASSWD ou credencial em cache
            if run(["sudo", "-n", "true"], capture_output=True, timeout=10).returncode == 0:
                return "sudo"
        except (OSError, subprocess.SubprocessError):
            pass
    if which("pkexec") and (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        return "pkexec"
    return "indisponivel"


def make_plan(kind: str, packages=(), *, manager: str | None = None, **probe) -> Plan:
    manager = manager or detect_manager(platform=probe.get("platform"), which=probe.get("which", shutil.which))
    if manager is None:
        raise PackageError("não reconheci o gerenciador de pacotes deste sistema")
    if kind == "instalar":
        packages = valid_packages(packages)
        steps = [MANAGERS[manager][3] + packages]
    else:
        packages = []
        steps = update_steps(manager)
    elevation = elevation_method(manager, **{k: v for k, v in probe.items()
                                             if k in ("geteuid", "which", "run", "environ")})
    return Plan(kind, manager, steps, packages, elevation)


def package_exists(manager: str, name: str, *, run=subprocess.run) -> bool | None:
    """O pacote existe nos repositórios? None = não deu para saber."""
    query = MANAGERS[manager][4] + [name]
    try:
        result = run(query, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    out = (result.stdout or "") + (result.stderr or "")
    if manager == "apt":
        if "Candidate:" not in out:
            return False
        return "Candidate: (none)" not in out
    if result.returncode != 0:
        return False
    return bool(out.strip())


def commands_to_run(plan: Plan) -> list[list[str]]:
    env_apt = ["env", "DEBIAN_FRONTEND=noninteractive"] if plan.manager == "apt" else []
    if plan.elevation in ("nenhuma", "root"):
        return [env_apt + step if env_apt and plan.elevation == "root" else step for step in plan.steps]
    if plan.elevation == "sudo":
        return [["sudo", "-n"] + step for step in plan.steps]
    if plan.elevation == "pkexec":
        script = " && ".join(shlex.join(step) for step in plan.steps)
        return [["pkexec"] + (env_apt or ["env"]) + ["sh", "-c", script]]
    raise PackageError("sem permissão de administrador disponível")


def how_to_allow(plan: Plan) -> str:
    return (f"Não tenho permissão de administrador. Rode você mesmo: {plan.display()}. "
            "Para eu fazer isso sozinha, instale o polkit (pkexec), que abre a janela de senha do "
            "sistema, ou crie uma regra do sudo só para o gerenciador de pacotes (veja o README, "
            "seção Pacotes).")


@skill("pacotes", description="atualiza o sistema e instala pacotes", permission=CONFIRM,
       category="sistema", examples=("atualiza o sistema", "instala o pacote vlc"))
def execute(plan: Plan, *, run=subprocess.run, log_path=None, extra_flatpak: bool = True) -> tuple[bool, str]:
    """Executa um plano já confirmado. Devolve (ok, resumo)."""
    commands = commands_to_run(plan)
    if plan.kind == "atualizar" and extra_flatpak and flatpak_step():
        commands.append(flatpak_step())
    if log_path is None:
        from ..platform import betty_data_dir

        log_path = betty_data_dir() / "pacotes.log"
    started = time.monotonic()
    tail = ""
    with open(log_path, "a", encoding="utf-8") as log:
        log.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} {plan.kind} via {plan.manager} "
                  f"({plan.elevation}) ===\n")
        for command in commands:
            log.write("$ " + shlex.join(command) + "\n")
            log.flush()
            try:
                result = run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             timeout=STEP_TIMEOUT, stdin=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                return False, f"o passo '{command[-1]}' passou de 2 horas e foi interrompido"
            except OSError as error:
                return False, f"não consegui executar {command[0]}: {error}"
            output = result.stdout or ""
            log.write(output[-20000:])
            tail = " ".join(output.strip().splitlines()[-2:])[:300]
            if result.returncode != 0:
                if command[0] == "pkexec" and result.returncode in (126, 127):
                    return False, "a autenticação foi cancelada ou negada"
                if command[0] == "flatpak":
                    continue  # Flatpak é extra: não estraga a atualização do sistema
                return False, f"falhou em '{shlex.join(command)}' (código {result.returncode}): {tail}"
    minutes = round((time.monotonic() - started) / 60, 1)
    return True, f"concluído em {minutes} min"
