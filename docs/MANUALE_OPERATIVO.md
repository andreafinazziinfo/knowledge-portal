# Manuale Operativo — Knowledge Portal

> **Piattaforma**: Knowledge Portal, portale di architettura software e server MCP in sola lettura
> **Versione**: 1.1.0 (`knowledge_portal.__version__`)
> **Licenza**: Apache 2.0
> **Lingua**: italiano. Riferimenti in inglese: [README](../README.md), [ARCHITECTURE](ARCHITECTURE.md), [SECURITY](../SECURITY.md).

---

## 1. Introduzione & Architettura

**Knowledge Portal** scansiona un repository (AST per Python, parser a struttura/regex per gli altri linguaggi e per i
file di configurazione), scrive artefatti JSON (grafo delle dipendenze, schema DB, rotte API, flussi di processo,
report di salute e audit) e li espone in tre modi: un portale web interattivo, un'API HTTP JSON e un server MCP in sola
lettura per gli agenti AI. Il runtime usa solo la **libreria standard di Python (3.10+)**: `dependencies = []`.

### Funzionalità principali

1. **Scanner poliglotta**: Python, TypeScript/JavaScript, Vue 3 (e Pinia), Go, Rust, C/C++, Java/Kotlin, C# e SQL
   (tabelle, colonne, chiavi primarie ed esterne). Un extra opzionale `treesitter` aggiunge un backend di parsing.
2. **Floorplan SVG** generato da `architecture.yaml` (`knowledge-portal floorplan`).
3. **Database & Schema Lineage**: schede tabella e grafo relazionale a partire dai file SQL.
4. **Dashboard adattiva**: legge `data/views-manifest.json` e nasconde le viste senza dati.
5. **Analytics sul grafo**: cicli di dipendenze e nodi orfani.
6. **Health & Audit Center**, report Markdown/SARIF 2.1.0 e comando `gate` per la CI.
7. **Server MCP**: 37 tool in sola lettura e 22 risorse `portal://`; con `--code-mode` solo 2 tool (vedi sezione 3.6).
8. **Esportatore statico "zero-server"** (`knowledge-portal export`), adatto a GitHub Pages.
9. **Immagine Docker** su GHCR: `ghcr.io/andreafinazziinfo/knowledge-portal`.

I numeri misurati (budget di token, conteggi, tempi di scansione) sono in [BENCHMARKS.md](BENCHMARKS.md).

---

## 2. Installazione

### Metodo A: da sorgente (Python)

```bash
git clone https://github.com/andreafinazziinfo/knowledge-portal.git
cd knowledge-portal
python3 -m venv .venv && . .venv/bin/activate      # su Windows: .\.venv\Scripts\Activate.ps1
pip install -e .                                   # installazione editabile
```

Per sviluppare e lanciare i test: `pip install -e '.[test]'`.

### Metodo B: pacchetto pip

```bash
pip install knowledge-portal
```

L'interfaccia web è **dati del pacchetto** (`knowledge_portal._ui`, costruita da `template/`): la wheel e
l'installazione editabile la includono, quindi `serve` funziona anche fuori dal repository. La UI è di sola lettura e il
portale non vi scrive mai.

### Metodo C: Docker

```bash
docker volume create portal-data
# 1) scan una volta: il progetto è montato in sola lettura, i dati vanno nel volume scrivibile /portal-data
docker run --rm -v "$(pwd)":/project:ro -v portal-data:/portal-data \
  ghcr.io/andreafinazziinfo/knowledge-portal:latest scan /project
# 2) servi il portale (porta pubblicata solo su loopback)
docker run -d --name kp -p 127.0.0.1:8000:8000 -v "$(pwd)":/project:ro -v portal-data:/portal-data \
  ghcr.io/andreafinazziinfo/knowledge-portal:latest
```

Dettagli dell'immagine (dal `Dockerfile`):

- gira come utente non-root `portaluser`; `/project` è il progetto, `/portal-data` è un volume per i dati generati;
- variabili impostate: `PORTAL_DATA_DIR=/portal-data/data`, `PORTAL_READ_ONLY=1`, `PORTAL_ALLOWED_HOSTS=localhost,127.0.0.1`;
- il comando predefinito è `serve --port 8000 --host 0.0.0.0 --dir .`, perché dentro il container serve ascoltare su tutte
  le interfacce; per questo la porta va pubblicata su `127.0.0.1` (`-p 127.0.0.1:8000:8000`);
