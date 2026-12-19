# Comandos, sintaxes e exemplos

A Betty aceita comandos por **linha de comando (CLI)**, **texto** (`>>> ` no terminal, Discord ou Central de Controle) e **voz** (após a palavra de ativação `"Betty"`). A referência gerada diretamente do código fica em [referencia.md](referencia.md).

## Linha de comando (CLI)

Os subcomandos entram por `betty.cli.entry` e **não** importam o `main` (nem carregam voz, TTS ou serviços de fundo):

| Comando | Função |
|---|---|
| `betty` | Inicia a assistente normalmente (no Termux, abre a interface texto Android) |
| `betty doctor [--rapido] [--reparar] [--relatorio]` | Verifica dependências, configuração, serviços, integridade dos módulos e tarefas órfãs; compara com a última inicialização saudável. `--rapido` pula a importação de todos os módulos; `--reparar` aplica correções seguras; `--relatorio` grava JSON reproduzível (sem segredos) |
| `betty backup [destino]` | Exporta `memory.json`, `agenda.json`, `memories.json`, `memory_graph.json` e `features.json` para um `.zip` |
| `betty restore arquivo.zip [-y]` | Restaura um backup (cria um backup de segurança em `<dados>/backups` antes) |
| `betty memoria [busca]` | Lista memórias estruturadas ativas (e contradições/alterações) ou busca por termo |
| `betty perfil [padrao\|economica\|equilibrada\|completa\|auto]` | Mostra ou altera o perfil de recursos (padrão: `padrao`) |
| `betty skills [listar]` | Lista estado, intervalo, classificação e motivo de pausa de cada funcionalidade |
| `betty skills pausar <nome> [minutos] [--motivo texto]` | Pausa uma funcionalidade (com tempo opcional) |
| `betty skills retomar <nome>` | Retoma uma funcionalidade pausada |
| `betty skills ativar\|desativar <nome> [--perfil p]` | Cria exceção de ativação (geral ou por perfil) |
| `betty skills intervalo <nome> <segundos> [--perfil p]` | Define intervalo personalizado |
| `betty skills auto <nome> on\|off [--perfil p]` | Alterna execução automática vs sob demanda |
| `betty skills motivo <nome>` | Mostra o estado e o motivo de pausa |
| `betty skills padrao <nome> [--perfil p]` | Remove as exceções criadas para a funcionalidade |
| `betty skills consumo` | Orienta a medir o consumo em execução com `betty profile live` |
| `betty config` | Lista todas as variáveis `BETTY_*` com valor efetivo (segredos ocultos) e valida |
| `betty docs [arquivo]` | Gera a referência de comandos, ações, tipos de etapa, plugins e variáveis a partir do código (ex.: `betty docs docs/referencia.md`) |
| `betty avatar status` | Estado do avatar, backend, PID e diagnóstico de imagens |
| `betty avatar ativar\|desativar\|mostrar\|ocultar` | Controla o avatar (vale na hora se a Betty estiver rodando) |
| `betty avatar configuracao [opção valor]` | Lista ou altera opções (ex.: `scale 1.5`, `opacity 0.8`, `position superior-esquerdo`, `assets meu-conjunto`) |
| `betty avatar testar [segundos]` | Abre o renderizador sozinho e percorre as 12 expressões simulando fala (padrão: 12 s) |
| `betty painel [--sem-navegador]` | Abre a Central de Controle local em `127.0.0.1` |
| `betty atualizar` | Executa `git fetch`, mostra commits novos e só aplica (`git pull --ff-only` + `uv sync`) com confirmação |
| `betty profile [scenarios\|live\|bench] [--segundos N] [--pid PID] [--perfis]` | Mede consumo real (CPU por thread, RAM/PSS, despertares, Ollama separado) com proteção térmica automática |

## Comandos fixos de texto (antes do roteador de IA)

Reconhecidos por frase exata (`src/betty/commands/conta.py`):

- `ajuda`, `help`, `comandos`
- `login [e-mail]`, `cadastro [e-mail]` *(bloqueados pelo Discord; senha pedida via `getpass`)*
- `logout`, `sair da conta`, `desconectar conta`
- `status supabase`, `estado supabase`
- `status sync`, `estado sync`, `estado da sincronizacao`
- `sync`, `sincronizar`, `sincronizar agora`, `sincronizacao agora`
- `recursos`, `uso de recursos`
- `protecao`, `protecao limites`, `protecao ativar`, `protecao desativar`

