# Nexus2 — Documentazione Tecnica

## Panoramica

Nexus2 è un sistema di GDR testuale AI-powered ambientato nel mondo fantasy di Eldoria. Combina tre componenti principali:

1. **Wiki persistente** basata su file markdown, letta e scritta dagli NPC tramite tool calling
2. **Agenti NPC** guidati da LLM con personalità, stato del gioco e integrazione Second Life
3. **Analizzatore psicologico** del player che traccia tratti comportamentali cross-session

Il sistema è progettato per girare NPC in-world in un sim Second Life, con il server HTTP che funge da pannello di controllo e memoria persistente.

---

## Stack tecnologico

| Layer | Tecnologia |
|---|---|
| Web server | Python stdlib `http.server.ThreadingHTTPServer` (porta 6001) |
| LLM backend | DeepSeek V4-Flash (default) o OpenRouter via API OpenAI-compatible |
| SDK LLM | `openai` Python SDK (client universale) |
| Wiki storage | File `.md` flat su filesystem — nessun database |
| Parallelismo | `concurrent.futures.ThreadPoolExecutor` stdlib |
| Grafo wiki | vis.js 9.1.9 via CDN |
| Variabili d'ambiente | `python-dotenv` |
| Logging rich | `rich` (opzionale, fallback a print) |

Dipendenze esterne minime: nessun web framework, nessun ORM, nessun message broker.

---

## Struttura del progetto

```
nexus2/
├── main.py                    # HTTP server, routing, rendering HTML/Markdown
├── wiki.py                    # Storage wiki, tool definitions per LLM
├── generate_conversation.py   # Logica agente NPC, profilo player, comandi SL
├── llm.py                     # Client LLM, agent loop tool-calling
├── .env                       # API keys e configurazione provider
│
├── NPCs/                      # Definizioni NPC in JSON
│   ├── tavern.jorin.json
│   ├── city.cassian.json
│   └── ...
│
├── wiki/                      # Pagine wiki markdown (generate e manuali)
│   ├── index.md               # Indice auto-generato
│   ├── Lore.md
│   ├── Jorin.md
│   ├── Profilo Giocatore - Claudio.md
│   ├── Inventario Giocatore - Claudio.md
│   └── conversations/         # Trascrizioni sessioni salvate
│       └── Jorin-Claudio-20260501_120000.md
│
├── raw/                       # Documenti sorgente (non modificati dall'LLM)
├── cache/                     # Cache risposte QA
└── .venv/                     # Virtualenv Python
```

---

## Moduli core

### `llm.py` — Client LLM e agent loop

Unico punto di accesso a tutti i provider LLM. Supporta DeepSeek e OpenRouter tramite l'SDK OpenAI (API-compatible).

#### Funzioni principali

**`chat(prompt, model, system, response_format, timeout)`**
Chiamata LLM semplice (una sola richiesta, nessun tool). Usata per analisi veloci.

**`chat_fast(prompt, system, response_format, timeout)`**
Alias di `chat()` con il modello "fast" configurato. Usato per analisi secondarie non bloccanti.

**`agent(prompt, tools, dispatch, model, system, label, on_tool, response_format, timeout)`**
Agent loop tool-calling. Continua a iterare finché il modello non smette di chiamare tool.

```
while True:
    response = client.chat.completions.create(model, messages, tools)
    if no tool_calls:
        return content, stats
    for tc in tool_calls:
        result = dispatch[tc.function.name](args)
        messages.append(tool_result)
```

Restituisce `(content: str, stats: dict)` con `elapsed`, `turns`, `prompt_tokens`, `completion_tokens`, `cost_usd`.

#### Configurazione provider

Controllata da `LLM_PROVIDER` in `.env` (`deepseek` o `openrouter`).

