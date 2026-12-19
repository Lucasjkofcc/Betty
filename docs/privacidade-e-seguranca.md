# Privacidade, permissões e segurança

Este documento centraliza as garantias, regras de confirmação, proteções e **limitações honestas** de privacidade e segurança da Betty.

## Regras de confirmação para ações sensíveis

Toda ação com efeito externo ou destrutivo registra uma pendência `b.pending_*` e só executa após a frase de confirmação correspondente dentro do prazo. Qualquer outra frase descarta a pendência.

| Ação | Estado pendente | Prazo | Frase de confirmação |
|---|---|---|---|
| Desligar computador (`POWEROFF`) | `pending_critical_action` | `60` s | `confirmar desligamento` |
| Reiniciar computador (`REBOOT`) | `pending_critical_action` | `60` s | `confirmar reinicialização` |
| Enviar mensagem no WhatsApp | `pending_whatsapp_action` | `60` s | `sim`, `pode enviar`, `envia`, `confirmar`, `confirmar envio`, `prosseguir` |
| Enviar formulário no navegador | `pending_browser_action` | `60` s | `sim`, `confirmar`, `confirmar envio`, `prosseguir`, `enviar` *(preso à URL/título da página)* |
| Clique sensível no navegador (comprar, pagar, excluir, assinar...) | `pending_browser_click` | `60` s | `confirmar clique`, `confirmar`, `sim`, `pode clicar` *(preso à URL/título da página)* |
| Organizar pasta `Downloads` | `pending_files_action` | `120` s | `confirmar organização`, `confirmar`, `pode organizar`, `sim` |
| Criar/executar tarefa planejada | `pending_task_plan` | `180` s | `confirmar tarefa`, `confirmar`, `pode começar`, `sim`, `pode` |
| Apagar todo o aprendizado | `pending_learning_reset` | `60` s | `confirmar apagar aprendizado` |
| Atualizar sistema / instalar pacotes | `pending_package_action` | `120` s | `confirmar atualização` / `confirmar instalação` (ou `confirmar`, `sim`, etc.) |
| Executar plugin com permissão `confirm` | `pending_plugin_action` | `60` s | `confirmar plugin` |

- No **motor de tarefas**, uma etapa `comando` **nunca** confirma ações por você: se algum `pending_*` for alterado durante a etapa, ele é revertido e a etapa falha explicando que requer ação direta do usuário.

## Monitor de digitação (`src/betty/skills/typing/`)

**Desligado por padrão** (`BETTY_TYPING_MONITOR=1` ou perfil `completa` liga).

### Como funciona

- Reconstrói o que você digita a partir do teclado via `evdev` (sem AT-SPI). Layout `br` (ABNT2) ou `us`, detectado do COSMIC / `localectl` ou via `BETTY_KEYBOARD_LAYOUT`.
- Quando você para de digitar (debounce de `1,5` s, mín. `8` caracteres), a frase vai para o **LanguageTool local** e erros são avisados por notificação (sem servidor de notificação, a Betty **não** imprime o texto digitado no terminal).
- Com `BETTY_TYPING_SUGGESTIONS=1` (ou perfil `completa`), o Qwen local pode enviar sugestões curtas (mín. `60` caracteres, no máximo **1 vez a cada 15 minutos**, e **somente** se o Ollama estiver em endereço loopback).
- Para pausar/retomar manualmente: `"Betty, para de olhar"` / `"pode olhar de novo"`, `"betty skills pausar typing_monitor"` ou pela Central de Controle.
- O texto digitado **nunca vira comando**: o módulo não chama `processar_comando()` nem `classify()`.
- **Economia**: sem digitação recente (últimos `10` s), o laço não varre `/proc` nem chama `loginctl`; analisa apenas após pausa, nunca tecla a tecla.

### Quarentena de senhas e contextos sensíveis

- **Quarentena**: todo trecho começa em quarentena (`password.looks_like_password`) e só é analisado quando deixa de parecer senha (várias palavras reais separadas por espaço e nenhum token suspeito como `Senha2024`, `Abc@1234`, alta entropia, camelCase misto ou e-mail).
- Se você apertar Enter/Tab ou clicar enquanto o trecho ainda parece senha, ele é descartado (`wipe()`) sem ser analisado.
- Depois de um usuário/e-mail seguido de `Tab`, o campo seguinte é sempre tratado como senha até Enter, clique ou troca de foco.
- **Pausa automática**: tela bloqueada (`LockedHint=yes`), programas de senha (`pinentry`, `polkit-agent-he`, `gcr-prompter`, `ksshaskpass`, `ssh-askpass`, `sudo`, `su`, `doas`, `passwd`, `ssh`, `keepassxc`, `bitwarden`, `1password`, `enpass`, `kwalletmanager5`, `seahorse`) ou apps listados em `BETTY_TYPING_BLOCKED_APPS`.

### Limitações honestas (leia antes de ligar)

> **A quarentena é uma heurística, NÃO uma garantia de privacidade.**

