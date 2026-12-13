# Continuazione dei lavori (handoff per una nuova sessione cloud)

Stato al 13 dicembre 2026. Questo file serve per riprendere il piano "audit → voto 9+" in una nuova chat
di Claude in cloud. In fondo c'è il prompt pronto da incollare.

## Dove siamo

**Voto stimato: circa 8,7/10 all'ultimo audit** (4,7 al primo, 6,4 al secondo). Dopo l'ultimo audit sono stati
completati i lavori che puntavano alle sezioni più basse (architettura 8,0, performance 7,5, frontend 8,5,
affidabilità 8,5); il voto per sezione va **rimisurato** con l'audit finale, non è stato ancora rifatto.

**Catena di PR**, tutte aperte e da unire **in ordine** (#11 → #18) con "Create a merge commit" (non squash):

| PR | Branch | Base | Stato |
|---|---|---|---|
| #11 | `security/audit-hardening` | `main` | pronta, CI verde (restano 2 avvisi CodeQL da decidere) |
| #12 | `refactor/phase-2` | #11 | pronta |
| #13 | `frontend/v2` | #12 | pronta |
| #14 | `refactor/architecture` | #13 | pronta |
| #15 | `test/quality-suite` | #14 | pronta |
| #16 | `ops/release` | #15 | pronta |
| #17 | `quality/wave-b` | #16 | pronta |
| #18 | `final/wave-c` | #17 | **pronta**: contiene anche architettura e lint frontend, integrati |

Cosa è stato fatto in #18 (tutto integrato in `final/wave-c`):

- **Performance**: cache AST condivisa e precalcolo in background degli analizzatori pesanti; scan a freddo circa 2x più
  veloce (`docs/BENCHMARKS.md`, sezione 3.1).
- **Portabilità** Windows/macOS e correzioni dei workflow.
- **Architettura**: `call_graph`, `vertical_slices`, `iac_topology` e `arch_health` divisi in moduli; complessità
  ciclomatica ≤ 20 per funzione (regola `C90` di ruff); facciate deprecate con `DeprecationWarning` e sezione "Public API"
  in `docs/ARCHITECTURE.md`.
- **Frontend**: ESLint 9 (`eslint-plugin-no-unsanitized`) e Prettier con job CI `frontend-lint`; `Portal.html` annidabile
  (SafeHtml) usato ovunque; rimossi i pulsanti Diff, IDE e Console; accessibilità a 0 violazioni anche moderate; UI in
  inglese (restano poche etichette italiane: `Cicli`/`Orfani` nei grafi, `Copia SQL` e `Con Foreign Keys` in DB Lineage);
  telemetria con POST.
- **Correzioni**: l'indice FTS usava un lock per istanza (race su `DROP/CREATE`, errori 500 su `/api/search`): lock e stato
  ora condivisi per file; le disconnessioni dei client non generano più errori rumorosi; il fuzzer XSS ora legge davvero i
  dati avvelenati (prima serviva dati puliti e non dimostrava nulla), con autoverifica e fallimento su ogni 5xx.

La CI completa di GitHub parte solo sulle PR verso `main`: finché la catena non è unita, i workflow
(tranne `bench.yml`) non sono mai girati. Cosa aspettarsi e come leggere i fallimenti è in
`docs/CI_FIRST_RUN.md`. Punto noto da sistemare prima: `package-lock.json` è in `.gitignore` ma il job `frontend-lint`
usa `npm ci` (vedi `docs/FOLLOWUP_MANUALE.md`, sezione 1).

## Lavori rimasti

I lavori di architettura e di lint frontend sono **fatti** e integrati in `final/wave-c` (i branch `wip5/*` possono essere
cancellati). Resta:

1. **Il proprietario unisce le PR #11 → #18** in ordine (azione manuale, vedi `docs/FOLLOWUP_MANUALE.md`).
2. **Primo giro di CI su `main`** e correzione di ciò che fallisce (Windows, macOS, Docker, release, `frontend-lint`),
   leggendo i log con `gh`, ognuna in una PR dedicata.
3. **Audit finale** con i voti per sezione (stessi pesi del report precedente) per verificare il 9+; se non ci si arriva,
   un ultimo giro mirato.
4. Aggiornare `docs/FOLLOWUP_MANUALE.md` e questo file.

Le azioni che solo il proprietario può fare (Docker, impostazioni GitHub, PyPI) sono in
`docs/FOLLOWUP_MANUALE.md`.

## Convenzioni del progetto

- I lavori si fanno con **sub-agent Sonnet**, ognuno nella propria git worktree con file assegnati e
  porte distinte. Ogni lavoro va in una **PR dedicata**; Claude rivede, integra e verifica tutto prima del
  merge. Le azioni locali vanno in `docs/FOLLOWUP_MANUALE.md`.
- I commit finiscono con le righe `Co-Authored-By` e `Claude-Session` indicate dalla sessione.
- Soglie, tutte obbligatorie in CI:
  ```bash
  ruff check knowledge_portal tests scripts && ruff format --check knowledge_portal   # include C90: complessità <= 20
  mypy                                  # strict, configurato in pyproject.toml
  interrogate knowledge_portal          # >= 80%
  bandit -r knowledge_portal -s B104 -ll
  python verify_sanitization.py . && python scripts/vendor_manifest.py --check
  python scripts/gen_docs.py --check    # rigenerare con: python scripts/gen_docs.py
  pytest tests --ignore=tests/e2e -q -n auto --cov=knowledge_portal --cov-branch --cov-fail-under=86
  python scripts/bench/bench_check.py --check scripts/bench/baseline.json
  npm ci && npx eslint template/dashboard template/views/js template/views/portal-core.js template/views/portal-ui.js template/views/live-reload.js
  npx prettier --check template/dashboard template/views/js template/views/portal-core.js template/views/portal-ui.js template/views/live-reload.js
  ```
- E2E nel browser (Playwright 1.65.2; se il download di Chromium è bloccato, usare un Chrome di sistema
  con `PLAYWRIGHT_CHROMIUM_EXECUTABLE`):
  ```bash
  npm install --no-save playwright@1.65.2 axe-core@4
  python -m knowledge_portal.cli scan sample_project            # dati in sample_project/.portal (ignorato da git)
  PORTAL_ACCESS_LOG=0 python -m knowledge_portal.cli serve --host 127.0.0.1 --port 18999 --dir sample_project &
  PORTAL_BASE_URL=http://127.0.0.1:18999 node tests/e2e/playwright_smoke.mjs
  PORTAL_BASE_URL=http://127.0.0.1:18999 node tests/e2e/views_a11y.mjs
  XSS_PORT=18998 PORTAL_PYTHON=$PWD/.venv/bin/python node tests/e2e/xss_regression.mjs
  PORTAL_PYTHON=$PWD/.venv/bin/python node tests/e2e/dashboard_functional.mjs
  PORTAL_PYTHON=$PWD/.venv/bin/python node tests/e2e/floorplan_xss.mjs
  XSS_PORT=18997 PORTAL_PYTHON=$PWD/.venv/bin/python node tests/e2e/xss_taint_fuzz.mjs    # fallisce su ogni 5xx e se non serve i dati avvelenati
  ```
  Usare porte libere: due server sulla stessa porta producono falsi fallimenti.
- Dopo test e scan `git status --porcelain` deve restare vuoto.

## Prompt da incollare nella nuova chat

```text
Lavoriamo sulla mia repo GitHub andreafinazziinfo/knowledge-portal (collegala con accesso in scrittura e
clonala). Sto portando avanti un piano di audit per portare il voto complessivo del progetto a 9+.

Leggi prima di tutto docs/CONTINUAZIONE_LAVORI.md e docs/FOLLOWUP_MANUALE.md (sul branch final/wave-c, oppure su
main se le PR sono già state unite): descrivono lo stato, la catena di PR #11 → #18, le convenzioni e i lavori rimasti.
I lavori di architettura e di lint frontend sono già fatti e integrati in final/wave-c.

Poi, nell'ordine:
1. Controlla con gh quali PR tra #11 e #18 sono state unite e lo stato della CI su main (quali workflow sono
   girati, con che esito). Se ci sono fallimenti, leggi i log.
2. Correggi ogni fallimento di CI in una PR dedicata verso main (una per causa), affidandola a sub-agent Sonnet
   ognuno nella propria git worktree con file assegnati e porte distinte (Opus solo per i lavori critici). Rivedi tu
   ogni PR prima di consegnarmela, fai passare tutte le soglie elencate nel file e gli E2E, e verifica che
   git status resti pulito.
3. Rifai l'audit finale con i voti per sezione (stessi pesi del report precedente) e dimmi se siamo a 9+. Se non ci
   siamo, proponi e lancia l'ultimo giro necessario, sempre con PR dedicate.
4. Aggiorna docs/FOLLOWUP_MANUALE.md con tutto quello che devo fare per forza io in locale o su GitHub, e
   docs/CONTINUAZIONE_LAVORI.md se il lavoro non finisce in questa sessione.

Rispondimi in italiano. Le PR le unisco io.
```
