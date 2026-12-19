# Memória e aprendizado

A Betty combina três camadas locais de persistência para fatos, relações e padrões de uso: a memória legada (`memory.json`), a memória estruturada v2/v3 em SQLite (`memory.db`) e o aprendizado local de uso (`aprendizado.sqlite3`).

## 1. Memória legada (`memory.json`)

Implementada em `src/betty/memory.py` (no diretório de execução atual).

- **`load_memory()`**: carrega o dicionário salvo em `memory.json` (retorna `{}` se não existir).
- **`save_memory(key, value)`**: grava de forma atômica (arquivo temporário + `os.replace`), enfileira upsert na sincronização Supabase (`betty_memory`) e espelha fatos do usuário (`str`, `int`, `float`, exceto chaves `autonomy:`) na memória estruturada v2 (quando já aberta).
- **`get_memory(key)`**: recupera um valor pela chave.
- **`apply_remote_memory(key, value=None, *, deleted=False)`**: aplica alterações vindas da sincronização sem enfileirar de volta.
- Chaves internas usadas pela autonomia ficam neste arquivo: `knowledge:*`, `autonomy:state`, `autonomy:history`, `autonomy:interests:lucas`, `autonomy:interests:betty`, `autonomy:interest_observations`, `autonomy:last_discovery_announcement`.

> **Aviso de segurança:** `memory.json` está versionado no repositório por herança e contém dados pessoais; não o modifique em commits de código/documentação.

## 2. Memória estruturada v2 e v3 (`memory.db`)

Implementada em `src/betty/memory_store.py`, salva em `<dados>/memory.db` (`betty_data_dir() / "memory.db"`). O esquema é versionado (`SCHEMA_VERSION = 3`) com migrações automáticas.

### Tipos de memória (v2 + v3)

| Tipo | Uso | Expiração padrão | Variável de expiração (`0` = nunca) |
|---|---|---|---|
| `episodic` | Acontecimentos (lembretes, conversas curtas, eventos) | 90 dias (conversas: 30 dias) | `BETTY_MEMORY_EPISODIC_DAYS` |
| `semantic` | Fatos e conhecimentos ("nome: Ana") | nunca | `BETTY_MEMORY_SEMANTIC_DAYS` |
| `preference` | Preferências ("editor favorito: VS Code") | nunca | `BETTY_MEMORY_PREFERENCE_DAYS` |
| `project` | Projetos em andamento | nunca | `BETTY_MEMORY_PROJECT_DAYS` |
| `procedural` | Como fazer algo ("para resolver X, faça Y") — **v3** | nunca | `BETTY_MEMORY_PROCEDURAL_DAYS` |

### Recursos da v2

- **Espelhamento e importação única**: fatos salvos com `save_memory()` são espelhados aqui; o `memory.json` antigo é importado **uma vez** (sem ser apagado), ignorando chaves `autonomy:`.
- **Recuperação automática**: memórias relevantes (palavras em comum + recência + confiança + bônus para `preference`/`semantic`) entram no prompt da conversa (`context_for()`, limite de `900` caracteres).
- **Contradições**: um valor novo para a mesma `key` supera o antigo (`superseded_by`), que permanece no histórico e aparece em `uv run betty memoria`.
- **Expiração e consolidação**: `keep(id)` remove a expiração; na inicialização (`prepare_storage`), memórias expiradas são removidas (`purge_expired`) e duplicatas ativas são consolidadas (`consolidate`).

### Recursos da v3 (grafo de entidades e relações)

- **Entidades** (`entities`): `pessoa`, `projeto`, `lugar`, `coisa`.
- **Relações** (`relations`): ligam origem → relação → destino e referenciam a memória de origem.
- **Frases reconhecidas (`commands/memoria.py`)**:
  - `"lembra que Ana trabalha no projeto Atlas"` → relação `Ana — trabalha em → Atlas` (tipo `projeto`).
  - `"lembra que Pedro é meu irmão"` → pessoa `Pedro` com relação `irmão`.
  - `"o que você sabe sobre Ana"` / `"quem é Ana"` → lista memórias e relações ligadas à entidade.
  - `"como eu faço X"` / `"como resolvo X"` → busca memórias `procedural`.
- **Ligação automática (`_auto_link`)**: menções como `"meu irmão Pedro"` ou `"projeto Atlas"` são ligadas automaticamente às entidades correspondentes (e memórias `project` ligam a própria chave).
- **Recuperação por contexto**: memórias ligadas a uma entidade citada na pergunta ganham reforço (+1) no ranking de `recall()`.
- **Memória de conversa**: cada conversa deixa apenas uma memória episódica curta (até 5 palavras-chave do assunto e o humor fictício da Betty), com expiração de **30 dias** (`humor.remember_conversation`).
- **Backup**: `uv run betty backup` inclui `memories.json`, `memory_graph.json` (entidades, vínculos e relações) e `features.json`, além de `memory.json` e `agenda.json`.

## 3. Aprendizado local de uso (`aprendizado.sqlite3`)

Implementado em `src/betty/aprendizado.py`, salvo em `<dados>/aprendizado.sqlite3`. Pode ser desligado com `BETTY_LEARNING=0` ou pausado no gerenciador (`learning`).

- **O que registra**:
  - Contagem e horário das ações do roteador executadas (`actions`).
  - Assinaturas normalizadas de comandos repetidos (`commands`: minúsculas, sem acentos, prefixo `"betty"` removido e números trocados por `#`, máx. `120` caracteres), taxa de sucesso/falha, horários e últimos 30 dias distintos.
  - Erros recorrentes (`errors`: tipo da exceção + assinatura).
  - Soluções ensinadas pelo usuário (`solutions`: `"lembra que para resolver X, Y"` — também salvas como memória `procedural` na v3).
- **Privacidade**: comandos de `login`, `cadastro`, `senha` ou com tokens que pareçam senha (`password.token_is_suspicious`) **não são registrados**.
- **O que faz com isso**:
  - Relatório (`"o que você aprendeu"`): skills mais usadas, erros que se repetem (≥ 3 ocorrências), horários mais tranquilos (com ≥ 30 ações totais) e sugestões de automação.
  - Sugestões de automação (`"sugestões de automação"`): quando o mesmo comando repete ≥ 3 vezes no mesmo horário em ≥ 3 dias diferentes (com mais sucessos que falhas), sugere criar tarefa ou lembrete recorrente.
  - Consulta de soluções (`"como resolvo X"`).
- **Desfazer**: `"esquece o aprendizado sobre X"` apaga comando, erros e desativa soluções correspondentes; `"apaga o aprendizado"` zera todas as tabelas (exige **`confirmar apagar aprendizado`** em 60 s; não mexe na memória pessoal).
- **Regra absoluta**: aprender **nunca** altera o código-fonte da Betty nem aplica automações sozinho.
