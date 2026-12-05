"""MCP tool registry: JSON schemas for every portal tool."""

from __future__ import annotations

from typing import Any

TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "portal_search",
        "description": "Search the federated Knowledge Portal index (code symbols, API routes, ADRs, UI stores, docs).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search term"},
                "limit": {"type": "integer", "default": 15},
            },
            "required": ["query"],
        },
    },
    {
        "name": "portal_process_flow",
        "description": "Inspect end-to-end execution traces (entrypoint -> call chain -> database tables) from process-flows.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 10},
            },
        },
    },
    {
        "name": "portal_db_schema",
        "description": "Inspect database tables, columns, primary keys, and foreign keys from db-schema.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "table": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "portal_stack",
        "description": "Inspect project dependencies, containers, and tooling from stack-ecosystem.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "portal_telemetry",
        "description": "Fetch live /api/telemetry (CPU, RAM, disk, watcher, backend latency) or static snapshot stats.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "portal_read_doc",
        "description": "Safely read a Markdown doc, ADR, or source file inside the workspace (enforces path jail and denies .env/.git/frozen).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative path inside project directory"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "portal_graph_neighbors",
        "description": "Inspect 1-hop or 2-hop neighbors and edges of a node in graph.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "node_id": {"type": "string", "description": "Node ID or label substring"},
                "depth": {"type": "integer", "default": 1},
            },
            "required": ["node_id"],
        },
    },
    {
        "name": "portal_context_pack",
        "description": "Generate a single-call compressed Markdown briefing fusing FTS5 search, blast radius, process flows, and architectural health within a token budget.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "Topic, symbol, or file path"},
                "max_tokens": {"type": "integer", "default": 4000},
            },
            "required": ["topic"],
        },
    },
    {
        "name": "portal_impact",
        "description": "Compute reverse-dependency blast radius (d=1/d=2/d=3 callers & affected process flows) for a symbol or file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Symbol name, node ID, or file path"},
                "max_depth": {"type": "integer", "default": 3},
            },
            "required": ["target"],
        },
    },
    {
        "name": "portal_health_audit",
        "description": "Inspect architectural health metrics: dependency cycles (Tarjan SCC), orphan modules, god-files, and cross-layer violations.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "portal_api_catalog",
        "description": "Query auto-discovered HTTP/WebSocket API endpoints, auth guards, handlers, and response models.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "default": "",
                    "description": "Optional path, method, tag, or handler filter",
                },
            },
        },
    },
    {
        "name": "portal_arch_diff",
        "description": "Compare current architecture snapshot against previous graph-prev.json and historical health trend.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "portal_call_chain",
        "description": "Inspect AST symbol-level callers, callees, typed signatures, and Route -> DB call chains.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "default": "",
                    "description": "Function/method name, route, or file filter",
                },
                "max_depth": {"type": "integer", "default": 3},
            },
        },
    },
    {
        "name": "portal_mission_pack",
        "description": "Generate a single-call task-scoped AI Mission Pack combining hybrid graph search, blast radius, symbol call-graph, invariants, and health snapshot within a token budget.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Engineering task or target feature"},
                "max_tokens": {"type": "integer", "default": 6000},
            },
            "required": ["task"],
        },
    },
    {
        "name": "portal_validate_change",
        "description": "Validate proposed file modifications against machine-readable architectural invariants (P4 frozen gate, blast radius).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "paths": {"type": "array", "items": {"type": "string"}, "description": "Relative file paths to modify"},
            },
            "required": ["paths"],
        },
    },
    {
        "name": "portal_pr_context",
        "description": "Analyze git diff against base ref to detect stale docs/ADRs (Doc-Drift), impacted tests, and generate a PR review summary.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "base": {"type": "string", "default": "main"},
            },
        },
    },
    {
        "name": "portal_config_matrix",
        "description": "Inspect environment variable drift (code vs .env.example vs docker-compose) and feature flags (never reads real .env).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "drift_only": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "portal_iac_topology",
        "description": "Inspect Dockerfiles, docker-compose services, Nginx proxies, Terraform/K8s resources, GitHub Actions, and IaC misconfigurations.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "portal_ai_registry",
        "description": "Inspect AI/LLM SDK usages, hardcoded Model IDs, Prompt templates, and prompt-injection/guardrail findings.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "portal_compliance",
        "description": "Inspect deterministic SOC2, ISO 27001, and EU AI Act readiness controls and audit evidence.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "framework": {"type": "string", "default": "all"},
            },
        },
    },
    {
        "name": "portal_cve_report",
        "description": "Inspect local air-gapped CVE vulnerability reports (pip-audit, npm-audit, osv-scanner, trivy) correlated against CycloneDX SBOM.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "portal_dead_code",
        "description": "Inspect import-aware symbol-level dead code (Python unreferenced functions/methods, unused JS/TS exports, unimported Vue components).",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "portal_deep_audit",
        "description": "Inspect ADR-080 P1+P2 deep audit: Dead Code, DB Migration Safety & SRE Resilience, Frontend & a11y Hygiene, Unified Quality Telemetry, and AST Semantic Clones.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "portal_git_dag",
        "description": "Inspect Git worktree hygiene matrix (clean/dirty/detached/stale), local branches, optional open PRs, stacked-PR DAG, recommended Merge Order, and CI workflows.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "refresh": {
                    "type": "boolean",
                    "default": False,
                    "description": "Force live re-scan of git worktrees and branches",
                },
            },
        },
    },
    {
        "name": "portal_adr_graph",
        "description": "Query Architecture Decision Record (ADR) timeline, superseding/dependency graph, and interactive Runbook catalog with checklists.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "domain": {
                    "type": "string",
                    "default": "",
                    "description": "Optional domain filter (Security, DataOps, Infra/CI, AI/MCP, Portal/UI, Architecture, General)",
                },
                "status": {
                    "type": "string",
                    "default": "",
                    "description": "Optional status filter (Accepted, Proposed, Superseded, Deprecated, Draft)",
                },
            },
        },
    },
    {
        "name": "portal_mission_control",
        "description": "Fetch the Executive Bento Mission Control snapshot (North Star KPIs, 6 subsystem traffic lights, prioritized P0/P1/P2 anomalies, and quick-jump cards).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "refresh": {
                    "type": "boolean",
                    "default": False,
                    "description": "Re-aggregate from latest portal artifacts",
                },
            },
        },
    },
    {
        "name": "portal_discover",
        "description": "Code Mode SDK discovery: returns the compact typed read-only `portal.*` API reference for writing multi-step query pipelines.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "portal_codemode",
        "description": "Execute a read-only, AST-sandboxed Python query pipeline against `portal.*` SDK in a single round-trip (no imports, no I/O, no mutations).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Python snippet using `portal.<method>(...)` assigning final value to `result`",
                },
            },
            "required": ["code"],
        },
    },
    {
        "name": "portal_slice_for_task",
        "description": "Token-budgeted task slicer (BM25-lite + deterministic PageRank + active ADRs + 1-hop + fast tests) guaranteeing <= max_tokens.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Engineering task description or target feature"},
                "max_tokens": {"type": "integer", "default": 2000},
                "focus_paths": {"type": "array", "items": {"type": "string"}, "default": []},
            },
            "required": ["task"],
        },
    },
    {
        "name": "portal_check_diff",
        "description": "Pre-commit/pre-PR diff guard with AI slop & cheat guard (phantom imports, sync I/O in async, removed asserts, noqa spam), Change Risk Score, blast radius, and fast tests.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "files": {"type": "array", "items": {"type": "string"}, "default": []},
                "base": {"type": "string", "default": "HEAD"},
                "max_tokens": {"type": "integer", "default": 1500},
            },
        },
    },
    {
        "name": "portal_agent_instructions_audit",
        "description": "Audit CLAUDE.md, AGENTS.md, .claude/, .cursor/, and copilot-instructions.md for dead paths, duplications, contradictions, and token bloat.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "detail": {"type": "string", "enum": ["summary", "compact", "full"], "default": "summary"},
            },
        },
    },
    {
        "name": "portal_handoff_pack",
        "description": "Generate a portable, verifiable cross-agent handoff snapshot (<= 1,500 tokens) with goal, touched files, invariants, and test command.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "default": ""},
                "files": {"type": "array", "items": {"type": "string"}, "default": []},
                "max_tokens": {"type": "integer", "default": 1500},
            },
        },
    },
    {
        "name": "portal_test_oracle",
        "description": "AST reverse test-to-code oracle returning the 3-8 fastest pertinent tests, ready-to-run command, fixtures, and blind-spot flags (<= 500 tokens).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "files": {"type": "array", "items": {"type": "string"}, "default": []},
                "symbols": {"type": "array", "items": {"type": "string"}, "default": []},
                "max_tests": {"type": "integer", "default": 8},
                "include_slow": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "portal_sarif_findings",
        "description": "Query normalized Universal SARIF 2.1.0 findings (Semgrep, Gitleaks, CodeQL, Trivy, Ruff SARIF, Hadolint SARIF).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "default": ""},
                "severity": {"type": "string", "default": ""},
                "detail": {"type": "string", "enum": ["summary", "compact", "full"], "default": "summary"},
            },
        },
    },
    {
        "name": "portal_vertical_slice",
        "description": "Trace cross-stack 6-layer vertical slices (UI Component -> Store -> API Client -> Backend Route -> Service/Task -> Redis/DB) with <= 800 token summary default.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "default": "",
                    "description": "Filter by feature, route, store, component, or table",
                },
                "layer": {"type": "string", "enum": ["all", "frontend", "api", "backend", "storage"], "default": "all"},
                "detail": {"type": "string", "enum": ["summary", "compact", "full"], "default": "summary"},
            },
        },
    },
    {
        "name": "portal_async_topology",
        "description": "Inspect async/event-driven topology: Celery tasks, Beat schedules, Redis keys/locks, Pub/Sub channels, and WebSocket/SSE streams (<= 700 token summary default).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["all", "celery", "beat", "redis", "pubsub", "ws", "sse"],
                    "default": "all",
                },
                "query": {"type": "string", "default": ""},
                "detail": {"type": "string", "enum": ["summary", "compact", "full"], "default": "summary"},
            },
        },
    },
    {
        "name": "portal_contract",
        "description": "Query Pydantic<->TypeScript schemas, schema drift, HTTPException/custom error taxonomy, DB table readers/writers matrix, Protobuf (.proto) wire contracts, or operational runtime modes (<= 800 token summary default).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["schemas", "drift", "errors", "db_rw", "runtime_modes", "proto"],
                    "default": "schemas",
                },
                "query": {"type": "string", "default": ""},
                "detail": {"type": "string", "enum": ["summary", "compact", "full"], "default": "summary"},
            },
        },
    },
]

