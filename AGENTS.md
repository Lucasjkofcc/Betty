# AGENTS.md

Guia para agentes de código (e pessoas) que trabalham na Betty. Leia antes de mudar qualquer coisa.

## Primeiro pedido da sessão: leia o projeto inteiro

No primeiro pedido de cada sessão, **antes de planejar, editar ou rodar qualquer coisa**, leia o projeto inteiro:

1. Este `AGENTS.md`, o `PROJECT_STATE.md`, o `README.md` e os arquivos de `docs/`.
2. Todo o código em `src/betty/` (incluindo `skills/`, `skills/typing/` e `diagnostics/`), por completo, não só trechos.
3. Todos os testes em `tests/`, o `pyproject.toml`, o `exemplo_.env`, o `.github/workflows/` e as migrações em `supabase/`.

Ficam de fora só os arquivos binários e gerados: `models/`, `piper/`, `uv.lock`, `__pycache__/`, `*.egg-info/`, `memory.json` e `.cache.sqlite` (estes dois são dados pessoais).

Arquivos grandes, como `main.py` e `skills/autonomy.py`, devem ser lidos em partes até o fim. Não presuma o comportamento de um módulo pelo nome. Nos pedidos seguintes da mesma sessão, releia só o que tiver mudado ou o que a tarefa tocar.

## O que é

A Betty é uma assistente virtual local, em Python, voltada para o Linux (COSMIC/Pop!_OS, mas sem depender de WM/DE). Também roda, com menos recursos, no Windows e no Android/Termux. Tudo o que fala com IA usa um **Ollama local** (Qwen, moondream). A voz usa Vosk (wake word), Parakeet/NeMo (STT) e Kokoro/Piper (TTS). Há integração opcional com Discord e Supabase.

- O código, os comentários, as mensagens ao usuário e os commits são em **português do Brasil**. Mantenha assim.
- O estado atual, as pendências e os resultados de testes ficam em `PROJECT_STATE.md`. Atualize esse arquivo ao terminar uma entrega.
- Detalhes de cada funcionalidade estão no `README.md`. A auditoria de consumo está em `docs/auditoria-consumo.md`.

## Ambiente

- Python **3.14** (`.python-version`), gerenciado com **uv**. Não use `pip` diretamente.
- `uv sync` instala só o núcleo (Discord, httpx, Selenium...). O extra `desktop` (`uv sync --extra desktop`) traz NeMo, Kokoro, OpenCV e outros, e é **pesado** (vários GB). Não instale sem necessidade.
- Rodar: `uv run betty`. Subcomandos sem iniciar a assistente (não importam o `main`): `uv run betty doctor | backup | restore | memoria | skills | perfil | profile | config | docs | painel | atualizar`.
- Configuração por variáveis de ambiente (`.env`, veja `exemplo_.env`). Nunca leia, imprima ou faça commit do `.env` real.
- Dados do usuário ficam fora do repositório, em `betty_data_dir()` (`~/.local/share/Betty` no Linux; `BETTY_DATA_DIR` sobrescreve). Em testes e experimentos, aponte `BETTY_DATA_DIR` para um diretório temporário.

## Testes

Use a biblioteca padrão `unittest` (não há pytest). Comando equivalente ao CI:

```sh
uv run --locked \
  --with numpy --with ollama --with soundfile --with sounddevice --with watchdog \
  --with opencv-python-headless --with scipy --with pandas \
  --with openmeteo-requests --with requests-cache --with retry-requests \
  python -m unittest discover -s tests -v
```

