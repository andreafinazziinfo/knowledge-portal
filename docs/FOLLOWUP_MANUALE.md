# Follow-up manuale — hardening di sicurezza 1.1.0

Questa PR è stata preparata e testata in un ambiente cloud senza Docker, senza accesso
alle impostazioni GitHub del repository e senza accesso alla rete generale. Qui sotto c'è
tutto quello che va fatto a mano, in locale o su GitHub, prima o dopo il merge.

## Prima del merge (in locale)

- [ ] **Build e smoke test del container.** Il daemon Docker non era disponibile, quindi
      l'immagine non è stata costruita. In locale:
      ```bash
      docker build -t knowledge-portal:test .
      docker run -d --name kp -p 127.0.0.1:8000:8000 knowledge-portal:test
      curl -f http://localhost:8000/dashboard.html
      curl -f http://localhost:8000/api/telemetry
      curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: evil.example' http://localhost:8000/api/stats   # atteso 403
      docker rm -f kp
      ```
- [ ] **Pinning dell'immagine base per digest.** Il registry Docker non era raggiungibile.
      ```bash
      docker buildx imagetools inspect python:3.11-alpine   # copiare il digest dell'indice multi-arch
      ```
      e sostituire nel `Dockerfile` `FROM python:3.11-alpine` con
      `FROM python:3.11-alpine@sha256:<digest>`, togliendo il TODO. Da lì Dependabot (ecosistema `docker`,
      già configurato) lo terrà aggiornato.
- [ ] **Prova a mano nel browser** delle viste più delicate con la nuova CSP, in particolare
      `views/data-explorer.html` (Perspective WASM: per questo `script-src` include `blob:`), il lettore
      Markdown con diagrammi Mermaid (ora `securityLevel: 'strict'`) e il catalogo API (Scalar).
      Gli E2E Playwright passano, ma controllano errori ed eventi, non l'aspetto.
- [ ] **macOS / Windows.** La sandbox Code Mode usa un processo figlio con `fork` e `resource`
      quando disponibili. Su Windows (e dove `fork` non è disponibile) passa in automatico
      all'esecuzione inline con i soli limiti interni all'interprete: il campo `isolation`
      della risposta dice quale modalità è stata usata. Se usi il portale su macOS, verifica che
      `knowledge-portal mcp --code-mode` funzioni normalmente.

## Dopo il merge (su GitHub)

- [ ] **Controllare la prima esecuzione della CI** su `main`: le action sono ora fissate per SHA
      (checkout v7.0.1, setup-python v7.1.0, setup-node v7.2.0, build-push v7.4.0, codeql-action v4.39.5
      ecc.), c'è un nuovo step `pip-audit`, il controllo del manifest degli asset e la soglia di copertura
      è passata dal 65% al 75% (attuale: circa 79,6%). Il workflow Docker non è stato eseguibile qui.
- [ ] **Settings → Code security → Private vulnerability reporting**: attivarlo (SECURITY.md lo indica
      come canale di segnalazione).
- [ ] **Security Advisory.** Le vulnerabilità corrette (argument injection su `git diff` con scrittura di
      file arbitraria, CORS `*` con lettura di sorgenti e dotfile da qualunque sito, DoS della sandbox,
      XSS dal Markdown scansionato) riguardano tutte le versioni precedenti. Dopo il rilascio, pubblicare
      un GitHub Security Advisory che indichi la 1.1.0 come versione corretta.
- [ ] **Branch protection su `main`**: richiedere i job della CI Suite e, in Settings → Actions → General,
      attivare l'obbligo di action fissate a uno SHA completo.
- [ ] **Release**: aggiornare la data nel `CHANGELOG.md`, poi `git tag v1.1.0 && git push origin v1.1.0`.
      Il workflow Docker pubblicherà i tag `1.1.0` e `1.1` (oltre a `latest` da `main` e allo SHA).
- [ ] **Secret opzionale `SANITIZE_KEYWORDS`** (Settings → Secrets → Actions), con le parole chiave
      private separate da virgola. Il repo ora contiene solo gli hash SHA-256 delle parole della vecchia
      lista; il secret aggiunge anche il confronto per sottostringa, che cattura forme composte.

## Release su PyPI e firma (PR di operatività)

- [ ] **PyPI → Publishing → Add a pending publisher**: progetto `knowledge-portal`, owner `andreafinazziinfo`,
      repository `knowledge-portal`, workflow `release.yml`, environment `pypi`.