- `HEALTHCHECK` ogni 30 s su `http://127.0.0.1:8000/healthz`.

Se raggiungi il container con un altro nome o IP, estendi la allowlist: `-e PORTAL_ALLOWED_HOSTS=localhost,127.0.0.1,portal.example.com`.

### Metodo D: docker compose

`docker-compose.yml` monta il progetto in sola lettura (`PORTAL_PROJECT_DIR`, default `./sample_project`) e il volume
`portal-data`, con `read_only: true`, `tmpfs` su `/tmp`, `no-new-privileges`, porta `127.0.0.1:8000:8000`, `PORTAL_READ_ONLY=1`,
`PORTAL_ALLOWED_HOSTS=localhost,127.0.0.1` e `PORTAL_ACCESS_LOG=1`.

```bash
docker compose run --rm knowledge-portal scan /project     # riempie il volume portal-data
docker compose up -d
PORTAL_PROJECT_DIR=/percorso/progetto docker compose up -d  # per scegliere un altro progetto
```

Attenzione: il healthcheck di `docker-compose.yml` oggi chiama `/api/telemetry`, mentre quello del `Dockerfile` chiama
`/healthz` (consigliato: non dipende da `PORTAL_REQUIRE_AUTH`). Se imposti `PORTAL_REQUIRE_AUTH=all`, usa `/healthz`
anche nel compose.

### Dove finiscono i dati generati

I dati generati stanno in `<progetto>/.portal/data/` (JSON/JS, indice di ricerca SQLite FTS5). `llms.txt`, `llms-full.txt`
e la cache incrementale (`.portal-cache.json`) stanno in `<progetto>/.portal/`; `knowledge-portal floorplan` scrive in
`<progetto>/.portal/views/floorplan.html`. La cartella `.portal/` è ignorata da git (aggiungila al `.gitignore` dei
progetti che scansioni).