Controle de modo de entrada (`src/betty/main.py`):

- `voz` — ativa o modo voz
- `teclado` — confirma que a entrada por texto está sempre disponível
- `pare`, `sair`, `desativar` — (quando em modo voz) desativa a escuta por voz mantendo o terminal ativo

## Comandos por frase natural

Tratados antes do roteador de IA, na ordem de `commands.text_handlers()`:

### Pacotes e atualização do sistema
- `"atualiza o sistema"` / `"atualize os pacotes"` → mostra o comando e espera **`confirmar atualização`** (2 min)
- `"instala o pacote vlc"` / `"instala o vlc e o gimp"` → confere se existem e espera **`confirmar instalação`** (2 min)

### Avatar visual (PNGTuber)
- `"ativa o avatar"` / `"desativa o avatar"`
- `"mostra o avatar"` / `"esconde o avatar"`
- `"muda a expressão"` (próxima) / `"muda a expressão para furiosa"` (por 1 minuto) / `"expressão automática"`
- `"coloca o avatar em modo silencioso"` / `"volta a animar o avatar"`
- `"configura o avatar"` / `"avatar maior"` / `"avatar menor"` / `"tamanho do avatar 150"`
- `"opacidade do avatar 80"` / `"avatar no canto superior esquerdo"`
- `"liga/desliga as piscadas do avatar"` / `"liga/desliga as animações do avatar"` / `"avatar sempre visível liga/desliga"`
- `"imagens do avatar <conjunto>"` / `"qual o estado do avatar"`

### Área de transferência
- `"copie a versão mais recente do Python pra clipboard"`
- `"procure a versão mais recente do Firefox e cole aqui"`
- `"copia 'texto literal' para a área de transferência"` / `"copia isso"` / `"copia a última resposta"`
- `"o que tem na área de transferência"` / `"lê o clipboard"`
- `"resume/traduz/explica/corrige o que eu copiei"`
- `"limpa a área de transferência"`

### Voz, humor, painel, plugins e modo ausente
- `"cala a boca"`, `"para de falar"`, `"chega"`, `"silêncio"` — interrompe a fala e esvazia a fila
- `"modo silencioso"` / `"sai do modo silencioso"`
- `"conversa contínua ligada"` / `"conversa contínua desligada"`
- `"qual seu humor"` / `"como você está"`
- `"estou saindo"` / `"voltei"` — modo ausente (avisos vão para o Discord)
- `"abre o painel"` / `"quais plugins"`

### Tarefas de várias etapas e aprendizado
- `"pesquisa ThinkPad T14 e Dell Latitude 5440, compara e prepara um relatório"` *(plano local)*
- `"planeja: abrir o spotify e me lembrar de beber água às 15h"` *(planejamento pelo Qwen)*
- `"confirmar tarefa"` / `"cancelar"` (prazo: 3 min)
- `"minhas tarefas"` / `"progresso da tarefa 3"` / `"status da tarefa 3"`
- `"pausa a tarefa 3"` / `"retoma a tarefa 3"` / `"cancela a tarefa 3"`
- `"o que você aprendeu"` / `"sugestões de automação"`
- `"esquece o aprendizado sobre abrir steam"`
- `"apaga o aprendizado"` → exige **`confirmar apagar aprendizado`** (60 s)
- `"lembra que para resolver X, Y"` / `"como resolvo X"`

### Sistema operacional, contexto e arquivos
- `"o que eu estou fazendo?"` / `"qual o meu contexto?"`
- `"quais janelas"` / `"janela ativa"` / `"áreas de trabalho"` / `"monitores conectados"`
- `"maximiza/minimiza/restaura/foca a janela do <app>"` *(limitado ao backend de janelas disponível; sem API pública no COSMIC)*
- `"quais processos mais pesados"` / `"o que está consumindo CPU"` / `"processos travados"`
- `"o Firefox está aberto?"` / `"fecha o <app> com segurança"` (SIGTERM apenas em processos seus)
- `"por que o PC está lento?"` / `"saúde do PC"`
- `"brilho em 60"` / `"aumenta o brilho em 10"` / `"diminui o brilho"`
- `"procura o arquivo <nome>"` / `"quais arquivos com o texto <trecho>"`
- `"arquivos duplicados"` / `"o que está ocupando espaço"`
- `"organiza os downloads"` → mostra plano e espera **`confirmar organização`** (2 min)
- `"cria a pasta <nome>"` / `"compacta <caminho>"` / `"extrai <arquivo>"`

