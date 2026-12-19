# Estado do projeto Betty

Última atualização: 2026-12-18.

## Implementado nesta rodada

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
- Fases 4–6 do roteiro: sistema operacional/COSMIC, navegador e planejador, tela, voz e personalidade.
- Medir no Inspiron 7580 com `betty profile live` (Ollama, Parakeet, Kokoro e MX150 não foram medidos).
- Decisões do usuário:
  - perfil para o Inspiron;
  - descarregar os modelos de voz quando ociosos;
  - limites de threads do PyTorch/OpenBLAS;
  - desativar de vez a detecção facial ou os comentários da tela.
- O `_processar_comando` ainda não usa o registro de skills.
- `memory.json` e `.cache.sqlite` continuam versionados no repositório (já era assim). O `memory.json` contém dados pessoais.
