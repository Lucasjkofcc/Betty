# Referência da Betty (gerada)

Gerado por `uv run betty docs`. Não edite à mão: rode o comando de novo.

## Funcionalidades

| nome | custo | descrição |
|---|---|---|
| `app_index` | leve (contínua) | índice de aplicativos |
| `attention` | leve (contínua) | reclamações por ociosidade |
| `autonomy` | pesada (sob demanda) | pesquisas autônomas |
| `avatar` | opcional (contínua) | avatar visual (PNGTuber) |
| `battery_monitor` | leve (contínua) | bateria |
| `browser` | desnecessária em segundo plano (sob demanda) | navegador da Betty |
| `control_center` | desnecessária em segundo plano (sob demanda) | painel de controle |
| `discord` | leve (contínua) | Discord |
| `facial_check` | pesada (contínua) | detecção facial |
| `health_history` | leve (contínua) | histórico de saúde do PC |
| `input_activity` | leve (contínua) | atividade de teclado/mouse |
| `learning` | leve (sob demanda) | aprendizado de uso |
| `ollama_health` | leve (contínua) | aviso de Ollama fora do ar |
| `reminders` | essencial (contínua) | lembretes da agenda |
| `resource_monitor` | essencial (contínua) | proteção de recursos |
| `screen_monitor` | pesada (sob demanda) | comentários periódicos da tela |
| `sync` | leve (contínua) | sincronização Supabase |
| `tasks` | leve (contínua) | motor de tarefas |
| `tts` | moderada (sob demanda) | fala (Kokoro/Piper) |
| `typing_monitor` | opcional (contínua) | corretor de digitação |
| `typing_suggestions` | opcional (sob demanda) | sugestões ao digitar (Qwen) |
| `voice` | moderada (contínua) | comando de voz (palavra de ativação) |

## Comandos por frase

### voz

Fala, modo silencioso, conversa contínua e humor.

- "cala a boca", "para de falar", "chega": interrompe a fala e esvazia a fila.
  Por voz isso só funciona entre falas (o microfone fica pausado enquanto a
  Betty fala, para ela não ouvir a si mesma); por texto ou Discord, a qualquer momento.
- "modo silencioso" / "sai do modo silencioso": responde por notificação, sem
  falar e sem pausar sua música.
- "conversa contínua ligada/desligada": escuta continuação sem "Betty".
- "qual seu humor", "como você está".
- "estou saindo" / "voltei": modo ausente (avisos pelo Discord).
- "abre o painel": Central de Controle local; "quais plugins".

### conta

Comandos de texto fixos: ajuda, conta Supabase, sincronização e recursos.

São reconhecidos antes do roteador de IA, por frase exata.

### tarefas

Comandos de tarefas planejadas e de aprendizado.

Exemplos:
- "pesquisa ThinkPad T14 e Dell Latitude 5440, compara e prepara um relatório"
- "planeja: abrir o spotify e me lembrar de beber água às 15h"
- "minhas tarefas", "progresso da tarefa 3", "pausa/retoma/cancela a tarefa 3"
- "o que você aprendeu", "sugestões de automação", "esquece o aprendizado sobre abrir steam"
- "lembra que para resolver X, faça Y", "como resolvo X"

Um plano sempre é mostrado e só começa depois de "confirmar tarefa".

### sistema_operacional

Comandos de texto/voz: janelas, processos, arquivos, brilho, saúde e contexto.

Reconhecidos por frase (sem acentos), antes do roteador de IA. Organizar
downloads pede confirmação antes de mover qualquer arquivo.

### navegador

Controle do Firefox da Betty.

### autonomia

Autonomia (estudos em segundo plano) e interesses do usuário.

### memoria

Memória v3 por frase: relações e consultas por pessoa/projeto.

- "lembra que Ana trabalha no projeto Betty" → relação Ana —trabalha em→ Betty
- "lembra que Pedro é meu irmão" → pessoa Pedro com a relação "irmão"
- "o que você sabe sobre Ana" / "quem é Ana" → memórias e relações dela
- "como eu faço X" → memórias procedurais

### sessao

Ligar/desligar funcionalidades por voz ou texto durante a sessão.

