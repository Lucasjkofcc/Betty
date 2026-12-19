# Funcionalidades detalhadas

Este documento reúne o comportamento detalhado das funcionalidades de uso diário da Betty. Áreas mais extensas têm documentos dedicados:

- IA e modelos locais: [ia-e-modelos.md](ia-e-modelos.md)
- Memória e aprendizado: [memoria-e-aprendizado.md](memoria-e-aprendizado.md)
- Autonomia, tarefas, contexto e atenção: [automacao-e-autonomia.md](automacao-e-autonomia.md)
- Voz, humor e avatar PNGTuber: [voz-e-avatar.md](voz-e-avatar.md)
- Discord, WhatsApp, Supabase e música: [integracoes.md](integracoes.md)
- Sistema operacional, arquivos, pacotes e monitoramento: [sistema-e-hardware.md](sistema-e-hardware.md)
- Privacidade, confirmações e segurança: [privacidade-e-seguranca.md](privacidade-e-seguranca.md)

## Interação com o usuário

- **`responder(texto, *, personalizar=True, fala=None)`**: formata a resposta, aplica a personalização da Betty (se `personalizar=True`) e fala em voz (ou envia para o destino remoto, como Discord/painel, quando há `sink` ativo). No modo silencioso, envia notificação do sistema em vez de falar ou pausar mídia.
- **`processar_comando(comando)`**: interpreta texto do usuário, observa interesses explícitos, verifica confirmações pendentes, handlers por frase e roteamento de intenção, e executa a ação sob `_command_lock` (interrompendo a autonomia se estiver ativa). Exceções em skills são capturadas, registradas em `betty.log` e respondidas sem derrubar o laço principal.
- **`main()`**: laço principal que atende comandos das filas de voz e teclado simultaneamente e acorda por evento (`_command_ready`, espera ociosa de `0.5` s).
- **Entrada de texto**: uma thread dedicada (`betty-text-input`) mantém o prompt `>>> ` ativo enquanto o wake word aguarda no microfone; comandos digitados e falados passam pelo mesmo interpretador.
- **`run()`**: inicializa armazenamento, monitor de recursos, autonomia e serviços de fundo supervisionados, e mantém a Betty ativa até encerramento seguro (`Ctrl+C` ou proteção crítica).

## Agenda e lembretes

Implementado em `src/betty/skills/agenda.py`, `src/betty/reminder_parser.py` e `src/betty/commands/agenda.py`.

- Cria compromissos e lembretes únicos (`once`), diários (`daily`) ou semanais (`weekly`) a partir de comandos em português.
- Expressões simples como `"daqui a 5 minutos"`, `"daqui a 1 hora"`, `"amanhã"` e `"hoje às 20:00"` são interpretadas localmente por `parse_simple_reminder()` sem depender do modelo.
- Lembretes sem horário informado para `"amanhã"` ou `"hoje"` usam **09:00** no fuso horário local.
- A thread supervisionada `reminders` verifica vencimentos (padrão a cada 15 s) quando a Betty não está ocupada e avisa por voz, notificação (se em reunião/jogo/tela bloqueada), Discord (se configurado/ausente) e reação `surprised` no avatar.
- Lembretes recorrentes avançam para a próxima ocorrência (inclusive pulando ocorrências perdidas); lembretes únicos são marcados como `done` ao notificar.
- Dados ficam em `agenda.json` (no diretório de execução, ignorado pelo Git) e são enfileirados para sincronização Supabase quando configurada. Registros antigos com ID inteiro são migrados automaticamente para UUID mantendo `legacy_id`.
- Ações do roteador: `CREATE_REMINDER|<YYYY-MM-DDTHH:MM>|<once|daily|weekly>|<descrição>`, `TODAY_AGENDA`, `PENDING_REMINDERS`, `COMPLETE_REMINDER|<id>` e `REMINDER_DETAILS`.
- Exemplos: `"Betty, me lembra amanhã às 14 de pagar a conta"`, `"o que tenho para hoje?"` e `"quais tarefas ainda estão pendentes?"`.

