"""Heurística "isso parece uma senha?".

Todo trecho começa em quarentena. Ele só é liberado para análise quando
deixa de parecer senha: várias palavras reais separadas por espaço e
nenhum token suspeito. Na dúvida, continua em quarentena.

É uma heurística, não uma garantia de privacidade: uma frase-senha feita de
palavras comuns ("cavalo bateria grampo") é indistinguível de texto normal.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

_DICTIONARY_PATHS = (
    Path("/usr/share/hunspell/pt_BR.dic"),
    Path("/usr/share/myspell/pt_BR.dic"),
    Path("/usr/share/dict/brazilian"),
    Path("/usr/share/dict/portuguese"),
)

# Palavras portuguesas muito comuns: base mínima quando não há dicionário.
_COMMON_WORDS = frozenset(
    """
    a o as os um uma uns umas de da do das dos em na no nas nos por para pra pro
    com sem sob sobre e ou mas que se não nao sim já ja eu tu ele ela nós nos vós
    eles elas você voce vocês voces me te lhe meu minha seu sua isso isto aquilo
    esse essa este esta aquele aquela ser estar ter haver ir fazer poder dizer
    é e está esta são sao foi era vai vou tem tenho temos fica ficar quero queria
    preciso pode posso muito mais menos bem mal hoje amanhã amanha ontem agora
    aqui ali lá la onde quando como porque porquê qual quais quem tudo nada
    algo alguém alguem coisa coisas dia dias tempo vez vezes ano anos casa
    trabalho obrigado obrigada oi olá ola tchau bom boa bons boas novo nova
    também tambem só so ainda depois antes então entao até ate gente mesmo
    """.split()
)

_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+(?:-[A-Za-zÀ-ÖØ-öø-ÿ]+)*")
_EMAIL_RE = re.compile(r"\S+@\S+\.\S+")


def load_dictionary(paths=_DICTIONARY_PATHS) -> frozenset[str] | None:
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        words = set()
        for line in lines:
            word = line.split("/", 1)[0].strip().casefold()
            if word and not word.isdigit():
                words.add(word)
        if words:
            return frozenset(words)
    return None


def _char_classes(token: str) -> int:
    return sum(
        (
            any(c.islower() for c in token),
            any(c.isupper() for c in token),
            any(c.isdigit() for c in token),
            any(not c.isalnum() for c in token),
        )
    )


def _entropy(token: str) -> float:
    counts = Counter(token)
    total = len(token)
    return -sum(n / total * math.log2(n / total) for n in counts.values())


def token_is_suspicious(token: str) -> bool:
    """Um token isolado com cara de senha, chave ou código."""
    stripped = token.strip(".,;:!?()[]\"'«»")
    if not stripped:
        return False
    if _EMAIL_RE.fullmatch(stripped):
        return True  # dado pessoal; e costuma vir junto de login
    has_alpha = any(c.isalpha() for c in stripped)
    has_digit = any(c.isdigit() for c in stripped)
    if has_alpha and has_digit:
        return True  # hunter2, abc123, Senha2024
    if len(stripped) >= 6 and _char_classes(stripped) >= 3:
        return True
    inner = stripped[1:]
    if any(c.isupper() for c in inner) and any(c.islower() for c in stripped) and len(stripped) >= 6:
        return True  # camelCase aleatório: xKpQrTz
    if any(c in "@#$%&*_=+|\\/<>{}~^" for c in stripped):
        return True
    if len(stripped) >= 12 and _entropy(stripped) > 3.6 and " " not in stripped:
        return True
    return False


def looks_like_password(text: str, dictionary: frozenset[str] | None = None) -> bool:
    """True enquanto o trecho ainda pode ser uma senha (deve ficar em quarentena)."""
    tokens = text.split()
    if len(tokens) < 2:
        return True
    if any(token_is_suspicious(token) for token in tokens):
        return True

    words = [match.group(0).casefold() for match in _WORD_RE.finditer(text)]
    if len(words) < 2:
        return True
    known = dictionary | _COMMON_WORDS if dictionary else _COMMON_WORDS
    recognized = sum(1 for word in words if word in known)

    if dictionary:
        return not (recognized >= 2 and recognized / len(words) >= 0.5)
    # Sem dicionário: mais rígido.
    letters_only = all(_WORD_RE.fullmatch(t.strip(".,;:!?()\"'")) for t in tokens if t.strip(".,;:!?()\"'"))
    return not (len(tokens) >= 3 and letters_only and recognized >= 1)


def looks_like_login_identifier(text: str) -> bool:
    """Um e-mail ou nome de usuário isolado, típico do campo antes da senha."""
    stripped = text.strip()
    if not stripped or " " in stripped:
        return False
    return bool(_EMAIL_RE.fullmatch(stripped)) or bool(
        re.fullmatch(r"[A-Za-z0-9._-]{3,64}", stripped)
    )