### Navegador da Betty
- `"quais abas"` / `"marca a aba 2 como trabalho"`
- `"resume a página"`
- `"histórico do navegador"` / `"apaga o histórico do navegador"`
- `"salva a sessão"` / `"restaura a sessão"`
- `"downloads recentes"` / `"organiza os downloads da Betty"`

### Autonomia (relatórios por frase)
- `"relatório da autonomia"` / `"o que você fez hoje"` / `"o que você fez sozinha"`
- `"o que aconteceu enquanto eu estava fora"` / `"resumo desde a última sessão"`
- `"histórico da autonomia página 2"`
- `"temas relacionados a <assunto>"`

### Memória v3 (entidades e relações)
- `"lembra que Ana trabalha no projeto Atlas"`
- `"lembra que Pedro é meu irmão"`
- `"o que você sabe sobre Ana"` / `"quem é Ana"`
- `"como eu faço X"` / `"como resolvo X"`

### Controle de sessão, digitação e perfis
- `"Betty, para de olhar"` / `"pode olhar de novo"` (monitor de digitação)
- `"status das funcionalidades"` / `"usa o perfil econômico"` (ou equilibrada/completa/padrão/auto)
- `"pausa a detecção facial por 30 minutos"` / `"retoma a autonomia"` / `"por que a detecção facial está pausada?"`
- `"desativa/ativa a detecção facial"`, `"desativa/ativa os comentários da tela"`, `"desativa/ativa as reclamações periódicas"`, `"desativa/ativa as reclamações"`
- `"pausar a música"` / `"pausa o som"`

### WhatsApp (frases naturais)
- `"manda <mensagem> para <contato>"` / `"envia <mensagem> pra <contato> no whatsapp"` → prepara e exige confirmação

### Plugin Pomodoro
- `"pomodoro"` / `"pomodoro de 50 minutos"` / `"para o pomodoro"` / `"como está o pomodoro"`

### Atalhos locais do roteador
- `"hora"`, `"horas"`, `"horário"` → `TIME` (sem chamar o modelo)
- Expressões simples de lembrete (`"daqui a 5 minutos"`, `"amanhã às 14"`, `"hoje às 20:00"`) → `CREATE_REMINDER|...` (sem chamar o modelo)

## Ações do roteador (Qwen)

Quando nenhuma frase fixa/natural casa, o `qwen.classify()` devolve uma das ações validadas abaixo (`X|arg` recebe argumento):

### Sistema e utilidades
- `TIME`, `BATTERY`, `CPU`, `UPTIME`, `TEMPERATURE`
- `VOLUME_NOW`, `VOLUME_UP`, `VOLUME_UP <1-100>`, `VOLUME_DOWN`, `VOLUME_DOWN <1-100>`, `MUTE`
- `POWEROFF`, `REBOOT` *(exigem confirmação: `confirmar desligamento` / `confirmar reinicialização`)*
- `OPEN_PROGRAM <programa>`, `CLOSE_PROGRAM <programa>`, `OPEN_GAME <jogo>`
- `CALCULATE|<expressão>`
- `READ_SCREEN`
- `SEARCH_WEB|<consulta>`
- `SAVE_MEMORY|<chave>|<valor>`, `GET_MEMORY|<chave>`
- `UNKNOWN` (encaminha para conversa livre)

### Agenda
- `CREATE_REMINDER|<YYYY-MM-DDTHH:MM>|<once|daily|weekly>|<descrição>`
- `TODAY_AGENDA`, `PENDING_REMINDERS`, `REMINDER_DETAILS`
- `COMPLETE_REMINDER|<id>`

