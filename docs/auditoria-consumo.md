# Auditoria de consumo da Betty — 2026-12-18

> **Onde foi medido:** desktop Ryzen 5 5500 (12 threads), GTX 1080, 15,5 GiB de RAM,
> COSMIC. **Não** é o Inspiron 7580. Neste PC não estão instalados o Ollama nem as
> dependências de desktop (PortAudio, Vosk, NeMo/Parakeet, Kokoro) e não há câmera.
> O que não pôde ser medido está marcado como **não medido**. Números de
> referência que não vieram de medição estão marcados como **referência pública**.
>
> Para medir no Inspiron com tudo rodando: `betty profile live` (com a Betty aberta),
> `betty profile scenarios --perfis` e `betty profile bench`.

## 1. Inventário

| # | Funcionalidade | Onde | Como roda | Frequência |
|---|---|---|---|---|
| 1 | Laço principal (filas de comando) | `main.py` `run()`/`main()` | contínuo | antes 10x/s, agora acorda por evento (≤2x/s ocioso) |
| 2 | Entrada de texto | `_read_text_commands` | thread bloqueada em `input()` | por evento |
| 3 | Palavra de ativação (Vosk) | `skills/stt.py` | microfone aberto o tempo todo | contínuo (blocos de áudio) |
| 4 | Transcrição (Parakeet/NeMo) | `skills/stt.py` `get_model()` | carrega no 1º comando e fica na RAM | sob demanda |
| 5 | Fala (Kokoro ou Piper) | `skills/tts.py` | thread geradora + fila | sob demanda; modelo fica na RAM |
| 6 | Detecção facial (YuNet + câmera) | `skills/facial_check.py` | contínuo | 5 detecções/s |
| 7 | Comentários periódicos da tela (grim + moondream) | `main.monitor_screen`, `skills/tela.py` | thread | a cada 10–30 min |
| 8 | Leitura de tela/OCR (tesseract) | `skills/tela.py` | sob demanda | — |
| 9 | Attention (ociosidade, madrugada, uptime) | `skills/attention.py` | thread | 10 s |
| 10 | Atividade de teclado/mouse (evdev) | `skills/input_activity.py`, `mouse_activity.py` | 1 thread de leitura + 1 de consulta | por evento / 2 s |
| 11 | Monitor de digitação | `skills/typing/monitor.py` | thread | 0,3 s digitando, 1 s ocioso |
| 12 | Sugestões ao digitar (Qwen) | idem | sob demanda | no máx. 1 a cada 15 min |
| 13 | Lembretes | `skills/agenda.py` | thread (lê `agenda.json`) | 15 s |
| 14 | Bateria | `main.monitor` | thread | 40 s (não existe mais sem bateria) |
| 15 | Proteção de recursos (psutil) | `resource_monitor.py` | thread | 5 s |
| 16 | Aviso de Ollama fora do ar | `main._monitor_ollama_health` | thread | 60 s |
| 17 | Autonomia (pesquisas) | `skills/autonomy.py` | thread agendadora | a cada 6 h, até 3/dia, só ocioso |
| 18 | Índice de aplicativos | `skills/application_index.py` | watchdog (inotify) + rescan | por evento / 24 h |
| 19 | Sincronização Supabase | `sync_service.py` | thread | 60 s |
| 20 | Discord | `skills/discordia.py` | thread asyncio + websocket | por evento |
| 21 | Navegador (Selenium + Firefox) | `skills/browser.py` | sob demanda | — |
| 22 | WhatsApp, música, mídia, programas | `skills/whatsapp.py`, `media.py`, `program.py` | sob demanda | — |
| 23 | Memória (JSON + SQLite v2) | `memory.py`, `memory_store.py` | sob demanda | — |
| 24 | Ollama gerenciado | `ollama_shutdown.py` | processo externo `ollama serve` | contínuo |
| 25 | Qwen (roteamento/conversa) | `qwen.py` | por comando; fica 5 min na RAM | sob demanda |
| 26 | Supervisores de thread | `skills/registry.safe_thread` | mesma thread do serviço | — |

## 2. Consumo medido

CPU em % de **um** núcleo. A resolução é de 0,07% (1 tick de 10 ms em 15 s), então
valores ≤0,13% são ruído de medição. RSS em MiB. Os processos são isolados e usam
dados temporários.

| Cenário | CPU % | RSS | Threads | Despertares/s |
|---|---|---|---|---|
| A. mínimo (laço antigo, 0,1 s) | 0,05 | 48 | 14 | **10,0** |
| A. mínimo (laço novo, 0,5 s) | 0,00 | 40 | 14 | **2,0** |
| B. todos os serviços leves de fundo | 0,07 | 62 | 41 | 11,4 |
| + attention | ≤0,13 | +2 | +1 | 0 |
| + lembretes | ≤0,13 | +1 | +1 | 0 |
| + atividade de teclado/mouse | ≤0,13 | +1 | +1 | +1,2 |
| + monitor de digitação | ≤0,13 | +8 | 0 | 0 |
| + índice de aplicativos | ≤0,13 | +15 | **+21** (inotify) | +2,9 |
| + proteção de recursos | ≤0,13 | +2 | +1 | +0,2 |
| + aviso do Ollama | ≤0,13 | +10 | +1 | 0 |
| + bateria | ≤0,13 | +2 | +1 | 0 |
| + memória SQLite | ≤0,13 | +3 | 0 | 0 |
| + discord.py (só importar) | ≤0,13 | +30 | 0 | 0 |

