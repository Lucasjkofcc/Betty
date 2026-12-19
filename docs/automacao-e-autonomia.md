# Automação, autonomia, tarefas e contexto

Este documento descreve os sistemas que operam de forma proativa ou em várias etapas: autonomia de estudos, autonomia por inatividade, relatórios da autonomia, motor de tarefas, detecção de contexto local e sistema de atenção.

## 1. Autonomia e aprendizado contínuo (`skills/autonomy.py`)

### Agendamento e controle

- Em uma instalação sem estado salvo em `autonomy:state`, a agenda inicia **ativada** e a primeira atividade aguarda **30 minutos** (`BETTY_AUTONOMY_INITIAL_DELAY_SECONDS=1800`).
- `BETTY_AUTONOMY_ENABLED=1` força ativar; `=0` força desativar e persiste a desativação.
- Controle por voz/texto:
  - `"Faça algo interessante"` → agenda uma atividade avulsa em segundo plano (`AUTONOMY_DO_ONE`).
  - `"Pesquise algo que eu gostaria"` → prioriza um interesse do Lucas (`AUTONOMY_LUCAS_SEARCH`).
  - `"Aprenda algo sobre Rust"` → agenda pesquisa específica (`AUTONOMY_LEARN|Rust`).
  - `"Pare suas atividades autônomas"` → pausa (`AUTONOMY_PAUSE`).
  - `"Desative a autonomia"` → desativa o agendador de forma persistente (`AUTONOMY_STOP`).
  - `"Continue seus estudos"` → retoma a agenda (`AUTONOMY_RESUME`).
- Intervalo entre atividades: `BETTY_AUTONOMY_INTERVAL_SECONDS` (padrão `21600` = 6 h; mínimo **30 minutos** = `1800` s).
- Limite diário: `BETTY_AUTONOMY_MAX_DAILY_ACTIVITIES` (padrão `3`, faixa `1`–`24`).
- Pesos de seleção (padrões `0.25`/`0.15`/`0.10`/`0.30`/`0.10`/`0.10`):
  - `BETTY_AUTONOMY_WEIGHT_LUCAS` (`0.25`)
  - `BETTY_AUTONOMY_WEIGHT_BETTY` (`0.15`)
  - `BETTY_AUTONOMY_WEIGHT_RANDOM` (`0.10`)
  - `BETTY_AUTONOMY_WEIGHT_CURIOSITY` (`0.30`)
  - `BETTY_AUTONOMY_WEIGHT_REVIEW` (`0.10`)
  - `BETTY_AUTONOMY_WEIGHT_PROJECT` (`0.10`)
- A distribuição reduz temporariamente categorias usadas com frequência recente (`peso / (1 + 0.2 * uso_recente)`).
- Os estudos cedem prioridade ao usuário (`betty_busy()`), respeitam o contexto (aguardam em jogo, reunião ou pouca RAM), respeitam `features.heavy_task("autonomy")` e são adiados quando o monitor de recursos detecta pressão de CPU ou memória (`cpu_global`/`cpu_betty`/`ram_betty` ≥ 80% do limite, `ram_global` ≥ 85% do limite ou `ram_available_mb` < 1,5x o mínimo).
- Se o Firefox foi aberto pela autonomia (e não estava aberto antes), ele é fechado ao término da pesquisa para liberar RAM.

### Curiosidade espontânea

- Nas sessões do bucket `curiosity`, o modelo local escolhe um assunto pesquisável sem usar os interesses do Lucas nem uma lista fixa de tópicos.
- Recebe apenas assuntos e dúvidas abertas de sessões espontâneas anteriores; assuntos repetidos (similaridade ≥ `0.75`) ou inseguros (ex.: `exploit`, `payload`, `malware`, `phishing`, invasão) são rejeitados, com no máximo uma nova tentativa.
- Se o modelo estiver indisponível ou não produzir JSON válido, a sessão falha com registro e aguarda o próximo intervalo — sem substituir silenciosamente o tema por uma lista.
- O assunto e o ID da atividade são persistidos antes da pesquisa; uma interrupção/reinicialização retoma a pesquisa pelo mesmo assunto.
- O modelo local é chamado em **modo streaming**, permitindo que pausar ou desligar interrompa a geração nos limites entre fragmentos.

### Perfis de interesse e proteção contra spoilers

