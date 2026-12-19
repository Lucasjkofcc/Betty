# Sistema, hardware, arquivos e pacotes

Este documento reúne monitoramento de recursos, métricas de hardware, detecção facial, atividade do PC, controle de sistema operacional, arquivos e gerenciamento de pacotes.

## 1. Proteção de recursos (`src/betty/resource_monitor.py`)

Monitora separadamente CPU e RAM **globais** e **da Betty**, além da memória disponível do sistema (requer `psutil`; sem ele, avisa e fica indisponível).

- Eventos operacionais da aplicação e motivos de encerramentos críticos ficam em `<dados>/betty.log` (rotação automática em `2 MB`, até **`4` cópias antigas**). Eventos do monitor também são registrados em `<dados>/resource-monitor.log`.
- Avisa por voz/Discord/log após `BETTY_RESOURCE_ALERT_SECONDS` (padrão `10` s) e só solicita encerramento seguro após o limite persistir por `BETTY_RESOURCE_CRITICAL_SECONDS` (padrão `30` s).
- Usa **histerese** (`BETTY_RESOURCE_HYSTERESIS_PERCENT=5`, `BETTY_RAM_AVAILABLE_HYSTERESIS_MB=250`) e intervalo de recuperação (`BETTY_RESOURCE_RECOVERY_SECONDS=60`).
- No encerramento crítico (`servicos.critical_shutdown`), fecha o Firefox exclusivo da Betty, para monitor de recursos, autonomia e sincronização automática.
- Limites ajustáveis: `BETTY_CPU_GLOBAL_LIMIT` (`90`), `BETTY_CPU_BETTY_LIMIT` (`85`), `BETTY_RAM_GLOBAL_LIMIT` (`90`), `BETTY_RAM_BETTY_LIMIT_PERCENT` (`40`), `BETTY_RAM_AVAILABLE_MIN_MB` (`500`). Todos os detalhes em [configuracao.md](configuracao.md#proteção-de-recursos-resource_monitorpy).
- Comandos de controle: `recursos`, `protecao`, `protecao limites`, `protecao ativar`, `protecao desativar`.

## 2. Detecção facial (`src/betty/skills/facial_check.py`)

- Detecta rostos com OpenCV (`FaceDetectorYN`, modelo `models/face_detection_yunet_2023mar.onnx`, resolução `320x240`, score `0.6`).
- Configurado por padrão para **1 thread** no OpenCV (`BETTY_OPENCV_THREADS=1`), reduzindo o uso de CPU em ~7x em medição local (veja [auditoria-consumo.md](auditoria-consumo.md)).
- Quando desativada (por comando de sessão ou pelo gerenciador), **libera a câmera** e suspende o detector até ser reativada.
- Pula a detecção enquanto há atividade recente de teclado/mouse via `evdev` (últimos `2` s) e reduz o ritmo quando a tela está bloqueada (`1,0` s).
- Se não houver rosto detectado por **20 segundos**, pausa a mídia e bloqueia a tela:
  - **Linux**: `playerctl --all-players pause` e `loginctl lock-session` (funciona em qualquer DE), com `hyprlock` como fallback.
  - **Windows**: `pausar_temporario(wait=True)`, comando `APPCOMMAND_MEDIA_PAUSE` e `LockWorkStation`.

## 3. Atividade do PC sem depender de WM/DE

Implementado em `src/betty/skills/input_activity.py` e `src/betty/skills/mouse_activity.py`.

Backends em ordem de preferência:

1. **`evdev` (Linux)**: lê teclado e mouse direto de `/dev/input/event*` em Python puro (sem dependências compiladas). Funciona no COSMIC, Hyprland, GNOME, KDE, X11, Wayland e TTY. Requer que o usuário esteja no grupo `input` (`sudo usermod -aG input $USER` e entrar de novo na sessão). Guarda **apenas o horário da última atividade** (só publica eventos para quem se inscrever, como o monitor de digitação).
2. **`logind` (Linux)**: lê `IdleSinceHint` da sessão via `loginctl`, quando o ambiente gráfico publica.
3. **`hyprctl` (Linux/Hyprland)**: consulta `cursorpos` (legado).
4. **`pyautogui` (Windows)**: consulta a posição do cursor (somente mouse).

- `mouse_active_within()` considera o PC ativo se houve atividade nos últimos **5 minutos** (`300` s) por padrão.

## 4. Funções de sistema, bateria e hardware

Implementadas em `src/betty/skills/time.py`, `src/betty/skills/battery.py`, `src/betty/skills/system.py` e `src/betty/skills/temperature.py`.

| Função | Descrição | Observações de plataforma |
|---|---|---|
| `get_time()` | Retorna a hora atual (`HH:MM`) | Multiplataforma |
| `battery_check()` | Avisa se bateria `<= 15%` descarregando ou `>= 80%` carregando | Thread só inicia se houver bateria |
| `get_battery()` | Percentual inteiro da bateria | Desktop: `psutil`; Android: `termux-battery-status` (Termux:API) |
| `get_plugged()` | Informa se está conectado à energia | Idem |
| `has_battery()` | Verifica se há bateria disponível | Idem |
| `cpu_info()` | Resumo de uso e frequência da CPU | Com fallback `/proc/stat` e `/sys/devices/system/cpu/cpu0/cpufreq` sem `psutil` |
| `cpu_check()` | Alerta se CPU `>= 90%` | — |
| `cpu_percent()` | Percentual atual de uso da CPU (intervalo 1 s) | Fallback `/proc/stat` |
| `cpu_freq()` | Frequência atual da CPU | Fallback sysfs |
| `ram_percent()` | Percentual de RAM em uso | Fallback `/proc/meminfo` |
| `ram_info()` | Texto com GB usados e totais de RAM | Fallback `/proc/meminfo` |
| `disk_info()` | Armazenamento usado e total | `/` no desktop; `Path.home()` no Android |
| `temperatures()` | Temperaturas dos sensores do sistema | Fallback `/sys/class/thermal/thermal_zone*/temp` |
| `uptime_info()` | Texto legível do tempo desde o último boot | Fallback `/proc/uptime` |
| `get_uptime_seconds()` | Uptime em segundos (usado pelo sistema de atenção) | Fallback `/proc/uptime` |
| `get_temperature()` | Temperatura externa atual (clima via Open-Meteo) | Cache `.cache.sqlite` (10 min); ver [integracoes.md](integracoes.md#previsão-do-tempo--temperatura-skillstemperaturepy) |

> **Observação:** `monitor()` (`servicos.monitor_battery`) checa a bateria a cada `40` s no perfil padrão (`120` s no econômico). Se não houver bateria detectada, a thread não é iniciada.

## 5. Sistema operacional e saúde do PC (`sistema_operacional.py`, `monitoramento.py`)

Ferramentas de usuário no Linux, **sem `sudo`**:

- **Janelas**: usa `hyprctl` (Hyprland), `swaymsg` (Sway) ou `wmctrl` (X11/XWayland; `xdotool` para minimizar). Permite listar, ver janela ativa, focar, maximizar, restaurar, minimizar (Sway/wmctrl), fechar e listar áreas de trabalho.
  - **Limitação no COSMIC:** o COSMIC ainda não expõe uma API pública de controle de janelas; a Betty informa isso claramente em vez de fingir.
- **Processos** (leitura de `/proc`):
  - Lista os que mais usam CPU e RAM (`top_processes`).
  - Detecta processos presos em espera de disco (`D`) ou zumbis (`Z`) (`stuck_processes`).
  - Verifica se um aplicativo está aberto (`"o Firefox está aberto?"`).
  - `"fecha o <app> com segurança"`: envia **apenas `SIGTERM`** (nunca `SIGKILL` automático) e **apenas para processos do próprio usuário**.
- **Saúde do PC (`monitoramento.py`)**: coleta uma amostra por minuto (`saude.sqlite3`, retenção de **7 dias**) lendo apenas `/proc` e `/sys`: CPU, RAM, temperatura máxima, bateria, carga (`loadavg`) e monitores conectados (`/sys/class/drm`, avisando quando mudam). Comandos: `"por que o PC está lento?"` e `"saúde do PC"`.
- **Brilho**: ajusta via `SetBrightness` do `logind` (`gdbus`) ou `brightnessctl` (mínimo `5%` para nunca apagar totalmente a tela).
- **Notificações**: D-Bus (`org.freedesktop.Notifications` via `gdbus`) ou `notify-send`.
- **Monitores**: lê saídas conectadas direto de `/sys/class/drm/card*-*/status` (funciona em qualquer DE).

## 6. Arquivos (`src/betty/arquivos.py`)

Todas as operações ficam **estritamente restritas à pasta pessoal do usuário** (`safe_path()` recusa caminhos fora de `~`):

- Busca por nome (`find_by_name`) e por conteúdo em arquivos de texto (`find_by_content`, mínimo 3 caracteres, máx. 2 MB/arquivo), pulando pastas ocultas e de dependências (`.git`, `node_modules`, `.venv`, `__pycache__`, `.cache`, `.local`, `.mozilla`, `.steam`, `snap`, `.var`), com limites de tempo e quantidade (`20.000` arquivos).
- Arquivos duplicados (`find_duplicates`): mesmo tamanho + mesmo SHA-256 em `~/Downloads` (não apaga nada sozinha).
- Uso de espaço (`directory_sizes`): maiores pastas/arquivos na pasta pessoal.
- Criar pastas (`create_folder`).
- Compactar (`zip`, `gztar`, `xztar`) e extrair (`zip` e `tar`), **bloqueando caminhos perigosos** (*path traversal* em zips e `filter="data"` em tars).
- **Organizar downloads** (`plan_downloads` / `apply_plan`): feito em duas fases — mostra o plano por categoria (`Imagens`, `Documentos`, `Vídeos`, `Áudio`, `Compactados`, `Instaladores`, `Código`), ignora downloads parciais (`.part`, `.crdownload`, `.download`, `.tmp`) e arquivos modificados nos últimos 5 min, só move após **`confirmar organização`** (prazo: 2 min) e **nunca sobrescreve** (adiciona sufixo `(1)`, `(2)`...).

## 7. Pacotes e atualização do sistema (`src/betty/skills/pacotes.py`)

Comandos: `"atualiza o sistema"` / `"atualize os pacotes"` e `"instala o pacote vlc"` / `"instala o vlc e o gimp"`.

- **Gerenciadores detectados automaticamente**: `apt` (Debian/Ubuntu/Pop!_OS/Mint), `dnf`, `yum` (Fedora/RHEL), `pacman` (Arch/Manjaro), `zypper` (openSUSE), `apk` (Alpine), `xbps` (Void), `emerge` (Gentoo), `pkg` (Termux), `winget` (Windows) e `brew` (macOS). O **Flatpak** entra na atualização quando existe (falha no Flatpak não invalida a atualização do sistema).
- **Validação e confirmação**:
  - Valida nomes de pacotes (`^[A-Za-z0-9][A-Za-z0-9+._:@/-]{0,99}$`, sem prefixo `-`, máx. `10` pacotes por vez).
  - Antes de instalar, confere se o pacote existe nos repositórios.
  - Mostra o comando (no Debian/Ubuntu/Pop!_OS: `sudo apt update && sudo apt upgrade -y`) e **só executa com `confirmar atualização` / `confirmar instalação`** em até **2 minutos**.
  - Roda em segundo plano dentro de `features.heavy_task("pacotes")` (timeout de 2 h por passo) e avisa ao terminar.
  - O registro completo fica em `<dados>/pacotes.log`.
- **Permissão sem pedir senha no terminal**: a Betty **nunca** pede a senha do `sudo` no terminal. Ela tenta, nesta ordem:
  1. Já ser `root`;
  2. `sudo -n` (funciona com regra `NOPASSWD` que você criou ou credencial do `sudo` ainda em cache);
  3. `pkexec` (polkit) em sessão gráfica, que abre a janela de senha do próprio sistema uma vez para todos os passos;
  4. Sem nenhum deles, explica e mostra o comando para você rodar manualmente.
- **Aviso de segurança sobre `sudoers`**: para atualizar sem pedir senha, crie você mesmo uma regra restrita ao gerenciador (`sudo visudo -f /etc/sudoers.d/betty`):

  ```sudoers
  seu_usuario ALL=(root) NOPASSWD: /usr/bin/apt update, /usr/bin/apt upgrade -y
  ```

  Liberar `apt install *` equivale a dar root a quem controla a Betty. Prefira o `pkexec` para instalar pacotes.
- **Nota de verificação**: nenhum comando real de pacote foi executado nos testes automatizados (apenas testes com simulação). Veja [../PROJECT_STATE.md](../PROJECT_STATE.md).