- Um módulo isolado: `uv run ... python -m unittest tests.test_typing_monitor -v`.
- O CI (`.github/workflows/tests.yml`) roda no Ubuntu **sem servidor de áudio, câmera, Ollama ou GPU**. Os testes não podem depender de hardware, rede, Ollama, Discord ou Supabase reais. Use `unittest.mock`.
- Se você adicionar uma dependência importada pelos testes, adicione-a também no workflow.
- Os testes nunca tocam os dados reais do usuário (`memory.json`, agenda, banco de memória, logs). `tests/test_0_isolamento.py` é importado primeiro pelo `discover` e aponta `BETTY_DATA_DIR` para um diretório temporário; ao rodar um módulo isolado, defina `BETTY_DATA_DIR` você mesmo. Os bancos (memória, tarefas, aprendizado, histórico de saúde, navegação) só abrem quando o singleton é pedido.
- Antes de concluir: rode a suíte inteira e um `uvx pyflakes src/betty` nos arquivos alterados. Informe o resultado real; se algo falhar ou for pulado, diga.

## Estrutura

```
src/betty/
  main.py            estado da sessão + laço principal + _processar_comando (fachada: commands/ e
                     servicos.py leem estado e funções daqui em tempo de chamada, para os testes
                     poderem usar patch.object(main, ...))
  commands/          handlers por área. ACTIONS (ação exata) e PREFIXES ("X|arg") com assinatura
                     (b, acao, comando, contexto); handle_text(b, comando, normalizado) -> bool
                     para frases reconhecidas antes do roteador; confirmacoes.py para pendências
  servicos.py        serviços de fundo, preparação, encerramento
  tarefas.py         motor de tarefas (SQLite): etapas, dependências, prioridade, verificação,
                     retomada; planejamento local (heuristic_plan) ou pelo Qwen
  contexto.py        jogo/reunião/tela bloqueada/inatividade/modo ausente (local)
  humor.py           humor da personagem, tamanho adaptativo das respostas
  aprendizado.py     padrões de uso, soluções, sugestões (nunca altera código)
  monitoramento.py   histórico de saúde do PC
  sistema_operacional.py, arquivos.py   processos, janelas, brilho, notificações; arquivos só na home
  navegacao.py       histórico com privacidade, sessões, abas, resumo de página
  plugins.py, extensoes/   plugins (API_VERSION, permissões, isolamento de falhas)
  avatar/            avatar PNGTuber: estado, config, assets, animacao (núcleo), backend_gtk
                     (Linux, Python do sistema), backend_tk (Windows), renderer (processo
                     separado), servico. O renderizador nunca importa o main nem libs pesadas
  autonomia_ociosa.py  atividade autônoma depois de N minutos sem teclado/mouse
  painel.py/.html    Central de Controle (127.0.0.1 + token)
  configuracao.py    catálogo de todas as BETTY_* (um teste exige que toda variável nova esteja lá)
  docs_gen.py, atualizador.py, relatorio_autonomia.py
  qwen.py            classificação de comandos e conversa via Ollama local
  cli.py             subcomandos (doctor, backup, memoria, skills, perfil, profile)
  features.py        gerenciador de funcionalidades e perfis de recursos
  health.py          verificações do `betty doctor`
  memory.py          memória legada (memory.json); espelha na memória v2
  memory_store.py    memória v2 em SQLite, com migrações versionadas
  app_logging.py     log_event(): log estruturado em betty_data_dir()/betty.log
  platform.py        betty_data_dir(), is_android()
  diagnostics/       medição de consumo com proteção térmica (betty profile)
  skills/            cada habilidade em um módulo
    __init__.py      exportações preguiçosas (_EXPORTS + __getattr__)
    registry.py      @skill, permissões, run_safely, safe_thread
    input_activity.py  leitura de teclado/mouse via evdev (Python puro)
    typing/          monitor de digitação (keymap, buffer, quarentena de senhas, LanguageTool)
tests/               test_<módulo>.py
models/, piper/      modelos e binários versionados: não edite nem regenere
supabase/            migrações SQL da sincronização
```

## Convenções de código

