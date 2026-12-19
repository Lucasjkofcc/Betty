# Betty

Assistente virtual em Python para controle de sistema, voz, pesquisa, automação e interação com IA local via Ollama.

## Requisitos

- Python 3.13+
- uv
- Ollama
- Modelos instalados no Ollama:
  - `qwen2.5:3b`
  - `moondream:latest`

## Estrutura principal

- `src/betty/main.py` — estado da sessão, laço principal e roteamento (fachada fina)
- `src/betty/commands/` — handlers de comandos por área (sistema, agenda, mídia, navegador, tarefas, voz...); tabelas de ações exatas e prefixos
- `src/betty/servicos.py` — serviços de fundo, preparação e encerramento
- `src/betty/tarefas.py` — motor de tarefas (planejar, executar, acompanhar, verificar)
- `src/betty/contexto.py`, `humor.py`, `aprendizado.py`, `monitoramento.py` — contexto do usuário, humor da personagem, padrões de uso e saúde do PC
- `src/betty/plugins.py` e `src/betty/extensoes/` — sistema de plugins (exemplo: `pomodoro.py`)
- `src/betty/painel.py` — Central de Controle local
- `src/betty/configuracao.py` — catálogo central das variáveis `BETTY_*`
- `src/betty/qwen.py` — roteamento de comandos e respostas com Ollama
- `src/betty/memory.py` — memória persistente em JSON
- `src/betty/skills/` — funções de sistema, voz, mídia, tela e automação
- `src/betty/skills/registry.py` — registro de skills, execução isolada e threads supervisionadas (reiniciam com backoff se caírem)
- `src/betty/health.py` e `src/betty/cli.py` — diagnóstico e subcomandos

## Funções da Betty

### 1. Monitoramento e segurança

- `facial_check()`
  - Detecta rostos com OpenCV
  - Quando desativado, libera a câmera e suspende o detector até ser reativado
  - Se não houver rosto por 20 segundos, pausa a música antes de bloquear a tela
    (controle do Spotify e comando de mídia no Windows; `playerctl` e `hyprlock` no Linux)

- `monitor()`
  - Checa a bateria periodicamente
- Proteção de recursos (`src/betty/resource_monitor.py`)
  - Monitora separadamente CPU/RAM global e da Betty e memória disponível
  - Eventos da aplicação e motivo de encerramentos críticos ficam em `betty.log`
    dentro do diretório de dados, com rotação automática e até quatro cópias antigas
  - Avisa após `BETTY_RESOURCE_ALERT_SECONDS` e só encerra após o limite persistir
    por `BETTY_RESOURCE_CRITICAL_SECONDS`; usa histerese e intervalo de recuperação
  - Os limites podem ser ajustados com `BETTY_CPU_GLOBAL_LIMIT`,
    `BETTY_CPU_BETTY_LIMIT`, `BETTY_RAM_GLOBAL_LIMIT`,
    `BETTY_RAM_BETTY_LIMIT_PERCENT`, `BETTY_RESOURCE_ALERT_SECONDS`,
    `BETTY_RESOURCE_CRITICAL_SECONDS`,
    `BETTY_RESOURCE_HYSTERESIS_PERCENT` e `BETTY_RESOURCE_RECOVERY_SECONDS`

- `monitor_screen()`
  - Analisa a tela em intervalos aleatórios e comenta o conteúdo observado com a personalidade da Betty
- `READ_SCREEN`
  - Analisa a tela sob comando e comenta o conteúdo observado sem inventar detalhes

- Sistema de atenção (`skills/attention.py`)
  - Mantém estados de atenção e aumenta a irritação conforme o tempo sem interação
  - Escolhe aleatoriamente entre várias frases em cada nível: 5, 15 e 30 minutos; 1, 3, 6, 12 e 24 horas
  - Depois de 24 horas, continua falando a cada 3 horas com frases do nível máximo
  - Ao receber uma nova interação após 15 minutos, escolhe uma reação aleatória compatível com o tempo de ausência
  - Reclama progressivamente do uptime após 8, 12, 24, 36, 48 e 60 horas
  - Ao completar 3 dias de uptime, recomenda reiniciar o PC sem fazê-lo automaticamente
  - Da meia-noite às 3h59, reclama em níveis crescentes se detectar movimento recente do mouse
  - Entre 4h e 5h59, dá uma última fala de desistência e não repete durante a manhã
  - Adia as falas de atenção enquanto a Betty está falando ou executando uma tarefa
- Atividade do PC sem depender de WM/DE (`skills/mouse_activity.py`, `skills/input_activity.py`)
  - Lê teclado e mouse direto do kernel (`/dev/input`, evdev em Python puro): funciona no COSMIC, Hyprland, GNOME, KDE, X11 ou Wayland
  - Guarda só o horário da última atividade; fallback para `IdleSinceHint` do logind, `hyprctl` e `pyautogui` (Windows)
  - `mouse_active_within()` considera o PC ativo se houve atividade nos últimos 5 minutos
  - Requisito: `sudo usermod -aG input $USER` e entrar de novo na sessão
- Bloqueio de tela por `loginctl lock-session` (qualquer DE), com `hyprlock` como fallback
- Monitor de digitação (`skills/typing/`), **desligado por padrão** (`BETTY_TYPING_MONITOR=1`)
  - Reconstrói o que você digita a partir do teclado (evdev), sem AT-SPI; layout ABNT2 ou US detectado do COSMIC/`localectl` ou `BETTY_KEYBOARD_LAYOUT`
  - Quando você para de digitar, a frase vai para o LanguageTool local e a Betty avisa erros por notificação
  - Com `BETTY_TYPING_SUGGESTIONS=1`, o Qwen local sugere algo útil (no máximo uma vez a cada 15 minutos; só com Ollama em loopback; o trecho é enviado ao Ollama local)
  - **Quarentena de senhas**: todo trecho começa em quarentena e só é analisado quando deixa de parecer senha (várias palavras reais, nenhum token como `Senha2024`, `Abc@1234`, e-mail). Se você apertar Enter/Tab ou clicar enquanto parece senha, o trecho é descartado sem ser analisado. Depois de um usuário/e-mail + Tab, o campo seguinte é sempre tratado como senha
  - Pausa sozinho com tela bloqueada ou programas de senha (pinentry, polkit, sudo, ssh, gerenciadores de senha); "Betty, para de olhar" / "pode olhar de novo"
  - A Betty não grava o que é digitado: nada vai para disco, log, memória, Supabase ou Discord
  - **A quarentena é uma heurística, não uma garantia de privacidade.** Uma frase-senha feita de palavras comuns separadas por espaço passa pelo detector. Em contextos sensíveis, pause o monitor ou liste o app em `BETTY_TYPING_BLOCKED_APPS`. `hunspell-pt-br` deixa o detector mais preciso, mas não elimina esse limite
  - Outros limites: trechos podem ficar na RAM do processo até o coletor de lixo liberar (e ir para o swap); a notificação mostra a palavra corrigida e pode ficar no histórico de notificações do ambiente gráfico; o LanguageTool local recebe a frase
  - LanguageTool: precisa rodar localmente; `BETTY_LANGUAGETOOL_URL` deve apontar para loopback