Priorità per la cartella dati: `--data-dir DIR` (per `scan` anche l'alias `--output`), poi la variabile `PORTAL_DATA_DIR`,
poi `<progetto>/.portal/data`. Il server serve la UI dal pacchetto e `/data/*`, `/views/data/*`, `/llms.txt` dalla
cartella dati. Finché non esiste uno scan la dashboard mostra il banner "run `knowledge-portal scan`", `/data/*` risponde
404 JSON e `/readyz` risponde 503 (`data_dir_missing`).

Dopo un aggiornamento da una versione precedente: rilancia `knowledge-portal scan` (i vecchi dati in `template/data` non
sono più letti) e correggi i client MCP che passavano `--data-dir .../template/data`.

---

## 3. Guida ai Comandi CLI

Comandi: `scan`, `export`, `serve`, `floorplan`, `audit`, `mcp`, `status`, `query`, `report`, `gate`, `pr-comment`.
`knowledge-portal <comando> --help` mostra tutte le opzioni.

### 3.1 Prima scansione (`scan`)

```bash
knowledge-portal scan                                  # directory corrente
knowledge-portal scan /percorso/progetto               # dati in /percorso/progetto/.portal/
knowledge-portal scan /percorso/progetto --data-dir /percorso/dati   # cartella dati personalizzata (alias: --output)
knowledge-portal scan --classic                        # solo AST Python, senza gli altri linguaggi
knowledge-portal scan --no-cache                       # ignora la cache di hash dei file
knowledge-portal scan --workers 2                      # worker paralleli dell'onda B (default min(4, CPU))
knowledge-portal scan --static-js                      # emette anche i wrapper window.*_DATA .js per file://
```

Al termine stampa nodi, archi, documenti indicizzati e `Data written to: <cartella dati>`. Sul `sample_project` incluso
la prima scansione richiede circa 0,2 s; sul repository stesso circa 4 s a freddo e 0,2 s con cache calda (misure in
[BENCHMARKS.md](BENCHMARKS.md), sezione 3.1). Variabile `KP_NO_PREFETCH=1`: disattiva il precalcolo in background degli
analizzatori pesanti (utile per il debug).

### 3.2 Avvio del portale (`serve`) ed esposizione in rete

```bash
knowledge-portal serve --dir /percorso/progetto --port 8000    # legge /percorso/progetto/.portal/data
```

Apri `http://127.0.0.1:8000/dashboard.html`. Il server ascolta di default su **127.0.0.1** (`--host` per cambiarlo,
`--data-dir` per usare un'altra cartella dati) e supporta SSE per il live-reload.

Per esporlo oltre il loopback (`--host 0.0.0.0`) imposta almeno:

```bash
export PORTAL_API_TOKEN='scegli-un-token-lungo'     # oppure lascia che ne generi uno (stampato una sola volta)
export PORTAL_REQUIRE_AUTH=all                      # il token serve anche per le letture
export PORTAL_ALLOWED_HOSTS='localhost,127.0.0.1,portal.example.com'
knowledge-portal serve --dir /percorso/progetto --host 0.0.0.0 --port 8000
```

| Variabile | Effetto |
|---|---|
| `PORTAL_API_TOKEN` | Token per le richieste mutanti (`POST`), da inviare come `X-Portal-Token: <token>` o `Authorization: Bearer <token>`. Con bind non-loopback, senza `PORTAL_READ_ONLY=1` e senza token, ne viene generato uno e stampato all'avvio. |
| `PORTAL_REQUIRE_AUTH` | `mutations` (default) o `all`. Con `all` il token serve per ogni richiesta (anche `GET /api/*`, `/data/*`, `/llms*.txt`) tranne `/healthz`, `/readyz` e i file statici della UI. Qualsiasi altro valore è trattato come `all`. Un bind non-loopback senza `all` stampa un avviso. |
| `PORTAL_READ_ONLY=1` | Le richieste mutanti rispondono `403` (`GET` e `/api/telemetry` restano attivi). Default nell'immagine Docker. |
| `PORTAL_ALLOWED_HOSTS` | Host aggiuntivi ammessi nell'header `Host`, separati da virgola (protezione DNS rebinding); `*` disattiva il controllo. Sono sempre ammessi `localhost`, `127.0.0.1`, `::1` e l'indirizzo di bind. |
| `PORTAL_CORS_ORIGINS` | Origini ammesse per le richieste cross-origin; di default nessun header CORS. |
| `PORTAL_RATE_LIMIT` | Limite per IP sulle rotte costose (`/api/rebuild`, `/api/sync`, `/api/codemode`, `/api/search`, `/api/impact`, `/api/context-pack`, ...). Default `30/min`; formati anche `5/s` e `100/hour`; `0` lo disattiva. Superato: `429` con `Retry-After`. Dietro un reverse proxy il limite vale per l'IP del proxy. |
| `PORTAL_ENABLE_CODEMODE=1` | Abilita l'endpoint HTTP di Code Mode (`POST /api/codemode`); di default è spento. |
| `PORTAL_CSP` | Sostituisce la Content-Security-Policy (stringa vuota: nessun header CSP). |
| `PORTAL_ACCESS_LOG` | Access log JSON su stdout; attivo di default, `0` lo spegne. |
| `PORTAL_LOG_LEVEL`, `PORTAL_LOG_FORMAT` | Log su stderr: `DEBUG`, `INFO`, `WARNING` (default), `ERROR`; formato `text` (default) o `json`. |
| `PORTAL_SHUTDOWN_TIMEOUT_S` | Secondi concessi alle richieste in corso dopo SIGTERM/SIGINT (default 10). |

Altre regole sempre attive: i `POST` accettano solo `Content-Type: application/json` (altrimenti `415`); `/api/file` e
`read_doc` leggono solo file di testo noti fino a 2 MB e rifiutano file e cartelle nascosti, chiavi e database;
l'header `Host` deve essere ammesso (altrimenti `403`); le connessioni SSE sono limitate a 16.

**Sonde**: `GET /healthz` (liveness, risponde sempre `200 {"status": "ok", "version": ...}`) e `GET /readyz` (`200` quando
i dati esistono e si caricano, altrimenti `503` con `reasons`: `data_dir_missing`, `no_data`, `data_unreadable`,
`rebuild_failed`). Non richiedono token e non sono soggette al rate limit, ma restano soggette alla allowlist degli `Host`.

**Arresto**: SIGTERM/SIGINT chiudono il listener, attendono le richieste in corso (`PORTAL_SHUTDOWN_TIMEOUT_S`), chiudono
gli stream SSE, fermano i worker di Code Mode ed escono con codice 0, anche come PID 1 in un container. Un secondo segnale
esce subito.

### 3.3 Esportazione statica (`export`)

Crea un sito statico auto-contenuto (HTML + JS + dati), consultabile anche da `file://` o da un host statico:

```bash
knowledge-portal export /percorso/codebase --output ./dist --name "My Project"
knowledge-portal export /percorso/codebase --data-dir /percorso/dati --output ./dist   # riusa dati già generati
```

Con `--data-dir` l'export non riscansiona: per l'uso da `file://` esegui prima `scan --static-js`. Per pubblicare su
GitHub Pages:

```bash
cd dist
git init && git checkout -b gh-pages
git add . && git commit -m "Deploy Knowledge Portal to GitHub Pages"
git remote add origin https://github.com/<utente>/<repo>.git
git push -f origin gh-pages
```

### 3.4 Floorplan dichiarativo (`floorplan`)

```bash
knowledge-portal floorplan architecture.yaml     # scrive <progetto>/.portal/views/floorplan.html (servito come /views/floorplan.html)
knowledge-portal floorplan architecture.yaml --output percorso/floorplan.html
```

### 3.5 Audit di sanitizzazione (`audit`) e comandi di consultazione

```bash
knowledge-portal audit .                                   # cerca segreti, percorsi locali e parole vietate
knowledge-portal status --json                             # telemetria live (--url) o snapshot statico (--data-dir)
knowledge-portal query "termine" --type search             # anche: flow, schema, stack, impact, health, context-pack, api-catalog, arch-diff
knowledge-portal report --format md                        # oppure sarif; --output FILE per scrivere su file
knowledge-portal gate --min-score 75 --max-cycles 0 --max-critical 0 [--rules .arch-rules.json]   # exit 1 se una soglia è violata
knowledge-portal pr-comment --base main                    # commento Markdown per PR con doc-drift e test impattati
```

`status`, `query`, `report`, `gate` e `pr-comment` accettano `--data-dir` (tutti tranne `status` anche `--dir` per il progetto), con le stesse regole di priorità della sezione 2.

### 3.6 Server MCP e Code Mode (`mcp`)

Esegui prima `scan`. Poi registra il server (trasporto stdio) nel tuo client MCP:

```json
{
  "mcpServers": {
    "knowledge-portal": {
      "command": "knowledge-portal",
      "args": ["mcp", "--dir", "/percorso/progetto"]
    }
  }
}
```

- `--data-dir` è facoltativo (default `<progetto>/.portal/data`, oppure `PORTAL_DATA_DIR`).
- `--url` indica il portale in esecuzione per i tool di telemetria live (default `http://127.0.0.1:8000`).
- Modalità standard: 37 tool in sola lettura, 22 risorse `portal://` e 2 prompt (`audit_pr_impact`, `onboard_module`).
  L'elenco completo è in [MCP_TOOLS.md](MCP_TOOLS.md).
- **`--code-mode`**: `tools/list` mostra solo `portal_discover` e `portal_codemode` (un interprete Python in sandbox, in
  sola lettura, per pipeline multi-step in un solo giro). Una `tools/call` verso qualunque altro tool risponde con
  l'errore JSON-RPC `-32601` ("Unknown tool"). Le risorse restano le stesse.
- Code Mode via **HTTP** (`POST /api/codemode`) è invece **disattivato** finché non imposti `PORTAL_ENABLE_CODEMODE=1`;
  abilitalo solo su istanze fidate e protette da token. I worker della sandbox (`forkserver`, `spawn` su Windows) sono
  regolati da `PORTAL_CODEMODE_WORKERS`, `PORTAL_CODEMODE_RECYCLE_AFTER`, `PORTAL_CODEMODE_TIMEOUT_S` e
  `PORTAL_CODEMODE_MAX_MEM_MB`; il campo `isolation` della risposta indica la modalità usata.

Prova rapida da riga di comando (stdin con messaggi JSON-RPC, uno per riga):

```bash
printf '%s\n%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"0"}}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' | knowledge-portal mcp --dir /percorso/progetto --code-mode
```

---

## 4. Guida alle Viste Principali

L'interfaccia è in inglese (restano poche etichette italiane, per esempio `Cicli` e `Orfani` nei grafi e `Copia SQL` in DB Lineage) ed è di **sola lettura**: non c'è un editor nel browser. La barra in alto ha i tab
Home, Mission Control, Reader, Graph Studio e Health & Audit, più i menu a tendina con le altre viste (40 pagine in
`template/views/`). Il pulsante **Rebuild** (`POST /api/rebuild`) rigenera i dati senza riavviare il server; il pulsante
a forma di luna/sole cambia tema. Se il server richiede un token (`PORTAL_API_TOKEN`), alla prima risposta `401` la UI lo
chiede una volta e lo tiene in `sessionStorage` per quella scheda. `Ctrl+K` apre la ricerca Omni-Search, `/` mette a
fuoco il campo di ricerca della vista, `Esc` chiude modali e filtri.

- **Grafo 2D e 3D**: trascina e usa la rotella per spostarti; un clic su un nodo mostra file, riga e collegamenti.
  I pulsanti **Cicli** (🔴) e **Orfani** (⚪) evidenziano dipendenze circolari e nodi isolati; **Isolate neighbours**
  mostra solo i vicini del nodo scelto; **Open in Reader** apre il file nel Reader. In 3D c'è anche **Reset Camera**.
- **Graph Studio**: 18 modalità (network, architettura, gerarchia) e **📷 Snapshot** per esportare la vista in SVG/PNG.
- **DB Lineage**: catalogo tabelle (colonne, PK, FK), grafo relazionale Vis.js, anteprima DDL e query JOIN generata,
  **Copia SQL** ed **Export JSON**. Senza file `.sql` la vista mostra un messaggio vuoto.
- **Floorplan SVG**: mappa dei servizi da `architecture.yaml`, ricerca ("Search services..."), zoom e cassetto di dettaglio.
- **Reader Markdown**: albero dei file a sinistra, indice dei contenuti, pulsante **Copy** sui blocchi di codice, backlinks;
  i diagrammi Mermaid si aprono in un lightbox con zoom e reset (`Esc` per chiudere). Il Markdown dei progetti scansionati
  è sanificato con DOMPurify e Mermaid gira in modalità `strict`.
- **Health & Audit**: radar, cicli, hotspot di complessità e git, test e copertura, sicurezza/SRE, IaC e compliance, con
  esportazioni **Print / PDF**, **Markdown** e **SARIF 2.1**.
- **API Catalog**: catalogo OpenAPI offline (Scalar) con endpoint raggruppati per tag.
- **Live Telemetry**: CPU, RAM, disco e avanzamento del rebuild da `/api/telemetry`; in modalità statica mostra lo snapshot.

---

## 5. Sicurezza, Container & CI/CD

### Hardening del server e del container

- Valori predefiniti sicuri: bind su `127.0.0.1`, allowlist degli `Host`, nessun CORS, POST solo JSON, rate limit
  `30/min`, Code Mode HTTP spento, CSP restrittiva senza `'unsafe-inline'` per gli script, sanitizzazione del Markdown,
  limiti e allowlist sui file leggibili. Dettagli e raccomandazioni in [SECURITY.md](../SECURITY.md).
- Nell'immagine Docker: utente non-root, `PORTAL_READ_ONLY=1`, filesystem di sola lettura (nel compose) con i dati nel volume
  `portal-data`, `no-new-privileges` e healthcheck su `/healthz`.
- Raccomandazioni per ogni bind non-loopback: `PORTAL_REQUIRE_AUTH=all` con un `PORTAL_API_TOKEN` robusto, reverse proxy
  con TLS e autenticazione, porta Docker pubblicata solo su `127.0.0.1` se non c'è un token.
- `knowledge-portal mcp`, `status` e `query` usano `PortalMcpEngine` con **SQLite FTS5 (`bm25` + prefisso)** su
  `omni-search.fts.sqlite`; i percorsi passano da `safe_resolve_under`/`safe_resolve_text_file`.

### Pipeline CI/CD

Il workflow `CI Suite` (`.github/workflows/ci.yml`) esegue:

- **Lint, tipi e sanitizzazione**: Ruff (regole e complessità massima 20 in `pyproject.toml`), Mypy strict, copertura
  docstring (`interrogate`, minimo 80%), Bandit, `verify_sanitization.py` e `scripts/vendor_manifest.py --check`.
- **Test Python**: matrice Linux 3.10-3.13 più Windows e macOS 3.12, con gate di copertura 86% (righe e rami) su Linux.
- **E2E Playwright**: dashboard e viste in Chromium headless (nessun errore JS/HTTP, XSS, accessibilità).
- **Wheel install smoke**: costruisce la wheel, la installa in un venv pulito fuori dal repository, scansiona e serve.
- **Frontend lint**: ESLint (`eslint-plugin-no-unsanitized`) e Prettier sul JavaScript della UI (`npm ci`).
- **Docker build check**: build dell'immagine di produzione.

Altri workflow: `codeql.yml`, `docker.yml` (pubblicazione su GHCR), `bench.yml` (budget di prestazioni sulle PR),
`mutation.yml` (settimanale, informativo), `scorecard.yml` e `release.yml` (tag `vX.Y.Z`: PyPI, SBOM, attestazioni).
Cosa guardare al primo giro è in [CI_FIRST_RUN.md](CI_FIRST_RUN.md).

---

## 6. Risoluzione dei problemi

| Sintomo | Causa probabile | Cosa fare |
|---|---|---|
| Dashboard con banner "run `knowledge-portal scan`"; `/data/*` risponde 404 JSON | Nessuno scan nella cartella dati usata dal server | Esegui `knowledge-portal scan <progetto>`; controlla la riga `Data:` stampata da `serve` e che `--data-dir`/`PORTAL_DATA_DIR` siano gli stessi di `scan` |
| `403 Forbidden: unrecognised Host header` | Accedi con un nome o IP non in allowlist (proxy, IP LAN, container) | Aggiungilo a `PORTAL_ALLOWED_HOSTS` (o `*` solo in ambienti fidati) |
| `401 Unauthorized` | Token mancante o errato (POST, oppure ogni richiesta con `PORTAL_REQUIRE_AUTH=all`) | Invia `X-Portal-Token` o `Authorization: Bearer`; nel browser inseriscilo nel prompt. Il token generato all'avvio è stampato una sola volta |
| `403 Portal is running in read-only mode` sul pulsante Rebuild | `PORTAL_READ_ONLY=1` (default in Docker) | Rilancia la scansione con `knowledge-portal scan` (nel container: `docker run ... scan /project`) |
| `415 Content-Type must be application/json` | POST con un altro content-type | Aggiungi `-H 'Content-Type: application/json'` |
| `429 Too Many Requests` | Superato `PORTAL_RATE_LIMIT` | Attendi `Retry-After` secondi, alza il limite (`100/min`) o usa `0` in test |
| `/readyz` risponde 503 | Vedi `reasons`: `data_dir_missing` (cartella dati assente), `no_data` (scan mai eseguito), `data_unreadable` (JSON illeggibile), `rebuild_failed` (ultimo rebuild fallito) | Rilancia `scan` o il rebuild; consulta i log |
| `403` "Code Mode over HTTP is disabled" | `PORTAL_ENABLE_CODEMODE` non impostata | Impostala a `1` solo su istanze fidate con token |
| Client MCP: errore `-32601` | Sei in `--code-mode` e chiami un tool diverso da `portal_discover`/`portal_codemode` | Rimuovi `--code-mode` o usa `portal_codemode` |
| Client MCP: nessun dato | Scan mancante o cartella dati diversa da quella del client | Passa `--dir` corretto o `--data-dir` |
| Il container non parte con `read_only: true` | Dati scritti fuori dal volume | Verifica `PORTAL_DATA_DIR=/portal-data/data` e il volume `portal-data` scrivibile |

**Log**: `PORTAL_LOG_LEVEL=DEBUG` (anche `PORTAL_LOG_FORMAT=json`) scrive su stderr, quindi non si mescola mai con il
JSON-RPC di MCP su stdout; l'access log JSON è su stdout (`PORTAL_ACCESS_LOG=0` per spegnerlo). Gli errori inattesi
rispondono 500 con un messaggio generico: il dettaglio (traceback a livello DEBUG) è nei log del server.
