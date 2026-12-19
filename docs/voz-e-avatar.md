# Voz, áudio, humor e avatar PNGTuber

Este documento cobre síntese de voz (TTS), reconhecimento de voz e wake word (STT), humor da personagem e o avatar visual PNGTuber.

## 1. Síntese de voz (TTS)

Implementada em `src/betty/skills/tts.py`, com proxy preguiçoso em `tts_proxy.py` e estado compartilhado em `tts_state.py`.

- **Motor atual**: **Kokoro** (`hexgrad/Kokoro-82M`, `lang_code="p"`, voz `pf_dora`, `SAMPLE_RATE = 24000`, em CPU), carregado apenas na primeira fala.
  - **Observação sobre Piper:** embora o rótulo de `features.py` e documentos antigos mencionem "Kokoro/Piper" e exista uma pasta `piper/` versionada no repositório, o código atual de `tts.py` usa apenas Kokoro (o parâmetro `model_path` existe somente por compatibilidade com chamadas antigas).
- **Funções**:
  - `speak(text, model_path=None, output_path="output.wav")` — limpa o texto e enfileira na `audio_queue`.
  - `clean_text(text)` — remove códigos ANSI e caracteres de controle.
  - `split_sentences(text)` — divide o texto preservando pontuação (`.`, `!`, `?`, `,`, `...`, `…`).
  - `silence(seconds)` — gera pausas naturais entre frases (`,` 0,15 s; `.` 0,45 s; `!`/`?` 0,50 s; `...`/`…` 0,80 s).
  - `generate_audio_chunks(text)` — gera os trechos de áudio com a velocidade do humor atual (`humor.get_mood().voice_speed()`).
  - `play_audio(file_path)` — reproduz arquivo WAV (`sounddevice` no Windows; `aplay -q` no Linux).
  - `play_audio_stream(audio_chunks)` — no Linux, inicia a reprodução via `aplay` (`S16_LE`, mono, 24 kHz) após pré-buffer de 0,4 s e gera os trechos seguintes em paralelo (`betty-tts-generator`), reduzindo a espera inicial e o uso de memória. O `stderr` do `aplay` é descartado para evitar mensagens `"underrun!!!"` no terminal (os engasgos ainda podem ocorrer sob carga de CPU).
  - `audio_worker()` — thread consumidora da fila de áudio; pausa e retoma mídia temporariamente (`pausar_temporario` / `retomar_temporario`), atualiza `is_speaking` e notifica ouvintes (`tts_state.notify_speech`) no início, fim, interrupção ou erro.
  - `stop_speaking()` — interrompe a fala atual, encerra o processo de reprodução e esvazia a fila.

> **Observação:** o `README.md` anterior citava `generate_audio(text)`, mas a função atual em `skills/tts.py` chama-se `generate_audio_chunks(text)`.

### Controles de fala e modo silencioso

- `"Cala a boca"`, `"para de falar"`, `"chega"`, `"silêncio"` — interrompem a fala e esvaziam a fila. **Limitação:** por voz isso só funciona entre falas, pois o microfone fica pausado enquanto a Betty fala (para não ouvir a si mesma); por texto ou Discord funciona a qualquer momento.
- `"Modo silencioso"` / `"sai do modo silencioso"` — responde por notificação do sistema e no terminal, sem falar nem pausar sua música.

## 2. Reconhecimento de voz (STT) e Wake Word

Implementado em `src/betty/skills/stt.py`.

### Instalação e áudio

```bash
uv sync --extra desktop
uv run --extra desktop betty
```

- **Linux**: requer PortAudio (`sudo apt install libportaudio2`) e acesso ao microfone.
- **Windows**: habilite o acesso ao microfone nas configurações de privacidade.
- **Seleção de microfone**: defina `BETTY_INPUT_DEVICE` com uma parte do nome do dispositivo (ex.: `G06-BT` no `run.bat`).
- **Sem servidor de áudio ou sem PortAudio**: `stt.py` usa o substituto `_AudioUnavailable`, permitindo que a Betty inicie normalmente com o microfone desativado.

### Fluxo de escuta e modelos