Microbenchmarks (regime estável, processos separados, 2 rodadas):

| Componente | Medido |
|---|---|
| YuNet 320x240, pool padrão do OpenCV (12 threads) | 27–31 ms de CPU por detecção → **13–15%** de um núcleo a 5/s; +33 MiB |
| YuNet 320x240, **1 thread** | **4,2 ms** por detecção → **2,1%** a 5/s, 0,4% a 1/s; latência ~4 ms |
| Vosk (palavra de ativação), áudio sintético | **1,8%** contínuo; +93 MiB; carga em 0,24 s |
| Firefox headless, about:blank, perfil temporário | 271–305 MiB PSS (só o processo principal: piso); 1,8% ocioso |

Não medido (sem a dependência ou sem o hardware): Ollama/Qwen, moondream, Parakeet,
Kokoro, captura da câmera (V4L2), grim/tesseract, conexão real do Discord,
sincronização real do Supabase, GPU do MX150.

Referências públicas (não são medições): qwen2.5:3b Q4_K_M ≈ 1,9 GB e moondream ≈ 1,7 GB
(downloads no Ollama). Os números dos modelos de voz são aritmética sobre a
contagem de parâmetros: Parakeet-TDT 0,6B ≈ 2,4 GB de pesos em fp32; Kokoro-82M
≈ 0,33 GB em fp32. Nos dois, somam-se o runtime do PyTorch e, no Parakeet, o do NeMo.

## 3. Comparação dos cenários

- **A → B:** todos os serviços leves juntos custam +22 MiB e CPU no ruído de medição. Nenhum deles pesa.
- **C:** o custo incremental de cada serviço leve fica abaixo da resolução de CPU. Em memória, os maiores são discord.py (+30 MiB), o índice de aplicativos (+15 MiB e 21 threads ociosas) e o urllib do aviso do Ollama (+10 MiB).
- **D (perfis):** neste PC os perfis econômico, equilibrado e completo deram o mesmo resultado (62 MiB). A diferença entre eles está justamente no que não roda aqui: câmera, Ollama e voz. Só o `betty profile scenarios --perfis` e o `live` no Inspiron mostram a diferença real.
- **Conclusão:** o consumo da Betty vem de 4 coisas: detecção facial (CPU contínua), modelos de IA na RAM (Qwen, moondream, Parakeet, Kokoro), Firefox e microfone. O resto é desprezível.

## 4. Combinações problemáticas

| Combinação | Evidência | Situação |
|---|---|---|
| moondream + Qwen | `tela.py` parava o moondream com `Popen` assíncrono e o Qwen era chamado logo em seguida para comentar a tela: os dois modelos ficavam carregados juntos (~3,6 GB, referência pública) | **corrigido:** espera o `ollama stop` terminar |
| Tela/autonomia/sugestões usando o Ollama ao mesmo tempo | não havia trava comum | **corrigido:** `features.heavy_task`, só uma tarefa pesada por vez |
| Navegador + autonomia | a autonomia abria o Firefox e não fechava (≥271 MiB residentes) | **corrigido:** fecha se não estava aberto antes |
| Parakeet + Kokoro + Qwen residentes | os três ficam na RAM depois do primeiro uso (≈2,4 + 0,33 GB de pesos + PyTorch + ~1,9 GB, referências públicas) | **sua decisão** (descarregar depois de um tempo ocioso aumenta a latência) |
| Ollama + reconhecimento facial | recursos diferentes (RAM do modelo × CPU); com 1 thread, o facial custa ~2% | sem conflito relevante |
| Indexador + monitoramento de arquivos | um único watchdog (inotify), sem duplicação; custa 21 threads ociosas | aceitável |
| STT + TTS | já coordenados: o microfone fecha enquanto a Betty fala | ok |
| Discord + autonomia | comandos remotos passam pelo mesmo `_command_lock` e interrompem a autonomia | ok |
| Contexto + digitação | um só leitor evdev compartilhado; a digitação só olha `/proc` quando você digitou há pouco | ok (otimizado) |
| Monitor de digitação ocioso | antes: `loginctl` + varredura do `/proc` a cada 2 s, mesmo sem ninguém digitando | **corrigido** |

## 5. Vale a pena desativar (com sua autorização)

- **Detecção facial** em máquinas sem câmera ou quando o bloqueio automático não importa. Mesmo otimizada, mantém a câmera ligada.
- **Comentários periódicos da tela:** cada execução carrega o moondream (~1,7 GB, referência pública) por alguns segundos.
- **Voz**, se você usar mais texto ou Discord: o Parakeet é o maior consumidor de RAM depois do primeiro comando.