| Variabile | Descrizione |
|---|---|
| `LLM_PROVIDER` | `deepseek` (default) o `openrouter` |
| `DEEPSEEK_API_KEY` | API key DeepSeek |
| `DEEPSEEK_DEFAULT_MODEL` | Modello DeepSeek (default: `deepseek-v4-flash`) |
| `OPENROUTER_API_KEY` | API key OpenRouter |
| `OPENROUTER_DEFAULT_MODEL` | Modello principale OpenRouter |
| `OPENROUTER_FAST_MODEL` | Modello secondario per chiamate veloci |

#### Calcolo costi

Costi calcolati automaticamente per token (USD). DeepSeek supporta `cached_tokens` per input con cache prefix.

---

### `wiki.py` — Storage e tool definitions

Gestisce tutta la persistenza su filesystem. Espone le stesse funzioni sia come API Python che come tool definitions JSON per l'LLM.

#### Directories

```python
WIKI_DIR         = nexus2/wiki/           # Pagine lore + player
CONVERSATIONS_DIR = nexus2/wiki/conversations/  # Trascrizioni
CACHE_DIR        = nexus2/cache/          # Cache QA
RAW_DIR          = nexus2/raw/            # Sorgenti immutabili
```

#### Funzioni wiki

| Funzione | Descrizione |
|---|---|
| `read_page(title)` | Legge pagina (esatto → case-insensitive → content search fallback) |
| `write_page(title, content)` | Crea/sovrascrive pagina + aggiorna cache in memoria |
| `append_page(title, content)` | Appende contenuto a pagina esistente |
| `delete_page(title)` | Elimina pagina (protegge `index` e `log`) |
| `list_pages()` | Lista tutti i titoli (JSON string) |
| `search_pages(query)` | Ricerca full-text su titoli e contenuto |
| `rebuild_index()` | Rigenera `wiki/index.md` con summary e link di ogni pagina |

#### Funzioni conversazioni

| Funzione | Descrizione |
|---|---|
| `save_conversation(npc, player, content)` | Salva trascrizione in `conversations/` con timestamp |
| `list_conversations()` | Lista filenames ordinati per data desc |
| `filter_conversations(npc, player, date_min, date_max, npc_exact, player_exact, sort)` | Filtra con parsing metadata da filename |
| `read_conversation(filename)` | Legge ultime 7 righe di dialogo (esclude JSON commands) |
| `conversation_metadata(filename)` | Estrae npc/player/timestamp dal filename |

#### Naming convention pagine

```python
"Profilo Giocatore - {player}"           # Profilo psicologico
"Inventario Giocatore - {player}"        # Inventario + crediti
"Sommario della Conversazione - {stem}"  # Riassunto conversazione
"Comandi della Conversazione - {stem}"   # Log comandi SL per conversazione
"Riferimento Comandi"                    # Documentazione formato comandi
```

#### Tool definitions per LLM (`TOOLS` + `DISPATCH`)

`wiki.TOOLS` è la lista di tool definitions nel formato OpenAI function-calling. `wiki.DISPATCH` è il dict `name → callable`. Gli NPC hanno accesso solo a `read_page` e `search_pages` (sottoinsieme di sola lettura).

---

### `generate_conversation.py` — Agente NPC e profilo player

Modulo centrale. Gestisce il ciclo di vita di una sessione conversazionale: dalla costruzione del prompt alla gestione dei reward, dall'analisi psicologica alla compilazione dei comandi Second Life.

#### Flusso di un turno (`run_single_turn`)