### 2. Interação com o usuário

- `responder(texto, *, personalizar=True, fala=None)`
  - Formata a resposta, personaliza o texto e fala em voz

- `processar_comando(comando)`
  - Interpreta texto do usuário, classifica a intenção e executa a ação correta

- `main()`
  - Loop principal que processa comandos por teclado e voz simultaneamente

- Entrada de texto
  - Uma thread independente mantém o prompt de teclado ativo enquanto o wake word aguarda no microfone; comandos digitados e falados usam o mesmo interpretador

- `run()`
  - Inicializa os monitores e mantém a Betty ativa

### 3. IA e classificação de comandos

- `classify(text, history="")`
  - Roteia a intenção em uma única chamada local e valida a sintaxe do comando antes da execução

- `conversar(texto, history="")`
  - Responde naturalmente com histórico recente, sem executar ferramentas

- `personalizar_resposta(texto)`
  - Aplica o estilo da Betty localmente, sem uma chamada adicional ao modelo

- `summarize_search(query, results)`
  - Resume resultados do Ollama local e valida os marcadores de valores numéricos

- `ask_qwen(text, history="")`
  - Faz uma chamada ao cliente persistente do Ollama local

- `finalizar_resposta(texto)`
  - Finaliza e organiza resposta para o usuário

- `garantir_reclamacao(texto, context="")`
  - Acrescenta reclamações variadas e ocasionais; `BETTY_COMPLAINT_RATE` configura a frequência (padrão `0.35`)

- `validate_command(response, user_text="")`
  - Rejeita comandos fora do formato documentado antes de serem executados

- `POWEROFF` / `REBOOT`
  - Exigem confirmação explícita correspondente em até 60 segundos

- `_indice_em_letras(indice)`
  - Codifica os marcadores usados para preservar valores numéricos

### 4. Memória

- `load_memory()`
  - Carrega a memória salva em `memory.json`

- `save_memory(key, value)`
  - Salva informações pessoais do usuário para uso posterior

- `get_memory(key)`
  - Recupera um valor da memória

- Memória estruturada v2 (`memory_store.py`, SQLite em `~/.local/share/Betty/memory.db`)
  - Tipos: episódica, semântica, preferência e projeto
  - Fatos salvos com `save_memory` são espelhados aqui; o `memory.json` antigo é importado uma vez, sem ser apagado
  - Recuperação automática: memórias relevantes entram no prompt da conversa
  - Contradições: um valor novo para a mesma chave supera o antigo, que fica no histórico (`betty memoria`)
  - Memórias episódicas expiram em 90 dias (`keep()` evita); duplicatas são consolidadas ao iniciar
  - Esquema versionado com migrações automáticas
- Memória v3 (mesmo banco, migração automática)
  - Tipo novo: procedural ("para resolver X, faça Y"); "como resolvo X" consulta
  - Entidades (pessoa, projeto, lugar, coisa) e relações entre elas, ligadas à memória de origem:
    "lembra que Ana trabalha no projeto Atlas", "lembra que Pedro é meu irmão", "o que você sabe sobre Ana"
  - Nomes de pessoas e projetos citados ("meu irmão Pedro", "projeto Atlas") são ligados automaticamente
  - Recuperação por contexto: memórias ligadas a uma entidade citada na pergunta sobem no ranking
  - Expiração configurável por tipo: `BETTY_MEMORY_<TIPO>_DAYS` (`0` = nunca)
  - Conversas deixam só uma memória episódica curta (palavras-chave do assunto e o humor), por 30 dias
  - O backup inclui o grafo de entidades e as preferências de funcionalidades

### Linha de comando

- `betty doctor` — verifica Ollama, modelos, áudio, câmera, Firefox, acesso ao teclado/mouse, LanguageTool, dicionário, Discord e Supabase
- `betty backup [pasta]` — exporta `memory.json`, `agenda.json` e as memórias estruturadas para um `.zip`
- `betty restore arquivo.zip` — restaura (faz um backup de segurança antes)
- `betty memoria [busca]` — lista ou busca memórias e mostra informações que mudaram
- `betty perfil [padrao|economica|equilibrada|completa|auto]` — perfil de recursos (padrão: `padrao`, comportamento anterior)
- `betty skills` — estado, intervalo e motivo de pausa de cada funcionalidade; `betty skills pausar|retomar|ativar|desativar|intervalo|auto|motivo <nome>` (use `--perfil` para exceções por perfil)
- `betty config` — todas as variáveis `BETTY_*` com valor efetivo e descrição (segredos ocultos) e validação
- `betty docs [arquivo]` — gera a referência de comandos, ações, tipos de etapa, plugins e variáveis a partir do código ([`docs/referencia.md`](docs/referencia.md))
- `betty painel` — abre a Central de Controle local
- `betty atualizar` — `git fetch`, mostra os commits novos e só aplica (`git pull --ff-only` + `uv sync`) se você confirmar; recusa com mudanças locais ou histórico divergente
- `betty doctor --reparar --relatorio --rapido` — correções seguras, relatório JSON reproduzível (segredos ocultos) e comparação com a última inicialização saudável
- `betty profile [scenarios|live|bench]` — mede consumo real (CPU por thread, RAM, threads, despertares, Ollama separado) com parada automática por temperatura, throttling ou falta de memória
- Auditoria de consumo e recomendações: [`docs/auditoria-consumo.md`](docs/auditoria-consumo.md)

### 5. Agenda e lembretes

- Cria compromissos e lembretes únicos, diários ou semanais a partir de comandos
  em português; expressões simples como "daqui a 5 minutos", "daqui a 1 hora",
  "amanhã" e "hoje às 20:00" são interpretadas localmente sem depender do modelo.
