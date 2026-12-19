# Arquitetura e estrutura do projeto

Este documento apresenta a organização interna da Betty, os fluxos principais e os caminhos de arquivos persistidos.

## Estrutura principal (`src/betty/`)

```text
src/betty/
  main.py                  estado da sessão, laço principal e fachada (_processar_comando)
  cli.py                   subcomandos CLI (sem importar o main)
  servicos.py              serviços de fundo, preparação de armazenamento e encerramento
  android.py               interface texto para Android/Termux
  config.py                carregamento do .env e configuração Supabase
  configuracao.py          catálogo central de todas as variáveis BETTY_*
  platform.py              betty_data_dir(), current_platform(), is_android()
  app_logging.py           log_event() rotativo em betty.log e quiet_third_party()
  features.py              perfis de recursos, pausas, exceções e trava heavy_task
  health.py                verificações do `betty doctor` e resumo de status
  qwen.py                  roteamento de comandos, conversa e utilitários via Ollama
  personalidade.txt        prompt base da personagem
  ollama_shutdown.py       inicialização e encerramento seguro do Ollama gerenciado
  memory.py                memória legada (memory.json) + espelho para v2
  memory_store.py          memória v2/v3 em SQLite (memory.db) com entidades e relações
  reminder_parser.py       parser local de lembretes simples em português
  resource_monitor.py      proteção contínua de CPU/RAM global e da Betty
  supabase.py              cliente HTTP/auth do Supabase
  sync.py                  motor offline de fila, tombstones e conflitos (sync.sqlite3)
  sync_service.py          orquestração da sincronização automática e shutdown
  tarefas.py               motor de tarefas em SQLite (etapas, dependências, verificação)
  contexto.py              detecção local de jogo, reunião, chamada, vídeo, música, IDE e modo ausente
  humor.py                 humor persistente da personagem e respostas adaptativas
  aprendizado.py           padrões de uso, erros recorrentes, soluções e sugestões (SQLite)
  monitoramento.py         histórico de saúde do PC (saude.sqlite3) e diagnóstico de lentidão
  sistema_operacional.py   processos, janelas, brilho, notificações e monitores
  arquivos.py              operações seguras de arquivos restritas à pasta pessoal
  navegacao.py             histórico com privacidade, sessões, abas, downloads e resumo
  plugins.py               API de plugins (API_VERSION=1, permissões, isolamento)
  extensoes/               plugins internos (ex.: pomodoro.py)
  autonomia_ociosa.py      disparo de autonomia após inatividade de teclado/mouse
  relatorio_autonomia.py   relatórios, temas repetidos, paginação e resumo entre sessões
  painel.py / painel.html  Central de Controle local (127.0.0.1 + token)
  docs_gen.py              gerador automático de docs/referencia.md
  atualizador.py           `betty atualizar` (git fetch + confirmação + pull --ff-only)
  avatar/                  avatar PNGTuber (processo separado + protocolo JSON)
    estado.py              expressões, aliases, humor → expressão e resolução
    config.py              config.json e status.json em <dados>/avatar/
    assets.py              descoberta, validação PNG (alfa/tamanho) e fallback
    placeholder.py         rostos neutros provisórios em Python puro
    protocolo.py           mensagens JSON por linha (Betty ↔ renderizador)
    animacao.py            núcleo comum (timers, piscar, flutuar, boca, arrastar, menu)
    backend_gtk.py         GTK3 (Linux, Python do sistema via XWayland)
    backend_tk.py          Tkinter (Windows e fallback Linux)
    renderer.py            escolha de backend e ProcessRenderer
    servico.py             supervisão, ganchos de fala/humor e recarga ao vivo
  commands/                handlers por área (ACTIONS, PREFIXES e handle_text)
    __init__.py            tabela agregada, normalize(), dispatch() e text_handlers()
    confirmacoes.py        tratamento de confirmações pendentes (pending_*)
    agenda.py, area_transferencia.py, autonomia.py, avatar.py, conta.py,
    conversa.py, memoria.py, midia.py, navegador.py, pacotes.py,
    sessao.py, sistema.py, sistema_operacional.py, tarefas.py, voz.py, whatsapp.py
  diagnostics/             medição de consumo com proteção térmica (`betty profile`)
    sampler.py, guard.py, harness.py, bench.py, profile.py, snapshot.py
  skills/                  habilidades (exportações preguiçosas em __init__.py)
    registry.py            @skill, permissões, run_safely e safe_thread
    input_activity.py      leitura de teclado/mouse via evdev (Python puro)
    typing/                monitor de digitação (keymap, buffer, password, languagetool, monitor)
    agenda.py, application_index.py, attention.py, autonomy.py, battery.py,
    browser.py, calculator.py, clipboard.py, discordia.py, facial_check.py,
    files.py*, media.py, mouse_activity.py, music.py*, pacotes.py,
    piratear.py*, poweroff.py, program.py, stt.py, system.py, tela.py,
    temperature.py, time.py, tts.py, tts_proxy.py, tts_state.py,
    volume.py, web.py, whatsapp.py
```