```
1. ThreadPool(2):
   ├── prefetch_lore(npc_data, user_text, turns)    ← legge fino a 6 pagine wiki in parallelo
   └── load_player_state(player_name)               ← inventario + crediti

2. build_agent_prompt(...)                          ← costruisce prompt con:
   ├── Memoria rilevante (token overlap scoring su turns storici)
   ├── Scambio recente (ultimi 6 scambi)
   ├── Lore pre-caricata
   └── Hint reward/teleport

3. llm.agent(prompt, tools=[read_page, search_pages], ...)
   └── NPC risponde con JSON: {dialogue, commands}

4. validate_commands(commands, npc_data)            ← whitelist animazioni/expressions
5. apply_state_changes(player, commands, npc_data)  ← applica give/remove/credits
6. enforce_nexus_reward_rules(...)                  ← logica reward deterministica
7. force_state_from_context(...)                    ← LLM secondario per teleport/notecard
8. compile_sl_commands(...)                         ← stringa per LSL

9. ThreadPool(2):
   ├── _llm_conv_analysis()    ← topics + summary real-time (fast model)
   └── load_player_state()     ← stato aggiornato

10. [dopo save] update_player_profile_async()       ← thread daemon, non bloccante
```

#### Sistema reward

La logica reward è **deterministica** e separata dal modello:

- `enforce_nexus_reward_rules()` controlla se il player ha l'item richiesto (o i crediti) E ha accettato l'offerta (keyword matching in italiano)
- `apply_state_changes()` applica direttamente le variazioni di stato libere dal modello, ma **blocca** give/remove protetti dall'NPC (gestiti esclusivamente da `enforce_nexus_reward_rules`)
- `force_state_from_context()` usa un LLM fast per rilevare teleport e notecard non emessi dal modello principale

Questo design evita che il modello possa auto-assegnarsi reward o rimuovere item protetti.

#### Costruzione del prompt (`build_agent_prompt`)

La memoria storica della conversazione è compressa con **token overlap scoring**: le righe più rilevanti semanticamente rispetto alla domanda corrente vengono selezionate tra gli scambi più vecchi (max 4), mentre i 6 scambi più recenti sono sempre inclusi integralmente.

#### Sistema comandi SL (`compile_sl_commands`)

Compila una stringa nel formato atteso dagli script LSL del sim:

```
[lookup=giocatore;llSetText=Benvenuto!;face=express_smile;anim=STAND TALK 1;notecard=Diario_Jorin|contenuto...] [TELEPORT_TO:Garin]
```

---

### `main.py` — HTTP server e rendering

Server HTTP multi-threaded basato su `ThreadingHTTPServer` stdlib. Nessun framework.

#### Routes

| Method | Path | Descrizione |
|---|---|---|
| GET | `/` | Home page con wiki index |
| GET | `/page/{title}` | Visualizza pagina wiki |
| GET | `/page/{title}/edit` | Editor markdown |
| POST | `/page/{title}/edit` | Salva modifica pagina |
| GET | `/search?q=` | Ricerca full-text |
| GET | `/conversations` | Lista conversazioni con filtri |
| GET | `/conversation/{filename}` | Visualizza trascrizione |
| POST | `/conversations/delete` | Elimina conversazioni per NPC o player |
| GET | `/players` | Lista pagine player |
| GET | `/graph` | Grafo interattivo wiki (vis.js) |
| GET | `/chat` | Selezione NPC per nuova chat |
| POST | `/chat` | Crea sessione e redirect |
| GET | `/chat/{session_id}` | UI chat live |
| POST | `/api/chat/{session_id}` | Invia messaggio (JSON API) |
| POST | `/api/chat/{session_id}/save` | Salva sessione |

#### Rendering Markdown