- Lembretes sem horário informado para "amanhã" usam 09:00 no fuso local.
- Avisa por voz quando um lembrete vence; lembretes recorrentes avançam para a
  próxima ocorrência e tarefas continuam pendentes até serem concluídas.
- `TODAY_AGENDA` consulta os compromissos de hoje.
- `PENDING_REMINDERS` lista os lembretes pendentes e seus números.
- `COMPLETE_REMINDER|<id>` conclui um lembrete pendente.
- Os dados ficam em `agenda.json`, no diretório de execução, e esse arquivo é
  ignorado pelo Git.
- Exemplos: "Betty, me lembra amanhã às 14 de pagar a conta", "o que tenho
  para hoje?" e "quais tarefas ainda estão pendentes?".

### 6. Sistema e hardware

- `get_time()`
  - Retorna a hora atual

- `battery_check()`
  - Verifica se a bateria está baixa ou em estado crítico

- `get_battery()`
  - Retorna o percentual da bateria

- `get_plugged()`
  - Informa se o dispositivo está conectado à energia

- `cpu_info()`
  - Dados do processador

- `cpu_check()`
  - Checklist rápido de uso da CPU

- `cpu_percent()`
  - Percentual atual de uso da CPU

- `cpu_freq()`
  - Frequência do processador

- `ram_percent()`
  - Uso de memória RAM

- `ram_info()`
  - Detalhes da memória RAM

- `disk_info()`
  - Informações de disco

- `temperatures()`
  - Temperaturas do sistema

- `uptime_info()`
  - Tempo desde o último boot

- `get_uptime_seconds()`
  - Retorna o uptime em segundos para verificações de duração

- `get_temperature()`
  - Temperatura atual do sistema

### 7. Áudio e voz

- `speak(texto)`
  - Converte texto em fala

- `listen_for_command()`
  - Monitora o microfone localmente com um modelo português do Vosk, restringindo o vocabulário de ativação a “Betty”; o Parakeet só transcreve após a ativação
- `listen(filename="input.wav", duration=5, fs=16000)`
  - Captura uma entrada curta e a transcreve em português com Parakeet

- `audio_worker()`
  - Thread responsável por tocar a fila de áudio
  - No Linux, começa a reprodução assim que o primeiro trecho fica pronto e gera
    os trechos seguintes durante a fala, reduzindo a espera inicial e o uso de memória


```bash
uv sync --extra desktop
uv run --extra desktop betty
```
### Wake Word
Depois de detectar “Betty”, a escuta aguarda até quatro segundos pelo início do comando e encerra a captura após 0,8 segundo de silêncio. Assim, uma pausa breve entre a ativação e o comando não é confundida com o fim da fala. O Parakeet reconhece automaticamente o idioma; a transcrição alternativa “Batch” para a ativação é descartada. Respostas curtas como “horário” também são interpretadas como pedido da hora.

No Linux, instale o PortAudio do sistema (por exemplo, `sudo apt install libportaudio2`) e permita acesso ao microfone. No Windows, habilite o acesso ao microfone nas configurações de privacidade. Para escolher um microfone pelo nome, defina `BETTY_INPUT_DEVICE` com uma parte do nome do dispositivo; o `run.bat` seleciona o headset G06-BT. Você pode digitar comandos no prompt enquanto a Betty aguarda “Betty” no microfone; ambos passam pela mesma interpretação de intenções. Diga “Betty, pare” ou “Betty, desativar” para interromper a escuta por voz sem desativar a entrada de texto. `Ctrl+C` encerra o processo.

O Parakeet usa `nvidia/parakeet-tdt-0.6b-v3` em CPU por padrão e baixa o modelo na primeira execução (são necessários pelo menos 2 GB de RAM). Defina `BETTY_PARAKEET_MODEL` para usar outro modelo compatível com NeMo.

- `clean_text(text)`
  - Limpa o texto antes de gerar fala

- `split_sentences(text)`
  - Divide o texto em frases para falas mais naturais

- `silence(seconds)`
  - Gera silêncio em áudio para encaixe de fala

- `generate_audio(text)`
  - Gera áudio a partir do texto

- `play_audio(file_path)`
  - Reproduz arquivo de áudio gerado

### 8. Volume, mídia e reprodução

- `volume_now()`
  - Retorna o volume atual

- `volume_up(amount=5)`
  - Aumenta o volume

- `volume_down(amount=5)`
  - Diminui o volume

- `mute()`
  - Silencia o sistema

- `pausar_midias()`
  - Pausa todos os players ativos

- `retomar_midias(players)`
  - Retoma reprodução dos players pausados

- `pausar_temporario()`
  - Pausa temporariamente a fala para não sobrepor áudio

- `retomar_temporario()`
  - Retoma a reprodução de áudio após pausa temporária

- `proxima_media()`
  - Avança para a próxima mídia em reprodução

- `anterior_media()`
  - Volta para a mídia anterior

- `media_status()`, `media_play(query)`, `media_pause()`, `media_resume()`,
  `media_next()` e `media_previous()`
  - Consultam e controlam MPRIS no Linux e Spotify por SMTC no Windows

- Comando de voz “pausar a música”
  - Pausa a reprodução sem retomá-la automaticamente

### Integração com WhatsApp e música

- O fluxo normal procura o destinatário diretamente na conversa/chave de busca
  do WhatsApp Web. Não é necessário cadastrar contatos manualmente.
- Cadastrar nomes e telefones em `whatsapp_contacts.json` continua sendo opcional
  para recursos antigos ou apelidos personalizados; esse cadastro não é usado
  para decidir números no envio automático.
- A integração usa a sessão Firefox gerenciada pela Betty e o perfil separado
  definido em `BETTY_FIREFOX_PROFILE` (ou o perfil Betty padrão). Entre no
  WhatsApp Web uma vez nessa sessão; o login e os contatos ficam salvos ali.
  Esse perfil separado permite manter o seu Firefox pessoal aberto ao mesmo
  tempo.
- A busca procura primeiro nas conversas e, se necessário, abre “Nova conversa”
  para localizar contatos pelo nome, sem exigir cadastro manual de números. A
  Betty não usa API paga nem contorna o login do WhatsApp.
- A Betty busca o nome do contato pela interface, evita seleções ambíguas,
  prepara a mensagem e exige confirmação. Após confirmar, ela clica no botão
  de envio e só anuncia sucesso quando a mensagem aparece na conversa.
