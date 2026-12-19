# Betty

Assistente virtual local em Python voltada para **Linux** (com suporte parcial no **Windows**, **macOS** e interface texto no **Android/Termux**), para controle de sistema, voz, pesquisa, automação, memória persistente e conversa com IA local via **Ollama**.

> Continuação indireta do projeto Jarvis :D

## Principais funcionalidades

- **Interação e voz**: entrada simultânea por teclado e voz (`Vosk` para wake word `"Betty"` + `Parakeet/NeMo` para STT + `Kokoro` para TTS em streaming no Linux), conversa contínua, modo silencioso, humor da personagem e **avatar visual PNGTuber** (janela transparente em processo separado).
- **IA local (Ollama)**: classificação e validação de comandos, conversa com contexto e personalidade (`qwen2.5:3b`), análise de tela e imagens (`moondream:latest`), resumos com proteção de valores numéricos e sugestões opcionais durante a digitação.
- **Produtividade e automação**: agenda e lembretes (únicos, diários e semanais), **motor de tarefas de várias etapas** com dependências e relatórios Markdown, **autonomia de estudos** e autonomia por inatividade, detecção local de contexto (jogo, reunião, chamada, vídeo, música, editor, modo ausente) e sistema de atenção.
- **Memória e aprendizado**: memória legada (`memory.json`), memória estruturada **v2/v3 em SQLite** (tipos episódica, semântica, preferência, projeto e procedural, mais entidades e relações) e aprendizado local de padrões de uso, erros e soluções (sem alterar código).
- **Sistema e utilidades**: monitoramento de CPU/RAM/bateria/temperatura, proteção automática de recursos, histórico de saúde do PC, controle de janelas/processos/brilho/notificações, operações seguras de arquivos na pasta pessoal, área de transferência, atualização/instalação de pacotes com confirmação, detecção facial com bloqueio automático e **Central de Controle** web local (`127.0.0.1` + token).
- **Navegador e web**: pesquisa via DuckDuckGo (`ddgs`) e controle do **Firefox** com perfil exclusivo via Selenium (abas, sessões, histórico com privacidade, downloads e resumos).
- **Extensibilidade**: sistema de plugins (`API_VERSION=1`, permissões e isolamento de falhas) com exemplo `pomodoro`, e gerenciador de funcionalidades/perfis (`padrao`, `economica`, `equilibrada`, `completa`, `auto`).

## Requisitos e dependências

- **Python** `>=3.13` (`.python-version` usa **3.14**)
- **uv**
- **Ollama** com os modelos instalados:
  - `qwen2.5:3b`
  - `moondream:latest`
- Extras de sistema no Linux para recursos completos: `libportaudio2`, `aplay`, `playerctl`, `grim`, `tesseract` (`-l por`), `wl-clipboard` (ou `xclip`/`xsel`), `firefox`, `python3-gi` (avatar GTK3) e acesso ao grupo `input` (`evdev`).

Detalhes completos por plataforma (Linux, Windows, macOS e Android/Termux) em [docs/instalacao.md](docs/instalacao.md).

## Instalação rápida

```bash
# 1. Baixar os modelos no Ollama
ollama pull qwen2.5:3b
ollama pull moondream:latest

# 2. Só o núcleo (texto, Discord, Selenium, memória, agenda)
uv sync
uv run betty

# 3. Com recursos de desktop (voz, câmera, pesquisa, psutil — download grande)
uv sync --extra desktop
uv run --extra desktop betty
```

**Android / Termux**: inicie com `./run_android.sh` (ou instale com `.venv/bin/pip install -e '.[android]'`). **Windows**: `run.bat` inicia com `BETTY_INPUT_DEVICE=G06-BT`.

## Primeiro uso e exemplos básicos

1. Copie `exemplo_.env` para `.env` e ajuste apenas o necessário (nunca faça commit do `.env`).
2. Verifique o ambiente com `uv run betty doctor` (use `uv run betty config` para inspecionar variáveis `BETTY_*`).
3. Inicie com `uv run betty` e digite ou diga `"Betty"`:
   - `"que horas são?"`
   - `"qual a temperatura?"`
   - `"abre o firefox"`
   - `"pesquise sobre inteligência artificial"`
   - `"aumenta o volume"`
   - `"Betty, me lembra amanhã às 14 de pagar a conta"`
   - `"leia a tela"`
   - `"pesquisa ThinkPad T14 e Dell Latitude 5440, compara e prepara um relatório"`
   - `"o que você aprendeu hoje?"`
   - `"desliga o computador"` *(exige `confirmar desligamento`)*
   - `"abre o painel"`

Subcomandos úteis (sem iniciar voz/TTS): `betty doctor`, `betty config`, `betty perfil`, `betty skills`, `betty memoria`, `betty backup`, `betty restore`, `betty avatar`, `betty painel`, `betty atualizar`, `betty docs`, `betty profile`.

## Pacotes