Renderer custom inline — nessuna libreria. Supporta: `# ## ###`, `- liste`, `` ``` `` blocchi codice, `[[WikiLink]]` e `[[Link|display]]` con auto-link alle pagine wiki.

#### Grafo wiki (`/graph`)

Legge tutte le pagine lore, estrae link `[[...]]`, calcola inbound count per dimensione nodo. Nodi colorati per tipo: arancione (NPC), blu (Lore), verde (Player). Visualizzazione interattiva con vis.js, click su nodo apre la pagina wiki.

#### Sessioni live

Dizionario in memoria `_SESSIONS: dict[str, dict]` con lock thread-safe. Ogni sessione contiene `npc_name`, `player_name`, `npc_data`, `system_prompt`, `turns`, `reward_done`, `cumulative`. Le sessioni sono in-memory only (no persistenza tra restart).

#### Hot reload

Thread watcher su `main.py` e `wiki.py`: al cambio di mtime esegue `os.execv()` per riavviare il processo.

---

## Sistema NPC

### Struttura JSON

Ogni NPC è definito in `NPCs/{area}.{nome}.json`. Campi rilevanti:

```json
{
  "name": "Jorin",
  "area": "Tavern",
  "role": "Custode di Sogni Perduti",
  "motivation": "...",
  "animations": "TALK SIT 1, TALK SIT 2, STAND TALK 1, TALK 2",
  "facial_expressions": "express_smile, express_laugh, express_toothsmile",
  "lookup": "giocatore, diario_sogni, ...",
  "llsettext": "descrizione capacità llSetText",
  "teleport": "108,228,29",
  "required_item": "trucioli_ferro",
  "required_quantity": "1",
  "treasure": "ciotola_offerta_sacra",
  "reward_credits": "0",
  "trading_rules": "...",
  "notecard_feature": "...",
  "ai_behavior_notes": "istruzioni per il modello",
  "dialogue_hooks": "frasi trigger per la conversazione"
}
```

### System prompt

Il system prompt è costruito dinamicamente da `build_system_prompt()` e include:
- Identità e tono del personaggio
- Stato attuale del player (inventario, crediti)
- Contesto interazioni Nexus (animazioni consentite, reward, teleport)
- Regole comportamentali specifiche per NPC
- Formato JSON obbligatorio di output

Cassian ha un system prompt personalizzato (tono aristocratico, hook politici). Gli altri NPC usano un template generico con tono accogliente.

---

## Profilo psicologico del player

### Struttura del profilo

Il profilo è salvato come pagina wiki `Profilo Giocatore - {player}` in formato markdown, parsato da `_parse_profile_from_wiki()`.

```
# Profilo Psicologico - Claudio

Stile di interazione: ...
Percezione del Velo: ...
Orientamento filosofico: information_seeking

## Tratti Principali

- curiosity: 7/10
- caution: 4/10
- empathy: 6/10
- skepticism: 8/10
- pragmatism: 5/10
- aggression: 2/10
- deception: 1/10
- honor: 7/10

## Motivazioni Inferite
## Fiducia
## Esperienze e Cambiamenti
## Achievements
## Note LLM
```

### Aggiornamento asincrono

Dopo `save_session()`, viene lanciato `update_player_profile_async()` in un thread daemon. Il worker:

1. Chiama `llm.chat_fast()` con il testo completo del dialogo e il profilo corrente
2. Il modello aggiorna i tratti su scala 1-10 e produce una nota qualitativa
3. Il profilo aggiornato viene scritto su wiki
4. `sync_player_pages()` sincronizza inventario e profilo

Il profilo è cross-session: NPCs diversi leggono lo stesso profilo e possono adattarsi al comportamento storico del player.

---

## Pre-fetch lore parallelo

`prefetch_lore()` legge in parallelo (fino a 6 thread) le pagine wiki più probabilmente rilevanti per la domanda del player, prima della chiamata al modello principale:

1. Pagina wiki dell'NPC corrente
2. Pagine standard: `Il Velo`, `Theron`, `Eldoria`
3. Parole capitalizzate estratte da `user_text` (possibili nomi propri)
4. Parole capitalizzate dagli ultimi 6 scambi della conversazione

Il contenuto (snippet 200 chars per pagina) viene iniettato nel prompt come sezione `## Lore contestuale`. Il modello usa il contesto pre-caricato e chiama `read_page`/`search_pages` solo per dettagli non presenti.

---

## Integrazione Second Life

Il sistema è progettato per controllare NPC in-world in un sim Second Life tramite script LSL che comunicano con il server HTTP.

### Formato sl_commands