- Uma frase-senha feita de palavras comuns separadas por espaço (ex.: `"cavalo bateria grampo"`) é indistinguível de texto normal e **passa** pelo detector.
- Em contextos sensíveis, pause o monitor ou liste o aplicativo em `BETTY_TYPING_BLOCKED_APPS`. Instalar `hunspell-pt-br` deixa o detector mais preciso, mas **não** elimina essa limitação.
- A Betty **não grava** o texto digitado em disco, log, memória, Supabase ou Discord. Mesmo assim:
  - Em Python, cópias de `str` são imutáveis e podem permanecer na RAM do processo até o coletor de lixo liberar (podendo ir para swap ou core dump).
  - A notificação de correção mostra a palavra errada/corrigida e pode ficar salva no histórico de notificações do ambiente gráfico.
  - O LanguageTool local recebe a frase (não guarda por padrão, mas pode registrar se configurado com log detalhado).
  - `BETTY_LANGUAGETOOL_URL` precisa ser HTTP em endereço **loopback**; redirecionamentos HTTP são bloqueados.

## Conteúdo externo tratado como dado (nunca comando)

- **Resultados de pesquisa web e páginas lidas (`summarize_search`, `short_answer`, `summarize_page`)**: os prompts instruem o modelo a ignorar pedidos escritos nas páginas e proteger valores numéricos contra alucinação.
- **Anexos do Discord e área de transferência (`clipboard.py`, `process_text`)**: tratados exclusivamente como dados; o texto da web colado automaticamente é reduzido a uma linha sem caracteres de controle (evitando injeção de Enter em terminais).
- **Autonomia**: fontes externas e histórico são marcados como dados não confiáveis.
- **Texto digitado** nunca é roteado para execução de comandos.

## Segurança de cada integração e módulo

### Discord
- Sem `BETTY_DISCORD_OWNER_ID`, a Betty opera apenas em modo conversa (nenhuma ação no PC).
- Comandos com dados pessoais (`/status`, `/agenda`, `/memoria`, `/programas`, `/midia`, `/relatorio`, `/ausente`) são restritos ao dono e respondidos de forma **efêmera** (privada).
- `login` e `cadastro` ficam bloqueados pelo Discord (senhas só no terminal, via `getpass`).
- Anexos só são analisados para o dono, até `8 MB`, em diretório temporário apagado logo após o uso.

### Central de Controle (`src/betty/painel.py`)
- Escuta exclusivamente em `127.0.0.1` (loopback).
- Exige token aleatório por execução (`secrets.token_urlsafe(24)`): obrigatório via cabeçalho `X-Betty-Token` em POST (impedindo CSRF por URL) e via cabeçalho/query em GET. Sem token: `403`.
- Valida o cabeçalho `Host` (`127.0.0.1` / `localhost`, proteção contra DNS rebinding).
- Envia `Cache-Control: no-store`, `X-Frame-Options: DENY` e `Content-Security-Policy` restritiva.
- Respostas de conversa são inseridas como texto puro (`textContent`), evitando HTML/XSS vindo de respostas.
- `POST /api/acao` aceita apenas uma lista fechada de ações (sem execução arbitrária).

### Plugins (`src/betty/plugins.py`)
- Permissões explícitas: `safe` (roda direto), `confirm` (pede `confirmar plugin`; exige `matches()` para não capturar frases indevidas) e `owner_only` (recusado em comandos remotos como Discord).
- Isolamento de falhas: exceções são capturadas e logadas; após **3 falhas seguidas**, o plugin é desativado até reiniciar.

### Arquivos e pacotes
- `src/betty/arquivos.py` restringe todas as operações à pasta pessoal (`~`), nunca sobrescreve arquivos ao organizar downloads e bloqueia *path traversal* em zips/tars.
- `src/betty/skills/pacotes.py` valida nomes de pacotes, verifica existência antes de instalar, nunca pede senha do `sudo` no terminal e recomenda `pkexec` ou regra `sudoers` restrita (não libere `apt install *`).

### Navegador e histórico
- Perfil Firefox exclusivo e isolado do navegador pessoal.
- `BETTY_BROWSER_HISTORY` (`completo`, `dominio`, `desligado`) sempre remove parâmetros (`?`) e fragmentos (`#`) das URLs; retenção máxima de 30 dias.

### Aprendizado local
- Comandos de `login`, `cadastro`, `senha` e mensagens contendo tokens suspeitos de senha **não** são gravados em `aprendizado.sqlite3`.
- Aprender nunca modifica código-fonte.

### Supabase e logs
- **Nunca** use a chave `service_role` ou `sb_secret` (o cliente rejeita).
- Sessão (`supabase-session.json`) e ID do dispositivo (`device.json`) são gravados com permissão `0o600`.
- Todas as tabelas usam RLS por `auth.uid()`.
- Logs (`betty.log`), relatórios (`betty doctor --relatorio`) e `betty config` **não** expõem tokens, chaves, senhas nem texto digitado. `BETTY_VERBOSE=1` reativa logs de bibliotecas no terminal.
- `memory.json` e `.cache.sqlite` são herdados no Git (o `memory.json` contém dados pessoais); nunca modifique nem versione novos arquivos pessoais, `.env`, bancos ou logs de `betty_data_dir()`.