*\* Módulos legados presentes no repositório, não exportados em `skills/__init__.py`.*

## Padrões arquiteturais importantes

### `main.py` como fachada fina
`main.py` guarda apenas o estado da sessão (confirmações `pending_*`, histórico, flags, filas de voz/texto), o laço principal (`main()` / `run()`) e `_processar_comando()`. Os módulos em `commands/` e `servicos.py` leem estado e funções de `betty.main` em tempo de chamada (`app()`), preservando um único ponto de estado e compatibilidade com `patch.object(main, ...)` nos testes.

### Exportações preguiçosas (`skills/__init__.py`)
Dependências pesadas ou de desktop são carregadas sob demanda via `_EXPORTS` + `__getattr__`, mantendo núcleo, agenda, memória e subcomandos CLI leves e funcionais mesmo no Android ou sem áudio/GPU.

### CLI isolada (`cli.py`)
`betty <subcomando>` entra por `cli.entry()`, evitando importar `main.py` (o que carregaria TTS, STT e serviços de fundo). `betty doctor --rapido` leva menos de 1 s.

### Threads supervisionadas (`skills/registry.py`)
Serviços de fundo iniciam com `safe_thread(...)` (threads nomeadas `betty-<nome>`, reinício com backoff exponencial em caso de exceção, limite `max_restarts`). O estado de cada serviço fica visível para `betty doctor` e para o painel via `registry.service_states()`.

Serviços iniciados no desktop (`servicos.start_background_services`): `facial-check`, `monitor` (bateria, se houver), `screen-monitor`, `input-activity`, `typing` (Linux), `attention`, `discord` (se ativo e configurado), `reminders`, `ollama-health`, `tasks`, `health-history`, `health-snapshot`, `avatar`, `idle-autonomy` (se habilitada) e `start` de plugins. Além disso, `resource-monitor` e `betty-text-input` rodam durante a sessão e o `autonomy` gerencia sua própria thread agendadora.

### Desacoplamento do avatar
O renderizador roda num processo separado (`ProcessRenderer`), nunca importa `main.py` nem bibliotecas pesadas de IA, e fala um protocolo JSON de linhas. Falhas gráficas não derrubam a Betty, e desativar encerra o processo de verdade.

### Nota sobre `@skill`
O registro `skills/registry.py` define `@skill`, `check_permission` e `run_safely`, mas `_processar_comando` atualmente despacha pelas tabelas de `commands/` e não verifica permissões via `@skill` para todas as ações (pendência registrada em [../PROJECT_STATE.md](../PROJECT_STATE.md)).

## Caminhos de arquivos e bancos de dados

### No diretório de dados (`betty_data_dir()` / `BETTY_DATA_DIR`)
- `betty.log` (+ até 4 rotações `.1`–`.4`, máx. 2 MB cada)
- `resource-monitor.log`
- `pacotes.log`
- `memory.db` (memória estruturada v2/v3)
- `tarefas.sqlite3` (motor de tarefas)
- `aprendizado.sqlite3` (padrões, erros e soluções)
- `saude.sqlite3` (histórico de saúde do PC por 7 dias)
- `navegacao.sqlite3` (histórico do Firefox da Betty por 30 dias)
- `sessao_navegador.json` (abas salvas do navegador da Betty)
- `sync.sqlite3` (fila offline, estado, cache local e conflitos Supabase)
- `supabase-session.json` (permissão `0o600`)
- `device.json` (permissão `0o600`)
- `features.json` (perfil, exceções e pausas)
- `humor.json` (humor atual da personagem)
- `ultima_sessao.json` (marca de encerramento para resumo entre sessões)
- `ultima_inicializacao_saudavel.json` (comparação do `betty doctor`)
- `firefox-profile/` (perfil Firefox exclusivo no Linux)
- `autonomous-projects/` (projetos demonstrativos isolados)
- `avatar/config.json`, `avatar/status.json`, `avatar/sets/<nome>/`
- `backups/` (backups de segurança feitos antes de `betty restore`)
- `diagnostics/` (relatórios de `betty doctor --relatorio` e `betty profile`)

### No diretório de cache do usuário
- Linux: `$XDG_CACHE_HOME/betty/applications.sqlite3` (índice de aplicativos)
- Windows: `%LOCALAPPDATA%\Betty\applications.sqlite3`
- macOS: `~/Library/Caches/Betty/applications.sqlite3`

### No diretório de execução (legado)
- `memory.json`, `agenda.json`, `whatsapp_contacts.json`, `preferences.json`, `.cache.sqlite`

### Relatórios de tarefas
- `~/Documentos/Betty/Relatórios/` (ou `~/Documents/Betty/Relatórios/` ou `~/Betty/Relatórios/`)