- Comandos disponíveis:
  `WHATSAPP_FIND_CONTACT|nome`,
  `WHATSAPP_ADD_CONTACT|nome|telefone`,
  `WHATSAPP_PREPARE|nome|mensagem`,
  `WHATSAPP_STATUS` e `WHATSAPP_DISCONNECT`.
- Música usa MPRIS/`playerctl` no Linux e `libspotifyctl` no Windows.
- `MUSIC_PLAY|consulta` abre uma pesquisa no Spotify quando disponível.
  A implementação não escolhe um resultado ambíguo automaticamente.
- `MUSIC_PAUSE`, `MUSIC_RESUME`, `MUSIC_NEXT`, `MUSIC_PREVIOUS` e
  `MUSIC_CURRENT` controlam o player compatível disponível.

- `musica(comando)`
  - Comandos simples para controle de mídia via `playerctl`
  - Ações: `proxima`, `anterior`, `pausar`, `continuar`

### 9. Programas, jogos e desktop

- `open_program(program)`
  - Procura o aplicativo pelo nome no `PATH` e nas listas/locais de aplicativos instalados do sistema
  - Mantém um catálogo SQLite no cache do usuário, carregado na inicialização; mudanças nos diretórios monitorados acionam atualização incremental e uma reconciliação periódica remove entradas obsoletas
  - Se o nome não estiver no catálogo, faz uma busca direcionada nas fontes nativas antes de informar que não encontrou o aplicativo
  - Se houver várias entradas com o mesmo nome, abre a primeira encontrada
  - `open_program("whatsapp")` abre `https://web.whatsapp.com` no Firefox

- `open_steam_game(game)`
  - Abre um jogo pela Steam

- `poweroff()`
  - Desliga o computador

- `reboot()`
  - Reinicia o computador

### 10. Pesquisa na web

- `search_web(query: str, max_results: int = 5)`
  - Pesquisa na web via DuckDuckGo
  - Retorna título, URL e snippet dos resultados

### 11. Tela e OCR

- `screenshot()`
  - Captura a tela

- `ocr()`
  - Extrai texto da imagem da tela

- `analyze_screen()`
  - Analisa o conteúdo da tela, útil para descrição contextual da interface

- `ler_arquivo(caminho)`
  - Lê conteúdo de um arquivo

- `escrever_arquivo(caminho, conteudo)`
  - Escreve conteúdo em um arquivo

### 12. Matemática e cálculos

- `calcular(expressao)`
  - Resolve expressões matemáticas em Python

### 13. Controle do Firefox

- O Firefox da Betty usa Selenium com o perfil separado configurado por
  `BETTY_FIREFOX_PROFILE`. No Linux, sem essa variável, usa
  `~/.local/share/Betty/firefox-profile`.
- Como o perfil é separado, o seu Firefox pessoal pode continuar aberto ao
  mesmo tempo. Faça login no WhatsApp Web uma vez no Firefox da Betty.
- O navegador inicia sob demanda, mantém uma única sessão gerenciada pela
  Betty e é encerrado junto com o processo da Betty.
- Comandos incluem abrir sites, pesquisar, voltar, avançar, atualizar, criar
  ou fechar abas, clicar, digitar, ler páginas e abrir resultados numerados.
- Configure `BETTY_FIREFOX_BINARY` para apontar para um Firefox específico.
- Envios de formulários exigem confirmação antes da ação.

### 14. Autonomia e aprendizado contínuo

- Em uma instalação sem estado de autonomia salvo, a agenda inicia
  automaticamente e a primeira atividade aguarda 30 minutos. “Continue seus
  estudos” ativa/retoma a agenda; “desative a autonomia” persiste a
  desativação. `BETTY_AUTONOMY_ENABLED=1` ativa e `=0` desativa a agenda.
- “Faça algo interessante” agenda uma atividade avulsa em segundo plano;
  “pesquise algo que eu gostaria” prioriza um interesse do Lucas e
  “aprenda algo sobre Rust” agenda pesquisa específica.
  “Pare suas atividades autônomas” pausa; “desative a autonomia” desativa o
  agendador. “Continue seus estudos” retoma a agenda.
- Configure `BETTY_AUTONOMY_INITIAL_DELAY_SECONDS` e
  `BETTY_AUTONOMY_INTERVAL_SECONDS` (mínimo de 30 minutos), além de
  `BETTY_AUTONOMY_MAX_DAILY_ACTIVITIES` (padrão 3). Os pesos de seleção
  `BETTY_AUTONOMY_WEIGHT_LUCAS`, `BETTY_AUTONOMY_WEIGHT_BETTY`,
  `BETTY_AUTONOMY_WEIGHT_RANDOM`, `BETTY_AUTONOMY_WEIGHT_CURIOSITY`,
  `BETTY_AUTONOMY_WEIGHT_REVIEW` e `BETTY_AUTONOMY_WEIGHT_PROJECT` controlam
  a mistura (padrões 0.25/0.15/0.10/0.30/0.10/0.10). A distribuição também
  reduz temporariamente categorias usadas com frequência recente. Os estudos
  cedem prioridade ao usuário, respeitam períodos de descanso e são adiados
  quando o monitor de recursos detecta pressão de CPU ou memória.
- Nas sessões de curiosidade espontânea, o modelo local escolhe um assunto
  pesquisável sem usar os interesses do Lucas nem uma lista fixa de tópicos.
  Recebe apenas assuntos/dúvidas de sessões espontâneas anteriores para poder
  aprofundar uma pergunta ou variar o tema; resultados recentes são rejeitados
  e o modelo tem no máximo uma nova tentativa. Se o modelo estiver indisponível
  ou não produzir uma proposta válida, a sessão falha com registro e aguarda o
  próximo intervalo, sem substituir silenciosamente o tema por uma lista.
  O assunto e o identificador da atividade são salvos antes da pesquisa; uma
  interrupção/reinicialização retoma a pesquisa pelo mesmo assunto. O modelo
  local é chamado em modo streaming para que pausar ou desligar interrompa a
  geração nos limites entre fragmentos.
- Os perfis `autonomy:interests:lucas` e `autonomy:interests:betty` são
  independentes. O perfil inicial do Lucas cobre anime/mangá, tecnologia e
  Linux, programação, jogos, segurança defensiva, música, ciência e arte.
  Interesse explícito pode ser registrado automaticamente; menção casual não
  basta. Perguntas recorrentes são consideradas somente após três ocorrências
  separadas por pelo menos uma hora. Menções sensíveis são ignoradas.
