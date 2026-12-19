"""Avatar visual da Betty (PNGTuber), preparado para trocar de renderizador.

Camadas (cada uma num módulo, sem importar o ``main``):

- ``estado``: expressões, mapa humor → expressão e ``resolve_expression``
  (qual rosto mostrar dado humor, fala, pensamento, ocupação, reação...);
- ``config``: configuração persistente (``avatar/config.json`` nos dados do
  usuário) com padrões vindos das variáveis ``BETTY_AVATAR_*``, e o arquivo
  de status que o ``betty avatar status`` lê;
- ``assets``: conjuntos de imagens (PNG com transparência), validação,
  arquivos ausentes, fallback; ``placeholder`` gera um rosto neutro;
- ``protocolo``: mensagens JSON (uma por linha) entre a Betty e o renderizador;
- ``renderer``: interface ``Renderer`` e ``ProcessRenderer`` (renderizador
  em processo separado: uma falha gráfica nunca derruba a Betty, e desativar
  libera de fato memória e recursos gráficos);
- ``backend_tk``: o renderizador PNGTuber (Tk + XShape/transparentcolor);
- ``servico``: ``AvatarService``, que junta humor, TTS, estado da Betty e
  configuração e fala com o renderizador.

Um renderizador Live2D futuro só precisa entender o mesmo protocolo
(``state``, ``config``, ``show``, ``hide``, ``react``, ``quit``); humor, voz e
comandos não mudam.
"""

__all__ = ["AvatarService", "get_service"]


def __getattr__(name):
    # Preguiçoso: o processo do renderizador importa só o que usa.
    if name in __all__:
        from . import servico

        return getattr(servico, name)
    raise AttributeError(name)
