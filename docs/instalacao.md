# Instalação, requisitos e execução

Este guia reúne os requisitos, as dependências externas, as instruções de instalação por plataforma e a configuração inicial da Betty.

## Requisitos gerais

- **Python**: `>=3.13` (`pyproject.toml`). O arquivo `.python-version` fixa **3.14** para uso com `uv`.
- **uv**: gerenciador de ambiente e pacotes (não use `pip` diretamente no desktop).
- **Ollama**: local ou remoto (configurado via `BETTY_OLLAMA_HOST`).
- **Modelos instalados no Ollama**:
  - `qwen2.5:3b` (classificação de comandos, conversa, resumos, sugestões e planejamento)
  - `moondream:latest` (análise de tela e de imagens enviadas ao Discord)

```bash
ollama pull qwen2.5:3b
ollama pull moondream:latest
```

## Instalação rápida (desktop)

### Só o núcleo

Instala as dependências básicas (`discord-py`, `dotenv`, `httpx`, `selenium`, `websockets`):

```bash
uv sync
uv run betty
```

### Com recursos de desktop (voz, câmera, pesquisa e monitoramento)

O extra `desktop` inclui dependências pesadas (vários GB), como NeMo, Kokoro, OpenCV, `psutil`, `vosk`, `sounddevice`, `soundfile`, `ddgs`, `mss`, `pyautogui`, `ollama`, `watchdog`, `openmeteo-requests`, `requests-cache`, `retry-requests`, `scipy`, `pandas`, `dbus-next` e `libspotifyctl`:

```bash
uv sync --extra desktop
uv run --extra desktop betty
```

> **Atenção:** o modelo Parakeet (`nvidia/parakeet-tdt-0.6b-v3`, usado em CPU por padrão) é baixado na primeira execução de voz e exige pelo menos **2 GB de RAM**. O Kokoro (`hexgrad/Kokoro-82M`) também carrega sob demanda na primeira fala. Veja medições de consumo em [auditoria-consumo.md](auditoria-consumo.md).

## Dependências externas e requisitos por plataforma

### Linux

- **Áudio / microfone**: PortAudio do sistema (ex.: `sudo apt install libportaudio2`) e permissão de acesso ao microfone. A reprodução em streaming usa `aplay`.
- **Atividade de teclado/mouse (`evdev`)**: necessário para `skills/input_activity.py`, `skills/mouse_activity.py`, autonomia por inatividade e monitor de digitação. Adicione seu usuário ao grupo `input` e entre de novo na sessão:

  ```bash
  sudo usermod -aG input $USER
  ```

- **Bloqueio de tela**: usa `loginctl lock-session` (funciona em qualquer DE) e `hyprlock` como fallback.
- **Mídia**: `playerctl` (MPRIS). Sem `playerctl`, o controle de mídia e a detecção de vídeo/música no contexto não funcionam.
- **Captura de tela e OCR**: `grim` e `tesseract` (com idioma português, `-l por`).
- **Área de transferência**:
  - Wayland: `wl-copy` / `wl-paste` (pacote `wl-clipboard`).
  - X11 / XWayland: `xclip` ou `xsel`.
  - Para **colar sozinha** (`Ctrl+V` automático): `wtype` (Wayland/wlroots) ou `ydotool` (Wayland/X11) ou `xdotool` (somente X11 puro). Sem eles, a Betty copia o valor e pede que você aperte `Ctrl+V`. No COSMIC, o `wtype` não foi testado.