- **`listen_for_command(stop_event=None, should_pause=None)`**: monitora o microfone localmente com **Vosk** (`models/vosk-model-small-pt-0.3`, ou `BETTY_VOSK_MODEL`), restringindo a gramática de ativação a `["betty", "beti", "bete", "[unk]"]`.
- **Parâmetros de captura**: taxa `16000` Hz, bloco `1600` amostras (0,1 s), espera inicial de até **`4` s** pelo início do comando, duração máxima de **`10` s**, encerramento após **`0,8` s** de silêncio e limiar VAD RMS `120`.
- **Parakeet (NeMo)**: só transcreve após a detecção da palavra de ativação. Usa `nvidia/parakeet-tdt-0.6b-v3` em CPU por padrão (configurável por `BETTY_PARAKEET_MODEL`). O modelo é baixado na primeira execução e requer pelo menos **2 GB de RAM**.
- **Limpeza e ruído**:
  - A transcrição alternativa `"Batch"` (além de `"betty"`, `"beti"`, `"bety"`, `"bete"`) para a ativação é descartada por `_remove_wake_word()`.
  - Respostas curtas como `"hora"`, `"horas"`, `"horário"` são tratadas diretamente como `TIME`.
  - Transcrições que são apenas ruído ou hesitação (`"hum"`, `"ah"`, `"eh"`, `"uh"`, ou menos de 3 caracteres úteis) são descartadas por `is_noise()`.
- **`listen(filename="input.wav", duration=5, fs=16000)`**: grava uma entrada curta e transcreve em português com Parakeet.
- **`listen_followup(window=6.0, ...)` — conversa contínua**: após um comando de voz, escuta uma continuação **sem** dizer `"Betty"` por `BETTY_CONVERSATION_WINDOW` segundos (padrão `6`; `0` desliga). Também desligada no modo silencioso. Comandos: `"conversa contínua ligada/desligada"`.
- Diga `"Betty, pare"` ou `"Betty, desativar"` para interromper a escuta por voz sem desativar a entrada de texto. `Ctrl+C` encerra o processo.

## 3. Humor da personagem (`src/betty/humor.py`)

- **Estados**: `normal`, `irritada`, `sentida`, `dramatica`, `animada`.
- **Gatilhos simples**: agradecimento/elogio → `animada`; ofensa → `sentida`; ignorada pela atenção → `irritada`; mesmo pedido repetido 3 vezes → `dramatica`.
- **Persistência e decaimento**: salvo em `<dados>/humor.json`; volta automaticamente a `normal` após **30 minutos** (`DECAY_SECONDS = 1800`).
- **Efeitos**:
  - Entra no prompt do Qwen (`prompt_hint`) e altera a velocidade da voz no TTS: `normal` `1.0`, `irritada` `1.08`, `sentida` `0.93`, `dramatica` `0.95`, `animada` `1.05`.
  - Notifica ouvintes registrados (como o avatar PNGTuber) sempre que o humor muda.
- **Limitação explícita**: é uma convenção de personagem. O prompt proíbe afirmar ter emoções humanas reais.
- **Respostas adaptativas**: `response_budget()` ajusta o tamanho máximo da resposta (`90`, `220` ou `420` tokens) conforme a pergunta, e `persona_reminder()` reforça a personalidade quando o histórico passa de 8 linhas.

## 4. Avatar visual (PNGTuber)

Implementado em `src/betty/avatar/` (11 módulos). Uma personagem 2D numa janela transparente, sem bordas e sempre por cima, que reflete o **estado real** da Betty (nunca adivinhado do texto).

### Mapeamento de estado e expressões

- **Humor real → expressão**: `normal`→`idle`, `irritada`→`irritated`, `sentida`→`sad`, `dramatica`→`dramatic`, `animada`→`happy`.
- **Outros estados automáticos**: `thinking` (processando comando), `busy` (tarefa pesada ou pacotes), `sleepy` (20 min inativo, ou 5 min entre 1h e 5h59), reação `surprised` (lembrete) e `happy` (tarefa concluída).
- **Fala**: enquanto o TTS fala, abre e anima a boca mantendo a emoção (irritada falando = rosto irritado de boca aberta). Fala interrompida, fila esvaziada ou erro do TTS fecham a boca imediatamente. No modo silencioso da Betty ela não finge falar. A boca alterna em ritmo de fala; ela **não** lê a energia do áudio.
- **Prioridade**: escolha manual (por 60 s) > reação > pensando > ocupada > humor > sono > neutra.
- **Expressões manuais extras**: `angry` (zangada) e `furious` (furiosa) não são estados do humor; aparecem só escolhidas à mão.

### Animações e consumo

- Piscar, respiração (1,2 px / 4 s), flutuação (3 px / 6,5 s), pulinho nas trocas/reações.
- **Oculto não roda nenhum timer.**
- Parado, só pisca e flutua, respeitando `BETTY_AVATAR_FPS` (padrão `12`; máximo **`4` quadros/s** no perfil `economica`). Não usa GPU.
- **Medição real** (Ryzen 5 5500, 15,5 GiB, COSMIC, renderizador GTK3, 8 s por estado — [../PROJECT_STATE.md](../PROJECT_STATE.md)):
  - RSS: **55 MiB**.
  - CPU de um núcleo: `0,3%` visível parado, `0,8%` falando, `0,0%` oculto.
  - Não medido no Inspiron 7580.