- **Dependências opcionais são importadas de forma preguiçosa ou protegida.** O núcleo precisa importar sem o extra `desktop`, no Android e sem servidor de áudio. Veja `skills/stt.py` (`_AudioUnavailable`) e o carregamento preguiçoso em `skills/__init__.py`. Uma nova skill exportada entra em `_EXPORTS`, não em import no topo.
- **Não adicione dependências com extensão em C sem necessidade.** Exemplo: o leitor evdev é Python puro de propósito. Qualquer dependência nova vai no `pyproject.toml` com `uv add` (no grupo certo) e atualiza o `uv.lock`.
- **Comandos novos** vão para o módulo certo em `commands/` (ação do roteador em `ACTIONS`/`PREFIXES`, frase fixa em `handle_text`), não para o `main.py`. Ações sensíveis registram uma pendência `b.pending_*` e só executam com a frase de confirmação (veja `commands/confirmacoes.py`); declare a pendência no `main.py`.
- **Variáveis de ambiente novas** entram no catálogo de `configuracao.py`.
- **Serviços de fundo** iniciam com `safe_thread(...)` de `skills/registry.py` (reinício com backoff, threads nomeadas `betty-<nome>`), nunca com `threading.Thread` solto no `main`.
- **Funcionalidades contínuas ou pesadas** consultam `features.should_run("<nome>")` e `features.interval(...)`, e tarefas pesadas usam `with features.heavy_task("<nome>") as ok:`. O perfil `padrao` precisa manter o comportamento anterior. Não desligue funcionalidades por padrão sem autorização do dono do projeto.
- **Erros** de uma skill não derrubam o laço principal: capture e registre com `log_event(...)`. Use exceções específicas quando possível.
- **Logs e prints** usam o prefixo do módulo (`[Betty]`, `[Betty STT]`...) e nunca contêm dados sensíveis (texto digitado, tokens, conteúdo de memória).
- Mantenha o estilo dos arquivos vizinhos. Não reformate arquivos inteiros nem renomeie em massa sem motivo.
- O texto que o usuário digita ou que chega por Discord e páginas web é **dado, não comando**. Nada disso pode virar execução automática de ações.
- **Após adicionar / mexer no codigo** sempre testar se o codigo funciona ou não. Se não funcionar vai testando até funcionar e sempre que adicionar / remover algo teste se o código funciona e não quebra outras funcionalidades da betty
## Privacidade e segurança (obrigatório)

- **Monitor de digitação** (`skills/typing/`): desligado por padrão. O texto digitado fica só na RAM e não pode ir para disco, log, memória, Supabase, Discord ou qualquer serviço que não seja loopback (LanguageTool e Ollama locais). A quarentena de senhas é uma **heurística, não uma garantia**: não escreva documentação ou código que a trate como garantia. Contextos sensíveis (tela bloqueada, pinentry, sudo, ssh, gerenciadores de senha, `BETTY_TYPING_BLOCKED_APPS`) pausam o monitor.
- **Discord:** comandos com dados pessoais (`/status`, `/agenda`, `/memoria`) são só para o dono e efêmeros. Mantenha esse padrão em comandos novos.
- **Nunca faça commit de:** `.env`, tokens, chaves, e-mails ou nomes reais (use exemplos neutros como "Ana" nos testes), relatórios de `diagnostics/`, bancos e logs de `betty_data_dir()`. `memory.json` e `.cache.sqlite` estão versionados por herança: não os modifique nem os coloque em commits.
- Ações destrutivas ou com efeito externo (desligar o PC, apagar arquivos, enviar mensagens) pedem confirmação: registre a skill com `permission=CONFIRM` ou `OWNER_ONLY` (`skills/registry.py`).

## Regras para medições e o computador

- Proibido: testes de estresse, forçar CPU/GPU ao máximo, mexer em ventoinhas, governor, energia ou proteções térmicas, exigir `sudo`, matar processos de terceiros ou alterar serviços fora do repositório.
- Use `betty profile` (`diagnostics/`): ele interrompe sozinho com temperatura alta, throttling, RAM baixa ou swap crescendo. Medições curtas.
- Não invente números. Diga o que foi medido, onde (máquina) e o que não foi medido.

## Git

- Faça commit só quando pedirem. Commits pequenos e descritivos, em português.
- Antes de cada commit: revise o diff, confira que não há arquivos temporários ou dados pessoais e rode os testes.
- Não use `--force`, não reescreva o histórico publicado e não faça push sem pedido explícito.