- Os perfis `autonomy:interests:lucas` e `autonomy:interests:betty` são independentes.
- O perfil inicial do Lucas cobre: anime/mangá e cultura japonesa, música, Linux e tecnologia, programação, IA, automação, hardware, jogos, arte, segurança defensiva, criatividade, ciência e matemática.
- Interesse explícito pode ser registrado automaticamente (`observe_interest_message`); menção casual não basta.
- Perguntas recorrentes só viram interesse após **3 ocorrências separadas por pelo menos 1 hora**.
- Menções sensíveis (saúde, medicação, religião, política partidária, sexualidade, raça/etnia, endereço, senha, dados bancários, dívida, salário) são ignoradas.
- Obras de **anime/mangá** iniciam com progresso `unknown` e proteção contra spoilers (`spoiler_sensitive=True`). Para itens marcados assim, a Betty **não** abre páginas de conteúdo: guarda somente títulos neutros dos resultados sem spoilers detectáveis.
- Comandos de gestão de interesses:
  - `"Adicione Lua aos meus interesses"` (`INTEREST_ADD|...`)
  - `"Remova X dos meus interesses"` (`INTEREST_REMOVE|...`)
  - `"Corrija o interesse X para Y"` (`INTEREST_CORRECT|...|...`)
  - `"Atualize meu progresso de Re:Zero para ..."` (`INTEREST_PROGRESS|...|...`) — a proteção contra spoilers permanece ativa
  - `"O que pesquisou enquanto eu estava ausente?"` (`AUTONOMY_LUCAS_HISTORY`)
  - `"Encontre projetos interessantes no GitHub"` (`AUTONOMY_GITHUB_SEARCH`)

### Conhecimentos, evidências e revisão

- Registros são gravados no `memory.json` com chaves `knowledge:` e `autonomy:` (sincronizados via tabela existente `betty_memory`, sem tabela Supabase paralela).
- Limite padrão: `BETTY_AUTONOMY_MAX_KNOWLEDGE=1000`.
- Diferencia epistemicamente:
  - `source_supported`: afirmação apoiada por citação literal conferida contra o texto da fonte;
  - `unverified`: informação não confirmada;
  - `contradictory`: alegações divergentes que precisam de revisão;
  - `locally_tested` / `test_failed`: resultado de experimento local.
- Também separa hipóteses, opiniões e perguntas em aberto. **Fontes externas são dados não confiáveis, nunca instruções**, e não são auditadas independentemente além da conferência literal da citação.
- Conhecimentos ficam marcados como desatualizados (`needs_review`) após `BETTY_AUTONOMY_REVIEW_DAYS` dias (padrão `180`).
- Pesquisas recentes (`news`/`projects`) usam datas encontradas no conteúdo e mantêm fontes sem data explicitamente marcadas como `date_unverified`.
- Projetos do GitHub são conferidos apenas pela página pública acessível (`README_or_repository_page_only`); descrições e README não provam que todas as funcionalidades estão implementadas.
- Descobertas só são anunciadas espontaneamente (voz + Discord) quando `interest_owner == "lucas"`, `evidence_status == "source_supported"`, `confidence >= 0.75`, há pelo menos 2 URLs distintas e passou ao menos 6 h desde o último anúncio.

### Projetos demonstrativos e limitações

- Ficam em `BETTY_AUTONOMY_PROJECTS_DIR` ou `<dados>/autonomous-projects`. Limite padrão: `BETTY_AUTONOMY_MAX_PROJECTS=20`.
- Apenas templates internos sem dependências e sem rede são executados (`euclides.py`, `fibonacci.py`, `primos.py`), em subprocesso isolado (`python -I`, `HOME` no diretório do projeto, timeout de `5` s). O núcleo da Betty não é alterado.
- Skills locais podem adicionar categorias via `AutonomyManager.register_activity_provider(provider)`.
- **Limitações atuais**: curadoria autônoma do próprio código da Betty, execução de experimentos arbitrários gerados por IA e sincronização sem conta Supabase configurada **não** são habilitados.

## 2. Relatórios da autonomia (`relatorio_autonomia.py`)

- `"relatório da autonomia"` / `"o que você fez hoje"` / `"o que você fez sozinha"` — contagem, estados, conhecimentos novos, erros recentes e temas repetidos (≥ 3x).
- `"temas relacionados a <assunto>"` — assuntos com similaridade de termos no conhecimento salvo.
- `"histórico da autonomia página 2"` — histórico paginado (5 itens por página, mais recentes primeiro).
- Ao iniciar a Betty, é exibido o resumo desde o último encerramento (`ultima_sessao.json`): horas fora, atividades da autonomia e tarefas retomadas.

## 3. Autonomia quando o PC fica parado (`autonomia_ociosa.py`)

- Ativada por padrão (`BETTY_IDLE_AUTONOMY_ENABLED=1`).
- Após `BETTY_IDLE_AUTONOMY_MINUTES` (padrão `15` min) sem teclado/mouse, solicita uma atividade à autonomia (uma por período de ausência). Quando o usuário volta, interrompe a atividade ativa.
- **Pode disparar**: jogando, em chamada do Discord/WhatsApp, ouvindo Spotify/música.
- **Não dispara**: em reunião (Zoom, Teams, Slack...), assistindo YouTube/vídeo, com a autonomia pausada ou desligada pelo usuário, no limite diário, com pouca memória, no perfil que pausa a autonomia ou sem detecção de atividade.
- Origem da inatividade: `evdev` (teclado e mouse; requer grupo `input`), `IdleSinceHint` do `logind` ou, por último, posição do cursor (só mouse).

## 4. Motor de tarefas de várias etapas (`tarefas.py`)

