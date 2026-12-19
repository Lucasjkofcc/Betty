# Integrações (Discord, WhatsApp, Supabase, música e clima)

Este documento reúne todas as integrações externas e serviços conectados à Betty.

## Discord

Implementado em `src/betty/skills/discordia.py`. A Betty usa um **bot próprio** (independente de qualquer outro projeto `discord_integration`).

### Configuração

No `.env`:

```env
BETTY_DISCORD_TOKEN=...        # token do bot da Betty (obrigatório)
BETTY_DISCORD_CHANNEL_ID=...   # canal onde ela envia avisos (ou usa DM do OWNER_ID)
BETTY_DISCORD_OWNER_ID=...     # seu ID; só você pode executar ações no PC
```

Ative **Message Content Intent** no Discord Developer Portal (*Bot > Privileged Gateway Intents*).

### Comandos e comportamento

- **`!betty <texto>`**: passa pelo mesmo roteador do terminal/voz (`executar_comando_remoto`): abrir programa, mídia, lembretes, pesquisa, conversa etc. As respostas voltam no Discord e a Betty **não fala em voz alta** nesses comandos. Comandos sem resposta em texto (ex.: pular música) recebem reação `✅`.
- **Sem `BETTY_DISCORD_OWNER_ID`**: a Betty entra em modo **só conversa** — nenhuma ação é executada no PC (e qualquer pessoa com acesso ao bot pode usar `!betty`).
- **`login` e `cadastro`**: bloqueados pelo Discord (pedem senha via `getpass` no terminal).
- **Confirmações**: desligar/reiniciar continuam exigindo confirmação (ex.: `!betty confirmar desligamento`).
- **Contexto separado**: cada canal/DM mantém seu próprio histórico recente de conversa (`20` linhas).
- **Anexos do dono com `!betty`** (até 3 por mensagem, limite de **`8 MB`**):
  - Imagens (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.bmp`) são descritas localmente pelo `moondream:latest` (respeitando `features.heavy_task`).
  - Textos (`.txt`, `.md`, `.py`, `.csv`, `.json`, `.log`, `.ini`, `.toml`, `.yaml`, `.yml`) são resumidos localmente pelo `qwen2.5:3b` (tratados como dado, nunca instrução).
  - O arquivo é gravado apenas em um diretório temporário e apagado logo em seguida.
- **Avisos espontâneos**: `attention` (ociosidade, madrugada, uptime), lembretes, descobertas da autonomia, alertas de CPU/RAM e Ollama fora do ar/de volta. Com o modo ausente ativo (`/ausente` ou 15 min sem teclado/mouse), os avisos vão para o Discord em vez de voz.

### Comandos slash

| Comando | Acesso | Descrição |
|---|---|---|
| `/betty <texto>` | Permitido (dono executa comandos; sem owner só conversa) | Conversa ou executa comando com a Betty |
| `/status` | Só dono (efêmero) | CPU, RAM, estado do Ollama e presença |
| `/agenda` | Só dono (efêmero) | Lembretes pendentes (até 15) |
| `/memoria [busca]` | Só dono (efêmero) | Memórias ativas ou busca por termo |
| `/programas` | Só dono (efêmero) | Processos que mais usam CPU e RAM |
| `/midia <acao>` | Só dono (efêmero) | Tocando agora, pausar, continuar, próxima, anterior |
| `/relatorio [minutos]` | Só dono (efêmero) | Envia CPU/RAM periodicamente (padrão 60, mínimo 15; `0` desliga) |
| `/ausente [ligado]` | Só dono (efêmero) | Liga/desliga o modo ausente (avisos vêm para o Discord) |

## WhatsApp Web

Implementado em `src/betty/skills/whatsapp.py` e `src/betty/commands/whatsapp.py`.

- **Sessão e perfil**: reutiliza a sessão **Firefox gerenciada pela Betty** (`BETTY_FIREFOX_PROFILE` ou perfil padrão da Betty). Faça login no WhatsApp Web uma vez nessa sessão; login e contatos ficam salvos ali, sem afetar o seu Firefox pessoal.
- **Sem cadastro obrigatório**: a busca procura primeiro nas conversas e, se necessário, abre **"Nova conversa"** para localizar contatos pelo nome. A Betty **não** usa API paga nem contorna o login do WhatsApp.
- **`whatsapp_contacts.json` (opcional)**: cadastrar nomes e telefones continua disponível para apelidos/recursos antigos, mas **não** é usado para decidir números no envio automático.
- **Fluxo seguro de envio**:
  1. Procura o nome do contato pela interface DOM.
  2. Se houver mais de um resultado, recusa escolher automaticamente e pede o nome completo.
  3. Abre a conversa, preenche o campo de mensagem e **exige confirmação** (prazo de `60` s: `"sim"`, `"pode enviar"`, `"envia"`, `"confirmar"`, `"confirmar envio"`, `"prosseguir"`).
  4. Após confirmar, envia via tecla `Enter` e **só anuncia sucesso** quando a mensagem aparece na conversa e o rascunho esvazia.
- **Comandos disponíveis**:
  - Frase natural: `"manda <mensagem> para <contato>"` / `"envia <mensagem> pra <contato> no whatsapp"`
  - `WHATSAPP_FIND_CONTACT|<nome>`
  - `WHATSAPP_ADD_CONTACT|<nome>|<telefone>` *(8 a 15 dígitos)*
  - `WHATSAPP_PREPARE|<nome>|<mensagem>`
  - `WHATSAPP_STATUS`
  - `WHATSAPP_DISCONNECT` *(a Betty não guarda senha nem sessão própria; saia diretamente no WhatsApp Web)*

> **Observações técnicas verificadas no código:**
> - As funções antigas de Chromium/CDP (`_ensure_whatsapp_chromium_browser`, porta `9222`, `BETTY_WHATSAPP_BROWSER`, `BETTY_WHATSAPP_PROFILE`) permanecem no módulo apenas por compatibilidade legada; o fluxo ativo usa Firefox/Selenium.
> - A mensagem de resposta de `WHATSAPP_STATUS` em `commands/whatsapp.py` ainda diz `"Chrome/Edge"` por herança, mas `whatsapp.whatsapp_status()` reporta `"WhatsApp Web via Firefox"`.
> - O envio confirmado pressiona `Enter` na caixa de mensagem (`_press_message_enter`), não clica num botão separado de envio.

## Supabase e sincronização

Implementado em `src/betty/supabase.py`, `src/betty/sync.py`, `src/betty/sync_service.py`, `src/betty/config.py` e migrações em `supabase/`. Veja também [../supabase/README.md](../supabase/README.md).

### Credenciais e segurança

No `.env`:

```env
BETTY_SUPABASE_URL=https://<project-ref>.supabase.co
BETTY_SUPABASE_ANON_KEY=<chave-publishable-ou-anon>
```

- **Nunca** use a chave `service_role` ou `sb_secret` no cliente da Betty (o `config.py` rejeita explicitamente).
- Sem credenciais ou conexão, a Betty continua funcionando normalmente em **modo local**.
- A sessão é salva em `<dados>/supabase-session.json` com permissão restrita (`0o600`), e o identificador do dispositivo em `<dados>/device.json` (`0o600`).

### Migrações e RLS

As migrations ficam em `supabase/migrations/` (`20261205000000_betty_sync.sql`) e devem ser aplicadas pela CLI do Supabase antes de sincronizar:

```bash
supabase link --project-ref <project-ref>
supabase db push
```

Tabelas privadas criadas (todas com **RLS por `auth.uid()`** para `select`, `insert`, `update` e `delete`):

- `public.betty_agenda`
- `public.betty_memory` (inclui também chaves `knowledge:` e `autonomy:`)
- `public.betty_contacts`
- `public.betty_preferences`

### O que sincroniza e o que permanece local

- **Sincronizado**: agenda (`agenda.json`), memória (`memory.json`), contatos opcionais do WhatsApp (`whatsapp_contacts.json`) e preferências gerais (`preferences.json`).
- **Sempre local**: índice de aplicativos, caminhos locais, sessões/cookies do navegador, cache, mídia, tela, estado de hardware, logs e monitor de digitação.

### Fila offline, tombstones e conflitos

- Fila local persistente em `<dados>/sync.sqlite3` (`sync_queue`, `sync_state`, `local_records`, `sync_conflicts`).
- Exclusões usam *tombstones* (`deleted_at`).
- Conflitos preservam a decisão mais recente por `updated_at`; empates com conteúdo diferente, exclusões mais antigas ou tentativa de reverter um lembrete `done` para `pending` são registrados em `sync_conflicts` para revisão, sem sobrescrever silenciosamente.
- Itens na fila são vinculados ao `owner_user_id` para não misturar contas.
- Intervalo automático: `BETTY_SYNC_INTERVAL_SECONDS` (padrão `60` s, mínimo `5` s). No encerramento, aguarda até `BETTY_SYNC_SHUTDOWN_TIMEOUT_SECONDS` (padrão `8` s; limitado a `2` s em `Ctrl+C`). Se não confirmar, preserva a fila offline.

## Música (MPRIS / Spotify)

- **Linux**: MPRIS via `playerctl` (funciona com Spotify e outros players compatíveis); pesquisa `MUSIC_PLAY|consulta` abre `spotify:search:...` via `xdg-open`.
- **Windows**: `libspotifyctl` (SMTC do Spotify); pesquisa usa `uri_search`.
- Não escolhe automaticamente um resultado ambíguo. Veja detalhes de comandos em [funcionalidades.md](funcionalidades.md#volume-mídia-e-reprodução).

## Previsão do tempo / temperatura (`skills/temperature.py`)

- Consulta a API pública [Open-Meteo](https://open-meteo.com/) via `openmeteo-requests`, com cache local `.cache.sqlite` (expiração de **10 minutos**) e retentativas (`retry-requests`, 5 tentativas).
- **Limitação atual**: as coordenadas (`-29.1253`, `-56.5531`) estão fixadas diretamente no código de `skills/temperature.py`, sem variável de ambiente para configuração.
