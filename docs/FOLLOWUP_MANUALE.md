# Cose da fare a mano (in locale o su GitHub)

Tutto il lavoro delle PR dalla #11 alla #18 è stato preparato e verificato in un ambiente cloud che **non
ha** Docker, macchine Windows o macOS, accesso alle impostazioni GitHub del repository né a PyPI. Qui c'è
solo quello che resta e che può fare soltanto il proprietario del repository, in ordine.

Legenda: 🖥️ sul tuo PC Windows 11 · 🐧 sul mini PC Proxmox (Linux, Docker) · 🌐 su github.com / pypi.org

## 1. Unire le PR, in ordine (🌐)

Le PR sono impilate: ognuna ha come base la precedente. Vanno unite **in quest'ordine**, aspettando ogni
volta la CI verde su `main`:

| Ordine | PR | Contenuto |
|---|---|---|
| 1 | #11 | Hardening di sicurezza 1.1.0 |
| 2 | #12 | Refactoring fase 2, UI nel pacchetto pip, dati in `<progetto>/.portal/` |
| 3 | #13 | Frontend 2.0: niente script inline, CSP stretta, XSS, accessibilità |
| 4 | #14 | Architettura: package `mcp/`, parser per linguaggio |
| 5 | #15 | Test: ~1.000 test, copertura 88% con branch, matrice multi-OS |
| 6 | #16 | Operatività e release: healthz/readyz, auth sulle letture, rate limit, pool Code Mode |
| 7 | #17 | Qualità: ruff esteso, mypy strict, docstring, `http/` e `codemode/` modulari, docs generate |
| 8 | #18 | Ultimo giro: scan 2× più veloce, portabilità Windows/macOS, architettura completata (generatori divisi, complessità ≤ 20, facciate deprecate), lint frontend (ESLint e Prettier in CI), accessibilità a 0, correzioni FTS e disconnessioni client. **Pronta** (non più bozza) |

- [ ] Unirle in ordine **#11 → #18**, ognuna con **"Create a merge commit"** (non squash né rebase): le PR successive
      contengono i commit delle precedenti, e con lo squash GitHub mostrerebbe conflitti.
- [ ] Dopo ogni merge GitHub sposta da solo la base della PR successiva su `main`. Se non succede, cambiarla
      a mano ("Edit" accanto al titolo).
- [ ] **Prima esecuzione della CI**: nessun workflow è mai girato su GitHub, tranne il controllo delle
      prestazioni. Ora comprende anche il job `frontend-lint` (ESLint e Prettier, richiede Node 20 e `npm ci`). Cosa guardare e come riprodurre ogni job in locale è in `docs/CI_FIRST_RUN.md`, con i comandi PowerShell e Docker per riprodurre ogni job.
      I punti più a rischio sono i job Windows e macOS e il workflow Docker. Se qualcosa fallisce, basta
      chiedere: i log si possono leggere e correggere da qui.
- [ ] **`package-lock.json` da committare**: oggi è elencato in `.gitignore`, ma il job `frontend-lint` esegue `npm ci`,
      che senza lockfile fallisce. Rimuovere la riga `package-lock.json` da `.gitignore`, poi in locale
      `npm install` (genera il lockfile con le versioni esatte di `package.json`) e committare `package-lock.json`.

## 2. Docker (🐧)

- [ ] **Build e prova dell'immagine**, mai costruita finora. Dalla cartella del repository:
      ```bash
      docker build -t knowledge-portal:test .
      docker volume create portal-data
      # 1) scan una volta (i dati vanno nel volume, il progetto resta in sola lettura)
      docker run --rm -v "$PWD/sample_project:/project:ro" -v portal-data:/portal-data knowledge-portal:test scan /project
      # 2) serve
      docker run -d --name kp -p 127.0.0.1:8000:8000 \
        -v "$PWD/sample_project:/project:ro" -v portal-data:/portal-data knowledge-portal:test
      curl -f http://127.0.0.1:8000/healthz
      curl -f http://127.0.0.1:8000/readyz
      curl -f http://127.0.0.1:8000/dashboard.html >/dev/null
      curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: evil.example' http://127.0.0.1:8000/api/stats   # atteso 403
      docker inspect --format '{{.State.Health.Status}}' kp   # atteso: healthy (dopo ~30 s)
      docker stop kp && docker logs kp | tail -3              # atteso: arresto pulito, exit 0
      docker rm kp
      ```
