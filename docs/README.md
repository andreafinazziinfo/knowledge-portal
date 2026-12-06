# Documentation index

| Document | Language | Audience | Content |
| --- | --- | --- | --- |
| [../README.md](../README.md) | English | Everyone | Overview, quick start, security settings, MCP setup, CLI. |
| [ARCHITECTURE.md](ARCHITECTURE.md) | English | Contributors, reviewers | Flows, package map, security model, trust boundaries, testing, CI/release. |
| [API_HTTP.md](API_HTTP.md) | English | Integrators | HTTP API reference (generated). Machine-readable: [openapi.json](openapi.json) (OpenAPI 3.1). |
| [MCP_TOOLS.md](MCP_TOOLS.md) | English | AI agent builders | MCP tools, Code Mode surface, resources, prompts (generated). |
| [BENCHMARKS.md](BENCHMARKS.md) | English | Maintainers, evaluators | Token budget, counts, scan times and the CI performance budget. |
| [../SECURITY.md](../SECURITY.md) | English | Security researchers, operators | Security policy and reporting. |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | English | Contributors | Setup, tests, style, docs regeneration, releases. |
| [MANUALE_OPERATIVO.md](MANUALE_OPERATIVO.md) | Italian | Operators | Installation, server configuration, Docker, CI/CD. |
| [MANUALE_UTENTE_E_AI.md](MANUALE_UTENTE_E_AI.md) | Italian | Users, AI agents | User guide and JSON query protocol for agents. |
| [FOLLOWUP_MANUALE.md](FOLLOWUP_MANUALE.md) | Italian | Maintainers | Follow-up notes on the manuals. |
| [CONTINUAZIONE_LAVORI.md](CONTINUAZIONE_LAVORI.md) | Italiano | Stato del piano di audit e prompt per riprendere il lavoro in una nuova sessione |
| [GALLERY.md](GALLERY.md) | Language-neutral | Everyone | Screenshots of every view. |

Generated files ([API_HTTP.md](API_HTTP.md), [openapi.json](openapi.json), [MCP_TOOLS.md](MCP_TOOLS.md))
are produced by `python scripts/gen_docs.py`; `python scripts/gen_docs.py --check` (also run by the
unit tests) fails when they are stale.