- **Controle de janelas**: `hyprctl` (Hyprland), `swaymsg` (Sway) ou `wmctrl` (X11/XWayland, com `xdotool` para minimizar). No COSMIC ainda não há API pública de controle de janelas.
- **Brilho**: `gdbus` (via `org.freedesktop.login1.Session.SetBrightness`) ou `brightnessctl`.
- **Notificações**: D-Bus (`gdbus` em `org.freedesktop.Notifications`) ou `notify-send`.
- **Avatar PNGTuber**: usa GTK3 do Python do sistema (`python3-gi`, já presente no Pop!_OS/Ubuntu/Fedora) via XWayland, para transparência real. Sem GTK3, cai para Tkinter (com XShape no X11 puro, ou janela retangular sob Wayland). Veja [voz-e-avatar.md](voz-e-avatar.md#4-avatar-visual-pngtuber).
- **Firefox / Selenium**: `firefox` (ou `firefox-esr`) e `geckodriver` (o Selenium Manager pode baixar automaticamente).
- **Monitor de digitação (opcional, desligado por padrão)**:
  - **LanguageTool local** em loopback (`BETTY_LANGUAGETOOL_URL`, padrão no módulo: `http://127.0.0.1:8081/v2/check`).
  - **`hunspell-pt-br`** (opcional, deixa a heurística de senha mais precisa; não elimina suas limitações).
- **Fechar programas**: usa `pkill -TERM`.

### Windows

- **Microfone**: habilite o acesso ao microfone nas configurações de privacidade do Windows.
- **Seleção de microfone**: defina `BETTY_INPUT_DEVICE` com uma parte do nome do dispositivo. O script `run.bat` seleciona o headset `G06-BT` e executa `uv run betty`:

  ```bat
  @ECHO OFF
  set "BETTY_INPUT_DEVICE=G06-BT"
  uv run betty
  ```

- **Mídia e bloqueio de tela**: usa `libspotifyctl` (Spotify por SMTC), comando de mídia `APPCOMMAND_MEDIA_PAUSE` e `LockWorkStation`.
- **Atividade do PC**: usa `pyautogui.position()` (somente mouse).
- **Área de transferência**: PowerShell (`Set-Clipboard` / `Get-Clipboard`) e `SendKeys('^v')` para colar.
- **Captura de tela**: `mss`.
- **Avatar PNGTuber**: Tkinter com cor-chave (`-transparentcolor`). **Não testado numa máquina Windows.**
- **Fechar programas**: PowerShell (`CloseMainWindow()`).
- **Pacotes**: `winget`.

### macOS

Suporte parcial em módulos específicos:

- **Área de transferência**: `pbcopy` / `pbpaste` e `osascript` para colar.
- **Índice de aplicativos**: `/Applications`, `~/Applications`, `/System/Applications` e `mdfind`.
- **Fechar programas**: `osascript`.
- **Pacotes**: `brew`.
- **Perfil do Firefox da Betty**: `~/Library/Application Support/Betty/firefox-profile`.

### Android / Termux

No Termux, inicie a interface Android a partir da raiz do projeto com:

```sh
./run_android.sh
```

O script entra na raiz do projeto, define `PREFIX=/data/data/com.termux/files/usr` se necessário e seleciona a interface Android automaticamente (usando `uv run --no-sync`, `.venv/bin/python` ou `python`).

No Termux ARM64, use Python 3.13 ou superior:

```bash
python -m venv .venv
.venv/bin/pip install -e '.[android]'
betty
```

**Comportamento e limitações no Android/Termux:**

- Inicia uma **interface texto** (`src/betty/android.py`) que **não** carrega controles de mouse, TTS, STT desktop, D-Bus, indexador de aplicativos, captura de tela nem avatar visual.
- Configure o Ollama remoto ou local via `BETTY_OLLAMA_HOST`, por exemplo:

  ```env
  BETTY_OLLAMA_HOST=http://192.168.1.20:11434
  ```

- No Android, a Betty conversa com o Ollama pela API HTTP usando `httpx`; o SDK Python do Ollama e a pesquisa web ficam no extra `desktop`.
- O extra `android` **não** instala `psutil`. CPU, memória, uptime e armazenamento usam `/proc` e `shutil`; temperatura só é exibida se o Android expuser sensores térmicos em `/sys/class/thermal`.
- Bateria usa `termux-battery-status` (Termux:API / pacote `termux-api`), se instalado. Caso contrário, a Betty informa que a leitura de bateria não está disponível.
- Área de transferência: `termux-clipboard-set` / `termux-clipboard-get`, se disponíveis.
- Pacotes: `pkg`.
- Dados do usuário: `~/betty` (ou `BETTY_DATA_DIR`).
- Comandos disponíveis na interface texto Android: `ajuda`, `sair`, `status`, `sync`, `login e@dominio`, `cadastro e@dominio`, `logout`, `agenda`, `pendentes`, `memoria` e `lembrar chave=valor` (além de conversa livre com o Ollama). O texto de ajuda lista `login e@dominio senha`, mas o código solicita a senha com `getpass` (sem eco no terminal).

## Configuração inicial (`.env`)

Copie `exemplo_.env` para `.env` na raiz do projeto e ajuste apenas o que precisar. A Betty procura o `.env` nesta ordem (`src/betty/config.py`):

1. `./.env` (diretório atual)
2. `<raiz-do-projeto>/.env`
3. `~/.betty/.env`

> Nunca faça commit do `.env` real nem compartilhe tokens ou chaves.

Veja todas as variáveis suportadas e seus valores padrão em [configuracao.md](configuracao.md) ou com:

```bash
uv run betty config
```

## Diretório de dados da Betty

Os dados locais do usuário ficam fora do repositório em `betty_data_dir()` (`src/betty/platform.py`), podendo ser sobrescritos por `BETTY_DATA_DIR`:

| Plataforma | Caminho padrão |
|---|---|
| Linux | `$XDG_DATA_HOME/Betty` (normalmente `~/.local/share/Betty`) |
| Windows | `%APPDATA%\Betty` |
| Android / Termux | `~/betty` |

Arquivos criados no diretório de execução atual (legado): `memory.json`, `agenda.json`, `whatsapp_contacts.json`, `preferences.json` e `.cache.sqlite` (cache de clima).

## Verificação após instalar

Rode o diagnóstico sem iniciar voz nem a assistente completa:

```bash
uv run betty doctor
```

O `betty doctor` verifica diretório de dados, Ollama, modelos (`qwen2.5:3b`, `moondream:latest`), áudio (`sounddevice`), Vosk, OpenCV, Selenium, Firefox, `geckodriver`, `playerctl`, acesso a `/dev/input` (evdev), LanguageTool local, dicionário pt-BR, Discord, Supabase, integridade dos módulos, configuração `BETTY_*`, serviços supervisionados e tarefas órfãs.

Opções úteis:

```bash
uv run betty doctor --rapido
uv run betty doctor --reparar
uv run betty doctor --relatorio
```

## Execução e primeiro uso

```bash
uv run betty
```

A entrada por **texto** (`>>> `) fica ativa imediatamente em uma thread própria enquanto o wake word ("Betty") aguarda no microfone — ambos passam pelo mesmo interpretador. Diga "Betty, pare" ou "Betty, desativar" para pausar apenas a escuta por voz sem desligar o teclado. `Ctrl+C` encerra o processo com segurança.

Para ver os subcomandos disponíveis sem iniciar a assistente, consulte [comandos.md](comandos.md#linha-de-comando-cli).

## Atualização pelo Git

```bash
uv run betty atualizar
```

Executa `git fetch`, mostra os commits novos e arquivos alterados e só aplica (`git pull --ff-only` + `uv sync`) após confirmação explícita. Recusa atualizar se houver mudanças locais não commitadas, se o branch não acompanhar um remoto ou se o histórico tiver divergido.