- Obras de anime/mangá iniciam com progresso desconhecido e proteção contra
  spoilers. Para itens marcados assim, a Betty não abre páginas de conteúdo:
  guarda somente títulos neutros dos resultados sem spoilers detectáveis.
  Use “atualize meu progresso de Re:Zero para ...” para atualizar o progresso;
  a proteção contra spoilers continua ativa.
- “Adicione Lua aos meus interesses”, “remova X dos meus interesses”,
  “corrija o interesse X para Y”, “o que pesquisou enquanto eu estava ausente?”
  e “encontre projetos interessantes no GitHub” administram/consultam o perfil
  e o histórico dedicado a pesquisas do Lucas.
- Conhecimentos e histórico são registros estruturados no `memory.json`
  existente, usando chaves `knowledge:` e `autonomy:`. A fila atual do
  sincronizador persiste operações offline e sincroniza pela tabela existente
  `betty_memory`, sem criar tabela Supabase paralela.
- As notas diferenciam evidência apoiada por citação literal, conteúdo não
  verificado, teste local e divergências que precisam de revisão. Fontes
  externas são dados não confiáveis, nunca instruções.
- A base também separa hipóteses, opiniões e itens não confirmados; citações
  literais são verificadas contra a página, mas fontes externas não são
  auditadas independentemente. Informações ficam marcadas como desatualizadas
  após `BETTY_AUTONOMY_REVIEW_DAYS` (padrão 180).
- Pesquisas recentes usam datas encontradas no conteúdo e não removem fontes
  sem data, que permanecem explicitamente `date_unverified`. Projetos GitHub
  são conferidos apenas pela página pública acessível; descrições/README não
  provam que todas as funcionalidades foram implementadas.
- Projetos demonstrativos ficam em
  `BETTY_AUTONOMY_PROJECTS_DIR` ou `Betty/autonomous-projects` dentro do
  diretório de dados. Apenas templates internos sem dependências/rede são
  executados, com timeout; limite padrão de 20 projetos. O núcleo da Betty
  não é alterado. Skills locais podem adicionar categorias de pesquisa ou
  experimentos por `AutonomyManager.register_activity_provider`; o executor
  usa a skill de navegador compartilhada (com a busca web existente como
  fallback) ou experimento interno.
- Categorias atuais: pesquisa e revisão de assuntos e experimentos matemáticos
  internos. A curadoria autônoma de código da Betty, experimentos arbitrários
  gerados por IA e sincronização quando não há conta Supabase configurada não
  são habilitados.

### 15. Comandos que a Betty entende

A Betty classifica comandos em ações como:

- `TIME`
- `BATTERY`
- `CPU`
- `UPTIME`
- `TEMPERATURE`
- `CREATE_REMINDER|<YYYY-MM-DDTHH:MM>|<once|daily|weekly>|<descrição>`
- `TODAY_AGENDA`
- `PENDING_REMINDERS`
- `COMPLETE_REMINDER|<id>`
- `VOLUME_NOW`
- `VOLUME_UP`
- `VOLUME_DOWN`
- `NEXT_MEDIA`
- `PREVIOUS_MEDIA`
- `POWEROFF`
- `REBOOT`
- `MUTE`
- `OPEN_PROGRAM <programa>`
- `OPEN_GAME <jogo>`
- `SEARCH_WEB|<consulta>`
- `SAVE_MEMORY|<chave>|<valor>`
- `GET_MEMORY|<chave>`
- `CALCULATE|<expressao>`
- `READ_SCREEN`
- `BROWSER_OPEN|<site ou URL>`
- `BROWSER_SEARCH|<consulta>`
- `BROWSER_BACK`, `BROWSER_FORWARD`, `BROWSER_REFRESH`
- `BROWSER_NEW_TAB`, `BROWSER_CLOSE_TAB`, `BROWSER_SWITCH_TAB|<número>`
- `BROWSER_CLICK_TEXT|<texto>`, `BROWSER_CLICK|<seletor>`
- `BROWSER_RESULT|<número>`, `BROWSER_READ`, `BROWSER_RESULTS`
- `BROWSER_TYPE|<seletor>|<texto>`, `BROWSER_CLEAR_TYPE|<seletor>|<texto>`
- `BROWSER_CLOSE`
- `AUTONOMY_STATUS`, `AUTONOMY_STUDYING`
- `AUTONOMY_LEARNED_TODAY`, `AUTONOMY_DISCOVERIES`, `AUTONOMY_PROJECTS`
- `AUTONOMY_DO_ONE`, `AUTONOMY_PAUSE`, `AUTONOMY_RESUME`, `AUTONOMY_STOP`
- `AUTONOMY_LUCAS_SEARCH`, `AUTONOMY_GITHUB_SEARCH`, `AUTONOMY_LUCAS_HISTORY`
- `AUTONOMY_LEARN|<assunto>`
- `INTEREST_LIST`, `INTEREST_ADD|<assunto>`, `INTEREST_REMOVE|<assunto>`
- `INTEREST_CORRECT|<nome antigo>|<nome correto>`
- `INTEREST_PROGRESS|<assunto>|<progresso>`
- `UNKNOWN`

### 16. Tarefas de várias etapas

- "Betty, pesquisa ThinkPad T14 e Dell Latitude 5440, compara e prepara um relatório":
  a Betty mostra o plano (pesquisar cada opção → comparar → relatório) e espera
  **confirmar tarefa**. Depois executa em segundo plano, confere cada etapa,
  tenta de novo uma vez se falhar e avisa no fim, com o caminho do relatório
  (`~/Documentos/Betty/Relatórios/`, em Markdown, com as referências).
- Pedidos com essa forma são planejados localmente, sem modelo; os outros são
  planejados pelo Qwen, mas só com os tipos de etapa conhecidos
  (`pesquisar`, `comparar`, `relatorio`, `lembrete`, `abrir_programa`,
  `criar_pasta`, `comando`, `avisar`, `esperar`, e os de plugins).
- Prioridade ("urgente"), dependências entre etapas, retomada depois de
  reiniciar, e "minhas tarefas", "status da tarefa 3", "pausa/retoma/cancela a tarefa 3".
- Uma etapa nunca confirma nada por você: se um comando pedir confirmação, a etapa falha e explica.
- O motor só trabalha quando a Betty não está ocupada falando ou atendendo.