Cobre o monitor de digitação, o gerenciador de funcionalidades (pausar,
retomar, perfil, status) e as chaves da sessão (detecção facial, comentários
da tela, reclamações). Recebe o comando já normalizado.

### whatsapp

WhatsApp: frases naturais de envio e ações do roteador.

## Ações do roteador (Qwen)

O classificador devolve uma destas ações; `X|arg` recebe argumento.

- **sistema**: `BATTERY`, `CALCULATE|`, `CLOSE_PROGRAM`, `CPU`, `MUTE`, `OPEN_GAME`, `OPEN_PROGRAM`, `POWEROFF`, `READ_SCREEN`, `REBOOT`, `TEMPERATURE`, `TIME`, `UPTIME`, `VOLUME_DOWN`, `VOLUME_NOW`, `VOLUME_UP`
- **agenda**: `COMPLETE_REMINDER|`, `CREATE_REMINDER|`, `PENDING_REMINDERS`, `REMINDER_DETAILS`, `TODAY_AGENDA`
- **midia**: `MUSIC_CURRENT`, `MUSIC_NEXT`, `MUSIC_PAUSE`, `MUSIC_PLAY`, `MUSIC_PLAY|`, `MUSIC_PREVIOUS`, `MUSIC_RESUME`, `NEXT_MEDIA`, `PAUSE_MEDIA`, `PREVIOUS_MEDIA`
- **whatsapp**: `WHATSAPP_ADD_CONTACT|`, `WHATSAPP_DISCONNECT`, `WHATSAPP_FIND_CONTACT|`, `WHATSAPP_PREPARE|`, `WHATSAPP_STATUS`
- **conversa**: `GET_MEMORY|`, `SAVE_MEMORY|`, `SEARCH_WEB`, `UNKNOWN`
- **autonomia**: `AUTONOMY_DISCOVERIES`, `AUTONOMY_DO_ONE`, `AUTONOMY_GITHUB_SEARCH`, `AUTONOMY_LEARNED_TODAY`, `AUTONOMY_LEARN|`, `AUTONOMY_LUCAS_HISTORY`, `AUTONOMY_LUCAS_SEARCH`, `AUTONOMY_PAUSE`, `AUTONOMY_PROJECTS`, `AUTONOMY_RESUME`, `AUTONOMY_STATUS`, `AUTONOMY_STOP`, `AUTONOMY_STUDYING`, `INTEREST_ADD|`, `INTEREST_CORRECT|`, `INTEREST_LIST`, `INTEREST_PROGRESS|`, `INTEREST_REMOVE|`
- **navegador**: `BROWSER_BACK`, `BROWSER_CLEAR_TYPE|`, `BROWSER_CLICK_TEXT|`, `BROWSER_CLICK|`, `BROWSER_CLOSE`, `BROWSER_CLOSE_TAB`, `BROWSER_DOUBLE_CLICK|`, `BROWSER_FORWARD`, `BROWSER_HOVER|`, `BROWSER_LINKS`, `BROWSER_NEW_TAB`, `BROWSER_OPEN|`, `BROWSER_PRESS|`, `BROWSER_READ`, `BROWSER_READ_ELEMENT|`, `BROWSER_REFRESH`, `BROWSER_RESULTS`, `BROWSER_RESULT|`, `BROWSER_SCROLL|`, `BROWSER_SEARCH|`, `BROWSER_SELECT|`, `BROWSER_STRUCTURE`, `BROWSER_SUBMIT|`, `BROWSER_SWITCH_TAB|`, `BROWSER_TITLE`, `BROWSER_TYPE|`, `BROWSER_URL`

## Tipos de passo das tarefas

| tipo | descrição | parâmetros |
|---|---|---|
| `abrir_programa` | abre um programa e confere se abriu | nome |
| `avisar` | avisa você | mensagem |
| `comando` | executa um comando comum da Betty | texto |
| `comparar` | compara os resultados das etapas de que depende (critérios opcionais) | — |
| `criar_pasta` | cria uma pasta na sua pasta pessoal | caminho |
| `esperar` | espera alguns segundos | segundos |
| `lembrete` | cria um lembrete | quando, titulo |
| `pesquisar` | pesquisa na web e resume com as fontes | consulta |
| `pomodoro` | inicia um pomodoro (minutos) | minutos |
| `relatorio` | escreve um relatório Markdown com as etapas de que depende e as fontes | titulo |

