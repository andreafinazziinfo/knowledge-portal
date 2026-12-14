# Prima esecuzione della CI su GitHub: guida operativa

Questo documento serve al primo giro dei workflow in `.github/workflows/`, che fino al merge delle PR non hanno mai girato su GitHub.
La revisione e stata fatta in modo statico e simulando su Linux quello che si poteva (vedi "Cosa non e stato verificato").
Aspettati comunque uno o due giri di correzioni: e normale, e questa guida ti dice dove guardare.

## 1. Cosa guardare, workflow per workflow

| Workflow | Quando parte | Cosa deve succedere | Primo posto dove guardare se e rosso |
|---|---|---|---|
| `ci.yml` / `code-quality` | push su `main`/`develop`, PR verso `main` | ruff, mypy, interrogate, bandit, sanitizzazione e manifest dei vendor verdi | l'ultimo step eseguito (il messaggio dello strumento e autoesplicativo) |
| `ci.yml` / `polyglot-and-export-tests` (6 job) | dopo `code-quality` | Linux 3.10-3.13 con gate di copertura 86%; Windows e macOS 3.12 senza gate | per Windows/macOS: step "Run Polyglot Unit Tests", sezione `short test summary info` |
| `ci.yml` / `portal-playwright-e2e` | dopo `code-quality` | scan + server su porta 18999 + `playwright_smoke.mjs` | log del server (stampato in fondo) e screenshot/trace di Playwright |
| `ci.yml` / `wheel-install-smoke` | dopo `code-quality` | wheel costruita, installata in un venv pulito fuori dal repo, 7 URL rispondono 200 | step "Build wheel and check its content" (conteggio file `_ui`) |
| `ci.yml` / `frontend-lint` | in parallelo a `code-quality` | `npm ci`, ESLint e Prettier senza avvisi | step "Install dev-only lint tooling": `npm ci` usa il `package-lock.json` versionato: se fallisce, rigenerarlo con `npm install` e committarlo |
| `ci.yml` / `docker-build-check` | dopo `code-quality` | `docker build` dell'immagine | errori `pip install` dentro il Dockerfile |
| `codeql.yml` | push `main`, PR, lunedi | analisi `python` e `javascript-typescript` | vedi rischio "default setup" sotto |
| `scorecard.yml` | push `main`, lunedi, manuale | SARIF caricato in Code scanning | vedi rischio "repo privato" sotto |
| `bench.yml` | PR che toccano `knowledge_portal/**` o `scripts/bench/**` | tutte le metriche entro 1,5x del budget | `bench-results.json` negli artifact |
| `mutation.yml` | lunedi, manuale | informativo (`continue-on-error`): non blocca mai | riepilogo del job (`GITHUB_STEP_SUMMARY`) |
| `docker.yml` | push su `main` e tag `v*.*.*` | build locale, smoke test del container, push multi-arch su GHCR | step "Container Smoke Test" (stampa `docker logs` se il server non parte) |
| `release.yml` | solo tag `v*.*.*` | build, test della wheel, SBOM, provenance, PyPI, GitHub Release | vedi sezione 4 |

Ordine consigliato per il primo giro: aprire una PR verso `main` (parte `ci.yml`, `codeql.yml`, `bench.yml` se si toccano i file giusti), poi lanciare a mano `scorecard.yml` e `mutation.yml` da "Actions > Run workflow". `docker.yml` e `release.yml` partono solo dopo il merge / il tag: provali prima in locale (sezione 3).

## 2. Rischi noti per piattaforma

### Windows (`windows-latest`, Python 3.12)

Lo shell predefinito degli step `run:` e **PowerShell**, non bash. Per questo lo step che esegue pytest ha `shell: bash` e anche lo step finale "Working tree must stay clean" (usa `test -z`). Qualsiasi nuovo step con sintassi bash su Windows deve avere `shell: bash`.

Rischi gia corretti nel codice e coperti da test (`tests/unit/core/test_portability.py`, `tests/security/test_regressions.py`):