- [ ] **Fissare l'immagine base per digest** (il registry non era raggiungibile dal cloud):
      ```bash
      docker buildx imagetools inspect python:3.11-alpine   # copiare il digest dell'indice multi-arch
      ```
      In `Dockerfile` sostituire `FROM python:3.11-alpine` con `FROM python:3.11-alpine@sha256:<digest>` e
      togliere il commento `TODO`. Dependabot (ecosistema `docker`, già configurato) lo terrà aggiornato.
- [ ] **docker-compose** ora pubblica la porta solo su `127.0.0.1:8000` e monta il progetto in sola lettura
      più un volume `portal-data`. Se usi il portale da altre macchine della rete: `ports: ["8000:8000"]`,
      aggiungi a `PORTAL_ALLOWED_HOSTS` il nome o l'IP con cui ci arrivi e valuta `PORTAL_REQUIRE_AUTH=all`.

## 3. Prova sul PC Windows (🖥️)

La matrice CI include Windows, ma una prova reale prima del merge riduce le sorprese. In PowerShell:

```powershell
git clone https://github.com/andreafinazziinfo/knowledge-portal; cd knowledge-portal
git checkout final/wave-c          # branch della PR #18 (o main dopo il merge)
py -3.12 -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -e ".[test]"
pytest tests --ignore=tests/e2e -q -n auto
knowledge-portal scan sample_project
knowledge-portal serve --dir sample_project     # poi apri http://127.0.0.1:8000/dashboard.html

# facoltativo: lint del frontend (serve Node 20+; usa il lockfile una volta committato, altrimenti `npm install`)
npm ci; npx eslint template/dashboard template/views/js template/views/portal-core.js template/views/portal-ui.js template/views/live-reload.js
npx prettier --check template/dashboard template/views/js template/views/portal-core.js template/views/portal-ui.js template/views/live-reload.js
```

- [ ] **Clone Windows già esistente**: la PR #18 aggiunge `.gitattributes` con fine riga LF. Se in un clone
      vecchio, dopo il pull, compaiono file modificati solo per i fine riga:
      `git rm -r --cached . -q; git reset --hard` (scarta le modifiche locali non salvate).
- [ ] Nel browser controllare a vista: dashboard (tutte le schede, tema chiaro e scuro), lettore Markdown con
      diagrammi Mermaid, `views/data-explorer.html` (Perspective/WASM), catalogo API (Scalar), grafi 2D e 3D,
      floorplan. Gli E2E automatici controllano errori, XSS e accessibilità, non l'aspetto.
- [ ] `knowledge-portal mcp --dir sample_project` con il tuo client MCP: un paio di chiamate, più una in
      `--code-mode`. Su Windows la sandbox usa worker `spawn`; il campo `isolation` della risposta dice
      quale modalità è stata usata.

## 4. Impostazioni GitHub (🌐)

- [ ] **Settings → Code security → Private vulnerability reporting**: attivarlo (`SECURITY.md` lo indica
      come canale per le segnalazioni).
- [ ] **Security Advisory**: dopo il rilascio della 1.1.0, pubblicarne una che descriva le vulnerabilità
      corrette (argument injection su `git diff` con scrittura di file arbitraria, CORS `*` con lettura di
      sorgenti e dotfile da qualunque sito, DoS della sandbox, XSS dal Markdown scansionato e dai tooltip dei
      grafi) e indichi la 1.1.0 come versione corretta.
- [ ] **Settings → Branches → protezione di `main`**: richiedere i job della CI (code quality, test su tutta
      la matrice, wheel-install-smoke, frontend-lint, E2E) e le review.
- [ ] **Settings → Actions → General**: attivare l'obbligo di action fissate a uno SHA completo (tutti i
      workflow sono già conformi).
- [ ] **Code scanning**: decidere sui 2 avvisi CodeQL rimasti aperti dalla PR #11 ("Uncontrolled command
      line" in `mcp_budget`/`mcp_tools`, "Uncontrolled data used in path expression" nel server). Sono
      validati da `safe_git_ref`/`safe_git_paths` e da `safe_resolve_text_file`, con test e mutation testing;
      se sei d'accordo, chiuderli come "False positive" con un rimando alle spiegazioni nei thread della PR #11.
- [ ] **Secret opzionale `SANITIZE_KEYWORDS`** (Settings → Secrets → Actions): le parole private separate da
      virgola. Il repository contiene solo i loro hash; il secret aggiunge il controllo per sottostringa.