Nada disso foi desativado: só o perfil escolhido por você muda isso.

## 6. Sob demanda (em vez de contínuo)

- Leitura da tela (já é), navegador (já é, agora também depois da autonomia), OCR (já é).
- Comentários da tela: agora só rodam com usuário presente, RAM livre e Ollama desocupado.
- Autonomia: só com PC ocioso e recursos livres (já era assim). O perfil equilibrado passa para a cada 12 h.
- Sugestões ao digitar: no máximo uma a cada 15 min, só com texto longo, Ollama livre e RAM disponível.

## 7. Configurações

`betty perfil <nome>` (ou "Betty, usa o perfil equilibrado"). O padrão continua
`padrao`, que mantém o comportamento anterior.

| Funcionalidade | Econômica | Equilibrada | Completa |
|---|---|---|---|
| Detecção facial | desligada | 2/s | 5/s |
| Comentários da tela | desligado | ~45 min | ~20 min |
| Voz | desligada | ligada | ligada |
| Monitor de digitação | desligado | conforme `.env` | ligado |
| Sugestões ao digitar | desligadas | desligadas | 1/15 min |
| Autonomia | desligada | 12 h | 6 h |
| Sincronização | 5 min | 2 min | 1 min |
| Aviso do Ollama | 5 min | 2 min | 1 min |
| Attention / lembretes / recursos | 30 s / 30 s / 10 s | 15 s / 15 s / 5 s | 10 s / 15 s / 5 s |
| Qwen na RAM após resposta | 1 min | 5 min | 5 min |

`auto` escolhe pelo hardware: menos de 7,5 GiB ou até 4 threads → econômica; menos
de 14 GiB ou até 8 threads → equilibrada (é o caso do Inspiron); acima disso → completa.

## 8. Gerenciamento implementado

- `betty skills` lista estado, intervalo, classificação e motivo de cada funcionalidade.
- `betty skills pausar <nome> [minutos] [--motivo …]`, `retomar`, `ativar`, `desativar`, `intervalo <nome> <s>`, `auto <nome> on|off`, `motivo <nome>` e `padrao <nome>`. Use `--perfil` para criar uma exceção só para aquele perfil.
- Por voz ou texto: "pausa a detecção facial por 30 minutos", "retoma a autonomia", "por que a detecção facial está pausada?", "status das funcionalidades", "usa o perfil econômico".
- Consumo aproximado: `betty profile live` mede a Betty em execução com CPU por thread (cada serviço tem nome próprio de thread) e o Ollama separado.
- As mudanças feitas por `betty skills` em outro terminal valem na hora para a Betty aberta. A exceção são Discord e voz, que precisam reiniciar.
- Uma falha no gerenciador nunca desliga funcionalidades: em caso de erro, vale o comportamento antigo.

## 9. Limitações

- As medições não foram feitas no Inspiron. Pelos números que conheço, o núcleo do i5-8265U é mais lento que o do Ryzen 5 5500, então os percentuais de CPU devem ser maiores lá. Não há como converter com precisão: meça com `betty profile`.
- A resolução de CPU é de 0,07% numa janela de 15 s. Os serviços leves ficaram abaixo disso.
- Os benchmarks não incluem o driver da câmera nem fala real no Vosk.
- O Firefox foi medido em about:blank e só no processo principal.
- Ollama, Parakeet, Kokoro e GPU não foram medidos (não estão instalados aqui).
- O Ryzen não expõe contadores de throttling. No Intel, a proteção usa `thermal_throttle`.
- A proteção dos testes para tudo em ≥80°C, em +15°C confirmado em duas leituras, com menos de 12% de RAM livre ou com swap crescendo mais de 256 MiB. A primeira rodada foi interrompida por um pico isolado do Tctl, que motivou a exigência de duas leituras.

## 10. Recomendações para o Inspiron 7580

1. Rode `betty doctor` e depois `betty profile live --segundos 60` com a Betty aberta, em uso normal. Isso mostra o consumo real de cada thread e do Ollama.
2. Perfil **equilibrada** (ou `auto`, que escolhe a mesma coisa): detecção facial a 2/s, tela a cada ~45 min e autonomia a cada 12 h.
3. Com 9,4 GiB, evite ter Qwen, Parakeet, Kokoro e Firefox carregados ao mesmo tempo. Se `profile live` mostrar swap, considere `BETTY_OLLAMA_KEEP_ALIVE=1m` ou o perfil econômico. Medir o descarregamento dos modelos de voz depois de um tempo ocioso é o próximo passo, e precisa da sua decisão.
4. MX150 (2 GB): o Ollama pode colocar parte do Qwen na GPU, mas Qwen e moondream não cabem juntos. Isso não foi medido.
5. Não mexer em governor, ventoinhas ou proteções térmicas: nada disso é necessário.