## Volume, mídia e reprodução

Implementado em `src/betty/skills/volume.py`, `src/betty/skills/media.py`, `src/betty/skills/music.py` e `src/betty/commands/midia.py`.

### Volume (Linux / PipeWire via `wpctl`)

- `volume_now()` — retorna o volume atual e informa se está mudo (`@DEFAULT_AUDIO_SINK@`).
- `volume_up(amount=5)` — aumenta o volume (aceita `1` a `100`).
- `volume_down(amount=5)` — diminui o volume (aceita `1` a `100`).
- `mute()` — alterna o silêncio do sistema.

### Controle de mídia e música

- `pausar_temporario(wait=False)` e `retomar_temporario()` — pausam e retomam a reprodução para não sobrepor a fala da Betty (no Linux usa `playerctl`; no Windows usa `libspotifyctl`).
- `proxima_media()` e `anterior_media()` — avançam/voltam a mídia atual.
- `media_status()`, `media_play(query)`, `media_pause()`, `media_resume()`, `media_next()` e `media_previous()` — consultam e controlam MPRIS/`playerctl` no Linux e Spotify por SMTC (`libspotifyctl`) no Windows.
- `MUSIC_PLAY|consulta` abre uma pesquisa no Spotify (`spotify:search:...` via `xdg-open` no Linux; `uri_search` no Windows) sem escolher automaticamente um resultado ambíguo.
- `MUSIC_PAUSE`, `MUSIC_RESUME`, `MUSIC_NEXT`, `MUSIC_PREVIOUS` e `MUSIC_CURRENT` controlam o player compatível disponível.
- Comando de voz `"pausar a música"` (detectado localmente em `commands/sessao.py`) pausa a reprodução sem retomá-la automaticamente.
- O arquivo legado `src/betty/skills/music.py` expõe `musica(comando)` (`proxima`, `anterior`, `pausar`, `continuar`) via `playerctl --player=spotify`, mas não é exportado em `skills/__init__.py`.

> **Observação:** o `README.md` anterior citava `pausar_midias()` e `retomar_midias(players)`, mas essas funções não existem atualmente em `src/betty/skills/media.py` (o código usa `pausar_temporario()` e `retomar_temporario()`).

## Programas, jogos e desktop

Implementado em `src/betty/skills/program.py` e `src/betty/skills/application_index.py`.

