# Estado do projeto Betty

Última atualização: 2026-12-18 (rodada 2).

## Rodada 2: o que falta do roteiro, otimização e divisão do main.py

### main.py dividido
- `main.py` caiu de 2263 para cerca de 620 linhas. Ficaram o estado da sessão, o laço e o `_processar_comando`.
- `commands/`: um módulo por área (sistema, agenda, mídia, WhatsApp, conversa, autonomia, navegador, confirmações, sessão, conta, sistema operacional, tarefas, voz, memória). Cada um tem tabelas `ACTIONS`/`PREFIXES` e `handle_text`, no lugar da cadeia de `if/elif`.
- `servicos.py`: serviços de fundo, preparação e encerramento.
- O `main` continua como fachada: os módulos leem estado e funções dele na hora da chamada, então os testes antigos com `patch.object(main, ...)` seguem valendo.
- `betty <subcomando>` agora entra por `cli.entry` e não importa o `main` (que carrega TTS/STT e a thread de áudio): `betty doctor --rapido` leva ~0,8 s.

### Itens novos
- **Motor de tarefas** (`tarefas.py`).
  - Etapas com dependências, prioridade, verificação de cada resultado, uma nova tentativa, retomada depois de reiniciar, pausar/retomar/cancelar.
  - Plano local para "pesquisa A e B, compara e prepara um relatório"; nos outros casos o Qwen planeja, restrito aos tipos conhecidos.
  - Relatório Markdown com os resumos, a comparação e as referências.
  - Uma etapa nunca confirma ação sensível.
- **Aprendizado** (`aprendizado.py`): uso por horário, ações frequentes, erros recorrentes, soluções, sugestões de automação, esquecer/zerar. Não grava login nem texto com cara de senha. Não muda código.
- **Plugins** (`plugins.py`, `extensoes/pomodoro.py`):
  - API versionada, dependências, permissões, início/parada padronizados, carregamento por módulo.
  - Falhas isoladas: 3 seguidas desativam o plugin.
  - Plugin `confirm` sem `matches()` é recusado.
- **Central de Controle** (`painel.py`, `betty painel`, "abre o painel"): só 127.0.0.1, token por execução, checagem de Host, POST só com cabeçalho e ações de uma lista fechada.
- **Contexto** (`contexto.py`):
  - Detecta jogo, reunião (app de chamada + microfone em uso), tela bloqueada, inatividade e pouca memória.
  - Modo ausente, em que os avisos vão para o Discord.
  - A autonomia espera em jogo, reunião ou com pouco recurso.
- **Diagnóstico** (`diagnostics/snapshot.py`, `betty doctor --reparar --relatorio --rapido`):
  - Integridade dos módulos, configuração (pelo catálogo central), serviços supervisionados (`registry.service_states`) e tarefas órfãs.
  - Relatório reproduzível sem segredos e comparação com a última inicialização saudável.
- **Memória v3**:
  - Tipo `procedural`.
  - Entidades e relações (pessoa, projeto, lugar) ligadas às memórias, com ligação automática ("meu irmão Pedro", "projeto Atlas").
  - Recuperação pelas entidades citadas e expiração configurável por tipo.
  - Grafo e preferências no backup; migração v2→v3 testada.
- **Voz e personalidade**:
  - Humor da personagem persistente, que volta ao normal sozinho e muda o prompt e a velocidade da voz. O prompt proíbe afirmar emoções reais.
  - Tamanho de resposta adaptativo e reforço de personalidade em conversa longa.
  - Interromper a fala, modo silencioso, conversa contínua sem palavra de ativação (janela configurável), filtro de ruído/hesitação.
  - Memória de conversa só com palavras-chave.
- **Navegador**:
  - Busca de elementos por função e texto, cliques com nova tentativa.
  - Confirmação de cliques perigosos, presa à página.
  - Abas por tarefa, resumo da página com fonte (texto da página tratado como dado).
  - Sessão salva e restaurada, pasta de downloads própria e organizador.
  - Histórico com privacidade (`completo`/`dominio`/`desligado`, sem parâmetros de URL, 30 dias).
  - Playwright avaliado e não adotado (motivo no README).
- **Discord**: `/programas`, `/midia`, `/relatorio`, `/ausente`; análise local de anexos do dono (imagem → moondream, texto → Qwen, limite de 8 MB, arquivo temporário).
- **Sistema operacional e arquivos** (`sistema_operacional.py`, `arquivos.py`):
  - Processos, travados, fechar com segurança (só os seus) e janelas onde há backend. No COSMIC a Betty diz que não há API, em vez de fingir.
  - Brilho, notificações, monitores, saúde do PC com histórico, "por que está lento".
  - Arquivos só na home, nunca sobrescreve; extração protegida contra caminhos perigosos.
  - A análise de tela recebe a janela ativa e os diálogos abertos.