- [ ] **GitHub → Settings → Environments**: creare `pypi` con reviewer obbligatori (approvazione manuale
      di ogni pubblicazione).
- [ ] **GitHub → Settings → Rules → Tag rulesets**: limitare chi può creare tag `v*`.
- [ ] Per rilasciare: aggiornare la data in `CHANGELOG.md` (`## [X.Y.Z] - AAAA-MM-GG`), far coincidere il tag
      con `knowledge_portal.__version__` e creare il tag su un commit di `main`.
- [ ] Facoltativo: firma keyless dell'immagine Docker con cosign e attestazione SBOM in `docker.yml`
      (snippet con SHA fissati disponibile su richiesta; serve `id-token: write` sul job).
- [ ] Scorecard pubblica i risultati solo se il repository è pubblico.

## Decisioni da prendere

- [ ] **Vecchia lista di parole chiave nella storia git.** `verify_sanitization.py` non contiene più la
      lista in chiaro, ma resta in tutti i commit precedenti e in eventuali fork o clone: considerala
      pubblica. Riscrivere la storia (`git filter-repo`) più force push è possibile, ma rompe i clone
      esistenti e non elimina le copie già scaricate. Nota anche che gli hash di parole brevi o comuni si
      possono ritrovare per forza bruta: proteggono dalla lettura casuale, non da un attaccante deciso.
- [ ] **Docker compose** ora pubblica la porta solo su `127.0.0.1:8000`. Se lo usavi da altre macchine
      della rete, rimetti `8000:8000` e aggiungi a `PORTAL_ALLOWED_HOSTS` il nome o l'IP con cui ci arrivi.

## Cambi di comportamento da comunicare a chi usa il portale

- `knowledge-portal serve` ora ascolta su `127.0.0.1` di default (prima `0.0.0.0`). Per esporlo in rete
  serve `--host 0.0.0.0`; in quel caso, se non sei in `PORTAL_READ_ONLY=1` e non hai impostato
  `PORTAL_API_TOKEN`, all'avvio viene generato e stampato un token da usare per le chiamate POST.
- Le richieste con un header `Host` diverso da `localhost`, `127.0.0.1`, `::1` o dall'indirizzo di bind
  ricevono 403: chi apre il portale con un hostname o un IP di rete deve aggiungerlo a
  `PORTAL_ALLOWED_HOSTS` (separati da virgola, `*` disattiva il controllo).
- Nessun header CORS di default; per chiamare le API da un'altra origine usare `PORTAL_CORS_ORIGINS`.
- I POST richiedono `Content-Type: application/json` (altrimenti 415). Eventuali script che chiamano
  `/api/rebuild` con `curl -X POST` senza header vanno aggiornati.
- `/api/codemode` via HTTP è disattivato di default (`PORTAL_ENABLE_CODEMODE=1` per riattivarlo).
  Il server MCP non è toccato da questa opzione.
- `/api/file` e `read_doc` leggono solo file di testo con estensioni note, fino a 2 MB, e rifiutano
  qualsiasi file o cartella nascosta (`.npmrc`, `.ssh/`, `.aws/` ecc.).
- `GET /llms.txt` non genera più i file se mancano: si generano con `knowledge-portal scan`.

## Fase 2 del piano

Fatto nella PR di refactoring (branch `refactor/phase-2`):

- [x] Tabella di dispatch in `server.py` e `PortalMcpEngine` condiviso in cache.
- [x] `audit_analyzers.py` diviso nel package `generators/audit/` e `mcp_budget.py` nel package
      `mcp_tools/`, con i vecchi moduli mantenuti come facciate compatibili.
- [x] Test riorganizzati per modulo (`tests/unit/<area>/`), con `tests/README.md`.
- [x] README ridotto e numeri misurati in `docs/BENCHMARKS.md`.

Ancora aperto:

- ~~Separazione tra template immutabile e dati generati~~ Fatto: la UI e package data (`knowledge_portal._ui`) e i dati
  vanno in `<progetto>/.portal/` (vedi CHANGELOG).
- Frontend, controlli residui non fatti riga per riga: `views/data-explorer.html`, l'uso di `innerHTML`
  dentro le librerie vendorizzate (Scalar, KaTeX, d3, vis-network, 3d-force-graph), `stack-diagram.html`
  e `floorplan.html`.