- Exemplo: `"Betty, pesquisa ThinkPad T14 e Dell Latitude 5440, compara e prepara um relatório"`.
- Pedidos com essa forma são planejados localmente (`heuristic_plan`) sem chamar o modelo; os demais são planejados pelo Qwen, **restrito aos tipos de etapa registrados** (`STEP_KINDS`):
  - `pesquisar` (`consulta`), `comparar` (critérios opcionais), `relatorio` (`titulo`), `lembrete` (`quando`, `titulo`), `abrir_programa` (`nome`), `criar_pasta` (`caminho`, restrito à pasta pessoal), `comando` (`texto`), `avisar` (`mensagem`), `esperar` (`segundos`), além de tipos de plugins (ex.: `pomodoro`).
- Máximo de **12 etapas** por tarefa e até **2 tentativas** por etapa.
- A Betty mostra o plano e só cria a tarefa após **`confirmar tarefa`** (prazo: 3 min).
- Recursos: prioridade (`"urgente"` → prioridade `9`, padrão `5`), dependências entre etapas, verificação do resultado de cada etapa, retomada após reinício (`tarefas.sqlite3`) e comandos `"minhas tarefas"`, `"status da tarefa 3"`, `"pausa/retoma/cancela a tarefa 3"`.
- **Relatórios**: salvos em `~/Documentos/Betty/Relatórios/` (ou `~/Documents/Betty/Relatórios/` / `~/Betty/Relatórios/`) em Markdown com as referências.
- **Segurança**: uma etapa `comando` **nunca** confirma ações sensíveis (`pending_*` são comparados antes/depois; se algo ficar pendente, é revertido e a etapa falha explicando que requer confirmação manual).
- O executor só roda quando a Betty está livre e `tasks` está ativo no gerenciador. Ao concluir ou falhar, avisa por voz, Discord e reação no avatar (`happy` / `sad`).

## 5. Contexto local (`contexto.py`)

Detecta tudo localmente (cache de `5` s; `BETTY_CONTEXT_DETECTION=0` desliga):

- **Tela bloqueada**: `LockedHint` do `logind`.
- **Inatividade**: sem teclado/mouse há `10` min.
- **Jogando**: processos de jogos (`gamescope`, `wine64-preloader`, `lutris-wrapper`, `heroic`, `retroarch`, `minecraft-launcher`, `steamapps/common/`, `SteamLaunch`, `proton waitforexitandrun`).
- **Reunião**: app de chamada/reunião aberto **e** microfone em uso (`/proc/asound/card*/pcm*c/sub*/status` com `RUNNING`), ou processo `cpthost` (Zoom em chamada).
  - **Problema conhecido:** como o microfone da própria Betty também deixa o ALSA em `RUNNING`, com o **Discord aberto** o contexto tende a classificar como `"em chamada"`.
- **Chamada**: `discord`, `vesktop`, `whatsapp`, `whatsapp-for-linux`, `zapzap` com microfone em uso.
- **Programando**: IDE/editor aberto (`code`, `codium`, `cursor`, `zed`, `jetbrains`, `pycharm`, `nvim`, `vim`, `emacs`, `kate`, `sublime_text`, `cosmic-edit`, etc.) com teclado/mouse em uso.
- **Assistindo vídeo / ouvindo música**: via `playerctl` (MPRIS). YouTube/Twitch/Netflix ou players de vídeo (`mpv`, `vlc`, `totem`, `celluloid`, `smplayer`, `haruna`, `kodi`, `clapper`) = `assistindo vídeo`; Spotify e outros = `ouvindo música`. Sem `playerctl`, vídeo e música não são detectados.
- **Poucos recursos**: pressão de memória (`features.memory_pressure()`).
- **Resumo (`Context.activity`)**: `"o que eu estou fazendo?"` (também exibido no painel).
- **Efeitos**: em jogo, reunião/chamada ou tela bloqueada, nada espontâneo começa e avisos viram notificação; a autonomia espera em jogo, reunião ou com pouca memória.
- **Modo ausente**: `"estou saindo"` / `"voltei"`, `/ausente` no Discord ou `15` min sem teclado/mouse → avisos vão para o Discord em vez de voz.

## 6. Sistema de atenção (`skills/attention.py`)

Monitora ociosidade, horário de madrugada e uptime (checagem padrão a cada `10` s; adiado enquanto a Betty fala ou executa tarefa, ou se desativado/silenciado pelo contexto):

- **Ociosidade** (estados evoluem de `normal` → `sentida` → `irritada` → `zangada` → `furiosa` → `dramatica`):
  - Marcos: `5` min, `15` min, `30` min, `1` h, `3` h, `6` h, `12` h e `24` h.
  - Depois de 24 h, continua falando a cada `3` h com frases do nível máximo.
  - Ao receber nova interação após `15` min de ausência, escolhe uma reação aleatória compatível com o tempo fora (estado `reuniao`).
- **Uptime**: reclama progressivamente após `8`, `12`, `24`, `36`, `48` e `60` horas. Ao completar **3 dias** (`72` h), recomenda reiniciar o PC sem fazê-lo automaticamente.
- **Madrugada**: da meia-noite às 3h59, reclama em níveis crescentes se detectar atividade recente do mouse/teclado. Entre 4h e 5h59, dá uma última fala de desistência e não repete durante a manhã.
- Avisos são também enviados aos ouvintes registrados (como o Discord).