* **CRLF**: Git for Windows fa il checkout con `core.autocrlf=true`. Il nuovo `.gitattributes` forza LF (`* text=auto eol=lf`), altrimenti gli hash del manifest dei vendor e i confronti byte a byte cambiano.
* **Codifica**: il Python di Windows decodifica l'output dei sottoprocessi con la code page (cp1252). Le chiamate a `git` ora usano `encoding="utf-8", errors="replace"`; lo stdio MCP viene forzato a UTF-8 con LF; `cli.main()` imposta `errors="replace"` su stdout/stderr per non andare in crash su caratteri non rappresentabili.
* **`signal.SIGXCPU`** non esiste su Windows: il codice del pool Code Mode ora usa `getattr` (prima sarebbe stato un `AttributeError` quando un worker muore).
* **Nomi file alias**: su Windows `nome.`, `nome ` e `nome:stream` puntano allo stesso file di `nome`. `safe_resolve_under` li rifiuta su tutte le piattaforme; i nomi riservati (`frozen`, `__pycache__`) sono confrontati senza distinguere maiuscole.
* **File aperti**: `FtsSearchEngine` ora chiude sempre la connessione SQLite (anche in caso di errore) e la scrittura atomica ritenta `os.replace` su `PermissionError`.

Test che su Windows vengono **saltati** (con motivo): SIGTERM/SIGINT del server, pool di worker Code Mode (pid/limiti POSIX), isolamento con `fork`, symlink, fake `gh` come script `sh`, golden dello scan (solo Linux, salvo `UPDATE_GOLDEN`).