A Betty detecta automaticamente o gerenciador de pacotes do sistema (`apt`, `dnf`, `yum`, `pacman`, `zypper`, `apk`, `xbps`, `emerge`, `pkg`, `winget`, `brew`) e Flatpak. Comandos como `"atualiza o sistema"` e `"instala o pacote vlc"` sempre exigem confirmação (`confirmar atualização` / `confirmar instalação`) e nunca pedem a senha do `sudo` no terminal (usam `sudo -n` ou `pkexec`). Veja configuração e aviso sobre `sudoers` em [docs/sistema-e-hardware.md#7-pacotes-e-atualização-do-sistema-srcbettyskillspacotespy](docs/sistema-e-hardware.md#7-pacotes-e-atualização-do-sistema-srcbettyskillspacotespy).

## Integrações disponíveis

- **Discord**: bot próprio com `!betty`, comandos slash (`/betty`, `/status`, `/agenda`, `/memoria`, `/programas`, `/midia`, `/relatorio`, `/ausente`), análise local de anexos (até 8 MB) e avisos espontâneos.
- **WhatsApp Web**: busca nativa e envio com confirmação na sessão Firefox exclusiva da Betty (sem API paga e sem cadastro obrigatório).
- **Supabase**: sincronização opcional e offline-first (agenda, memória, contatos opcionais e preferências) com fila persistente, tombstones e RLS (`auth.uid()`).
- **Música e clima**: MPRIS/`playerctl` (Linux), `libspotifyctl`/SMTC (Windows) e Open-Meteo (cache de 10 min).

Configuração completa em [docs/integracoes.md](docs/integracoes.md) e [supabase/README.md](supabase/README.md).

## Avisos importantes e limitações relevantes

- **Privacidade**: o monitor de digitação é **desligado por padrão** (`BETTY_TYPING_MONITOR=1`); o texto digitado fica só na RAM, não é gravado pela Betty e nunca vira comando. A quarentena de senhas é uma **heurística, não uma garantia**.
- **Confirmações obrigatórias**: desligar/reiniciar, enviar WhatsApp, enviar formulários, cliques sensíveis no navegador, organizar downloads, criar tarefas, apagar aprendizado, instalar/atualizar pacotes e plugins `confirm` sempre exigem confirmação explícita.
- **Plataformas e hardware**: no **COSMIC** não há API pública de controle de janelas; no **Android/Termux** a interface é apenas texto (sem voz, mouse, captura de tela ou avatar); o backend Tk do avatar no **Windows** e os cliques através do avatar no COSMIC ainda não foram verificados em hardware real.
- **Consumo de memória**: com Kokoro e NeMo carregados o processo pode passar de ~1,77 GiB RSS (além do Parakeet e dos modelos no Ollama). Use `uv run betty perfil equilibrada` ou `economica` se necessário.

Detalhes em [docs/privacidade-e-seguranca.md](docs/privacidade-e-seguranca.md) e [docs/auditoria-consumo.md](docs/auditoria-consumo.md).

## Documentação detalhada

| Documento | Conteúdo |
|---|---|
| [docs/instalacao.md](docs/instalacao.md) | Requisitos, dependências externas, instalação (Linux, Windows, macOS, Android/Termux) e primeiro uso |
| [docs/funcionalidades.md](docs/funcionalidades.md) | Agenda, mídia, programas, pesquisa web, tela/OCR, cálculos, navegador, área de transferência, plugins e painel |
| [docs/comandos.md](docs/comandos.md) | Subcomandos CLI, comandos fixos, frases naturais, ações do roteador e exemplos |
| [docs/configuracao.md](docs/configuracao.md) | Todas as variáveis `BETTY_*`, valores padrão reais e perfis de recursos |
| [docs/ia-e-modelos.md](docs/ia-e-modelos.md) | Ollama, modelos (`qwen2.5:3b`, `moondream:latest`), classificação, personalidade e consumo |
| [docs/memoria-e-aprendizado.md](docs/memoria-e-aprendizado.md) | Memória legada (`memory.json`), v2/v3 em SQLite (entidades e relações) e aprendizado local |
| [docs/automacao-e-autonomia.md](docs/automacao-e-autonomia.md) | Autonomia, curiosidade espontânea, inatividade, relatórios, tarefas, contexto e atenção |
| [docs/voz-e-avatar.md](docs/voz-e-avatar.md) | TTS (Kokoro), STT/wake word (Vosk + Parakeet), humor e avatar PNGTuber |
| [docs/integracoes.md](docs/integracoes.md) | Discord, WhatsApp Web, Supabase, música e clima |
| [docs/sistema-e-hardware.md](docs/sistema-e-hardware.md) | Proteção de recursos, hardware, detecção facial, atividade, SO, arquivos e pacotes |
| [docs/privacidade-e-seguranca.md](docs/privacidade-e-seguranca.md) | Confirmações, monitor de digitação, isolamento, dados externos, RLS e limitações |
| [docs/testes.md](docs/testes.md) | Como rodar os testes, organização da suíte, CI e cenários não testados em hardware real |
| [docs/arquitetura.md](docs/arquitetura.md) | Estrutura de módulos, padrões internos e caminhos de dados/logs/bancos |
| [docs/referencia.md](docs/referencia.md) | Referência gerada automaticamente do código (`uv run betty docs`) |
| [docs/auditoria-consumo.md](docs/auditoria-consumo.md) | Medições de consumo, combinações problemáticas e recomendações |
| [PROJECT_STATE.md](PROJECT_STATE.md) | Estado atual do projeto, entregas, medições e pendências |

## Testes e contribuição

A suíte usa `unittest` e roda sem hardware real, rede, Ollama, Discord ou Supabase:

```sh
uv run --locked \
  --with numpy --with ollama --with soundfile --with sounddevice --with watchdog \
  --with opencv-python-headless --with scipy --with pandas \
  --with openmeteo-requests --with requests-cache --with retry-requests \
  python -m unittest discover -s tests -v
```

Antes de enviar mudanças, consulte [docs/testes.md](docs/testes.md), execute a suíte completa e `uvx pyflakes src/betty`. Código, comentários, mensagens ao usuário e commits são em **português do Brasil**.
