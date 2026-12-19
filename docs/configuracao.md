# Configuração e variáveis de ambiente

Todas as variáveis `BETTY_*` são catalogadas em `src/betty/configuracao.py`, validadas por `uv run betty doctor` e listadas (com segredos ocultos) por `uv run betty config`. Um teste automatizado (`tests/test_rodada2.py`) falha se o código usar uma variável `BETTY_*` fora do catálogo.

A lista gerada automaticamente direto do código também está disponível em [referencia.md](referencia.md#variáveis-de-ambiente).

> **Sobre divergências encontradas na verificação com o código:** os valores padrão abaixo refletem o **comportamento real do código**. Quando `configuracao.py` ou `exemplo_.env` informam um valor diferente ou uma variável não é mais lida no código, isso é indicado explicitamente na coluna de observações.

## Geral e personalidade

| Variável | Padrão real (código) | Descrição |
|---|---|---|
| `BETTY_DATA_DIR` | Linux: `~/.local/share/Betty` (`$XDG_DATA_HOME/Betty`); Windows: `%APPDATA%\Betty`; Android: `~/betty` | Sobrescreve o diretório de dados do usuário |
| `BETTY_PROFILE` | `padrao` | Perfil de recursos: `padrao`, `economica`, `equilibrada`, `completa` ou `auto` |
| `BETTY_COMPLAINT_RATE` | `0.35` | Frequência das reclamações ocasionais da Betty (`0` a `1`) |
| `BETTY_CONVERSATION_WINDOW` | `6` | Segundos de escuta contínua sem dizer "Betty" após uma resposta por voz (`0` desliga) |
| `BETTY_VERBOSE` | `0` | `1` mostra no terminal os logs das bibliotecas (downloads, avisos do NeMo/Kokoro/PyTorch); `0` envia para `betty.log` |
| `BETTY_MAIN_POLL_SECONDS` | `0.5` (apenas em `diagnostics/harness.py`) | **Observação:** o catálogo lista `0.1`, mas `main.py` usa `MAIN_IDLE_WAIT = 0.5` fixo e não lê essa variável |

## Ollama e modelos

| Variável | Padrão real (código) | Descrição |
|---|---|---|
| `BETTY_OLLAMA_HOST` | `http://127.0.0.1:11434` | Endereço do servidor Ollama (aceita fallback `OLLAMA_HOST`) |
| `BETTY_OLLAMA_KEEP_ALIVE` | `5m` (`1m` no perfil `economica`) | Tempo que o modelo Qwen permanece na RAM após responder |
| `BETTY_START_OLLAMA` | `0` (`ollama_shutdown.py`) | Inicia `ollama serve` se o host for local e não houver servidor respondendo (`1`/`true`/`yes`/`on`). **Observação:** `configuracao.py` indica `1`, mas o default lido em `ollama_shutdown.py` é `"0"` |
| `OLLAMA_BINARY` | `ollama` no `PATH` | Caminho alternativo do binário do Ollama (não é `BETTY_*`) |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Fallback caso `BETTY_OLLAMA_HOST` não esteja definida |
| `BETTY_OPENCV_THREADS` | `1` | Número de threads do OpenCV na detecção facial (`0` usa o padrão do OpenCV; `1` reduziu ~7x a CPU em medição) |

## Voz e áudio

| Variável | Padrão real (código) | Descrição |
|---|---|---|
| `BETTY_INPUT_DEVICE` | vazio (padrão do sistema) | Parte do nome do microfone (ex.: `G06-BT` no `run.bat`) |
| `BETTY_VOSK_MODEL` | `models/vosk-model-small-pt-0.3` | Caminho do modelo offline do Vosk para wake word (no catálogo aparece `models/`) |
| `BETTY_PARAKEET_MODEL` | `nvidia/parakeet-tdt-0.6b-v3` | Modelo NeMo usado na transcrição em CPU |

## Proteção de recursos (`resource_monitor.py`)

| Variável | Padrão real (código) | Descrição |
|---|---|---|
| `BETTY_RESOURCE_PROTECTION` | `1` | Ativa/desativa a proteção automática de CPU/RAM |
| `BETTY_RESOURCE_CHECK_SECONDS` | `5` | Intervalo entre checagens (mínimo `1.0` s) |
| `BETTY_RESOURCE_ALERT_SECONDS` | `10` | Tempo contínuo acima do limite até alertar (limitado a `BETTY_RESOURCE_CRITICAL_SECONDS`) |
| `BETTY_RESOURCE_CRITICAL_SECONDS` | `30` | Tempo contínuo acima do limite até solicitar encerramento seguro (mínimo `1.0` s) |
| `BETTY_RESOURCE_HYSTERESIS_PERCENT` | `5` | Folga percentual para considerar CPU/RAM recuperadas |
| `BETTY_RESOURCE_RECOVERY_SECONDS` | `60` | Intervalo de recuperação (*cooldown*) após sair de um incidente |
| `BETTY_CPU_GLOBAL_LIMIT` | `90` | Limite global de CPU do sistema (%) |
| `BETTY_CPU_BETTY_LIMIT` | `85` | Limite de CPU do processo da Betty (%) |
| `BETTY_RAM_GLOBAL_LIMIT` | `90` | Limite global de RAM do sistema (%) |
| `BETTY_RAM_BETTY_LIMIT_PERCENT` | `40` | Limite de RAM do processo da Betty (%) |
| `BETTY_RAM_AVAILABLE_MIN_MB` | `500` | Memória disponível mínima do sistema (MB) |
| `BETTY_RAM_AVAILABLE_HYSTERESIS_MB` | `250` | Folga em MB para sair do alerta de RAM disponível |

## Autonomia e inatividade

| Variável | Padrão real (código) | Descrição |
|---|---|---|
| `BETTY_AUTONOMY_ENABLED` | sem valor = ativa se não houver estado salvo | `1`/`true`/`yes`/`on` ativa; `0`/`false`/`no`/`off` desativa e persiste a desativação |
| `BETTY_AUTONOMY_INITIAL_DELAY_SECONDS` | `1800` (30 min) | Espera antes da primeira atividade autônoma (faixa `0`–`604800`) |
| `BETTY_AUTONOMY_INTERVAL_SECONDS` | `21600` (6 h) | Intervalo entre atividades (mínimo `1800` s = 30 min; máximo `2592000` s) |
| `BETTY_AUTONOMY_MAX_DAILY_ACTIVITIES` | `3` | Limite diário de atividades concluídas/testadas (faixa `1`–`24`) |
| `BETTY_AUTONOMY_MAX_KNOWLEDGE` | `1000` | Limite máximo de registros `knowledge:` (faixa `1`–`5000`) |
| `BETTY_AUTONOMY_MAX_PROJECTS` | `20` | Limite de projetos demonstrativos (faixa `1`–`100`) |
| `BETTY_AUTONOMY_PROJECTS_DIR` | `<dados>/autonomous-projects` | Diretório isolado dos projetos demonstrativos |
| `BETTY_AUTONOMY_REVIEW_DAYS` | `180` | Dias até marcar um conhecimento como desatualizado (`needs_review`) (faixa `1`–`3650`) |
| `BETTY_AUTONOMY_WEIGHT_LUCAS` | `0.25` | Peso da categoria de interesses do Lucas (`0`–`1`) |
| `BETTY_AUTONOMY_WEIGHT_BETTY` | `0.15` | Peso da categoria de interesses da Betty (`0`–`1`) |
| `BETTY_AUTONOMY_WEIGHT_RANDOM` | `0.10` | Peso da categoria de exploração aleatória (`0`–`1`) |
| `BETTY_AUTONOMY_WEIGHT_CURIOSITY` | `0.30` | Peso da categoria de curiosidade espontânea (`0`–`1`) |
| `BETTY_AUTONOMY_WEIGHT_REVIEW` | `0.10` | Peso da categoria de revisão de conhecimentos (`0`–`1`) |
| `BETTY_AUTONOMY_WEIGHT_PROJECT` | `0.10` | Peso da categoria de projetos demonstrativos (`0`–`1`) |
| `BETTY_IDLE_AUTONOMY_ENABLED` | `1` | Atividades autônomas quando o PC fica parado sem teclado/mouse |
| `BETTY_IDLE_AUTONOMY_MINUTES` | `15` | Minutos de inatividade até disparar uma atividade (faixa `1`–`1440`) |
| `BETTY_INTERESTS_KEY` | — | **Observação:** consta no catálogo `configuracao.py`, mas no código `BETTY_INTERESTS_KEY` é apenas uma constante interna (`"autonomy:interests:betty"`) e não é lida de `os.environ` |

## Contexto, aprendizado, memória e privacidade

| Variável | Padrão real (código) | Descrição |
|---|---|---|
| `BETTY_CONTEXT_DETECTION` | `1` | Detecta jogo, reunião, chamada, vídeo, música, editor, tela bloqueada e inatividade (`0` desliga) |
| `BETTY_LEARNING` | `1` | Aprendizado local de padrões de uso, erros e soluções (`0` desliga) |
| `BETTY_BROWSER_HISTORY` | `completo` | Histórico do Firefox da Betty: `completo` (sem `?`/`#`), `dominio` ou `desligado` |
| `BETTY_MEMORY_EPISODIC_DAYS` | `90` | Expiração das memórias episódicas em dias (`0` = nunca) |
| `BETTY_MEMORY_SEMANTIC_DAYS` | `0` | Expiração de fatos/semânticas em dias (`0` = nunca) |
| `BETTY_MEMORY_PREFERENCE_DAYS` | `0` | Expiração de preferências em dias (`0` = nunca) |
| `BETTY_MEMORY_PROJECT_DAYS` | `0` | Expiração de projetos em dias (`0` = nunca) |
| `BETTY_MEMORY_PROCEDURAL_DAYS` | `0` | Expiração de procedimentos em dias (`0` = nunca) |

## Monitor de digitação

| Variável | Padrão real (código) | Descrição |
|---|---|---|
| `BETTY_TYPING_MONITOR` | `0` | Ativa o monitor de digitação (ligado por padrão apenas no perfil `completa`) |
| `BETTY_TYPING_SUGGESTIONS` | `0` | Ativa sugestões curtas do Qwen local ao digitar (ligado por padrão apenas no perfil `completa`) |
| `BETTY_TYPING_BLOCKED_APPS` | vazio | Nomes de processos (separados por vírgula, truncados em 15 chars como em `/proc/<pid>/comm`) que pausam o monitor |
| `BETTY_KEYBOARD_LAYOUT` | auto-detectado (COSMIC → `localectl` → `br`) | Layout do teclado: `br` (ABNT2) ou `us` |
| `BETTY_LANGUAGETOOL_URL` | `http://127.0.0.1:8081/v2/check` | Endpoint HTTP local (obrigatoriamente loopback) do LanguageTool. **Observação:** `configuracao.py` exibe `http://127.0.0.1:8081`, mas `languagetool.py` usa `/v2/check` |

## Navegador e WhatsApp

| Variável | Padrão real (código) | Descrição |
|---|---|---|
| `BETTY_FIREFOX_BINARY` | auto (`firefox` / `firefox-esr`) | Caminho específico para o executável do Firefox |
| `BETTY_FIREFOX_PROFILE` | Linux: `<dados>/firefox-profile`; Windows: `%APPDATA%\Mozilla\Firefox\Profiles\Betty` ou `%APPDATA%\betty\firefox-profile`; macOS: `~/Library/Application Support/Betty/firefox-profile` | Perfil exclusivo do Firefox gerenciado pela Betty |
| `BETTY_WHATSAPP_BROWSER` | auto (Chrome/Chromium/Edge) | Executável usado apenas pelo lançador Chromium/CDP **legado** |
| `BETTY_WHATSAPP_PROFILE` | `<cache>/Betty/whatsapp-chromium` | Perfil usado apenas pelo lançador Chromium/CDP **legado** |

## Integrações (Discord e Supabase)

| Variável | Padrão real (código) | Descrição |
|---|---|---|
| `BETTY_DISCORD_TOKEN` | vazio | Token do bot próprio da Betty (segredo) |
| `BETTY_DISCORD_CHANNEL_ID` | vazio | ID do canal onde a Betty envia avisos espontâneos |
| `BETTY_DISCORD_OWNER_ID` | vazio | Seu ID de usuário Discord (necessário para comandos no PC e slash privados) |
| `BETTY_SUPABASE_URL` | vazio | URL do projeto Supabase (aceita fallback `SUPABASE_URL`) |
| `BETTY_SUPABASE_ANON_KEY` | vazio | Chave `publishable`/`anon` — **nunca** `service_role` (aceita fallbacks `SUPABASE_ANON_KEY`, `SUPABASE_KEY` e `SUPASE_KEY`) |
| `BETTY_SYNC_INTERVAL_SECONDS` | `60` | Intervalo de sincronização automática (mínimo `5.0` s) |
| `BETTY_SYNC_SHUTDOWN_TIMEOUT_SECONDS` | `8` | Espera máxima pela sincronização final ao sair (limitada a `2.0` s em `Ctrl+C`) |

## Avatar visual (PNGTuber)

Escolhas feitas por voz, texto, menu do botão direito ou `betty avatar ...` ficam salvas em `<dados>/avatar/config.json` e têm precedência sobre as variáveis abaixo.

| Variável | Padrão real (código) | Descrição |
|---|---|---|
| `BETTY_AVATAR_AUTOSTART` | `1` | `0` impede carregar a interface ao iniciar (pode ativar depois) |
| `BETTY_AVATAR_START` | `visivel` | Modo inicial: `visivel` ou `oculto` |
| `BETTY_AVATAR_BACKEND` | `auto` | Renderizador: `auto` (GTK3 no Linux, Tk no Windows), `gtk` ou `tk` |
| `BETTY_AVATAR_SCALE` | `1.0` | Escala do avatar (`0.25` a `3.0`) |
| `BETTY_AVATAR_OPACITY` | `1.0` | Opacidade (`0.2` a `1.0`; depende do ambiente gráfico) |
| `BETTY_AVATAR_POSITION` | `inferior-direito` | `inferior-direito`, `inferior-esquerdo`, `superior-direito`, `superior-esquerdo`, `centro` ou `x,y` |
| `BETTY_AVATAR_FPS` | `12` | Limite máximo de quadros/s (`2` a `30`; no perfil `economica` é limitado a `4`) |
| `BETTY_AVATAR_ANIMATIONS` | `1` | Respiração, flutuação e pulinhos de transição |
| `BETTY_AVATAR_BLINK` | `1` | Piscadas periódicas |
| `BETTY_AVATAR_ASSETS` | `placeholder` | Nome de conjunto em `<dados>/avatar/sets/` ou caminho absoluto |
| `BETTY_AVATAR_TOPMOST` | `1` | Mantém sempre sobre as outras janelas |
| `BETTY_AVATAR_QUIET` | `0` | Modo silencioso do avatar (imagem parada) |

## Painel e plugins

| Variável | Padrão real (código) | Descrição |
|---|---|---|
| `BETTY_PANEL_PORT` | `0` (porta aleatória) | Porta da Central de Controle (sempre restrita a `127.0.0.1`) |
| `BETTY_PLUGINS_DISABLED` | vazio | Nomes de plugins desativados, separados por vírgula |

## Perfis de recursos e gerenciador de funcionalidades

O gerenciador (`src/betty/features.py`) separa o que está *implementado* do que está *rodando*. O estado fica em `<dados>/features.json` e é relido automaticamente quando alterado por `betty skills` ou `betty perfil` (Discord e voz exigem reiniciar).

| Funcionalidade | Econômica | Equilibrada | Completa |
|---|---|---|---|
| Detecção facial (`facial_check`) | desligada | 2/s (`0.5` s) | 5/s (`0.2` s) |
| Comentários da tela (`screen_monitor`) | desligado | ~45 min | ~20 min |
| Voz (`voice`) | desligada | ligada | ligada |
| Monitor de digitação (`typing_monitor`) | desligado | conforme `.env` | ligado |
| Sugestões ao digitar (`typing_suggestions`) | desligadas | desligadas | 1/15 min |
| Autonomia (`autonomy`) | desligada | 12 h | 6 h |
| Avatar (`avatar`) | máx. 4 FPS | 12 FPS | 12 FPS |
| Sincronização (`sync`) | 5 min | 2 min | 1 min |
| Aviso do Ollama (`ollama_health`) | 5 min | 2 min | 1 min |
| Atenção / lembretes / recursos | 30 s / 30 s / 10 s | 15 s / 15 s / 5 s | 10 s / 15 s / 5 s |
| Histórico de saúde (`health_history`) | 5 min | 1 min | 1 min |
| Bateria (`battery_monitor`) | 2 min | 40 s | 40 s |
| Atividade de entrada (`input_activity`) | 5 s | 2 s | 2 s |
| Qwen na RAM após resposta | 1 min | 5 min | 5 min |

- **`padrao`** (padrão): mantém o comportamento original; `typing_monitor` e `typing_suggestions` continuam opt-in via `.env`.
- **`auto`**: escolhe automaticamente pelo hardware:
  - `< 7,5 GiB` RAM ou `<= 4` threads → `economica`
  - `< 14 GiB` RAM ou `<= 8` threads → `equilibrada`
  - acima disso → `completa`
- **Coordenação de tarefas pesadas (`features.heavy_task`)**: impede que duas tarefas pesadas (ex.: comentários da tela, autonomia, sugestões de digitação, pacotes, análise de imagem no Discord) executem ao mesmo tempo.
- Se o gerenciador falhar, ele nunca desliga funcionalidades: vale o comportamento anterior.

> **Observação:** as 22 funcionalidades e suas classificações de custo estão em [referencia.md](referencia.md#funcionalidades). Os resultados de medições e recomendações de perfil estão em [auditoria-consumo.md](auditoria-consumo.md).
