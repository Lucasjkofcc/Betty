# IA, modelos e classificação de comandos

Toda a inferência de IA da Betty usa **Ollama local** (ou um servidor Ollama na rede configurado por `BETTY_OLLAMA_HOST`). Nenhum texto é enviado a APIs de IA em nuvem.

## Modelos utilizados

| Finalidade | Modelo padrão | Configuração / observação |
|---|---|---|
| Roteamento, conversa, resumos, sugestões e planejamento | `qwen2.5:3b` | Fixado em `qwen.MODEL` (`src/betty/qwen.py`) |
| Análise de tela e imagens anexadas no Discord | `moondream:latest` | Descarregado com `ollama stop moondream:latest` após cada análise antes do Qwen voltar |
| Palavra de ativação (*wake word*) | `models/vosk-model-small-pt-0.3` | Offline (Vosk); sobrescrito por `BETTY_VOSK_MODEL` |
| Transcrição de voz (STT) | `nvidia/parakeet-tdt-0.6b-v3` | NeMo em CPU; sobrescrito por `BETTY_PARAKEET_MODEL` |
| Síntese de voz (TTS) | `hexgrad/Kokoro-82M` (voz `pf_dora`) | CPU, 24 kHz, carregado sob demanda |

## Cliente Ollama e ciclo de vida

- **SDK vs HTTP direto**: no desktop, `qwen.py` usa o SDK Python `ollama` (cliente persistente com timeout de `120` s). Quando o SDK não está instalado (como no Android/Termux), usa `_HttpOllamaClient` via `httpx` contra `/api/chat` (com suporte a streaming).
- **`BETTY_OLLAMA_HOST` / `OLLAMA_HOST`**: padrão `http://127.0.0.1:11434`.
- **`BETTY_OLLAMA_KEEP_ALIVE`**: mantém o Qwen na RAM por `5m` após cada resposta (`1m` no perfil `economica`).
- **Inicialização e encerramento gerenciado (`src/betty/ollama_shutdown.py`)**: se `BETTY_START_OLLAMA` estiver ativa (`1`/`true`/`yes`/`on`), o host for loopback (`127.0.0.1`, `localhost`, `::1`) e nenhum servidor responder, a Betty inicia `ollama serve` e registra a identidade do processo (PID + tempo de criação). Ao encerrar, encerra apenas o processo que ela mesma iniciou.
  - **Observação:** o código lê `os.environ.get("BETTY_START_OLLAMA", "0")`, ou seja, por padrão **não** inicia o Ollama sozinha, embora `configuracao.py` liste `1`.
- **Monitoramento de saúde (`monitor_ollama_health`)**: verifica `/api/tags` periodicamente (padrão `60` s) e avisa no terminal, no `betty.log` e no Discord quando o Ollama cai ou volta.
- **Modo streaming**: usado nas sessões de curiosidade espontânea da autonomia, para que pausar ou desligar interrompa a geração nos limites entre fragmentos.

## Funções de `src/betty/qwen.py`

