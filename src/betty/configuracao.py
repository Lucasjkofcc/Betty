"""Configuração centralizada: o catálogo de todas as variáveis BETTY_*.

Cada módulo continua lendo ``os.environ`` (para não mudar comportamento),
mas este catálogo é a fonte única para: validação (``betty doctor``), a
listagem ``betty config`` (com segredos mascarados), a documentação gerada e
o teste que garante que nenhuma variável nova fica sem descrição.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Setting:
    name: str
    kind: str            # num, bool, choice, url, text, secret, path
    default: str
    description: str
    group: str
    choices: tuple[str, ...] = ()


_B = ("", "0", "1", "true", "false", "sim", "nao", "on", "off")
S = Setting
SETTINGS: tuple[Setting, ...] = (
    # Geral
    S("BETTY_DATA_DIR", "path", "~/.local/share/Betty", "onde ficam os dados do usuário", "geral"),
    S("BETTY_PROFILE", "choice", "padrao", "perfil de recursos", "geral",
      ("padrao", "economica", "equilibrada", "completa", "auto")),
    S("BETTY_MAIN_POLL_SECONDS", "num", "0.1", "espera do laço principal entre comandos", "geral"),
    S("BETTY_COMPLAINT_RATE", "num", "padrão do código", "frequência das reclamações (0 a 1)", "personalidade"),
    S("BETTY_CONVERSATION_WINDOW", "num", "6", "segundos de escuta sem 'Betty' após responder (0 desliga)", "voz"),
    # Ollama e modelos
    S("BETTY_OLLAMA_HOST", "url", "http://127.0.0.1:11434", "servidor Ollama", "modelos"),
    S("BETTY_OLLAMA_KEEP_ALIVE", "text", "padrão do código", "tempo que o modelo fica na RAM", "modelos"),
    S("BETTY_START_OLLAMA", "bool", "1", "iniciar o Ollama se não estiver rodando", "modelos"),
    S("BETTY_PARAKEET_MODEL", "text", "padrão do código", "modelo de transcrição", "voz"),
    S("BETTY_VOSK_MODEL", "path", "models/", "modelo da palavra de ativação", "voz"),
    S("BETTY_INPUT_DEVICE", "text", "", "microfone (nome ou índice)", "voz"),
    S("BETTY_OPENCV_THREADS", "num", "1", "threads do OpenCV", "recursos"),
    # Recursos
    S("BETTY_RESOURCE_PROTECTION", "bool", "1", "proteção de CPU/RAM", "recursos"),
    S("BETTY_CPU_BETTY_LIMIT", "num", "padrão do código", "limite de CPU da Betty (%)", "recursos"),
    S("BETTY_CPU_GLOBAL_LIMIT", "num", "padrão do código", "limite de CPU do sistema (%)", "recursos"),
    S("BETTY_RAM_BETTY_LIMIT_PERCENT", "num", "padrão do código", "limite de RAM da Betty (%)", "recursos"),
    S("BETTY_RAM_GLOBAL_LIMIT", "num", "padrão do código", "limite de RAM do sistema (%)", "recursos"),
    S("BETTY_RAM_AVAILABLE_MIN_MB", "num", "padrão do código", "RAM livre mínima (MB)", "recursos"),
    S("BETTY_RAM_AVAILABLE_HYSTERESIS_MB", "num", "padrão do código", "folga para sair do alerta de RAM", "recursos"),
    S("BETTY_RESOURCE_CHECK_SECONDS", "num", "padrão do código", "intervalo da checagem", "recursos"),
    S("BETTY_RESOURCE_ALERT_SECONDS", "num", "padrão do código", "tempo acima do limite até alertar", "recursos"),
    S("BETTY_RESOURCE_CRITICAL_SECONDS", "num", "padrão do código", "tempo crítico até encerrar", "recursos"),
    S("BETTY_RESOURCE_RECOVERY_SECONDS", "num", "padrão do código", "tempo para considerar recuperado", "recursos"),
    S("BETTY_RESOURCE_HYSTERESIS_PERCENT", "num", "padrão do código", "folga para sair do alerta de CPU", "recursos"),
    # Autonomia
    S("BETTY_AUTONOMY_ENABLED", "bool", "1", "pesquisas autônomas", "autonomia"),
    S("BETTY_AUTONOMY_INITIAL_DELAY_SECONDS", "num", "padrão do código", "espera antes da primeira atividade", "autonomia"),
    S("BETTY_AUTONOMY_INTERVAL_SECONDS", "num", "padrão do código", "intervalo entre atividades", "autonomia"),
    S("BETTY_AUTONOMY_MAX_DAILY_ACTIVITIES", "num", "padrão do código", "atividades por dia", "autonomia"),
    S("BETTY_AUTONOMY_MAX_KNOWLEDGE", "num", "padrão do código", "conhecimentos guardados", "autonomia"),
    S("BETTY_AUTONOMY_MAX_PROJECTS", "num", "padrão do código", "projetos guardados", "autonomia"),
    S("BETTY_AUTONOMY_PROJECTS_DIR", "path", "padrão do código", "pasta de projetos da autonomia", "autonomia"),
    S("BETTY_AUTONOMY_REVIEW_DAYS", "num", "180", "dias até revisar um conhecimento", "autonomia"),
    S("BETTY_INTERESTS_KEY", "text", "padrão do código", "chave dos interesses na memória", "autonomia"),
    # Contexto, aprendizado, memória
    S("BETTY_CONTEXT_DETECTION", "bool", "1", "detectar jogo/reunião/tela bloqueada (local)", "privacidade"),
    S("BETTY_LEARNING", "bool", "1", "aprender padrões de uso (local, sem texto livre)", "privacidade"),
    S("BETTY_BROWSER_HISTORY", "choice", "completo", "histórico do Firefox da Betty", "privacidade",
      ("completo", "dominio", "desligado")),
    S("BETTY_MEMORY_EPISODIC_DAYS", "num", "90", "expiração de memórias episódicas (0 = nunca)", "memória"),
    S("BETTY_MEMORY_SEMANTIC_DAYS", "num", "0", "expiração de fatos (0 = nunca)", "memória"),
    S("BETTY_MEMORY_PREFERENCE_DAYS", "num", "0", "expiração de preferências (0 = nunca)", "memória"),
    S("BETTY_MEMORY_PROJECT_DAYS", "num", "0", "expiração de projetos (0 = nunca)", "memória"),
    S("BETTY_MEMORY_PROCEDURAL_DAYS", "num", "0", "expiração de procedimentos (0 = nunca)", "memória"),
    # Digitação
    S("BETTY_TYPING_MONITOR", "bool", "0", "corretor de digitação (texto só na RAM)", "privacidade"),
    S("BETTY_TYPING_SUGGESTIONS", "bool", "0", "sugestões do Qwen ao digitar", "privacidade"),
    S("BETTY_TYPING_BLOCKED_APPS", "text", "", "apps onde o monitor pausa (vírgulas)", "privacidade"),
    S("BETTY_KEYBOARD_LAYOUT", "choice", "br", "layout do teclado", "digitação", ("br", "us")),
    S("BETTY_LANGUAGETOOL_URL", "url", "http://127.0.0.1:8081", "LanguageTool local", "digitação"),
    # Navegador e WhatsApp
    S("BETTY_FIREFOX_BINARY", "path", "", "executável do Firefox", "navegador"),
    S("BETTY_FIREFOX_PROFILE", "path", "padrão do código", "perfil exclusivo da Betty", "navegador"),
    S("BETTY_WHATSAPP_BROWSER", "text", "padrão do código", "navegador do WhatsApp Web", "navegador"),
    S("BETTY_WHATSAPP_PROFILE", "path", "padrão do código", "perfil do WhatsApp Web", "navegador"),
    # Integrações
    S("BETTY_DISCORD_TOKEN", "secret", "", "token do bot", "integrações"),
    S("BETTY_DISCORD_OWNER_ID", "num", "", "seu ID (comandos no PC)", "integrações"),
    S("BETTY_DISCORD_CHANNEL_ID", "num", "", "canal dos avisos", "integrações"),
    S("BETTY_SUPABASE_URL", "url", "", "projeto Supabase", "integrações"),
    S("BETTY_SUPABASE_ANON_KEY", "secret", "", "chave pública do Supabase", "integrações"),
    S("BETTY_SYNC_INTERVAL_SECONDS", "num", "padrão do código", "intervalo da sincronização", "integrações"),
    S("BETTY_SYNC_SHUTDOWN_TIMEOUT_SECONDS", "num", "padrão do código", "espera da sincronização ao sair", "integrações"),
    S("BETTY_VERBOSE", "bool", "0", "mostrar no terminal os logs das bibliotecas (downloads, avisos)", "geral"),
    S("BETTY_IDLE_AUTONOMY_ENABLED", "bool", "1",
      "atividades autônomas quando o PC fica parado (sem mouse/teclado)", "autonomia"),
    S("BETTY_IDLE_AUTONOMY_MINUTES", "num", "15", "minutos sem mouse/teclado até começar", "autonomia"),
    # Avatar (PNGTuber); escolhas feitas por voz/menu/CLI ficam salvas e valem mais
    S("BETTY_AVATAR_AUTOSTART", "bool", "1", "abrir o avatar com a Betty (0 = não carrega a interface)", "avatar"),
    S("BETTY_AVATAR_START", "choice", "visivel", "como o avatar aparece ao iniciar", "avatar",
      ("visivel", "oculto")),
    S("BETTY_AVATAR_SCALE", "num", "1.0", "tamanho do avatar (0.25 a 3)", "avatar"),
    S("BETTY_AVATAR_OPACITY", "num", "1.0", "opacidade (0.2 a 1; depende do ambiente gráfico)", "avatar"),
    S("BETTY_AVATAR_POSITION", "text", "inferior-direito", "canto (inferior-direito...) ou x,y", "avatar"),
    S("BETTY_AVATAR_FPS", "num", "12", "quadros por segundo máximos das animações", "avatar"),
    S("BETTY_AVATAR_ANIMATIONS", "bool", "1", "respiração, flutuação e transições", "avatar"),
    S("BETTY_AVATAR_BLINK", "bool", "1", "piscar", "avatar"),
    S("BETTY_AVATAR_ASSETS", "text", "placeholder", "conjunto de imagens (nome ou caminho)", "avatar"),
    S("BETTY_AVATAR_TOPMOST", "bool", "1", "sempre sobre as outras janelas", "avatar"),
    S("BETTY_AVATAR_BACKEND", "choice", "auto", "renderizador: auto (GTK no Linux, Tk no Windows), gtk ou tk",
      "avatar", ("auto", "gtk", "tk")),
    S("BETTY_AVATAR_QUIET", "bool", "0", "modo silencioso do avatar (imagem parada)", "avatar"),
    # Painel e plugins
    S("BETTY_PANEL_PORT", "num", "aleatória", "porta da Central de Controle (só 127.0.0.1)", "painel"),
    S("BETTY_PLUGINS_DISABLED", "text", "", "plugins desligados (vírgulas)", "plugins"),
)
del S

BY_NAME = {setting.name: setting for setting in SETTINGS}


def _is_number(value: str) -> bool:
    try:
        float(value)
        return True
    except ValueError:
        return False


def validate(environ=None) -> list[str]:
    environ = os.environ if environ is None else environ
    problems = []
    for setting in SETTINGS:
        value = environ.get(setting.name, "").strip()
        if not value:
            continue
        if setting.kind == "num" and not _is_number(value):
            problems.append(f"{setting.name} deveria ser número")
        elif setting.kind == "bool" and value.casefold() not in _B:
            problems.append(f"{setting.name}={value!r} (use 1/0, true/false)")
        elif setting.kind == "choice" and value.casefold() not in setting.choices:
            problems.append(f"{setting.name}={value!r} (use {', '.join(setting.choices)})")
        elif setting.kind == "url" and "://" not in value and setting.name != "BETTY_OLLAMA_HOST":
            problems.append(f"{setting.name} deveria começar com http:// ou https://")
    if environ.get("BETTY_DISCORD_TOKEN") and not environ.get("BETTY_DISCORD_OWNER_ID"):
        problems.append("BETTY_DISCORD_OWNER_ID vazio: comandos no PC pelo Discord ficam bloqueados")
    return problems


def effective(environ=None) -> list[tuple[Setting, str, bool]]:
    """(configuração, valor mostrado, definido?) — segredos nunca aparecem."""
    environ = os.environ if environ is None else environ
    rows = []
    for setting in SETTINGS:
        value = environ.get(setting.name, "")
        defined = bool(value.strip())
        if setting.kind == "secret":
            shown = "definido (oculto)" if defined else "não definido"
        else:
            shown = value if defined else f"(padrão: {setting.default or 'vazio'})"
        rows.append((setting, shown, defined))
    return rows


def render(environ=None) -> str:
    groups: dict[str, list[str]] = {}
    for setting, shown, defined in effective(environ):
        mark = "*" if defined else " "
        groups.setdefault(setting.group, []).append(
            f" {mark} {setting.name} = {shown}  — {setting.description}")
    lines = []
    for group, items in groups.items():
        lines.append(f"\n[{group}]")
        lines.extend(items)
    lines.append("\n* = definido no ambiente/.env")
    return "\n".join(lines).lstrip("\n")