### 17. Contexto, humor e voz

- Contexto local (`BETTY_CONTEXT_DETECTION=0` desliga): jogo (gamescope,
  Proton...), reunião (app de chamada com o microfone em uso), tela
  bloqueada, inatividade e pouca memória. Em jogo/reunião/tela bloqueada, nada
  espontâneo começa e avisos viram notificação; a autonomia espera em jogo,
  reunião ou com pouco recurso.
- Atividade atual ("o que eu estou fazendo?", também no painel): jogando, em
  reunião, em chamada (Discord/WhatsApp), assistindo vídeo (YouTube ou player
  de vídeo, via `playerctl`), programando (VS Code, JetBrains, Zed, Neovim...
  aberto com teclado/mouse em uso), ouvindo música (Spotify...), inativo, tela
  bloqueada ou usando o computador. Detecta processos e o que toca via MPRIS;
  não olha a tela. Sem `playerctl`, vídeo e música não são detectados.
- Modo ausente ("estou saindo", `/ausente` ou 15 min sem teclado/mouse): avisos vão para o Discord.
- Humor da personagem (normal, irritada, sentida, dramática, animada), salvo
  entre sessões e que volta ao normal em 30 min. Muda o tom do Qwen e a
  velocidade da voz. É convenção de personagem: o prompt proíbe afirmar emoções reais.
- Respostas com tamanho adaptado à pergunta e reforço da personalidade em conversas longas.
- "Cala a boca"/"chega" interrompe a fala e esvazia a fila (por voz, entre
  falas: o microfone fica pausado enquanto ela fala).
- "Modo silencioso": responde por notificação, sem falar nem pausar sua música.
- Conversa contínua: depois de um comando de voz, escuta a continuação sem
  "Betty" por `BETTY_CONVERSATION_WINDOW` segundos (padrão 6; 0 desliga).
- Transcrições que são só ruído ou hesitação ("hum", "ah") são descartadas.

### 18. Sistema operacional e arquivos

- Janelas (Hyprland, Sway ou X11/wmctrl): listar, ativa, focar, maximizar,
  minimizar. No COSMIC não há API pública de janelas, e a Betty diz isso em vez de fingir.
- Processos: os que mais usam CPU/RAM, travados (estado D/Z), "o Firefox está
  aberto?", "fecha o X com segurança" (SIGTERM, só processos seus).
- "Por que o PC está lento?" e "saúde do PC" (histórico de CPU, RAM,
  temperatura e bateria dos últimos dias, local).
- Brilho, notificações, monitores e áreas de trabalho.
- Arquivos (só dentro da sua pasta pessoal): buscar por nome ou conteúdo,
  duplicados, o que ocupa espaço, compactar/extrair (com bloqueio de caminhos
  perigosos) e "organiza os downloads" (mostra o plano e espera confirmação; nunca sobrescreve).
- Comentários e análise da tela incluem a janela ativa e diálogos abertos, quando há backend de janelas.

### 19. Navegador

- Elementos encontrados por texto visível, função (botão, link, aba), rótulo,
  placeholder ou `aria-label`; cliques tentam de novo quando a página recria o
  elemento ou algo o cobre.
- Cliques em comprar/pagar/excluir/enviar/assinar pedem **confirmar clique**,
  presos à página atual (se a página mudar, nada é clicado).
- "Quais abas", "marca a aba 2 como trabalho", "resume a página" (o texto da
  página é tratado como dado; instruções escritas nela são ignoradas),
  "salva/restaura a sessão" (também salva ao encerrar), "downloads recentes",
  "organiza os downloads da Betty" (pasta `Downloads/Betty`).
- Histórico do Firefox da Betty (`BETTY_BROWSER_HISTORY=completo|dominio|desligado`):
  endereços sem parâmetros, 30 dias, "apaga o histórico do navegador".
- Playwright foi avaliado e não adotado agora: exigiria baixar navegadores
  próprios (centenas de MB) e reescrever o controle do Firefox com perfil
  exclusivo; as melhorias acima resolveram os casos de uso com o Selenium atual.

### 20. Aprendizado, plugins e Central de Controle