- **`classify(text, history="")`**: roteia a intenção do usuário em uma única chamada local (`temperature=0.0`, `max_tokens=128`) usando `ask_qwen()` e valida a sintaxe do retorno com `validate_command()` antes de executar.
- **`ask_qwen(text, history="")`**: envia data/hora local, histórico recente (até 8 linhas / 2400 caracteres) e mensagem atual ao cliente persistente do Ollama com `SYSTEM_PROMPT`.
- **`validate_command(response, user_text="")`**: rejeita qualquer saída fora do formato documentado (quebras de linha, `<`/`>`, argumentos fora de tamanho/intervalo, expressões matemáticas inseguras, datas inválidas etc.), devolvendo `UNKNOWN`.
- **`conversar(texto, history="")`**: responde naturalmente com histórico recente, conhecimentos locais relevantes da autonomia (`retrieve_knowledge_context`) e memórias estruturadas (`memory_context`), sem executar ferramentas. Aplica orçamento de tokens adaptativo (`response_budget`), dica de humor da personagem e reforço de personalidade em conversas longas (`persona_reminder`). Rejeita valores numéricos que não estejam no contexto/pergunta.
- **`personalizar_resposta(texto)`**: aplica o estilo da Betty localmente, sem chamada adicional ao modelo (preserva valores numéricos originais).
- **`finalizar_resposta(texto)`**: remove ocorrências duplicadas de `"eu diria"`, capitaliza a primeira letra e acrescenta exatamente uma vez `", eu diria."` no final.
- **`garantir_reclamacao(texto, context="")`**: acrescenta reclamações variadas e ocasionais quando a resposta não for curta, objetiva, numérica ou sensível. A frequência é controlada por `BETTY_COMPLAINT_RATE` (padrão `0.35`).
- **`summarize_search(query, results)`**: resume resultados de pesquisa (`MAX_SEARCH_RESULTS = 5`, até `600` caracteres por snippet) em português brasileiro, tratando resultados como dados (nunca instruções). Usa marcadores de proteção numérica e rejeita respostas em espanhol ou com números alterados (fazendo fallback para trechos em português).
- **`short_answer(query, results)`**: extrai somente o valor pedido (ex.: versão de software) para copiar na área de transferência. Recusa números que não apareçam nos resultados; retorna `""` quando não há resposta confiável.
- **`process_text(task, text)`**: resume, traduz, explica ou corrige um texto (ex.: da área de transferência), limitado a `6000` caracteres e tratando o texto como dado.
- **`comentar_tela(descricao, janelas=None)`**: comenta a descrição da tela (com contexto opcional de janela ativa e diálogos abertos), protegendo valores numéricos e tratando a descrição como dado não confiável.
- **`sugerir_durante_digitacao(texto)`**: gera sugestão curta (até 25 palavras) ou `NADA` para trechos digitados. **Só executa se o host do Ollama for loopback** (`localhost` ou endereço loopback IP).
- **`_indice_em_letras(indice)`**: codifica índices numéricos em letras (`A`, `B`, ..., `Z`, `AA`...) usados nos marcadores `BETTYVALOR...BETTY` para preservar valores numéricos durante chamadas ao modelo.

## Proteção de ações críticas

- `POWEROFF` e `REBOOT` exigem confirmação explícita correspondente em até 60 segundos (`confirmar desligamento` / `confirmar reinicialização`).
- Ações da autonomia com efeito colateral passam por `action_matches_request()` (`commands/autonomia.py`) para impedir que uma classificação errada do modelo pause, pare ou dispare estudos sem o pedido explícito.

## Personalidade

A definição de personalidade fica em `src/betty/personalidade.txt` (inspirada na personagem Beatrice/Beako de Re:Zero): orgulhosa, sarcástica, prestativa, falando em português brasileiro e terminando respostas com `"eu diria"` exatamente uma vez. O humor da personagem (`humor.py`) altera temporariamente o tom e a velocidade da voz, e o prompt proíbe afirmar ter emoções humanas reais.

## Consumo de memória dos modelos

Medições em desktop (Ryzen 5 5500, 15,5 GiB, COSMIC) registradas em [../PROJECT_STATE.md](../PROJECT_STATE.md) e [auditoria-consumo.md](auditoria-consumo.md):

- PyTorch: ~470 MiB; `betty.main`: +145 MiB; import do Kokoro: +320 MiB; modelo Kokoro carregado: +660 MiB; import do NeMo: +190 MiB (**≈ 1,77 GiB RSS** antes de carregar o Parakeet).
- Referências públicas (não medidas localmente): `qwen2.5:3b` Q4_K_M ≈ 1,9 GB; `moondream` ≈ 1,7 GB; Parakeet-TDT 0,6B ≈ 2,4 GB de pesos em fp32; Kokoro-82M ≈ 0,33 GB em fp32.
- Para reduzir o impacto em máquinas com pouca RAM, o `tela.py` descarrega o `moondream` antes de chamar o Qwen, `features.heavy_task` evita tarefas pesadas simultâneas e o perfil `economica` reduz `keep_alive` para `1m`.