### Controles (voz, texto, terminal e mouse)

- **Voz / texto**: `"ativa/desativa o avatar"`, `"mostra/esconde o avatar"`, `"muda a expressão"` (próxima), `"muda a expressão para furiosa"` (1 min), `"expressão automática"`, `"coloca o avatar em modo silencioso"` (imagem parada), `"volta a animar o avatar"`, `"configura o avatar"`, `"avatar maior/menor"`, `"opacidade do avatar 80"`, `"avatar no canto superior esquerdo"`, `"liga/desliga as piscadas do avatar"`, `"imagens do avatar <conjunto>"`, `"qual o estado do avatar"`.
- **Terminal** (sem iniciar voz/TTS):
  - `uv run betty avatar status|ativar|desativar|mostrar|ocultar`
  - `uv run betty avatar configuracao [opção valor]` (ex.: `scale 1.5`, `opacity 0.8`, `position superior-esquerdo`, `assets meu-conjunto`)
  - `uv run betty avatar testar [segundos]` (abre a janela sozinha e percorre as 12 expressões)
  - Com a Betty rodando, alterações valem na hora (`<dados>/avatar/config.json` é relido automaticamente).
- **Mouse**: arraste com o botão esquerdo para mover (a posição `x,y` fica salva); botão direito abre menu com ocultar, tamanho, opacidade, posição, imagens, animações, piscar, animar a fala, sempre visível, modo silencioso e desativar. Cliques nas áreas transparentes passam para a janela de baixo (região de entrada recortada pelo alfa) e a janela não rouba o foco.
- **Ocultar ≠ desativar**:
  - **Ocultado**: sai da tela, sem timers, mas o serviço/processo continua pronto e volta sem reiniciar.
  - **Desativado**: o processo do renderizador é encerrado (memória e recursos gráficos liberados) e a preferência fica salva. Desativado ao iniciar, a interface nem é carregada, mas `"ativa o avatar"` funciona depois. Voz, humor e memória não são afetados.

### Imagens próprias (conjuntos)

Crie `~/.local/share/Betty/avatar/sets/<nome>/` (ou informe um caminho absoluto em `BETTY_AVATAR_ASSETS`) com PNGs transparentes (alfa obrigatório; máx. `4096` px de lado e `16` MB por arquivo):

- `<expressão>.png` — boca fechada (**`idle.png` é obrigatória**)
- `<expressão>_open.png` — boca aberta (opcional)
- `<expressão>_blink.png` — olhos fechados (opcional)

Expressões: `idle`, `talking`, `happy`, `sad`, `irritated`, `angry`, `furious`, `dramatic`, `surprised`, `thinking`, `sleepy`, `busy`.

- Expressão ausente usa `idle.png`.
- Rosto emocional sem `_open` mantém a emoção de boca fechada (só a neutra cai para `talking.png`).
- Imagens inválidas (sem alfa, corrompidas, acima de `4096` px) são ignoradas com aviso no `betty avatar status`.
- Depois diga `"imagens do avatar <nome>"`.
- O conjunto incluído (`placeholder`) é gerado em Python puro sob demanda com rostos neutros provisórios.

### Comportamento por plataforma e limitações

| Plataforma | Backend | Status / observações |
|---|---|---|
| Linux | GTK3 do sistema (`python3-gi`) via XWayland (`GDK_BACKEND=x11`) | Transparência real e bordas suaves. Testado no COSMIC (12 expressões, boca animando, por cima do terminal). No Wayland puro janelas comuns não posicionam nem ficam por cima, por isso força XWayland em qualquer compositor. **Não verificado:** cliques atravessando áreas transparentes no COSMIC |
| Linux (sem `python3-gi`) | Tk (`backend_tk`) | Em X11 puro recorta com XShape; sob Wayland/XWayland o compositor pinta a área recortada de preto/cinza, ficando retangular |
| Windows | Tk com `-transparentcolor` | Sempre por cima e clicável através. **Não testado numa máquina Windows** |
| Android / Termux | indisponível | O status informa que não está disponível; o resto da Betty segue normal |

### Arquitetura e protocolo

`src/betty/avatar/` separa `estado`, `config`, `assets`, `placeholder`, `protocolo`, `animacao` (núcleo comum), `backend_gtk`, `backend_tk`, `renderer` e `servico`. O renderizador roda em **processo separado** (uma falha gráfica não derruba a Betty; 3 quedas seguidas desistem até reativar) comunicando-se via linhas JSON (`state`, `config`, `show`, `hide`, `react`, `quit` → `ready`, `status`, `moved`, `set`, `hide`, `disable`, `error`). Um backend Live2D futuro precisa apenas falar o mesmo protocolo.
