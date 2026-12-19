"""Controle do avatar por voz e texto (passa pelo mesmo roteamento de frases).

- "ativa o avatar" / "desativa o avatar" (desativar fecha a janela e libera
  os recursos; a preferência vale nas próximas vezes)
- "mostra o avatar" / "esconde o avatar" (esconder mantém o serviço pronto)
- "muda a expressão" (próxima), "muda a expressão para feliz", "expressão automática"
- "coloca o avatar em modo silencioso" (imagem parada) / "volta a animar o avatar"
- "configura o avatar" (mostra as opções), "avatar maior/menor", "tamanho do
  avatar 150", "opacidade do avatar 80", "avatar no canto superior esquerdo",
  "liga/desliga as piscadas do avatar", "liga/desliga as animações do avatar",
  "avatar sempre visível liga/desliga", "imagens do avatar <conjunto>"
- "qual o estado do avatar"

Funciona com a janela fechada ou desativada: os comandos falam com o
serviço da Betty (ou só salvam a preferência, se ele não estiver rodando).
"""

from __future__ import annotations

import re

from ..avatar import config as cfg
from ..avatar.estado import EXPRESSIONS, parse_expression

_CORNERS = {
    "inferior direito": "inferior-direito", "inferior esquerdo": "inferior-esquerdo",
    "superior direito": "superior-direito", "superior esquerdo": "superior-esquerdo",
    "centro": "centro", "meio": "centro",
}


class _Offline:
    """Sem serviço rodando (Android, testes, Betty iniciando): só persiste."""

    def configure(self, **changes):
        return cfg.save(**changes)

    def enable(self):
        cfg.save(enabled=True, visible=True)
        return "Avatar ativado; ele aparece quando a Betty estiver rodando num ambiente gráfico."

    def disable(self):
        cfg.save(enabled=False)
        return "Avatar desativado."

    def show(self):
        cfg.save(enabled=True, visible=True)
        return "Avatar marcado como visível."

    def hide(self):
        cfg.save(visible=False)
        return "Avatar marcado como oculto."

    def set_quiet(self, quiet):
        cfg.save(quiet=quiet)
        return "Modo silencioso do avatar ligado." if quiet else "O avatar voltou a animar."

    def set_manual(self, expression, seconds=60):
        return parse_expression(expression) if expression else None

    def status(self):
        running = cfg.read_status()
        if running:
            return running
        config = cfg.load()
        return {"ativado": config.enabled, "visivel": False, "renderizador": "parado (Betty sem avatar rodando)",
                "expressao": "idle", "animacao": "parada", "configuracao": config.__dict__, "erro": ""}


def _service():
    from ..avatar.servico import active_service

    return active_service() or _Offline()


def describe_status(status: dict) -> str:
    config = status.get("configuracao") or {}
    partes = [
        "ativado" if status.get("ativado") else "desativado",
        "visível" if status.get("visivel") else "não visível",
        f"expressão {status.get('expressao', 'idle')}",
        f"animação {status.get('animacao', '?')}",
        f"renderizador {status.get('renderizador', '?')}",
    ]
    if config:
        partes.append(f"tamanho {round(float(config.get('scale', 1)) * 100)}%, "
                      f"opacidade {round(float(config.get('opacity', 1)) * 100)}%, "
                      f"imagens '{config.get('assets', 'placeholder')}'")
    texto = "Avatar: " + ", ".join(partes) + "."
    if status.get("erro"):
        texto += f" Erro: {status['erro']}"
    return texto


def _number(text: str) -> float | None:
    match = re.search(r"(\d+(?:[.,]\d+)?)", text)
    return float(match.group(1).replace(",", ".")) if match else None


