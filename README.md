# Betty

Assistente virtual em Python para controle de sistema, voz, pesquisa, automação e interação com IA local via Ollama.

## Requisitos

- Python 3.14+
- uv
- Ollama
- Modelos instalados no Ollama:
  - `qwen2.5:3b`
  - `moondream:latest`

## Estrutura principal

- `src/betty/main.py` — orquestração principal da assistente
- `src/betty/qwen.py` — roteamento de comandos e respostas com Ollama
- `src/betty/memory.py` — memória persistente em JSON
- `src/betty/skills/` — funções de sistema, voz, mídia, tela e automação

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
  - Exige persistência do limite, usa histerese e intervalo de recuperação antes de novo alerta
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
- Monitor de mouse (`skills/mouse_activity.py`)
  - `monitor_mouse_activity()` consulta a posição do cursor via `hyprctl`
  - `mouse_active_within()` considera o PC ativo se o mouse se moveu nos últimos 5 minutos
- Corretor ortográfico (`skills/spelling.py`)
  - Monitora campos de texto editáveis expostos pelo AT-SPI, em sessões Wayland e X11
  - Verifica português brasileiro com um servidor LanguageTool local (`http://127.0.0.1:8081`)
  - Exibe uma notificação discreta com comentário da Betty e ações para aceitar ou ignorar a correção
  - Só altera o campo se o texto continuar igual ao que foi verificado; campos sem suporte de acessibilidade e campos de senha são ignorados
  - O servidor LanguageTool precisa estar instalado e em execução localmente. A URL pode ser alterada com `BETTY_LANGUAGETOOL_URL`, mas deve continuar apontando para um IP loopback (`127.0.0.1` ou `::1`); texto digitado não é enviado a serviços remotos
  - A captura depende de o aplicativo expor texto editável pelo AT-SPI e de a acessibilidade estar habilitada no ambiente gráfico. Em alguns desktops, é necessário habilitar a acessibilidade nas configurações do sistema; a cobertura pode variar entre aplicativos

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
- A integração usa Chrome, Chromium ou Edge no Linux/Windows por DevTools
  Protocol. Ela não usa API oficial paga, não salva senha e não contorna login.
- O WhatsApp Web precisa estar autenticado no perfil usado pela Betty.
  Configure `BETTY_WHATSAPP_BROWSER` com o executável do navegador ou
  `BETTY_WHATSAPP_PROFILE` com o diretório de perfil, se necessário.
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

### 13. Comandos que a Betty entende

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
- `UNKNOWN`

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