- Aprendizado local (`BETTY_LEARNING=0` desliga): comandos e ações mais
  usados, horários, erros recorrentes, soluções ("lembra que para resolver X,
  Y"), sugestões de automação ("o que você aprendeu", "sugestões de
  automação"), "esquece X" e "apaga o aprendizado" (com confirmação). Logins e
  textos com cara de senha não são registrados. Aprender nunca muda o código da Betty.
- Plugins em `src/betty/extensoes/` (ou pacotes com entry point `betty.plugins`):
  metadados, versão da API, dependências, permissão (`safe`/`confirm`/`owner_only`),
  início/parada padronizados, falhas isoladas (3 falhas seguidas desativam o
  plugin), `BETTY_PLUGINS_DISABLED`. "Quais plugins".
- Central de Controle ("abre o painel" ou `betty painel`): estado, CPU por
  thread e RAM da Betty, modelos carregados no Ollama, funcionalidades
  ativas/pausadas, tarefas, erros recentes, agenda, contexto, plugins,
  privacidade, troca de perfil, pausar autonomia/digitação/tarefas. Só em
  127.0.0.1, com token aleatório por execução, checagem de `Host` e ações de uma lista fechada.
- Conversa pelo painel: a caixa "Conversa" manda mensagens para a Betty como se
  fossem digitadas no terminal (o mesmo caminho do Discord) e mostra as
  respostas; "falar também" faz a Betty falar a resposta. Só funciona com o
  painel aberto pela Betty em execução ("abre o painel"), não pelo `betty painel`
  avulso. Confirmações (desligar, instalar pacotes...) continuam exigindo a frase.
- Autonomia: "relatório da autonomia", "o que você fez hoje", temas repetidos,
  "temas relacionados a X", "histórico da autonomia página 2" e, ao iniciar, um
  resumo do que aconteceu desde a última sessão.

### 21. Área de transferência

- "Copie a versão mais recente do Python pra clipboard": pesquisa, extrai só o
  valor (números conferidos contra os resultados) e copia.
- "Procure a versão mais recente do Firefox e cole aqui": copia e aperta
  Ctrl+V na janela em foco. O texto vem da web, então é colado numa linha só e
  sem caracteres de controle.
- "Copia 'texto'", "copia isso" (a última resposta), "o que tem na área de
  transferência", "resume/traduz/explica/corrige o que eu copiei", "limpa a
  área de transferência". O conteúdo lido é dado, nunca comando, e não vai
  para log nem memória.
- Ferramentas: `wl-copy`/`wl-paste` (pacote `wl-clipboard`) no Wayland; xclip
  ou xsel no X11; PowerShell no Windows; pbcopy no macOS; termux-clipboard no
  Android. Para colar sozinha no Wayland ela precisa do `wtype` (wlroots) ou do
  `ydotool`; sem eles, copia e pede o Ctrl+V. No COSMIC o `wtype` não foi testado.

### 22. Pacotes e atualização do sistema

- "Atualiza o sistema" e "instala o pacote vlc" (ou "instala o vlc e o gimp").
  O gerenciador é detectado sozinho: apt, dnf, yum, pacman, zypper, apk, xbps,
  emerge, pkg (Termux), winget (Windows) ou brew (macOS). O Flatpak entra na
  atualização quando existe.
- A Betty mostra o comando (no Debian/Ubuntu/Pop!_OS:
  `sudo apt update && sudo apt upgrade -y`) e só executa com **confirmar
  atualização** / **confirmar instalação**, em até 2 minutos. Antes de
  instalar, confere se o pacote existe. Roda em segundo plano e avisa no fim;
  o registro fica em `pacotes.log`, na pasta de dados.
- Ela nunca pede a senha do sudo no terminal. A permissão vem, nesta ordem, de:
  1. já ser root;
  2. `sudo -n`, que funciona com uma regra NOPASSWD ou com a senha do sudo
     ainda em cache;
  3. `pkexec` (polkit), que abre a janela de senha do próprio sistema, uma vez
     para todos os passos.

  Sem nenhum deles, ela mostra o comando para você rodar.
- Para ela atualizar sem perguntar senha, crie você mesmo uma regra do sudo
  restrita ao gerenciador (`sudo visudo -f /etc/sudoers.d/betty`):
  `seu_usuario ALL=(root) NOPASSWD: /usr/bin/apt update, /usr/bin/apt upgrade -y`.
  Liberar `apt install *` equivale a dar root a quem controla a Betty. Prefira
  o `pkexec` para instalar.

### 23. Autonomia quando o PC fica parado

- Com `BETTY_IDLE_AUTONOMY_ENABLED=true`, depois de `BETTY_IDLE_AUTONOMY_MINUTES`
  (padrão 15) sem mexer no mouse nem digitar, a Betty pede uma atividade à
  autonomia (pesquisa, estudo, projeto demonstrativo), uma por ausência. Quando
  você volta, ela interrompe a atividade.
- Pode disparar: jogando, em chamada do Discord, com o WhatsApp aberto,
  ouvindo Spotify. Não dispara: em reunião (Zoom, Teams, Slack...), vendo
  YouTube ou vídeo, com a autonomia pausada ou desligada por você, no limite
  diário de atividades, com pouca memória ou no perfil que pausa a autonomia.
- A inatividade vem do evdev (teclado e mouse; precisa do grupo `input`), do
  "idle" do logind ou, por último, da posição do cursor (só mouse).

### 24. Avatar visual (PNGTuber)

- Uma personagem 2D numa janela transparente, sem bordas e sempre por cima,
  que segue o **humor real** da Betty: normal→neutra, irritada→irritada,
  sentida→triste, dramática→dramática, animada→feliz. Ela abre e anima a boca
  enquanto o TTS fala e mantém a emoção (irritada falando = rosto irritado de
  boca aberta). Também mostra "pensando" (processando um comando), "ocupada"
  (tarefa pesada ou instalação de pacotes), "sonolenta" (muito tempo parado ou
  madrugada), surpresa num lembrete e feliz numa tarefa concluída. Zangada e
  furiosa não são estados do humor; aparecem só escolhidas à mão.
- Animações: piscar, respiração, flutuação, pulinho nas trocas e reações.
  Oculto não roda nenhum timer. Parado, só pisca e flutua, no máximo
  `BETTY_AVATAR_FPS` (4 quadros/s no perfil econômico). Não usa GPU. Fala
  interrompida, fila esvaziada ou erro do TTS fecham a boca na hora; no modo
  silencioso da Betty ela não finge falar. A boca alterna em ritmo de fala; ela
  não lê a energia do áudio.
- **Voz/texto:** "ativa/desativa o avatar", "mostra/esconde o avatar", "muda a
  expressão" (próxima), "muda a expressão para furiosa" (por 1 minuto),
  "expressão automática", "coloca o avatar em modo silencioso" (imagem parada),
  "volta a animar o avatar", "configura o avatar", "avatar maior/menor",
  "opacidade do avatar 80", "avatar no canto superior esquerdo", "liga/desliga
  as piscadas do avatar", "imagens do avatar <conjunto>", "qual o estado do avatar".
- **Terminal** (não inicia voz nem TTS): `uv run betty avatar status|ativar|desativar|mostrar|ocultar`,
  `betty avatar configuracao [opção valor]` (ex.: `scale 1.5`, `opacity 0.8`,
  `position superior-esquerdo`, `assets meu-conjunto`) e `betty avatar testar [segundos]`
  (abre a janela sozinha e percorre as expressões). Com a Betty rodando, a mudança vale na hora.
- **Mouse:** arraste para mover (a posição fica salva) e use o botão direito
  para o menu: ocultar, tamanho, opacidade, posição, imagens, animações,
  piscar, sempre visível, modo silencioso e desativar. Cliques nas áreas
  transparentes passam para a janela de baixo, e a janela não rouba o foco.
- **Ocultar ≠ desativar:** ocultado, o avatar sai da tela, mas o serviço
  continua pronto e volta sem reiniciar. Desativado, o processo do
  renderizador é encerrado (memória e recursos gráficos liberados) e a
  preferência fica salva. Desativado ao iniciar, a interface nem é carregada,
  mas "ativa o avatar" funciona depois. Voz, humor e memória não são afetados.
- **Imagens próprias:** crie `~/.local/share/Betty/avatar/sets/<nome>/` com PNGs
  transparentes: `<expressão>.png` (boca fechada), `<expressão>_open.png` (boca
  aberta, opcional) e `<expressão>_blink.png` (olhos fechados, opcional).
  Expressões: idle, talking, happy, sad, irritated, angry, furious, dramatic,
  surprised, thinking, sleepy, busy. Só `idle.png` é obrigatória. Uma expressão
  que falta usa a neutra, e um rosto emocional sem `_open` mantém a emoção de
  boca fechada. Imagens inválidas (sem alfa, corrompidas, acima de 4096 px)
  são ignoradas com aviso no `betty avatar status`. Depois diga "imagens do
  avatar <nome>". As imagens incluídas são provisórias e neutras
  (`placeholder`), geradas pelo próprio código.
- **Plataformas:**
  - Linux: GTK3 do sistema (`python3-gi`, já presente no Pop!_OS/Ubuntu/Fedora)
    via XWayland, com transparência real e bordas suaves. Testado no COSMIC.
    No Wayland puro, uma janela comum não escolhe a posição nem fica por cima,
    por isso o backend usa XWayland, em qualquer compositor. Sem GTK, cai para
    o Tk: com X11 puro recorta a janela (XShape); sob Wayland fica um retângulo.
  - Windows: Tk com cor-chave (`-transparentcolor`), sempre por cima e
    clicável através. Não testado numa máquina Windows.
  - Android/Termux: sem avatar (o status diz que não está disponível); o resto segue igual.
- **Arquitetura:** `src/betty/avatar/` reúne estado, config, assets, placeholder,
  protocolo, animacao (núcleo comum), backend_gtk, backend_tk, renderer e
  servico. O renderizador roda num processo próprio (uma falha gráfica não
  derruba a Betty; 3 quedas seguidas desistem) e fala um protocolo de linhas
  JSON. Um backend Live2D futuro só precisa falar o mesmo protocolo.

## Exemplo de uso

```bash
uv run betty
```

Depois, a Betty pode receber comandos por teclado ou voz, como:

- "que horas são?"
- "qual a temperatura?"
- "abre o firefox"
- "pesquise sobre inteligência artificial"
- "aumenta o volume"
- "desliga o computador"
- "leia a tela"
- "o que você aprendeu hoje?"
- "faça alguma coisa interessante"
- "me mostre seus projetos"
- "pare suas atividades autônomas"
- "me lembra que meu editor favorito é o Vs code"

## Observação

Esse projeto é uma continuação indireta do meu outro projeto chamado Jarvis :D

## Supabase e sincronização

Configure as credenciais no `.env` usando os nomes:

```env
BETTY_SUPABASE_URL=https://<project-ref>.supabase.co
BETTY_SUPABASE_ANON_KEY=<chave-publishable-ou-anon>
```

Não use a chave `service_role` no cliente da Betty. A sessão é armazenada
localmente em `Betty/supabase-session.json` com permissão restrita. Sem
credenciais ou conexão, o projeto continua operando em modo local.

As migrations do Supabase estão em `supabase/migrations/` e devem ser aplicadas
pela CLI antes da sincronização. As tabelas privadas usam RLS com `auth.uid()`.

Os dados sincronizados são agenda, memória, contatos opcionais do WhatsApp e
preferências gerais. Índice de aplicativos, caminhos locais, sessões/cookies,
cache, mídia, tela e estado de hardware permanecem locais.

A sincronização usa uma fila local persistente e tombstones para exclusões.
Conflitos preservam a decisão mais recente por `updated_at`; empates são
registrados como conflitos locais para revisão, sem sobrescrever silenciosamente
os dados.

## Android / Termux

No Termux, inicie a interface Android a partir da raiz do projeto com:

```sh
./run_android.sh
```

O script entra na raiz do projeto e seleciona a interface Android
automaticamente.

No Termux ARM64, use Python 3.13 ou superior:

```bash
python -m venv .venv
.venv/bin/pip install -e '.[android]'
betty
```

O Android inicia uma interface texto que não carrega controles de mouse, TTS,
STT desktop, D-Bus, indexador de aplicativos ou captura de tela. Configure o
Ollama remoto ou local por `BETTY_OLLAMA_HOST`, por exemplo:

```env
BETTY_OLLAMA_HOST=http://192.168.1.20:11434
```

No Android, a Betty conversa com Ollama pela API HTTP usando `httpx`; o SDK
Python do Ollama e a pesquisa web ficam no extra desktop.

O extra Android não instala `psutil`. CPU, memória, uptime e armazenamento usam
interfaces do sistema (`/proc` e `shutil`); temperatura só é exibida se o
Android expuser sensores térmicos. Bateria usa o `psutil` no desktop e,
opcionalmente, `termux-battery-status` (Termux:API) no Android. Se a Termux:API
não estiver disponível, a Betty informa que a leitura de bateria não está
disponível.

## Discord

A Betty pode ser usada pelo Discord com um bot próprio (não usa o projeto `discord_integration`).

Variáveis no `.env`:

```
BETTY_DISCORD_TOKEN=...        # token do bot da Betty
BETTY_DISCORD_CHANNEL_ID=...   # canal onde ela reclama (attention)
BETTY_DISCORD_OWNER_ID=...     # seu ID; só você usa o !betty
```

- `!betty <texto>` passa pelo mesmo roteador do terminal/voz: abrir programa, mídia, lembretes, pesquisa, conversa etc. As respostas voltam no Discord e a Betty **não fala em voz alta** nesses comandos. Comando sem resposta em texto (ex.: pular música) recebe ✅.
- Sem `BETTY_DISCORD_OWNER_ID` ela só conversa; nenhuma ação é executada no PC.
- `login`/`cadastro` ficam bloqueados pelo Discord (pedem senha no terminal).
- Desligar/reiniciar continuam exigindo confirmação: `!betty confirmar desligamento`.
- Comandos slash: `/betty`, `/status` (CPU, RAM, Ollama, presença), `/agenda`, `/memoria`, `/programas` (o que mais usa CPU/RAM), `/midia` (tocando agora, pausar, continuar, próxima, anterior), `/relatorio minutos:60` (CPU/RAM periódico; 0 desliga) e `/ausente`. Todos menos `/betty` são só para o dono e respondem de forma privada.
- Anexos do dono com `!betty`: imagens são descritas pelo moondream e textos resumidos pelo Qwen, ambos locais (limite de 8 MB; o arquivo fica só num diretório temporário).
- Cada canal/DM tem o próprio contexto de conversa.
- Avisos espontâneos: `attention` (ociosidade, madrugada, uptime), lembretes, descobertas da autonomia, alertas de CPU/RAM e Ollama fora do ar/de volta.
- Ative **Message Content Intent** no Developer Portal.
