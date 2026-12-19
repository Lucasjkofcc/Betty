"""Hora, bateria, CPU, volume, temperatura, energia, programas, cálculo e tela."""

from __future__ import annotations

import time

CRITICAL_CONFIRMATION_SECONDS = 60


def _time(b, acao, comando, contexto):
    b.responder(f"São {b.get_time()}.")


def _battery(b, acao, comando, contexto):
    if not b.battery_available:
        b.responder("Este dispositivo não possui uma bateria disponível.")
        return
    battery = b.get_battery()
    if battery is None:
        b.responder("Não foi possível obter o nível da bateria.")
        return
    b.responder(f"Bateria em {battery} por cento.")


def _cpu(b, acao, comando, contexto):
    b.responder(b.cpu_info())


def _uptime(b, acao, comando, contexto):
    b.responder(b.uptime_info())


def _volume_now(b, acao, comando, contexto):
    b.responder(b.volume_now())


def _ask_critical(action, mensagem):
    def handler(b, acao, comando, contexto):
        b.pending_critical_action = (
            action,
            time.monotonic() + b.CRITICAL_CONFIRMATION_SECONDS,
        )
        b.responder(b.finalizar_resposta(mensagem), personalizar=False)

    return handler


def _volume_change(attribute):
    def handler(b, acao, comando, contexto):
        partes = acao.split()
        function = getattr(b, attribute)
        if len(partes) > 1:
            b.responder(function(int(partes[1].replace("%", ""))))
        else:
            b.responder(function())

    return handler


def _temperature(b, acao, comando, contexto):
    temperatura = int(round(b.get_temperature()))
    b.responder(
        b.finalizar_resposta(f"{temperatura}°C"),
        personalizar=False,
        fala=b.finalizar_resposta(f"{temperatura} graus Celsius"),
    )


def _mute(b, acao, comando, contexto):
    b.mute()
    b.responder(b.volume_now())


def _open_program(b, acao, comando, contexto):
    partes = acao.split(maxsplit=1)
    if len(partes) > 1:
        b.responder(b.open_program(partes[1]))


def _close_program(b, acao, comando, contexto):
    partes = acao.split(maxsplit=1)
    if len(partes) > 1:
        b.responder(b.close_program(partes[1]))


def _open_game(b, acao, comando, contexto):
    b.responder(b.open_steam_game(acao.split(" ", 1)[1]))


def _calculate(b, acao, comando, contexto):
    expressao = acao.split("|", 1)[1].strip()
    try:
        resultado = b.calcular(expressao)
    except Exception:
        b.responder("Não consegui calcular isso.")
    else:
        b.responder(f"O resultado é: {resultado}.")


def _read_screen(b, acao, comando, contexto):
    resultado = b.analyze_screen()
    if not resultado:
        b.responder("Não consegui identificar o que aparece na tela.")
        return
    try:
        comentario = b.comentar_tela(resultado)
    except RuntimeError as error:
        print(f"[Betty] Falha ao comentar a tela: {error}")
        b.responder(
            b.finalizar_resposta("Não consegui comentar a tela usando o modelo local."),
            personalizar=False,
        )
        return
    b.responder(comentario, personalizar=False)


ACTIONS = {
    "TIME": _time,
    "BATTERY": _battery,
    "CPU": _cpu,
    "UPTIME": _uptime,
    "VOLUME_NOW": _volume_now,
    "POWEROFF": _ask_critical(
        "POWEROFF", "Confirme o desligamento respondendo confirmar desligamento."
    ),
    "REBOOT": _ask_critical(
        "REBOOT", "Confirme a reinicialização respondendo confirmar reinicialização."
    ),
    "TEMPERATURE": _temperature,
    "MUTE": _mute,
    "READ_SCREEN": _read_screen,
}

PREFIXES = [
    ("VOLUME_UP", _volume_change("volume_up")),
    ("VOLUME_DOWN", _volume_change("volume_down")),
    ("OPEN_PROGRAM", _open_program),
    ("CLOSE_PROGRAM", _close_program),
    ("OPEN_GAME", _open_game),
    ("CALCULATE|", _calculate),
]
