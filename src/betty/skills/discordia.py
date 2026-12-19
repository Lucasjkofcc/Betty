"""Integração da Betty com o Discord.

- `!betty <texto>` passa pelo mesmo caminho do terminal/voz: o roteador do Qwen
  decide se é um comando (abrir programa, pular música, lembretes...) ou conversa,
  e as respostas da Betty voltam no Discord (sem falar em voz alta).
  Comandos só funcionam com BETTY_DISCORD_OWNER_ID definido; sem ele, a Betty
  só conversa (nenhuma ação no PC).
- Comandos slash: /betty, /status, /agenda e /memoria (os três últimos só para o
  dono, com respostas visíveis apenas para ele).
- Cada canal/DM tem o próprio contexto de conversa.
- Avisos espontâneos: ociosidade/madrugada/uptime (attention), lembretes,
  descobertas da autonomia, alertas de recursos e Ollama fora do ar.

Este módulo é independente do projeto `discord_integration` (que controla o PC).
Use um bot/token próprio da Betty.

Variáveis de ambiente (.env):
    BETTY_DISCORD_TOKEN       token do bot da Betty (obrigatório)
    BETTY_DISCORD_CHANNEL_ID  canal onde ela reclama (ou use o OWNER_ID p/ DM)
    BETTY_DISCORD_OWNER_ID    seu ID de usuário; só você pode usar !betty
"""

import asyncio
import os
import threading
from collections import deque

import discord

from ..config import load_dotenv
from .attention import add_attention_listener, register_interaction

PREFIX = "!betty"
DISCORD_LIMIT = 2000
HISTORY_LINES = 20

intents = discord.Intents.default()
intents.message_content = True
bot = discord.Client(intents=intents)

_command_handler = None  # callable(texto) -> list[str]; vem do main.py
_loop: asyncio.AbstractEventLoop | None = None
_thread: threading.Thread | None = None
# Contexto de conversa separado por canal/DM.
_histories: dict[int, deque[str]] = {}
_history_lock = threading.Lock()
_commands_synced = False
_model_lock = threading.Lock()


def _env_int(name: str) -> int | None:
    value = os.environ.get(name, "").strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        print(f"[Betty Discord] {name} inválido (precisa ser número): {value!r}")
        return None


def extract_prompt(content: str) -> str | None:
    """Retorna o texto depois de '!betty', '' se vier sozinho, ou None se não for comando."""
    stripped = content.strip()
    if not stripped.casefold().startswith(PREFIX):
        return None
    rest = stripped[len(PREFIX) :]
    if rest and not rest[0].isspace():
        return None  # "!bettyxyz" não é o comando
    return rest.strip()


def split_message(text: str, limit: int = DISCORD_LIMIT) -> list[str]:
    text = text.strip()
    if not text:
        return []
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        chunks.append(text)
    return chunks


def _channel_history(channel_id: int) -> deque[str]:
    with _history_lock:
        history = _histories.get(channel_id)
        if history is None:
            history = _histories[channel_id] = deque(maxlen=HISTORY_LINES)
        return history


def _ask_betty(prompt: str, channel_id: int = 0) -> str:
    from ..qwen import conversar

    history = _channel_history(channel_id)
    with _model_lock:
        with _history_lock:
            context = "\n".join(history)
        answer = conversar(prompt, context)
    with _history_lock:
        history.append(f"Usuário: {prompt}")
        history.append(f"Betty: {answer}")
    return answer


def _is_allowed(author_id: int) -> bool:
    owner_id = _env_int("BETTY_DISCORD_OWNER_ID")
    return owner_id is None or author_id == owner_id


async def _destination():
    channel_id = _env_int("BETTY_DISCORD_CHANNEL_ID")
    if channel_id is not None:
        return bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)
    owner_id = _env_int("BETTY_DISCORD_OWNER_ID")
    if owner_id is not None:
        return await bot.fetch_user(owner_id)
    return None


async def _send_proactive(text: str) -> None:
    destination = await _destination()
    if destination is None:
        return
    for chunk in split_message(text):
        await destination.send(chunk)


def send_to_discord(text: str) -> bool:
    """Envia um aviso espontâneo; seguro para chamar de qualquer thread."""
    loop = _loop
    if loop is None or not bot.is_ready():
        return False
    future = asyncio.run_coroutine_threadsafe(_send_proactive(text), loop)

    def _log_failure(done):
        error = done.exception()
        if error is not None:
            print(f"[Betty Discord] Falha ao enviar aviso: {error}")

    future.add_done_callback(_log_failure)
    return True


tree = discord.app_commands.CommandTree(bot)


def _is_owner(user_id: int) -> bool:
    owner_id = _env_int("BETTY_DISCORD_OWNER_ID")
    return owner_id is not None and user_id == owner_id


def format_reminders(reminders: list[dict], limit: int = 15) -> str:
    if not reminders:
        return "Nenhum lembrete pendente."
    lines = [
        f"• {item.get('due_at', '?').replace('T', ' ')[:16]} — {item.get('title', '')}"
        for item in reminders[:limit]
    ]
    if len(reminders) > limit:
        lines.append(f"… e mais {len(reminders) - limit}.")
    return "\n".join(lines)


def format_memories(query: str | None) -> str:
    from ..memory_store import get_store

    store = get_store()
    records = store.recall(query, limit=10) if query else store.active()[:15]
    if not records:
        return "Não encontrei nada na memória."
    return "\n".join(f"• [{record.kind}] {record.content}" for record in records)


async def _owner_only(interaction: discord.Interaction) -> bool:
    if _is_owner(interaction.user.id):
        return True
    await interaction.response.send_message(
        "Só o meu mestre pode usar isso, eu diria.", ephemeral=True
    )
    return False