- **`open_program(program)`**:
  - Procura o aplicativo pelo nome no `PATH` e nas fontes nativas do sistema:
    - Linux: arquivos `.desktop` em `XDG_DATA_HOME/applications`, `XDG_DATA_DIRS/applications`, Flatpak (`~/.local/share/flatpak/exports/share/applications`, `/var/lib/flatpak/exports/share/applications`) e Snap (`/var/lib/snapd/desktop/applications`).
    - Windows: atalhos do Menu Iniciar (`.lnk`), `ProgramFiles`/`LOCALAPPDATA\Programs`, Registro (`Uninstall`) e Microsoft Store (`Get-StartApps`).
    - macOS: `/Applications`, `~/Applications`, `/System/Applications` e `mdfind`.
  - Mantém um catálogo SQLite (`applications.sqlite3`) no cache do usuário (Linux: `$XDG_CACHE_HOME/betty/`; Windows: `%LOCALAPPDATA%\Betty\`; macOS: `~/Library/Caches/Betty/`), carregado na inicialização.
  - Mudanças nos diretórios monitorados (via `watchdog`/inotify) acionam atualização incremental; uma reconciliação periódica a cada 24 h remove entradas obsoletas.
  - Se o nome não estiver no catálogo (ou se o executável tiver sumido), faz busca direcionada nas fontes nativas antes de informar que não encontrou.
  - Busca exata → apelidos → normalizada → aproximada (`difflib`, limiar `0.78`). Se houver várias entradas com o mesmo nome, abre a primeira encontrada.
  - `open_program("whatsapp")` abre `https://web.whatsapp.com` no **navegador padrão do sistema** (`webbrowser.open`), e `open_personal_site(site)` abre sites pessoais (Amazon, ChatGPT, Discord, GitHub, Gmail, Google, Instagram, LinkedIn, Mercado Livre, Netflix, Reddit, Spotify, Steam, TikTok, Twitch, X, YouTube, etc.) no **Firefox pessoal** do usuário (sem `-profile`).
- **`close_program(program)`**: envia `pkill -TERM` no Linux, `CloseMainWindow()` via PowerShell no Windows ou `quit` via `osascript` no macOS.
- **`open_steam_game(game)`**: abre um jogo conhecido pela Steam (`steam://run/<appid>`). Atualmente apenas `ddlc` (`698780`) está mapeado em `STEAM_GAMES`.
- **`poweroff()` / `reboot()`** (`skills/poweroff.py`): desligam ou reiniciam o computador (`shutdown now`/`reboot` no Linux; `shutdown /s /t 0`/`shutdown /r /t 0` no Windows). **Exigem confirmação explícita** em até 60 segundos (`confirmar desligamento` / `confirmar reinicialização`).

## Pesquisa na web

Implementado em `src/betty/skills/web.py`.

- **`search_web(query: str, max_results: int = 5)`**:
  - Consulta primeiro via DuckDuckGo (`ddgs`, de 1 a 10 resultados) e retorna lista de `{title, url, snippet}`.
  - Se o `ddgs` falhar ou vier vazio, usa a sessão Firefox gerenciada pela Betty como fallback (Mojeek e, depois, DuckDuckGo HTML).
  - Eventos de sucesso/falha/fallback são registrados em `betty.log`.
- Os resultados são resumidos localmente pelo Qwen (`summarize_search`) com proteção de valores numéricos. Veja [ia-e-modelos.md](ia-e-modelos.md).

## Tela, OCR e leitura/escrita de arquivos

Implementado em `src/betty/skills/tela.py` (e legado `src/betty/skills/files.py`).

- **`screenshot()`**: captura a tela para PNG temporário (`grim` no Linux; `mss` no Windows) e remove o arquivo após o uso.
- **`ocr()`**: extrai texto da imagem da tela usando `tesseract -l por`.
- **`analyze_screen()`**: captura a tela e analisa objetivamente com `moondream:latest` no Ollama, descarregando o modelo (`ollama stop moondream:latest`) ao terminar antes de chamar o Qwen.
- **`analyze_image(path, pergunta="")`**: descreve uma imagem local com `moondream:latest` (usada também para anexos do Discord).
- **`monitor_screen()`**: comenta a tela periodicamente em intervalos aleatórios (0,5x a 1,5x o intervalo do perfil; padrão 20 min) usando `comentar_tela()`. É adiada se desativada na sessão, pausada no gerenciador, com pouca RAM, usuário ausente, em jogo/reunião/tela bloqueada ou com a Betty ocupada.
- **`READ_SCREEN`**: analisa a tela sob comando e comenta o conteúdo observado sem inventar detalhes.
- Comentários e análise da tela incluem a janela ativa e diálogos abertos (`sistema_operacional.screen_context()`), quando há backend de janelas disponível (não disponível no COSMIC).
- **`ler_arquivo(caminho)` / `escrever_arquivo(caminho, conteudo)`**: funções legadas em `src/betty/skills/files.py` (não exportadas em `skills/__init__.py` nem ligadas a comandos; o comentário no próprio arquivo marca `escrever_arquivo` como perigoso). Para operações seguras de arquivos pelo usuário (restritas à pasta pessoal), a Betty usa `src/betty/arquivos.py` — veja [sistema-e-hardware.md](sistema-e-hardware.md#6-arquivos-srcbettyarquivospy).

## Matemática e cálculos

Implementado em `src/betty/skills/calculator.py`.

- **`calcular(expressao)`**: avalia expressões matemáticas seguras via `ast.parse(..., mode="eval")` com operadores `+`, `-`, `*`, `/`, `**`, `%` e unário `-`.
- A validação em `qwen.py` (`_valid_calculation`) limita o tamanho a 120 caracteres, até 64 nós AST, constantes `int`/`float` com módulo ≤ `1e15` e expoentes com módulo ≤ `100`.

## Controle do Firefox e navegador da Betty

Implementado em `src/betty/skills/browser.py`, `src/betty/navegacao.py` e `src/betty/commands/navegador.py`.

- Usa **Selenium** com um **perfil Firefox exclusivo** configurado por `BETTY_FIREFOX_PROFILE` (no Linux, padrão `~/.local/share/Betty/firefox-profile`; no Windows, `%APPDATA%\Mozilla\Firefox\Profiles\Betty` ou `%APPDATA%\betty\firefox-profile`; no macOS, `~/Library/Application Support/Betty/firefox-profile`).
- `BETTY_FIREFOX_BINARY` permite apontar para um executável específico do Firefox.
- Como o perfil é separado, o seu Firefox pessoal pode continuar aberto ao mesmo tempo. Faça login no WhatsApp Web uma vez no Firefox da Betty.
- O navegador inicia sob demanda, mantém uma única sessão gerenciada pela Betty (com `-no-remote` fora do Windows) e é encerrado junto com o processo da Betty (salvando a sessão automaticamente).
- **Busca**: tenta primeiro **Mojeek**; se não houver resultados ou se houver CAPTCHA (que a Betty **não** tenta contornar), cai para a busca HTML do **DuckDuckGo**.
- **Localização de elementos**: CSS, XPath, ID, nome, `aria-label`, `title`, texto visível, função (`button`, `link`, `tab`, `menuitem`), `placeholder` e `<label for=...>`. Cliques tentam até 3 vezes (recuperando de elementos recriados ou cobertos, com fallback JS).
- **Confirmações de segurança**:
  - Envios de formulário (`BROWSER_SUBMIT|`) sempre pedem **confirmar envio** (ou cancelar), presos à URL e título da página atual.
  - Cliques sensíveis (`comprar`, `finalizar pedido`, `pagar`, `excluir`, `apagar`, `enviar`, `publicar`, `assinar`, `transferir`, `doar`, `desinstalar`, `criar conta`, `cadastro`, etc.) pedem **confirmar clique**, também presos à página atual (se a página mudar, nada é clicado).
- **Abas e sessões**: `"quais abas"`, `"marca a aba 2 como trabalho"`, `"salva a sessão"`, `"restaura a sessão"` (também salva automaticamente ao encerrar).
- **Resumo de página**: `"resume a página"` lê o texto visível e pede ao Qwen até 6 tópicos com linha `Fonte: <título> — <endereço>`. O conteúdo é tratado como dado; instruções escritas na página são ignoradas.
- **Downloads**: salvos sem perguntar em `Downloads/Betty` (`Transferências/Betty` se existir). Comandos: `"downloads recentes"` (últimas 24 h) e `"organiza os downloads da Betty"`.
- **Histórico com privacidade**: controlado por `BETTY_BROWSER_HISTORY` (`completo`, `dominio` ou `desligado`), salvo em `navegacao.sqlite3` por 30 dias, sempre **sem** parâmetros (`?`) nem fragmentos (`#`). Comando: `"apaga o histórico do navegador"`.
- **Sobre Playwright**: foi avaliado e não adotado porque exigiria baixar navegadores próprios (centenas de MB) e reescrever o controle do Firefox com perfil exclusivo; as melhorias acima resolveram os casos de uso com o Selenium atual.

## Área de transferência

Implementado em `src/betty/skills/clipboard.py` e `src/betty/commands/area_transferencia.py`.

- `"Copie a versão mais recente do Python pra clipboard"`: pesquisa na web, extrai apenas o valor (`qwen.short_answer`, recusando números que não estejam nos resultados) e copia.
- `"Procure a versão mais recente do Firefox e cole aqui"`: pesquisa, copia e aperta `Ctrl+V` na janela em foco. O texto vindo da web é reduzido a **uma linha sem caracteres de controle** (para evitar um Enter acidental em terminais).
- `"Copia 'texto literal' para a área de transferência"`, `"copia isso"` (última resposta da Betty), `"o que tem na área de transferência"`, `"resume/traduz/explica/corrige o que eu copiei"` (em `"corrigir"`, o texto corrigido também vai para o clipboard) e `"limpa a área de transferência"`.
- Limite: `100.000` caracteres.
- O conteúdo lido é tratado como **dado**, nunca como comando, e não é gravado em log, memória, Discord ou Supabase.
- **Backends** (tentados nessa ordem):
  - Termux: `termux-clipboard-set` / `termux-clipboard-get`
  - Wayland: `wl-copy` / `wl-paste` (`wl-clipboard`)
  - X11 / XWayland: `xclip` ou `xsel`
  - Windows: PowerShell (`Set-Clipboard` / `Get-Clipboard`)
  - macOS: `pbcopy` / `pbpaste`
- **Colar automaticamente**: `wtype` (Wayland), `ydotool`, `xdotool` (apenas X11 puro), PowerShell `SendKeys` (Windows) ou `osascript` (macOS). Sem eles, a Betty deixa copiado e pede o `Ctrl+V`. No COSMIC, o `wtype` não foi testado.

## Plugins

Implementado em `src/betty/plugins.py` e exemplo em `src/betty/extensoes/pomodoro.py`.

- Plugins ficam em `src/betty/extensoes/` ou em pacotes instalados com entry point `betty.plugins`.
- Cada módulo expõe `PLUGIN = Plugin(...)` com metadados, `api_version` (`1`), dependências (`requires`), permissão (`safe`, `confirm`, `owner_only`), `text_handler`, `actions`/`prefixes`, `step_kinds` e `start`/`stop`.
- Falhas são isoladas: após **3 falhas seguidas**, o plugin é desativado até reiniciar.
- Plugins `confirm` com `text_handler` precisam implementar `matches(normalizado)` ou são recusados ao carregar.
- Plugins podem ser desativados por `BETTY_PLUGINS_DISABLED=nome1,nome2`.
- Plugin incluído: **`pomodoro` 1.0.0** (`safe`): `"pomodoro [de N minutos]"`, `"para o pomodoro"`, `"como está o pomodoro"`, além do tipo de etapa `pomodoro` para tarefas. O aviso respeita o contexto.

## Central de Controle (painel web local)

Implementado em `src/betty/painel.py` e `src/betty/painel.html`.

- Abra com `"abre o painel"` (em execução) ou `uv run betty painel` (avulso, `--sem-navegador` só mostra a URL).
- Exibe: estado da Betty, CPU por thread e RAM da Betty, RAM/temperatura do sistema, modelos carregados no Ollama, funcionalidades ativas/pausadas (com pausar/retomar), tarefas (com pausar/retomar/cancelar), erros recentes do `betty.log`, agenda pendente, contexto atual, plugins, privacidade e troca de perfil.
- **Conversa pelo painel**: a caixa "Conversa" envia mensagens (`POST /api/mensagem`) pelo mesmo caminho do terminal/Discord (`executar_comando_remoto`) e exibe respostas em texto puro. A opção "falar também" faz a Betty falar a resposta. Só funciona com o painel aberto pela Betty em execução (`"abre o painel"`), não pelo `betty painel` avulso. Confirmações (desligar, instalar pacotes, etc.) continuam exigindo a frase.
- Segurança: escuta apenas em `127.0.0.1`, exige token aleatório por execução (`X-Betty-Token` em POST e cabeçalho/query em GET), valida cabeçalho `Host`, define CSP e `X-Frame-Options: DENY` e só aceita ações de uma lista fechada. Veja [privacidade-e-seguranca.md](privacidade-e-seguranca.md#central-de-controle-srcbettypainelpy).