```
[lookup=TARGET;llSetText=TESTO;face=EXPRESSION;anim=ANIMATION;teleport=COORDS;notecard=NOME|CONTENUTO] [TELEPORT_TO:NPC] [OFFER_TELEPORT]
```

- `lookup`: oggetto/persona verso cui l'NPC guarda
- `llSetText`: testo flottante sopra la testa dell'NPC (max 60 chars)
- `face`: espressione facciale (whitelist per NPC)
- `anim`: animazione body (whitelist per NPC)
- `teleport`: coordinate SL per teleport diretto del player
- `notecard`: consegna documento in-world (nome + contenuto, max 600 chars)
- `[TELEPORT_TO:Nome]`: routing verso altro NPC del sim
- `[OFFER_TELEPORT]`: NPC offre teleport alla propria destinazione

### Coordinate NPC nel sim

Ogni NPC ha coordinate SL nel campo `teleport` del JSON (es. `"108,228,29"`). Il sistema risolve i nomi NPC verso le rispettive coordinate quando il modello emette `teleport_to`.

---

## Configurazione

### `.env`

```env
LLM_PROVIDER=deepseek           # deepseek | openrouter
DEEPSEEK_API_KEY=sk-...
DEEPSEEK_DEFAULT_MODEL=deepseek-v4-flash

OPENROUTER_API_KEY=sk-or-...
OPENROUTER_DEFAULT_MODEL=openai/gpt-4.1-mini
OPENROUTER_FAST_MODEL=google/gemini-2.0-flash-001
OPENROUTER_APP_URL=http://localhost
OPENROUTER_APP_TITLE=Nexus2

WIKI_BASE_PATH=                 # Prefisso path per reverse proxy (es. /nexus)
```

### Avvio

```bash
python main.py
# Wiki browser: http://127.0.0.1:6001
```

### Generazione conversazione da CLI

```bash
python generate_conversation.py --npc Jorin --player Claudio --turns 5
python generate_conversation.py --npc Cassian --player Claudio \
  --user-turns "Cosa pensi del Velo?|Quanto costa la pergamena?|Accetto"
```

---

## Flusso dati completo

```
Player (browser) → POST /api/chat/{id}
    │
    ├── prefetch_lore() ──────── wiki/*.md (parallelo, fino a 6)
    │
    ├── llm.agent()
    │   ├── DeepSeek/OpenRouter API
    │   └── tool calls → wiki.read_page / wiki.search_pages
    │
    ├── validate_commands()      whitelist NPC
    ├── apply_state_changes()    filesystem wiki
    ├── enforce_nexus_reward_rules()  logica deterministica
    ├── force_state_from_context()    LLM fast secondario
    ├── compile_sl_commands()    stringa LSL
    │
    ├── _llm_conv_analysis() ─── LLM fast (parallelo, non bloccante)
    │
    └── JSON response → browser

[su save]
    └── update_player_profile_async() → LLM fast → wiki/Profilo Giocatore - X.md
```

---

## Scelte architetturali notevoli

**Nessun database**: lo storage su file `.md` rende la wiki leggibile direttamente da umani e strumenti esterni. La cache in memoria (`_page_cache`) ammortizza le letture ripetute.

**Reward deterministico**: la logica di give/remove item è gestita da codice Python, non delegata al modello. Il modello può suggerire ma non eseguire direttamente variazioni di stato protette — previene exploit e comportamenti inconsistenti.

**Prompt con memoria compressa**: invece di inviare l'intera storia della conversazione, viene calcolato il token overlap tra la domanda corrente e gli scambi storici. Solo i più rilevanti vengono inclusi, insieme agli ultimi 6 sempre-inclusi.

**Tool access differenziato**: gli NPC in conversazione hanno accesso solo a `read_page` e `search_pages` (sola lettura). Le scritture wiki avvengono esclusivamente dal layer Python, mai direttamente dal modello durante il dialogo.