### Mídia e música
- `NEXT_MEDIA`, `PREVIOUS_MEDIA`, `PAUSE_MEDIA`
- `MUSIC_PLAY`, `MUSIC_PLAY|<consulta>`, `MUSIC_PAUSE`, `MUSIC_RESUME`, `MUSIC_NEXT`, `MUSIC_PREVIOUS`, `MUSIC_CURRENT`

### WhatsApp
- `WHATSAPP_FIND_CONTACT|<nome>`
- `WHATSAPP_ADD_CONTACT|<nome>|<telefone>` *(opcional; não exigido para envio)*
- `WHATSAPP_PREPARE|<nome>|<mensagem>`
- `WHATSAPP_STATUS`, `WHATSAPP_DISCONNECT`

### Navegador da Betty (Firefox)
- `BROWSER_OPEN|<site ou URL>`, `BROWSER_SEARCH|<consulta>`
- `BROWSER_BACK`, `BROWSER_FORWARD`, `BROWSER_REFRESH`
- `BROWSER_NEW_TAB`, `BROWSER_CLOSE_TAB`, `BROWSER_SWITCH_TAB|<número>`
- `BROWSER_CLICK_TEXT|<texto>`, `BROWSER_CLICK|<seletor>`, `BROWSER_DOUBLE_CLICK|<seletor>`, `BROWSER_HOVER|<seletor>`
- `BROWSER_RESULT|<número>`, `BROWSER_RESULTS`, `BROWSER_READ`, `BROWSER_READ_ELEMENT|<seletor>`
- `BROWSER_LINKS`, `BROWSER_STRUCTURE`, `BROWSER_URL`, `BROWSER_TITLE`
- `BROWSER_TYPE|<seletor>|<texto>`, `BROWSER_CLEAR_TYPE|<seletor>|<texto>`
- `BROWSER_SCROLL|<direção>|<quantidade>`, `BROWSER_PRESS|<tecla>`
- `BROWSER_SELECT|<seletor>|<valor>`, `BROWSER_SUBMIT|<seletor>` *(exige confirmação)*
- `BROWSER_CLOSE`

### Autonomia e interesses
- `AUTONOMY_STATUS`, `AUTONOMY_STUDYING`
- `AUTONOMY_LEARNED_TODAY`, `AUTONOMY_DISCOVERIES`, `AUTONOMY_PROJECTS`
- `AUTONOMY_DO_ONE`, `AUTONOMY_PAUSE`, `AUTONOMY_RESUME`, `AUTONOMY_STOP`
- `AUTONOMY_LUCAS_SEARCH`, `AUTONOMY_GITHUB_SEARCH`, `AUTONOMY_LUCAS_HISTORY`
- `AUTONOMY_LEARN|<assunto>`
- `INTEREST_LIST`, `INTEREST_ADD|<assunto>`, `INTEREST_REMOVE|<assunto>`
- `INTEREST_CORRECT|<nome antigo>|<nome correto>`
- `INTEREST_PROGRESS|<assunto>|<progresso>`

## Exemplos de uso

- `"que horas são?"`
- `"qual a temperatura?"`
- `"abre o firefox"`
- `"pesquise sobre inteligência artificial"`
- `"aumenta o volume"`
- `"desliga o computador"`
- `"leia a tela"`
- `"o que você aprendeu hoje?"`
- `"faça alguma coisa interessante"`
- `"me mostre seus projetos"`
- `"pare suas atividades autônomas"`
- `"me lembra que meu editor favorito é o Vs code"`
- `"Betty, me lembra amanhã às 14 de pagar a conta"`
- `"pesquise algo que eu gostaria"`
- `"aprenda algo sobre Rust"`
- `"adicione Lua aos meus interesses"`
- `"atualize meu progresso de Re:Zero para ..."`
- `"encontre projetos interessantes no GitHub"`
- `"o que pesquisou enquanto eu estava ausente?"`

## Comandos do Discord

Veja a lista completa de comandos `!betty` e slash (`/betty`, `/status`, `/agenda`, `/memoria`, `/programas`, `/midia`, `/relatorio`, `/ausente`) em [integracoes.md](integracoes.md#discord).

## Comandos da interface texto Android/Termux

Veja os comandos disponíveis no modo Android em [instalacao.md](instalacao.md#android--termux).
