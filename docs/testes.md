# Testes e verificação

A Betty usa apenas a biblioteca padrão **`unittest`** (não há `pytest`). Todos os testes devem rodar sem hardware real (sem servidor de áudio, câmera, Ollama, GPU, rede, Discord ou Supabase reais), usando `unittest.mock`.

## Executar a suíte completa (equivalente ao CI)

Comando configurado em `.github/workflows/tests.yml`:

```sh
uv run --locked \
  --with numpy --with ollama --with soundfile --with sounddevice --with watchdog \
  --with opencv-python-headless --with scipy --with pandas \
  --with openmeteo-requests --with requests-cache --with retry-requests \
  python -m unittest discover -s tests -v
```

> **Observação:** o CI roda em `ubuntu-latest` com Python `3.14`, instala `libportaudio2` e executa os testes com os extras leves acima (sem NeMo nem Kokoro). Se você adicionar uma dependência importada pelos testes, adicione-a também ao workflow.

## Executar um módulo isolado

`tests/test_0_isolamento.py` é importado primeiro pelo `discover` (ordem alfabética) e aponta `BETTY_DATA_DIR` para um diretório temporário (além de definir `BETTY_AVATAR_AUTOSTART=0`). Ao rodar **um módulo isolado**, defina `BETTY_DATA_DIR` manualmente para não tocar nos dados reais:

```sh
BETTY_DATA_DIR=/tmp/betty-testes uv run --locked \
  --with numpy --with ollama --with soundfile --with sounddevice --with watchdog \
  --with opencv-python-headless --with scipy --with pandas \
  --with openmeteo-requests --with requests-cache --with retry-requests \
  python -m unittest tests.test_typing_monitor -v
```

## Análise estática e validação rápida

```sh
uvx pyflakes src/betty
uv run betty config
uv run betty docs docs/referencia.md
```

## Organização da suíte (`tests/`, 32 arquivos)

| Arquivo | O que cobre |
|---|---|
| `test_0_isolamento.py` | Isola `BETTY_DATA_DIR` em diretório temporário e desliga autostart do avatar |
| `test_android_launcher.py` | Script `run_android.sh` |
| `test_android_optional_psutil.py` | Métricas de CPU/RAM/disco/bateria no Android sem `psutil` |
| `test_application_index.py` | Catálogo SQLite, descoberta, fuzzy matching e eventos de FS |
| `test_autonomy.py` | Agendador, pesos, curiosidade espontânea, perfis, anti-spoiler, evidências e projetos demo |
| `test_avatar.py` | Estado, assets, config, protocolo, núcleo de animação, serviço, ganchos TTS/humor, comandos, CLI e escolha de backend |
| `test_browser.py` | Controlador Firefox/Selenium, buscas, abas, cliques e classificação de ações |
| `test_facial_check.py` | Detecção facial, liberação da câmera, bloqueio e economia de CPU |
| `test_features.py` | Perfis, exceções, pausas, `heavy_task`, sampler, proteção térmica e economia do monitor de digitação |
| `test_foundation.py` | Memória v2 (`MemoryStore`), registro de skills, backup/restore, `health` e formatação Discord |
| `test_main_confirmation.py` | Confirmações críticas (`POWEROFF`/`REBOOT`), WhatsApp e formulários |
| `test_main_integration.py` | Fluxo completo no `main` (comando → handler → resposta) |
| `test_main_shutdown.py` | Encerramento seguro do laço principal e serviços |
| `test_media_integration.py` | Integração de controle de mídia/música |
| `test_memory_v3.py` | Memória procedural, entidades, relações, expiração por tipo e migração v2→v3 |
| `test_mouse_activity.py` | Backends de atividade (`evdev`, `logind`, `hyprctl`, `pyautogui`) e parsing |
| `test_ollama_shutdown.py` | Inicialização e encerramento seguro do Ollama gerenciado |
| `test_program.py` | Abertura/fechamento de programas e sites pessoais |
| `test_qwen.py` | Classificação, validação de comandos, proteção numérica, reclamações e conversa |
| `test_reminder_parser.py` | Parser local de lembretes relativos e de calendário |
| `test_resource_monitor.py` | Limites, alertas, histerese, cooldown e encerramento crítico |
| `test_rodada2.py` | Plugins, arquivos, aprendizado, contexto, histórico do navegador, catálogo `BETTY_*` e contexto de tela |
| `test_rodada2_extra.py` | Painel, relatórios de autonomia, atualizador git, tabela de comandos, memória por frase, confirmação de clique, Discord e multiplataforma |
| `test_stt_pause.py` | Pausa do microfone e substituto `_AudioUnavailable` sem áudio |
| `test_supabase_sync.py` | Configuração Supabase, sincronização no shutdown, fila offline, conflitos e migração UUID |
| `test_tarefas.py` | Motor de tarefas, dependências, verificação, relatórios, comandos e planejamento |
| `test_tts.py` | Fila de fala, streaming e limpeza de texto |
| `test_typing_monitor.py` | Keymap ABNT2/US, buffer, heurística de senha e monitor |
| `test_utilidades.py` | Área de transferência, `short_answer`, pacotes, autonomia ociosa, contexto, chat do painel e logs |
| `test_voz_humor.py` | Humor, velocidade de voz, modo silencioso, conversa contínua e filtro de ruído |
| `test_web.py` | Pesquisa web com `ddgs` e fallback para o Firefox |
| `test_whatsapp.py` | Busca nativa, ambiguidade, preparação e envio confirmado no WhatsApp |

## O que os testes automatizados não cobrem com hardware/serviços reais

Registrado em [../PROJECT_STATE.md](../PROJECT_STATE.md):

- Microfone e fala reais (interrupção por voz, conversa contínua, engasgos/underruns do `aplay`).
- Firefox real (busca por função, sessão, downloads, cliques reais).
- Discord real (comandos novos e anexos).
- Execução real de gerenciadores de pacotes (`apt`, `dnf`, `pacman`, `pkexec`).
- Backends de janela em sessão real (`hyprctl`, `swaymsg`, `wmctrl`).
- Detecção real de jogo/reunião numa sessão completa.
- Backend Tk do avatar em máquina Windows real.
- Cliques atravessando áreas transparentes do avatar no COSMIC.
- Medições de Ollama/Parakeet/Kokoro/MX150 no Inspiron 7580 (`betty profile live`).

## Diagnóstico de consumo (`betty profile`)

Para medir consumo real com proteção térmica automática (para em ≥ 80°C, +15°C em duas leituras, throttling térmico, < 12% RAM livre ou > 256 MiB de crescimento de swap):

```bash
uv run betty profile scenarios --perfis
uv run betty profile live --segundos 60
uv run betty profile bench
```

Resultados e limitações de medições já feitas ficam em [auditoria-consumo.md](auditoria-consumo.md).
