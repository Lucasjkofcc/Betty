"""Documentação gerada a partir do código: `betty docs [arquivo]`.

Lê, sem iniciar a Betty: funcionalidades (features), ações do roteador
(commands.known_actions), módulos de comandos por frase (docstrings), tipos
de passo do motor de tarefas, plugins carregados e variáveis BETTY_*
encontradas no código. Assim a documentação não fica para trás do código.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent


def _first_paragraph(obj) -> str:
    doc = inspect.getdoc(obj) or ""
    return doc.split("\n\n", 1)[0].replace("\n", " ").strip()


def env_variables() -> list[str]:
    found = set()
    for path in PACKAGE.rglob("*.py"):
        try:
            found.update(re.findall(r"\bBETTY_[A-Z0-9_]+\b", path.read_text(encoding="utf-8")))
        except OSError:
            continue
    # prefixos montados dinamicamente
    return sorted(v for v in found if not v.endswith("_"))


def generate() -> str:
    from . import commands, features, plugins, tarefas
    from .commands import (agenda, autonomia, conta, conversa, memoria, midia, navegador, sessao,
                           sistema, sistema_operacional, voz, whatsapp)
    from .commands import tarefas as cmd_tarefas

    linhas = ["# Referência da Betty (gerada)", "",
              "Gerado por `uv run betty docs`. Não edite à mão: rode o comando de novo.", ""]

    linhas += ["## Funcionalidades", "", "| nome | custo | descrição |", "|---|---|---|"]
    for nome, feature in sorted(features.FEATURES.items()):
        modo = "contínua" if feature.continuous else "sob demanda"
        linhas.append(f"| `{nome}` | {feature.classification} ({modo}) | {feature.label} |")

    linhas += ["", "## Comandos por frase", ""]
    for modulo in (voz, conta, cmd_tarefas, sistema_operacional, navegador, autonomia, memoria,
                   sessao, whatsapp):
        nome = modulo.__name__.rsplit(".", 1)[-1]
        linhas.append(f"### {nome}")
        linhas.append("")
        linhas.append(inspect.getdoc(modulo) or "(sem descrição)")
        linhas.append("")

    linhas += ["## Ações do roteador (Qwen)", "",
               "O classificador devolve uma destas ações; `X|arg` recebe argumento.", ""]
    por_modulo = {}
    for modulo in (sistema, agenda, midia, whatsapp, conversa, autonomia, navegador):
        nome = modulo.__name__.rsplit(".", 1)[-1]
        por_modulo[nome] = sorted(list(modulo.ACTIONS) + [p for p, _ in modulo.PREFIXES])
    for nome, acoes in por_modulo.items():
        linhas.append(f"- **{nome}**: " + ", ".join(f"`{a}`" for a in acoes))
    extras = sorted(set(commands.known_actions()) - {a for v in por_modulo.values() for a in v})
    if extras:
        linhas.append("- **plugins**: " + ", ".join(f"`{a}`" for a in extras))

    linhas += ["", "## Tipos de passo das tarefas", "", "| tipo | descrição | parâmetros |", "|---|---|---|"]
    for nome, kind in sorted(tarefas.STEP_KINDS.items()):
        linhas.append(f"| `{nome}` | {kind.description} | {', '.join(kind.params) or '—'} |")

    linhas += ["", "## Plugins", ""]
    try:
        carregados = list(plugins.load_all().values())
    except Exception as error:  # documentação não pode quebrar por um plugin
        carregados = []
        linhas.append(f"(falha ao carregar plugins: {type(error).__name__})")
    for loaded in carregados:
        p = loaded.plugin
        estado = "ativo" if loaded.enabled else f"desativado ({loaded.reason})"
        linhas.append(f"- **{p.name}** {p.version} — {p.description} [{p.permission}; {estado}]")
        if p.commands_help:
            linhas.append(f"  - {p.commands_help}")
    if not carregados:
        linhas.append("Nenhum plugin encontrado.")

    from .configuracao import BY_NAME

    linhas += ["", "## Variáveis de ambiente", "", "| variável | padrão | descrição |", "|---|---|---|"]
    for nome in env_variables():
        setting = BY_NAME.get(nome)
        if setting:
            linhas.append(f"| `{nome}` | {setting.default or '—'} | {setting.description} |")
        else:
            linhas.append(f"| `{nome}` | ? | (sem descrição no catálogo) |")
    linhas.append("")
    return "\n".join(linhas)


def write(path: str | Path) -> Path:
    path = Path(path)
    path.write_text(generate(), encoding="utf-8")
    return path
