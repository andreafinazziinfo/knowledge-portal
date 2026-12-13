# Continuazione dei lavori (handoff per una nuova sessione cloud)

Stato al 6 dicembre 2026. Questo file serve per riprendere il piano "audit → voto 9+" in una nuova chat
di Claude in cloud. In fondo c'è il prompt pronto da incollare.

## Dove siamo

**Voto stimato: circa 8,7/10** (4,7 al primo audit, 6,4 al secondo). Le sezioni sotto il 9 sono
architettura (8,0), performance (7,5 → migliorata in #18), frontend (8,5) e affidabilità (8,5).

**Catena di PR**, tutte aperte e da unire **in ordine** con "Create a merge commit" (non squash):

| PR | Branch | Base | Stato |
|---|---|---|---|
| #11 | `security/audit-hardening` | `main` | pronta, CI verde (restano 2 avvisi CodeQL da decidere) |
| #12 | `refactor/phase-2` | #11 | pronta |
| #13 | `frontend/v2` | #12 | pronta |
| #14 | `refactor/architecture` | #13 | pronta |
| #15 | `test/quality-suite` | #14 | pronta |
| #16 | `ops/release` | #15 | pronta |
| #17 | `quality/wave-b` | #16 | pronta |
| #18 | `final/wave-c` | #17 | **bozza**: performance e portabilità integrate, mancano i due lavori sotto |

La CI completa di GitHub parte solo sulle PR verso `main`: finché la catena non è unita, i workflow
(tranne `bench.yml`) non sono mai girati. Cosa aspettarsi e come leggere i fallimenti è in
`docs/CI_FIRST_RUN.md`.

## Lavori rimasti

1. **Architettura** (branch `wip/c1-arch`, interrotto, non rivisto). Fatti: divisione di `call_graph`,
   `vertical_slices` e `iac_topology` in moduli sotto le 500 righe e deprecazione lazy delle facciate.
   Mancano:
   - divisione di `generators/arch_health.py` (958 righe), solo spostando funzioni intere, perché #18
     ha modificato il corpo di `generate_arch_health` (prefetch);
   - complessità radon ≤ 20 per ogni funzione (oggi 36 oltre 20);
   - sezione "Public API" in `docs/ARCHITECTURE.md`, voce Deprecated nel CHANGELOG, test delle facciate;
   - verifica che l'output resti identico (golden).
2. **Frontend** (branch `wip/c3-frontend`, interrotto, non rivisto). Fatti: ESLint 9 con
   `eslint-plugin-no-unsanitized` e Prettier (`package.json` e lockfile), pulsanti Diff, IDE e Console
   rimossi, `Portal.html` annidabile (SafeHtml). Mancano:
   - azzerare i finding ESLint senza disable generici;
   - job CI `frontend-lint` (stessi SHA già usati in `ci.yml`);
   - `live-telemetry` che usa POST con `Portal.api`;
   - accessibilità a 0 anche per le violazioni moderate (`meta viewport`), ultime stringhe in italiano;
   - tutti gli E2E a 0 errori.
3. **Integrazione**: unire i due branch in `final/wave-c` risolvendo i conflitti con #18 (performance e
   portabilità toccano gli stessi generatori con modifiche di una riga), far passare tutte le soglie,
   togliere lo stato di bozza alla PR #18.
4. **Audit finale**: rimisurare tutto e aggiornare i voti per sezione, per verificare il 9+.
5. **Dopo il merge su `main`**: sistemare gli eventuali fallimenti del primo giro di CI (Windows, macOS,
   Docker, release) leggendo i log con `gh`.

Le azioni che solo il proprietario può fare (Docker, impostazioni GitHub, PyPI) sono in
`docs/FOLLOWUP_MANUALE.md`.

## Convenzioni del progetto

- I lavori si fanno con **sub-agent Sonnet**, ognuno nella propria git worktree con file assegnati e
  porte distinte. Ogni lavoro va in una **PR dedicata**; Claude rivede, integra e verifica tutto prima del
  merge. Le azioni locali vanno in `docs/FOLLOWUP_MANUALE.md`.
- I commit finiscono con le righe `Co-Authored-By` e `Claude-Session` indicate dalla sessione.
- Soglie, tutte obbligatorie in CI:
  ```bash
  ruff check knowledge_portal tests scripts && ruff format --check knowledge_portal scripts
  mypy                                  # strict, configurato in pyproject.toml
  interrogate knowledge_portal          # >= 80% (oggi 98,5%)
  bandit -r knowledge_portal -s B104 -ll
  python verify_sanitization.py . && python scripts/vendor_manifest.py --check
  python scripts/gen_docs.py --check    # rigenerare con: python scripts/gen_docs.py
  pytest tests --ignore=tests/e2e -q -n auto --cov=knowledge_portal --cov-branch --cov-fail-under=86
  python scripts/bench/bench_check.py --check scripts/bench/baseline.json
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
  ```
  Usare porte libere: due server sulla stessa porta producono falsi fallimenti.
- Dopo test e scan `git status --porcelain` deve restare vuoto.

## Prompt da incollare nella nuova chat

```text
Lavoriamo sulla mia repo GitHub andreafinazziinfo/knowledge-portal (collegala con accesso in scrittura e
clonala). Sto portando avanti un piano di audit per portare il voto complessivo del progetto a 9+.

Leggi prima di tutto docs/CONTINUAZIONE_LAVORI.md e docs/FOLLOWUP_MANUALE.md sul branch final/wave-c
(PR #18): descrivono lo stato, la catena di PR #11 → #18, le convenzioni e i lavori rimasti.

Poi, nell'ordine:
1. Controlla con gh lo stato delle PR #11–#18 (se qualcuna è stata unita, se la CI su main è girata e con
   che esito). Se ci sono fallimenti di CI su main, correggili per primi, in una PR dedicata.
2. Completa i due lavori interrotti, partendo dai branch wip/c1-arch (architettura: arch_health.py,
   complessità radon ≤ 20, facciate deprecate) e wip/c3-frontend (ESLint/Prettier in CI, accessibilità a
   0 anche moderate, live-telemetry, E2E). Lancia sub-agent Sonnet, uno per lavoro, ognuno nella propria
   git worktree con file assegnati e porte distinte. Il loro lavoro non è ancora stato rivisto: fallo
   rivedere e verificare.
3. Rivedi tu il lavoro degli agenti, integralo in final/wave-c risolvendo i conflitti, fai passare tutte
   le soglie e gli E2E elencati nel file, e togli lo stato di bozza alla PR #18.
4. Rifai l'audit finale con i voti per sezione (stessi pesi del report precedente) e dimmi se siamo a 9+.
   Se non ci siamo, proponi e lancia l'ultimo giro necessario.
5. Aggiorna docs/FOLLOWUP_MANUALE.md con tutto quello che devo fare per forza io in locale o su GitHub, e
   docs/CONTINUAZIONE_LAVORI.md se il lavoro non finisce in questa sessione.

Rispondimi in italiano. Le PR le unisco io.
```