- **Autonomia**: relatório, temas repetidos, relacionados, histórico paginado, resumo desde a última sessão.
- **Configuração centralizada** (`configuracao.py`, `betty config`): catálogo de todas as `BETTY_*`. Um teste falha se o código usar uma variável fora do catálogo.
- **`betty docs`**: gera `docs/referencia.md` a partir do código.
- **`betty atualizar`**: fetch, mostra os commits, só aplica `pull --ff-only` + `uv sync` com confirmação; recusa árvore suja ou histórico divergente.

### Correções encontradas no caminho
- `conta.py` checava o monitor de recursos em `globals()` errado.
- "Aumenta o brilho em 10" definia o valor absoluto.
- `betty doctor` avisava à toa com `BETTY_PROFILE` vazio.
- "Finalizar compra" não era clique sensível (só "comprar" era).
- A etapa `comando` só protegia 3 das confirmações pendentes.
- **Testes antigos gravavam valores falsos em `~/.local/share/Betty`** (`betty.log`, `resource-monitor.log`, `sync.sqlite3`). Agora `tests/test_0_isolamento.py` isola a suíte inteira; os dados reais ficaram intactos depois de rodá-la, conferido.
- Imports mortos removidos (sync, supabase, resource_monitor, browser, application_index).

## Testes (rodada 2, 2026-12-18)

| Execução | Resultado |
|---|---|
| Suíte completa com PortAudio | 362 testes OK |
| Sem PortAudio | 362 testes OK |
| Sem servidor de áudio (como o CI) | 362 testes OK |
| Fumaça pelo `main` (frases reais, modelo simulado) | ajuda, tarefas, memória/relações, humor, plugins, abas, histórico, autonomia, janelas, processos, pomodoro e modo ausente respondem certo |
| Tarefa ponta a ponta (web e Qwen simulados) | 4/4 etapas, verificada, relatório com resumos, comparação e referências |
| `betty painel` real em loopback | 403 sem token e com Host falso; 403 em POST só com token na URL; 400 em ação desconhecida; estado OK |
| `betty doctor` | 20 verificações, 0 falhas; avisos: geckodriver, evdev (falta relogar após entrar no grupo `input`), LanguageTool e dicionário |

Não testado com hardware/serviços reais nesta rodada: microfone e fala (interrupção, conversa contínua), Firefox real (busca por função, sessão, downloads), Discord real (comandos novos e anexos), backends de janela (Hyprland/Sway/wmctrl), detecção de jogo/reunião numa sessão real. A lógica de todos tem testes com simulação.

## Rodada 1


### Atividade e digitação sem depender de WM/DE
- `skills/input_activity.py`: lê teclado e mouse de `/dev/input` (evdev) em Python puro, sem dependência compilada. Guarda só o horário da última atividade. Exige que o usuário esteja no grupo `input`.
- `skills/mouse_activity.py`: backends em ordem evdev → `IdleSinceHint` do logind → `hyprctl` → `pyautogui` (Windows). A interface `mouse_active_within()` não mudou.
- `skills/facial_check.py`: bloqueio por `loginctl lock-session`, com `hyprlock` como fallback.
- `skills/typing/` (substitui o `spelling.py` com AT-SPI, que foi removido):
  - `keymap.py`: ABNT2/US com teclas mortas; o layout é detectado do COSMIC ou do `localectl`.
  - `buffer.py`: monta o texto em memória.
  - `password.py`: heurística de quarentena de senhas.
  - `languagetool.py`: cliente do LanguageTool, só em loopback.
  - `monitor.py`: junta tudo. Analisa depois de uma pausa na digitação, nunca tecla a tecla.
  - Desligado por padrão (`BETTY_TYPING_MONITOR=1` ou o perfil `completa` liga).
  - Pausa automática com tela bloqueada, programas de senha ou apps listados em `BETTY_TYPING_BLOCKED_APPS`. Também pausa por voz ou pelo gerenciador.
  - O texto digitado nunca vira comando.

### Base
- `skills/registry.py`: `@skill` com permissões (`safe`/`confirm`/`owner_only`), `run_safely` e `safe_thread`, que reinicia serviços que caírem, com backoff.
- `main.py`: uma exceção num comando é registrada no log e respondida, sem derrubar o laço. Todos os serviços de fundo agora são supervisionados.
- `memory_store.py`: memória v2 em SQLite.
  - Tipos episódica, semântica, preferência e projeto.
  - Recuperação por relevância, com as memórias entrando no prompt da conversa.
  - Contradições: o valor novo supera o antigo, que fica no histórico.
  - Expiração de 90 dias para memórias episódicas e consolidação de duplicatas.
  - Migrações versionadas; o `memory.json` é importado uma vez, sem ser apagado.
