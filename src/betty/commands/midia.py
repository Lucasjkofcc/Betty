"""Mídia e música."""

from __future__ import annotations


def _next_media(b, acao, comando, contexto):
    b.responder(b.proxima_media())


def _previous_media(b, acao, comando, contexto):
    b.anterior_media()


def _pause_media(b, acao, comando, contexto):
    if b.pausar_temporario(wait=True):
        print("[Betty] Música pausada.")
    else:
        print("[Betty] Não consegui pausar a música.")


def _resume(b, acao, comando, contexto):
    if b.media_resume()["status"] == "playing":
        b.responder("A reprodução foi retomada.")
    else:
        b.responder("Não consegui retomar a reprodução do player disponível.")


def _play_query(b, acao, comando, contexto):
    query = acao.partition("|")[2].strip()
    if b.media_play(query)["status"] == "search_opened":
        b.responder(f"Pesquisei {query} no player de música.")
    else:
        b.responder("Não encontrei um player compatível para reproduzir essa música.")


def _simple(attribute, expected, ok, fail):
    def handler(b, acao, comando, contexto):
        b.responder(ok if getattr(b, attribute)()["status"] == expected else fail)

    return handler


def _current(b, acao, comando, contexto):
    result = b.media_status()
    if result["status"] == "unavailable":
        b.responder("Não há um player compatível disponível.")
    elif result.get("track"):
        b.responder(f"Está tocando: {result['track']}.")
    else:
        b.responder("Não consegui identificar a música atual.")


ACTIONS = {
    "NEXT_MEDIA": _next_media,
    "PREVIOUS_MEDIA": _previous_media,
    "PAUSE_MEDIA": _pause_media,
    "MUSIC_PLAY": _resume,
    "MUSIC_RESUME": _resume,
    "MUSIC_PAUSE": _simple(
        "media_pause", "paused", "Música pausada.", "Não consegui pausar o player disponível."
    ),
    "MUSIC_NEXT": _simple(
        "media_next", "changed", "Avançando para a próxima música.",
        "Não consegui avançar a música no player disponível.",
    ),
    "MUSIC_PREVIOUS": _simple(
        "media_previous", "changed", "Voltando para a música anterior.",
        "Não consegui voltar para a música anterior.",
    ),
    "MUSIC_CURRENT": _current,
}

PREFIXES = [("MUSIC_PLAY|", _play_query)]