Cosa potrebbe ancora rompersi al primo giro (da guardare per primo): lunghezza dei percorsi in `tmp_path` (se compare `FileNotFoundError` con percorsi > 260 caratteri, abilita `git config --system core.longpaths true` o accorcia il nome del test), `PermissionError` in fase di pulizia di `tmp_path` (un file ancora aperto: cerca l'`open()` senza `with`), differenze di newline in test che confrontano testo generato.

### macOS (`macos-latest`, Python 3.12, Apple Silicon)

* Il metodo di avvio predefinito di `multiprocessing` e `spawn`; il pool Code Mode sceglie `forkserver` (disponibile su macOS) e non usa mai `fork` dal server multithread.
* Non esiste `/proc`: il limite `RLIMIT_AS` viene applicato solo dove la dimensione corrente e nota (Linux); su macOS resta il limite CPU piu il timeout a muro del genitore.
* `/tmp` e `/var/folders` sono symlink verso `/private/...`: il codice usa `resolve()` e la suite e stata provata con `TMPDIR` che passa da un symlink.
* Il file system e case-insensitive (APFS): i controlli sui nomi negati usano `.lower()`.
* Il golden dello scan e solo Linux.

### Linux

* Gate di copertura 86% (attuale 88%): se scende sotto, il job fallisce con `Required test coverage of 86% not reached`.
* Python 3.10 e il piu vecchio supportato: errori di sintassi/tipi `X | Y` in runtime compaiono solo li.
* `pip-audit` gira solo su 3.12 Linux, in un venv pulito: se compare una vulnerabilita nuova il job fallisce senza che il codice sia cambiato (aggiorna la dipendenza di test o aggiungi un'eccezione motivata).

### Rischi legati alle impostazioni del repository (non al codice)

1. **CodeQL "default setup"**: se in *Settings > Code security* e attivo il setup predefinito, il workflow avanzato `codeql.yml` fallisce al caricamento ("CodeQL analyses from advanced configurations cannot be processed when the default setup is enabled"). Disattiva il default setup oppure rimuovi il workflow.
2. **Scorecard**: `publish_results: true` funziona solo su repository **pubblici**. Su un repo privato imposta `publish_results: false` (e l'upload SARIF richiede GitHub Advanced Security).
3. **Environment `pypi`** e Trusted Publisher su PyPI (vedi `CONTRIBUTING.md`, sezione "Releasing"): senza, `publish-pypi` fallisce con 403. Ricorda che `publish-pypi` dipende da `provenance`, quindi serve anche *Settings > Actions > General > Workflow permissions* coerente con `id-token: write` / `attestations: write` (le attestazioni su repo privati richiedono un piano a pagamento).
4. **GHCR**: al primo push il pacchetto nasce privato e collegato al repository; per renderlo pubblico: profilo > Packages > Package settings.
5. **Secret `SANITIZE_KEYWORDS`**: opzionale; senza, l'audit usa solo gli hash nel repository (nelle PR da fork il secret non e disponibile, ed e previsto).
6. **Branch protection**: richiedi come check obbligatori i job `Lint, Types & Sanitization Audit` e `AST, Polyglot & Exporter Tests` (tutte le righe della matrice). Windows/macOS non sono nel gate di copertura.
7. Tutte le action sono fissate per SHA: le 17 SHA usate sono state controllate contro i tag (`git ls-remote`) e corrispondono. Dependabot le aggiornera mantenendo il commento con la versione.

## 3. Come leggere un fallimento

1. Apri la run, clicca sul job rosso, poi sullo step con la X rossa; "Search logs" cerca `Error`, `FAILED`, `Traceback`.
2. Per pytest guarda la sezione `short test summary info` in fondo: ogni riga e `FAILED percorso::test - motivo`. Con `-n auto` l'output dei test e raggruppato per worker; l'ordine non e significativo.
3. Distingui:
   * **Rosso solo su Windows o macOS** = problema di portabilita (percorsi, codifica, permessi, file aperti, `fork`). Riproduci con i comandi della sezione 4 e correggi il codice o marca il test `skipif(sys.platform == "win32", reason=...)` solo se davvero POSIX-only.
   * **Rosso solo su una versione di Python** = API non disponibile nelle versioni vecchie (3.10) o deprecazione nelle nuove (3.13).
   * **Rosso su tutti** = regressione vera.
   * **Rosso senza modifiche al codice** = dipendenza esterna (pip-audit, Playwright, action, immagine base Docker): guarda la data e le release dello strumento.
4. `fail-fast: false` e impostato sulla matrice: un job rosso non cancella gli altri, quindi vedi subito il quadro completo.
5. Per rilanciare solo i job falliti: *Re-run jobs > Re-run failed jobs*. Per il debug interattivo aggiungi temporaneamente `-x -vv` al comando pytest nel workflow.
6. Un job `skipped` non e un successo: controlla che non dipenda da un `needs:` fallito.

## 4. Riprodurre i job in locale

### 4.1 Windows 11 (PowerShell)

Prerequisiti: Python 3.12 da python.org (con il launcher `py`), Git for Windows. Se PowerShell blocca lo script di attivazione: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

```powershell
git clone https://github.com/andreafinazziinfo/knowledge-portal.git
cd knowledge-portal
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip setuptools
pip install -e ".[test]"
```

Per essere fedeli alla CI di GitHub, **non** impostare `PYTHONUTF8` (la CI non lo imposta: la code page predefinita e proprio cio che serve provare). Se vuoi vedere gli avvisi sulle codifiche implicite: `$env:PYTHONWARNDEFAULTENCODING = "1"`.

```powershell
# Job "polyglot-and-export-tests" su Windows (senza gate di copertura)
pytest tests --ignore=tests/e2e -q -n auto

# Un solo test, con output completo
pytest tests/unit/core/test_portability.py -vv -x

# Percorso con spazi e caratteri non ASCII, come fanno gli utenti reali
$env:TMPDIR = "$env:TEMP\prova àé con spazi"; New-Item -ItemType Directory -Force $env:TMPDIR | Out-Null
pytest tests --ignore=tests/e2e -q -n auto --basetemp "$env:TMPDIR\bt"

# Job "code-quality" (gli stessi strumenti, anche se in CI gira solo su Linux)
pip install ruff mypy bandit interrogate
python verify_sanitization.py .
python scripts/vendor_manifest.py --check
ruff check knowledge_portal tests scripts
ruff format --check knowledge_portal scripts
mypy
interrogate knowledge_portal
bandit -r knowledge_portal -s B104 -ll

# Scan + server di prova (stessi passi dello smoke)
python -m knowledge_portal.cli scan sample_project
python -m knowledge_portal.cli serve --host 127.0.0.1 --port 18999 --dir sample_project
# in un altro terminale:
curl.exe -s http://127.0.0.1:18999/api/telemetry
```

Wheel smoke e dry-run del release (stessi comandi dei workflow, adattati a PowerShell):

```powershell
python -m pip install build twine cyclonedx-bom==9.0.2
python -m build --outdir dist .
python -m twine check --strict (Get-ChildItem dist\* | ForEach-Object FullName)
$wheel = (Get-ChildItem dist\*.whl).FullName
python -m venv $env:TEMP\smoke-venv
& $env:TEMP\smoke-venv\Scripts\pip.exe install -q $wheel
& $env:TEMP\smoke-venv\Scripts\knowledge-portal.exe scan sample_project
python scripts/vendor_manifest.py --cyclonedx sbom-vendored-js.cdx.json
cyclonedx-py environment --pyproject pyproject.toml --sv 1.5 --of JSON -o sbom-python.cdx.json "$env:TEMP\smoke-venv\Scripts\python.exe"
# i test contro la wheel installata (come test-wheel in release.yml):
pip install "$wheel[test]"   # in un venv separato
$env:PORTAL_EXPECT_INSTALLED = "1"
pytest tests --ignore=tests/e2e -q -p no:cacheprovider
```

Controllo della versione del tag (stessa logica di `release.yml`):

```powershell
python -c "import re,pathlib; print(re.search(r'__version__\s*=\s*\"([^\"]+)\"', pathlib.Path('knowledge_portal/__init__.py').read_text(encoding='utf-8')).group(1))"
# il tag da creare e "v" + questo numero, ad esempio v1.1.0
```

I workflow si possono anche eseguire quasi interamente con `act` (richiede Docker Desktop), ma i job `windows-latest` e `macos-latest` non sono riproducibili con `act`: per quelli vale solo la macchina reale.

### 4.2 Docker sul mini PC Proxmox (Linux)

Suggerimento: usa una VM o un container LXC con Docker; non serve nulla di installato sull'host oltre a Docker. I comandi montano il repository in un container usa-e-getta; sostituisci `$PWD` con il percorso del clone.

```bash
git clone https://github.com/andreafinazziinfo/knowledge-portal.git && cd knowledge-portal

# Matrice Linux (3.10 ... 3.13), con gate di copertura sul solo 3.12
for v in 3.10 3.11 3.12 3.13; do
  docker run --rm -v "$PWD":/src:ro python:$v bash -c '
    cp -r /src /work && cd /work &&
    git config --global --add safe.directory /work &&
    python -m pip install -q -e ".[test]" &&
    pytest tests --ignore=tests/e2e -q -n auto'
done

# Job code-quality
docker run --rm -v "$PWD":/src:ro python:3.11 bash -c '
  cp -r /src /work && cd /work &&
  pip install -q ruff mypy bandit interrogate &&
  python verify_sanitization.py . && python scripts/vendor_manifest.py --check &&
  ruff check knowledge_portal tests scripts && ruff format --check knowledge_portal &&
  mypy && interrogate knowledge_portal && bandit -r knowledge_portal -s B104 -ll'

# Simulazione "locale non UTF-8" e percorso con spazi/accenti (utile per Windows)
docker run --rm -v "$PWD":/src:ro -e PYTHONUTF8=0 -e LANG=C -e LC_ALL=C -e PYTHONCOERCECLOCALE=0 python:3.12 bash -c '
  cp -r /src "/tmp/dir con spazi" && cd "/tmp/dir con spazi" &&
  python -m pip install -q -e ".[test]" && pytest tests --ignore=tests/e2e -q -n auto'
```

Build e smoke test dell'immagine (riproduce `docker-build-check` e `docker.yml`):

```bash
docker build -t knowledge-portal:ci .
docker build -t test-image:latest .

docker volume create portal-data
docker run --rm --read-only --tmpfs /tmp --security-opt no-new-privileges:true \
  -v "$PWD/sample_project:/project:ro" -v portal-data:/portal-data test-image:latest scan /project
docker run -d --name test-portal -p 127.0.0.1:8000:8000 --read-only --tmpfs /tmp \
  --security-opt no-new-privileges:true \
  -v "$PWD/sample_project:/project:ro" -v portal-data:/portal-data \
  -e PORTAL_ALLOWED_HOSTS=localhost,127.0.0.1 test-image:latest
sleep 3
for p in healthz readyz dashboard.html views/floorplan.html views/db-lineage.html data/views-manifest.json; do
  curl -fs -o /dev/null -w "%{http_code} /$p\n" http://localhost:8000/$p
done
docker exec test-portal python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"
docker exec test-portal id -u          # deve stampare 1000
docker inspect --format '{{.State.Health.Status}}' test-portal   # "starting" nei primi 30 s, poi "healthy"
docker logs test-portal
docker rm -f test-portal; docker volume rm portal-data

# Il multi-arch (arm64 con QEMU), come nel push su GHCR:
docker buildx build --platform linux/amd64,linux/arm64 -t knowledge-portal:multiarch .
```

Con `docker compose` (stessa configurazione di produzione: root in sola lettura, tmpfs su `/tmp`):

```bash
docker compose run --rm knowledge-portal scan /project
docker compose up -d && curl -fs http://127.0.0.1:8000/healthz
docker compose down -v
```

Job `bench`, `release` (dry-run senza pubblicare) ed E2E:

```bash
docker run --rm -v "$PWD":/src:ro python:3.12 bash -c '
  cp -r /src /work && cd /work && pip install -q -e . &&
  python scripts/bench/bench_check.py --check scripts/bench/baseline.json --tolerance 1.5 --json /tmp/bench.json'

docker run --rm -v "$PWD":/src:ro python:3.11 bash -c '
  cp -r /src /work && cd /work && pip install -q build==1.6.1 twine cyclonedx-bom==9.0.2 &&
  python -m build --outdir dist . && python -m twine check --strict dist/* &&
  python -m venv /tmp/target && /tmp/target/bin/pip install -q dist/*.whl &&
  mkdir sbom && cyclonedx-py environment --pyproject pyproject.toml --sv 1.5 --of JSON -o sbom/py.cdx.json /tmp/target/bin/python &&
  python scripts/vendor_manifest.py --cyclonedx sbom/js.cdx.json && ls -l dist sbom'

# E2E Playwright (immagine ufficiale con i browser gia installati)
docker run --rm --ipc=host -v "$PWD":/src:ro mcr.microsoft.com/playwright:v1.65.2-jammy bash -c '
  cp -r /src /work && cd /work && apt-get update -qq && apt-get install -y -qq python3-pip python3-venv >/dev/null &&
  pip install -q -e . --break-system-packages && npm install --no-save playwright@1.65.2 &&
  python3 -m knowledge_portal.cli scan sample_project &&
  (python3 -m knowledge_portal.cli serve --host 127.0.0.1 --port 18999 --dir sample_project &) && sleep 4 &&
  node tests/e2e/playwright_smoke.mjs'
```

## 5. Release: cosa succede al primo tag

`release.yml` esegue in ordine: `build` (controlla che il tag punti a un commit di `main` e coincida con `knowledge_portal.__version__`, poi `python -m build` e `twine check --strict`), `test-wheel` (suite contro la wheel installata su Python 3.10 e 3.12, con `PORTAL_EXPECT_INSTALLED=1`), `sbom` (CycloneDX Python + JS vendorizzato), `provenance`, `publish-pypi`, `github-release`.

Le parti non pubblicanti (build, twine, test della wheel, SBOM, controllo versione) sono state eseguite in locale con gli stessi comandi. Durante il dry-run e emerso e stato corretto un bug del test `test_ui_dir_source_checkout_falls_back_to_repo_template`, che falliva solo contro la wheel installata (confrontava con la posizione del repository invece che con quella del pacchetto importato): al primo tag `test-wheel` sarebbe stato rosso.

Prima del primo tag verifica: versione in `knowledge_portal/__init__.py`, sezione `## [x.y.z]` in `CHANGELOG.md` (altrimenti le note di rilascio sono generiche), Trusted Publisher su PyPI, environment `pypi`. Per provare senza rischi usa un tag di pre-release (`v1.1.1-rc1`): il passo `gh release create` aggiunge `--prerelease` quando il tag contiene un trattino. Attenzione: `publish-pypi` pubblica comunque, quindi per una prova totale usa TestPyPI o fermati prima di quel job.

## 6. Cosa non e stato verificato (solo analisi statica)

* Nessuna esecuzione reale su Windows o macOS: la revisione si e basata su lettura del codice, simulazioni su Linux (locale `C` senza UTF-8, `EncodingWarning` come errore, percorsi con spazi e accenti, `TMPDIR` che passa da un symlink, avvio dei worker forzato a `spawn`) e su test con `PureWindowsPath`.
* Nessun daemon Docker: l'immagine non e stata costruita. Il comportamento del container e stato simulato con la wheel installata, utente uid 1000 (`setpriv`), directory del progetto in sola lettura, `PORTAL_DATA_DIR` su un volume e `PORTAL_READ_ONLY=1`: scan, `/healthz`, `/readyz`, viste e rifiuto di un Host non ammesso (403) funzionano. Non verificati: `adduser` su Alpine, la proprieta del volume nominato al primo uso, QEMU/arm64, `HEALTHCHECK` eseguito da Docker.
* Le azioni di terze parti (attest, PyPI publish, scorecard, CodeQL, GHCR login) non sono eseguibili fuori da GitHub.
* Playwright e Chromium non sono stati eseguiti in questa revisione.
* `mutation.yml` non e stato eseguito (due ore di CPU, non bloccante); `actionlint` (con shellcheck) e pulito, salvo un suggerimento informativo (`ls` in un `run`).