## Plugins

- **pomodoro** 1.0.0 — temporizador Pomodoro com aviso que respeita o contexto [safe; ativo]
  - ('pomodoro [de N minutos]', 'para o pomodoro', 'como está o pomodoro')

## Variáveis de ambiente

| variável | padrão | descrição |
|---|---|---|
| `BETTY_AUTONOMY_ENABLED` | 1 | pesquisas autônomas |
| `BETTY_AUTONOMY_INITIAL_DELAY_SECONDS` | padrão do código | espera antes da primeira atividade |
| `BETTY_AUTONOMY_INTERVAL_SECONDS` | padrão do código | intervalo entre atividades |
| `BETTY_AUTONOMY_MAX_DAILY_ACTIVITIES` | padrão do código | atividades por dia |
| `BETTY_AUTONOMY_MAX_KNOWLEDGE` | padrão do código | conhecimentos guardados |
| `BETTY_AUTONOMY_MAX_PROJECTS` | padrão do código | projetos guardados |
| `BETTY_AUTONOMY_PROJECTS_DIR` | padrão do código | pasta de projetos da autonomia |
| `BETTY_AUTONOMY_REVIEW_DAYS` | 180 | dias até revisar um conhecimento |
| `BETTY_AVATAR_ANIMATIONS` | 1 | respiração, flutuação e transições |
| `BETTY_AVATAR_ASSETS` | placeholder | conjunto de imagens (nome ou caminho) |
| `BETTY_AVATAR_AUTOSTART` | 1 | abrir o avatar com a Betty (0 = não carrega a interface) |
| `BETTY_AVATAR_BACKEND` | auto | renderizador: auto (GTK no Linux, Tk no Windows), gtk ou tk |
| `BETTY_AVATAR_BLINK` | 1 | piscar |
| `BETTY_AVATAR_FPS` | 12 | quadros por segundo máximos das animações |
| `BETTY_AVATAR_OPACITY` | 1.0 | opacidade (0.2 a 1; depende do ambiente gráfico) |
| `BETTY_AVATAR_POSITION` | inferior-direito | canto (inferior-direito...) ou x,y |
| `BETTY_AVATAR_QUIET` | 0 | modo silencioso do avatar (imagem parada) |
| `BETTY_AVATAR_SCALE` | 1.0 | tamanho do avatar (0.25 a 3) |
| `BETTY_AVATAR_START` | visivel | como o avatar aparece ao iniciar |
| `BETTY_AVATAR_TOPMOST` | 1 | sempre sobre as outras janelas |
| `BETTY_BROWSER_HISTORY` | completo | histórico do Firefox da Betty |
| `BETTY_COMPLAINT_RATE` | padrão do código | frequência das reclamações (0 a 1) |
| `BETTY_CONTEXT_DETECTION` | 1 | detectar jogo/reunião/tela bloqueada (local) |
| `BETTY_CONVERSATION_WINDOW` | 6 | segundos de escuta sem 'Betty' após responder (0 desliga) |
| `BETTY_CPU_BETTY_LIMIT` | padrão do código | limite de CPU da Betty (%) |
| `BETTY_CPU_GLOBAL_LIMIT` | padrão do código | limite de CPU do sistema (%) |
| `BETTY_DATA_DIR` | ~/.local/share/Betty | onde ficam os dados do usuário |
| `BETTY_DISCORD_CHANNEL_ID` | — | canal dos avisos |
| `BETTY_DISCORD_OWNER_ID` | — | seu ID (comandos no PC) |
| `BETTY_DISCORD_TOKEN` | — | token do bot |
| `BETTY_FIREFOX_BINARY` | — | executável do Firefox |
| `BETTY_FIREFOX_PROFILE` | padrão do código | perfil exclusivo da Betty |
| `BETTY_IDLE_AUTONOMY_ENABLED` | 1 | atividades autônomas quando o PC fica parado (sem mouse/teclado) |
| `BETTY_IDLE_AUTONOMY_MINUTES` | 15 | minutos sem mouse/teclado até começar |
| `BETTY_INPUT_DEVICE` | — | microfone (nome ou índice) |
| `BETTY_INTERESTS_KEY` | padrão do código | chave dos interesses na memória |
| `BETTY_KEYBOARD_LAYOUT` | br | layout do teclado |
| `BETTY_LANGUAGETOOL_URL` | http://127.0.0.1:8081 | LanguageTool local |
| `BETTY_LEARNING` | 1 | aprender padrões de uso (local, sem texto livre) |
| `BETTY_MAIN_POLL_SECONDS` | 0.1 | espera do laço principal entre comandos |
| `BETTY_MEMORY_EPISODIC_DAYS` | 90 | expiração de memórias episódicas (0 = nunca) |
| `BETTY_MEMORY_PREFERENCE_DAYS` | 0 | expiração de preferências (0 = nunca) |
| `BETTY_MEMORY_PROCEDURAL_DAYS` | 0 | expiração de procedimentos (0 = nunca) |
| `BETTY_MEMORY_PROJECT_DAYS` | 0 | expiração de projetos (0 = nunca) |
| `BETTY_MEMORY_SEMANTIC_DAYS` | 0 | expiração de fatos (0 = nunca) |
| `BETTY_OLLAMA_HOST` | http://127.0.0.1:11434 | servidor Ollama |
| `BETTY_OLLAMA_KEEP_ALIVE` | padrão do código | tempo que o modelo fica na RAM |
| `BETTY_OPENCV_THREADS` | 1 | threads do OpenCV |
| `BETTY_PANEL_PORT` | aleatória | porta da Central de Controle (só 127.0.0.1) |
| `BETTY_PARAKEET_MODEL` | padrão do código | modelo de transcrição |
| `BETTY_PLUGINS_DISABLED` | — | plugins desligados (vírgulas) |
| `BETTY_PROFILE` | padrao | perfil de recursos |
| `BETTY_RAM_AVAILABLE_HYSTERESIS_MB` | padrão do código | folga para sair do alerta de RAM |
| `BETTY_RAM_AVAILABLE_MIN_MB` | padrão do código | RAM livre mínima (MB) |
| `BETTY_RAM_BETTY_LIMIT_PERCENT` | padrão do código | limite de RAM da Betty (%) |
| `BETTY_RAM_GLOBAL_LIMIT` | padrão do código | limite de RAM do sistema (%) |
| `BETTY_RESOURCE_ALERT_SECONDS` | padrão do código | tempo acima do limite até alertar |
| `BETTY_RESOURCE_CHECK_SECONDS` | padrão do código | intervalo da checagem |
| `BETTY_RESOURCE_CRITICAL_SECONDS` | padrão do código | tempo crítico até encerrar |
| `BETTY_RESOURCE_HYSTERESIS_PERCENT` | padrão do código | folga para sair do alerta de CPU |
| `BETTY_RESOURCE_PROTECTION` | 1 | proteção de CPU/RAM |
| `BETTY_RESOURCE_RECOVERY_SECONDS` | padrão do código | tempo para considerar recuperado |
| `BETTY_START_OLLAMA` | 1 | iniciar o Ollama se não estiver rodando |
| `BETTY_SUPABASE_ANON_KEY` | — | chave pública do Supabase |
| `BETTY_SUPABASE_URL` | — | projeto Supabase |
| `BETTY_SYNC_INTERVAL_SECONDS` | padrão do código | intervalo da sincronização |
| `BETTY_SYNC_SHUTDOWN_TIMEOUT_SECONDS` | padrão do código | espera da sincronização ao sair |
| `BETTY_TYPING_BLOCKED_APPS` | — | apps onde o monitor pausa (vírgulas) |
| `BETTY_TYPING_MONITOR` | 0 | corretor de digitação (texto só na RAM) |
| `BETTY_TYPING_SUGGESTIONS` | 0 | sugestões do Qwen ao digitar |
| `BETTY_VERBOSE` | 0 | mostrar no terminal os logs das bibliotecas (downloads, avisos) |
| `BETTY_VOSK_MODEL` | models/ | modelo da palavra de ativação |
| `BETTY_WHATSAPP_BROWSER` | padrão do código | navegador do WhatsApp Web |
| `BETTY_WHATSAPP_PROFILE` | padrão do código | perfil do WhatsApp Web |