## 5. Release su PyPI e GHCR (🌐)

- [ ] **pypi.org → Publishing → Add a pending publisher**: progetto `knowledge-portal`, owner
      `andreafinazziinfo`, repository `knowledge-portal`, workflow `release.yml`, environment `pypi`.
- [ ] **GitHub → Settings → Environments**: creare `pypi` con reviewer obbligatori, così ogni pubblicazione
      richiede un'approvazione manuale.
- [ ] **GitHub → Settings → Rules → Tag rulesets**: limitare chi può creare tag `v*`.
- [ ] **Rilasciare**: in `CHANGELOG.md` sostituire `Unreleased` con la data (`## [1.1.0] - AAAA-MM-GG`),
      verificare che coincida con `knowledge_portal.__version__`, poi da `main`:
      `git tag v1.1.0 && git push origin v1.1.0`. Il workflow costruisce wheel e sdist, esegue i test sul
      wheel, genera gli SBOM, pubblica su PyPI con attestazioni e crea la GitHub Release; `docker.yml`
      pubblica i tag `1.1.0`, `1.1` e `latest`.
- [ ] Facoltativo: firma keyless dell'immagine con cosign e attestazione SBOM in `docker.yml` (snippet con
      SHA fissati pronto su richiesta; serve `id-token: write` sul job).
- [ ] Scorecard pubblica i risultati solo se il repository è pubblico.

## 6. Decisioni da prendere

- [ ] **Vecchia lista di parole chiave nella storia git.** Non è più in chiaro nel codice, ma resta nei commit
      precedenti e in fork o clone: considerala pubblica. Riscrivere la storia (`git filter-repo` più force
      push) è possibile, ma rompe i clone esistenti e non cancella le copie già scaricate.
- [ ] **Facciate deprecate** (`audit_analyzers`, `mcp_budget`, `codemode_sandbox`, parti di `server` e `mcp_server`):
      la deprecazione è già attiva, chi le importa da fuori riceve un `DeprecationWarning` che indica il modulo
      sostitutivo. Decidere se rimuoverle in una 2.0 (l'API pubblica stabile e la tabella delle facciate sono in
      `docs/ARCHITECTURE.md`, sezione "Public API").

## 7. Cambi di comportamento da comunicare a chi usa il portale

- **Dati generati**: ora vanno in `<progetto>/.portal/` (aggiungilo al `.gitignore` dei progetti scansionati)
  oppure in `--data-dir` / `PORTAL_DATA_DIR`. Dopo l'aggiornamento serve un nuovo `knowledge-portal scan`.
  `scan --output` funziona ancora. I client MCP che passavano `--data-dir .../template/data` vanno aggiornati.
- **Rete**: `serve` ascolta su `127.0.0.1` di default. Con `--host 0.0.0.0`, se non sei in `PORTAL_READ_ONLY=1`
  e non hai impostato `PORTAL_API_TOKEN`, all'avvio viene stampato un token generato. Le richieste con un
  `Host` non previsto ricevono 403 (`PORTAL_ALLOWED_HOSTS`). Nessun header CORS di default
  (`PORTAL_CORS_ORIGINS`).
- **Autenticazione**: `PORTAL_REQUIRE_AUTH=all` protegge anche le letture (API, `/data/*`, `llms.txt`);
  l'interfaccia chiede il token una volta per scheda. Il default resta `mutations`.
- **Limiti**: `PORTAL_RATE_LIMIT` (default `30/min` per IP sulle rotte costose, `0` lo disattiva); i POST
  richiedono `Content-Type: application/json`; `/api/file` e `read_doc` leggono solo file di testo noti fino a
  2 MB e rifiutano file e cartelle nascosti.
- **Code Mode**: via HTTP è disattivato di default (`PORTAL_ENABLE_CODEMODE=1`); con `mcp --code-mode` i tool
  diversi da `portal_discover` e `portal_codemode` rispondono -32601.
- **Sonde e log**: `/healthz` e `/readyz` per Docker e orchestratori; log su stderr con
  `PORTAL_LOG_LEVEL` e `PORTAL_LOG_FORMAT=json`.
- **Interfaccia**: in inglese (restano poche etichette italiane nei grafi e in DB Lineage); l'editor nel browser è stato rimosso (il portale è in sola lettura);
  il pulsante Rebuild ora funziona davvero.