- `health.py` + `cli.py`: `betty doctor`, `backup`, `restore` e `memoria`.

### Discord
- Comandos slash `/betty`, `/status`, `/agenda` e `/memoria`. Os três últimos são só para o dono e respondem de forma privada.
- Contexto de conversa separado por canal.
- Avisos espontâneos: lembretes, descobertas da autonomia, alertas de recursos e Ollama fora do ar ou de volta.

### Auditoria de consumo e gerenciamento de recursos
O relatório completo está em `docs/auditoria-consumo.md`.
- `diagnostics/`: `betty profile scenarios|live|bench`.
  - Mede CPU por thread, RAM/PSS, threads e despertares, com o Ollama separado.
  - Proteção automática: para com temperatura alta, throttling, RAM baixa ou swap crescendo.
- `features.py`:
  - Perfis `padrao` (o padrão, igual ao comportamento anterior), `economica`, `equilibrada`, `completa` e `auto`.
  - Ativar, desativar, intervalo, execução automática, pausa com motivo e exceções por perfil.
  - `heavy_task` impede duas tarefas pesadas ao mesmo tempo.
  - Pela linha de comando com `betty skills` e `betty perfil`, ou por voz.
- Otimizações aplicadas, todas sem desativar funcionalidades:
  - OpenCV com 1 thread na detecção facial: cerca de 7x menos CPU (medido).
  - Detecção facial pulada enquanto há teclado/mouse ativo e mais lenta com a tela bloqueada.
  - Laço principal: de 10 para 2 despertares por segundo (medido).
  - A autonomia fecha o Firefox que ela mesma abriu.
  - O moondream é descarregado antes de o Qwen voltar.
  - Comentários da tela adiados com usuário ausente, RAM baixa ou Betty ocupada.
  - O monitor de digitação ocioso não chama mais `loginctl` nem varre o `/proc`.
  - `BETTY_OLLAMA_KEEP_ALIVE`, com 1 min no perfil econômico.

## Testes (2026-12-18)

| Execução | Resultado |
|---|---|
| Suíte completa no HEAD anterior (fe223e7, worktree limpo) | 157 testes, **4 erros** |
| Suíte completa com as mudanças | 238 testes, os **mesmos 4 erros**, 8 pulados |
| Os 4 módulos com erro + integração, com áudio e câmera simulados | 32 testes OK (1 pulado: OpenCV simulado) |
| `test_facial_check` com OpenCV real (`opencv-python-headless`) | 6 testes OK |

Os 4 erros eram de ambiente e já existiam: 3 por falta da PortAudio (`test_main_confirmation`, `test_main_shutdown`, `test_stt_pause`) e 1 por falta do OpenCV (`test_facial_check`).

### Correção do CI
- O workflow instala `libportaudio2` e os extras leves que os testes importam (OpenCV headless, SciPy, pandas, bibliotecas do clima).
- O runner não tem servidor de áudio, e `import sounddevice` falhava mesmo com a PortAudio instalada. Agora o `stt.py` usa um substituto que lança `PortAudioError` ao ser usado. Assim a Betty também abre sem áudio, com o microfone desativado.
- Resultado local: 259 testes OK em três cenários (sem PortAudio, com PortAudio e sem servidor de áudio como no CI, e com áudio real).

## Privacidade do monitor de digitação: limites conhecidos
- A quarentena é uma heurística, não uma garantia: frases-senha de palavras comuns passam por ela.
- A Betty não grava o texto digitado. Mesmo assim, ele fica na RAM do processo até o coletor de lixo liberar (pode ir para o swap), aparece na notificação de correção (o histórico de notificações do ambiente gráfico pode guardar) e é enviado ao LanguageTool local.

## Pendências
- Validar com hardware real o que a rodada 2 só testou com simulação (lista acima).
- Relogar a sessão para o evdev funcionar (o usuário já entrou no grupo `input`).
- COSMIC: controle de janelas depende de uma API pública que ainda não existe.
- Medir no Inspiron 7580 com `betty profile live` (Ollama, Parakeet, Kokoro e MX150 não foram medidos).
- Decisões do usuário:
  - perfil para o Inspiron;
  - descarregar os modelos de voz quando ociosos;
  - limites de threads do PyTorch/OpenBLAS;
  - desativar de vez a detecção facial ou os comentários da tela.
- O `_processar_comando` usa as tabelas de `commands/`, mas ainda não o `@skill` do registro (permissões por skill).
- `memory.json` e `.cache.sqlite` continuam versionados no repositório (já era assim). O `memory.json` contém dados pessoais.