async def _reply_chunks(interaction: discord.Interaction, text: str) -> None:
    chunks = split_message(text) or ["(sem resposta)"]
    await interaction.followup.send(chunks[0], ephemeral=True)
    for chunk in chunks[1:]:
        await interaction.followup.send(chunk, ephemeral=True)


@tree.command(name="status", description="CPU, RAM e estado do Ollama")
async def slash_status(interaction: discord.Interaction):
    if not await _owner_only(interaction):
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    from ..health import status_summary

    await _reply_chunks(interaction, await asyncio.to_thread(status_summary))


@tree.command(name="agenda", description="Lembretes pendentes")
async def slash_agenda(interaction: discord.Interaction):
    if not await _owner_only(interaction):
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    from .agenda import list_pending_reminders

    reminders = await asyncio.to_thread(list_pending_reminders)
    await _reply_chunks(interaction, format_reminders(reminders))


@tree.command(name="memoria", description="O que a Betty lembra (opcionalmente, busque algo)")
@discord.app_commands.describe(busca="assunto a procurar")
async def slash_memoria(interaction: discord.Interaction, busca: str | None = None):
    if not await _owner_only(interaction):
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    await _reply_chunks(interaction, await asyncio.to_thread(format_memories, busca))


@tree.command(name="betty", description="Fale com a Betty (o dono também pode dar comandos)")
@discord.app_commands.describe(texto="mensagem ou comando")
async def slash_betty(interaction: discord.Interaction, texto: str):
    if not _is_allowed(interaction.user.id):
        await interaction.response.send_message("Sem permissão.", ephemeral=True)
        return
    await interaction.response.defer(thinking=True)
    try:
        if _commands_enabled(interaction.user.id):
            answers = await asyncio.to_thread(_command_handler, texto)
            answer = "\n".join(item for item in answers if item and item.strip())
        else:
            answer = await asyncio.to_thread(_ask_betty, texto, interaction.channel_id or 0)
    except Exception as error:
        print(f"[Betty Discord] Erro no /betty: {error}")
        answer = "Algo deu errado por aqui. Veja o terminal da Betty, eu diria."
    chunks = split_message(answer) or ["✅"]
    for chunk in chunks:
        await interaction.followup.send(chunk)


@bot.event
async def on_ready():
    global _commands_synced
    print(f"[Betty Discord] Conectada como {bot.user}")
    if not _commands_synced:
        try:
            synced = await tree.sync()
            _commands_synced = True
            print(f"[Betty Discord] {len(synced)} comandos slash registrados.")
        except discord.HTTPException as error:
            print(f"[Betty Discord] Não consegui registrar os comandos slash: {error}")


def _commands_enabled(author_id: int) -> bool:
    owner_id = _env_int("BETTY_DISCORD_OWNER_ID")
    return (
        _command_handler is not None and owner_id is not None and author_id == owner_id
    )


async def _deliver(message: discord.Message, text: str) -> None:
    for index, chunk in enumerate(split_message(text)):
        if index == 0:
            await message.reply(chunk, mention_author=False)
        else:
            await message.channel.send(chunk)


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return
    prompt = extract_prompt(message.content)
    if prompt is None or not _is_allowed(message.author.id):
        return
    if not prompt:
        await message.reply(
            "Diga alguma coisa depois do !betty, criatura problemática, eu diria.",
            mention_author=False,
        )
        return

    command_mode = _commands_enabled(message.author.id)
    if not command_mode:
        comeback = register_interaction()
        if comeback:
            await message.channel.send(comeback)

    async with message.channel.typing():
        try:
            if command_mode:
                answers = await asyncio.to_thread(_command_handler, prompt)
                answer = "\n".join(item for item in answers if item and item.strip())
            else:
                answer = await asyncio.to_thread(_ask_betty, prompt, message.channel.id)
        except Exception as error:
            print(f"[Betty Discord] Erro ao processar o comando: {error}")
            await message.reply(
                "Algo deu errado por aqui. Veja o terminal da Betty e se o Ollama está rodando, eu diria.",
                mention_author=False,
            )
            return

    if answer:
        await _deliver(message, answer)
    elif command_mode:
        await message.add_reaction("\u2705")  # executou, mas sem nada pra dizer


async def _run(token: str) -> None:
    global _loop
    _loop = asyncio.get_running_loop()
    async with bot:
        await bot.start(token)


def _run_bot(token: str) -> None:
    try:
        asyncio.run(_run(token))
    except discord.LoginFailure:
        print("[Betty Discord] Token inválido; integração encerrada.")
    except discord.PrivilegedIntentsRequired:
        print(
            "[Betty Discord] Ative 'Message Content Intent' no Developer Portal "
            "(Bot > Privileged Gateway Intents)."
        )
    except Exception as error:
        print(f"[Betty Discord] Integração encerrada: {error}")


def start_discord(command_handler=None) -> bool:
    """Sobe o bot em uma thread. `command_handler(texto) -> list[str]` executa comandos."""
    global _thread, _command_handler
    _command_handler = command_handler
    load_dotenv()
    token = os.environ.get("BETTY_DISCORD_TOKEN", "").strip()
    if not token:
        print(
            "[Betty Discord] BETTY_DISCORD_TOKEN não definido; integração desativada."
        )
        return False
    if _thread is not None and _thread.is_alive():
        return True
    if _env_int("BETTY_DISCORD_OWNER_ID") is None:
        print(
            "[Betty Discord] Sem BETTY_DISCORD_OWNER_ID: modo só conversa "
            "(comandos no PC desativados) e qualquer pessoa com acesso ao bot pode usar !betty."
        )
    add_attention_listener(send_to_discord)
    _thread = threading.Thread(
        target=_run_bot, args=(token,), name="betty-discord", daemon=True
    )
    _thread.start()
    return True