def _configure(b, normalized: str) -> bool:
    service = _service()
    say = lambda texto: b.responder(texto, personalizar=False)  # noqa: E731
    current = cfg.load()
    if re.search(r"\bavatar (?:maior|aumenta\w*)\b|\baumenta\w* o avatar\b", normalized):
        config = service.configure(scale=round(current.scale + 0.25, 2))
        say(f"Avatar em {round(config.scale * 100)}%.")
        return True
    if re.search(r"\bavatar menor\b|\bdiminu\w* o avatar\b", normalized):
        config = service.configure(scale=round(current.scale - 0.25, 2))
        say(f"Avatar em {round(config.scale * 100)}%.")
        return True
    if re.search(r"\b(?:tamanho|escala)\b.*\bavatar\b|\bavatar\b.*\b(?:tamanho|escala)\b", normalized):
        value = _number(normalized)
        if value is not None:
            config = service.configure(scale=value / 100 if value > 5 else value)
            say(f"Avatar em {round(config.scale * 100)}%.")
            return True
    if re.search(r"\bopacidade\b", normalized) and "avatar" in normalized:
        value = _number(normalized)
        if value is not None:
            config = service.configure(opacity=value / 100 if value > 1 else value)
            say(f"Opacidade do avatar em {round(config.opacity * 100)}% (quando o ambiente gráfico permite).")
            return True
    for nome, posicao in _CORNERS.items():
        if re.search(rf"\bavatar\b.*\b(?:canto )?{nome}\b", normalized):
            service.configure(position=posicao)
            say(f"Avatar no {nome}.")
            return True
    match = re.search(r"\b(liga|ativa|desliga|desativa)\w* (?:as |a )?(piscadas?|animacoes?|animacao da fala)"
                      r"(?: do avatar)?\b", normalized)
    if match and ("avatar" in normalized or "piscada" in match.group(2)):
        on = match.group(1).startswith(("liga", "ativa"))
        key = {"piscada": "blink", "piscadas": "blink", "animacoes": "animations",
               "animacao": "animations", "animacao da fala": "talk_animation"}[match.group(2)]
        service.configure(**{key: on})
        say(f"{match.group(2).capitalize()} do avatar {'ligada(s)' if on else 'desligada(s)'}.")
        return True
    match = re.search(r"\bavatar sempre (?:visivel|na frente)\b(?: (liga|desliga)\w*)?", normalized)
    if match:
        on = match.group(1) != "desliga"
        service.configure(always_on_top=on)
        say(f"Sempre visível {'ligado' if on else 'desligado'}.")
        return True
    match = re.search(r"\b(?:imagens|conjunto|aparencia|visual) do avatar (?:para |como )?([\w\- ]+)$", normalized)
    if match:
        from ..avatar.assets import list_sets

        name = match.group(1).strip()
        if name not in list_sets():
            say(f"Não achei o conjunto '{name}'. Disponíveis: {', '.join(list_sets())}.")
            return True
        service.configure(assets=name)
        say(f"Imagens do avatar: {name}.")
        return True
    return False


def handle_text(b, comando, normalized) -> bool:
    texto = re.sub(r"^betty\s+", "", normalized)
    if "avatar" not in texto and "expressao" not in texto:
        return False
    say = lambda resposta: b.responder(resposta, personalizar=False)  # noqa: E731

    if re.search(r"\b(?:desativ|deslig)\w* (?:o )?avatar\b", texto):
        say(_service().disable())
        return True
    if re.search(r"\b(?:ativ|lig)\w* (?:o )?avatar\b", texto):
        say(_service().enable())
        return True
    if re.search(r"\b(?:escond|ocult|some)\w* (?:o )?avatar\b|\bavatar some\b", texto):
        say(_service().hide())
        return True
    if re.search(r"\b(?:mostr|exib|aparec)\w* (?:o )?avatar\b", texto):
        say(_service().show())
        return True
    if re.search(r"\bavatar\b.*\bmodo silencioso\b|\bmodo silencioso\b.*\bavatar\b", texto):
        say(_service().set_quiet(True))
        return True
    if re.search(r"\b(?:volta\w* a animar|anima\w*)(?: o)? avatar\b|\bvolta a animar\b", texto):
        say(_service().set_quiet(False))
        return True
    if re.search(r"\b(?:qual|como esta)\b.*\bestado do avatar\b|\bstatus do avatar\b|\bestado do avatar\b", texto):
        say(describe_status(_service().status()))
        return True
    if re.search(r"\bexpressao (?:automatica|normal de novo)\b|\bvolta a expressao\b", texto):
        _service().set_manual(None)
        say("Expressão automática: o avatar volta a seguir o humor.")
        return True
    match = re.search(r"\b(?:muda|troca|altera)\w* (?:a )?expressao(?: do avatar)?(?: para (.+))?$", texto)
    if match:
        service = _service()
        if match.group(1):
            escolhida = service.set_manual(match.group(1))
            if escolhida is None:
                say("Não conheço essa expressão. Use: neutra, feliz, triste, irritada, zangada, furiosa, "
                    "dramática, surpresa, pensando, sonolenta, ocupada ou falando.")
                return True
        else:
            atual = (service.status() or {}).get("expressao", "idle")
            proxima = EXPRESSIONS[(EXPRESSIONS.index(atual) + 1) % len(EXPRESSIONS)] if atual in EXPRESSIONS else "happy"
            escolhida = service.set_manual(proxima)
        say(f"Expressão {escolhida} por um minuto; depois volta a seguir o humor.")
        return True
    if _configure(b, texto):
        return True
    if re.search(r"\bconfigur\w* (?:o )?avatar\b|\bconfiguracao do avatar\b", texto):
        config = cfg.load()
        say(f"Avatar: tamanho {round(config.scale * 100)}%, opacidade {round(config.opacity * 100)}%, "
            f"posição {config.position}, imagens '{config.assets}', animações "
            f"{'ligadas' if config.animations else 'desligadas'}, piscar {'sim' if config.blink else 'não'}. "
            "Diga por exemplo 'avatar maior', 'opacidade do avatar 80', 'avatar no canto superior "
            "esquerdo', ou use o menu do botão direito sobre o avatar.")
        return True
    return False