_HEAVY_DETAIL_TOOLS = frozenset(
    {
        "portal_health_audit",
        "portal_git_dag",
        "portal_dead_code",
        "portal_adr_graph",
        "portal_config_matrix",
        "portal_api_catalog",
        "portal_db_schema",
        "portal_stack",
        "portal_iac_topology",
        "portal_ai_registry",
        "portal_call_chain",
        "portal_deep_audit",
        "portal_mission_control",
        "portal_compliance",
        "portal_cve_report",
        "portal_arch_diff",
        "portal_pr_context",
        "portal_impact",
        "portal_search",
        "portal_process_flow",
    }
)

# Attach universal detail/pagination schema properties to all heavy tools
for _spec in TOOLS_SPEC:
    if _spec["name"] in _HEAVY_DETAIL_TOOLS:
        _props = _spec["inputSchema"].setdefault("properties", {})
        _props.setdefault("detail", {"type": "string", "enum": ["summary", "compact", "full"], "default": "summary"})
        _props.setdefault("section", {"type": "string", "default": ""})
        _props.setdefault("path_prefix", {"type": "string", "default": ""})
        _props.setdefault("limit", {"type": "integer", "default": 25})
        _props.setdefault("offset", {"type": "integer", "default": 0})

CODE_MODE_TOOLS_SPEC: list[dict[str, Any]] = [
    t for t in TOOLS_SPEC if t["name"] in ("portal_discover", "portal_codemode")
]
