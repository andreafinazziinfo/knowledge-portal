/* Static knowledge index for the Omni-Search modal (Ctrl+K): curated views and visual explainers. */
(function () {
  'use strict';
  var KP = window.KP;
  KP.OMNI_ITEMS = [
      // System sections
      { id: 'home', title: 'Dashboard Overview', desc: 'Repo metrics, commit history, nodes and clusters', icon: '🏠', tags: 'overview home stats' },
      { id: 'reader', title: 'Documentation Reader', desc: 'Markdown navigator for documentation and quantitative papers', icon: '📖', tags: 'docs manuali markdown' },
      { id: 'graph', title: 'Knowledge Graph 2D/3D', desc: 'Graph of code relations, symbols and calls', icon: '🕸️', tags: 'ast vis.js three.js grafo' },
      { id: 'canvas', title: 'Obsidian Canvas', desc: 'Visual whiteboard and concept nodes', icon: '🎨', tags: 'canvas nodi mappa' },
      { id: 'tree', title: 'Directory Tree 3D', desc: 'Hierarchical tree of monorepo files and modules', icon: '🌳', tags: 'files folder albero' },
      { id: 'data-explorer', title: 'Pivot Data Explorer (WASM)', desc: 'Offline pivot tables and WebGL charts (Perspective) over all portal datasets', icon: '⊞', tags: 'perspective wasm pivot datagrid analytics explorer' },
      { id: 'stack-ecosystem', title: 'Tech Stack & Ecosystem', desc: 'Stack diagram with official logos, Python/npm dependencies, Docker and CI tools', icon: '🧩', tags: 'stack dependencies requirements package docker tools repo' },
      { id: 'floorplan', title: 'Floorplan Macro Cartography', desc: 'Interactive topology floorplan of the sample_service strategies', icon: '🗺️', tags: 'macro floorplan svg architettura' },
      { id: 'db-lineage', title: 'TimescaleDB Lineage', desc: 'Tables, hypertables, 17 Alembic migrations and data relations', icon: '🗄️', tags: 'db sql timescale alembic schema' },
      { id: 'async-topology', title: 'AsyncAPI & WebSocket', desc: 'Map of realtime flows, Redis Pub/Sub bridges and sockets', icon: '⚡', tags: 'websocket socket redis async' },
      { id: 'visual-explainer', title: '✨ Visual Explainer Hub', desc: 'Central hub of the 9 sequential interactive explainers', icon: '✨', tags: 'visual explainer suite hub' },
      { id: 'graph-studio', title: 'Graph Studio (20 Modes)', desc: 'Unified 2D/3D Graph, CodeCity, Edge Bundling, Radial Tree, Icicle, Hive Plot, Arch Diff', icon: '🕸️', tags: 'studio graph 3d codecity radial tree icicle hive sankey' },
      { id: 'mission-control', title: '🎯 Mission Control (Bento Command Center)', desc: 'Executive KPIs, 6 subsystem traffic lights, prioritized anomalies & quick-jump cards', icon: '🎯', tags: 'mission control bento hub kpi executive anomalies' },
      { id: 'git-pr-dag', title: '🌿 Stacked-PR DAG & Worktree Hygiene', desc: 'Layered branch/PR DAG, recommended merge order & filterable worktree status matrix', icon: '🌿', tags: 'git pr dag worktree branches stacked merge ci' },
      { id: 'adr-runbook-hub', title: '📘 ADR Timeline & Interactive Runbook Hub', desc: 'Chronological ADR dependency graph & interactive runbook checklists', icon: '📘', tags: 'adr decision graph timeline runbook checklist ops' },
      { id: 'ai-mission-launcher', title: '🚀 AI Mission Pack & CodeMode Workbench', desc: 'Token-budgeted AI context packs, AST-sandboxed CodeMode & MCP v2 catalog', icon: '🚀', tags: 'ai mission pack codemode mcp prompt sandbox' },
      { id: 'vertical-slices', title: '🔀 Cross-Stack Vertical Slice Explorer', desc: '6-layer Swimlane SVG: UI Component -> Store -> API Client -> Route -> Task -> Redis/DB', icon: '🔀', tags: 'vertical slice cross stack frontend backend pinia api db swimlane' },
      { id: 'test-oracle', title: '🧪 Test Oracle & Blind-Spots Explorer', desc: 'AST reverse map from source/symbol to fastest pytest/vitest commands & untested blind spots', icon: '🧪', tags: 'test oracle pytest vitest blind spot coverage' },
      { id: 'data-contracts', title: '📜 Data Contracts & Runtime Modes', desc: 'Pydantic <-> TypeScript schema drift, Error Taxonomy, DB R/W matrix & operational modes', icon: '📜', tags: 'pydantic typescript schema drift error taxonomy db rw runtime modes feature flags' },
      { id: 'arch-health', title: 'Health & Audit Center 4.0', desc: '16 zero-dep audit pillars: OWASP, SRE, API, DB N+1, CodeScene Risk, Martin Metrics', icon: '🩺', tags: 'health audit owasp security sre reliability martin dsm' },
      { id: 'api-catalog', title: '🌐 Live API & Endpoint Explorer', desc: 'Auto-discovered HTTP & WebSocket endpoints with auth, handler links, and OpenAPI 3.1', icon: '🌐', tags: 'api rest fastapi express go openapi router endpoints' },
      { id: 'adr-governance', title: '⚖️ ADR Governance', desc: 'Architecture Decision Records matrix and trade-off ledger', icon: '⚖️', tags: 'adr decisions governance architecture' },
      { id: 'quant-codex', title: '📐 Quant Codex', desc: 'Mathematical formula codex with KaTeX (LaTeX equations, algorithm specs)', icon: '📐', tags: 'math formula equations katex algorithm' },
      { id: 'live-telemetry', title: '📡 Live Telemetry & Auto-Sync', desc: 'Resource telemetry, Watcher status, Rebuild progress bar and backend health', icon: '📡', tags: 'live telemetry cpu ram watcher sync rebuild health' },
      { id: 'runbook-ops', title: '🛠️ Ops Runbook', desc: 'Container operations manual, 3-2-1 backups and emergency procedures', icon: '🛠️', tags: 'ops docker backup disaster recovery flat cancel' },
      { id: 'framework-constitution', title: '🏛️ Framework & Quality Constitution', desc: 'The 9 Engineering Pillars, the 4 AI Agent Tiers and the Technical Debt Ledger', icon: '🏛️', tags: 'framework pilastri debito tier dod' },
      { id: 'frontend-state', title: '⚡ UI Reactive State (17 Stores)', desc: 'Map of the Pinia stores, their link to the 19 Vue views and WebSocket', icon: '⚡', tags: 'pinia vue stores frontend state reattivo' },
      { id: 'worker-tasks', title: '⚙️ Workers & Celery Matrix', desc: 'The 13 distributed worker modules, Celery queues, triggers and Redis deduplication', icon: '⚙️', tags: 'celery workers tasks redis code cron' },
      { id: 'threat-matrix', title: '🛡️ Threat Model & Security Gates', desc: 'THREAT-001 to 004, IP boundary §8 and mechanical CI checks', icon: '🛡️', tags: 'security threat sandbox ip gates csp' },
      { id: 'data-ingestion', title: '🔌 Market Ingestion Connectors', desc: 'External data connectors: REST APIs, WebSockets, message brokers and data feeds', icon: '🔌', tags: 'ingestion connectors stream feeds webhooks' },
      { id: 'console', title: 'System Console', desc: 'Command terminal and diagnostic logs of the wiki server', icon: '💻', tags: 'console log cli terminal' },

      // Architecture Visual Deep Dives (Generic Reference Examples)
      { id: 'visual-explainer', targetUrl: 'views/explainers/visual_explainer_architecture_topology.html', title: '🏛️ 01 System Topology & Inter-Service Connections', desc: 'End-to-end topology: API gateway, message broker, database, worker engine', icon: '🏛️', tags: 'architecture topology connections gateway database' },
      { id: 'visual-explainer', targetUrl: 'views/explainers/visual_explainer_realtime_data_pipeline.html', title: '⚡ 02 Real-Time Event Pipeline & Stream Processing', desc: 'Event lifecycle: ingestion -> stream broker -> state cache -> UI WebSocket', icon: '⚡', tags: 'realtime pipeline events stream websocket' },
      { id: 'visual-explainer', targetUrl: 'views/explainers/visual_explainer_ai_copilot_pipeline.html', title: '🤖 03 AI Copilot Context & RAG Pipeline', desc: 'Deterministic router, context builder, RAG grounding, and streaming inference', icon: '🤖', tags: 'copilot ai llm router rag sse stream' },
      { id: 'visual-explainer', targetUrl: 'views/explainers/visual_explainer_resilience_circuit_breaker.html', title: '🛡️ 04 Resilience & Circuit Breakers', desc: 'Fault isolation, circuit breakers, fallback handlers, and graceful degradation', icon: '🛡️', tags: 'safety resilience circuit breaker fault tolerance' },
      { id: 'visual-explainer', targetUrl: 'views/explainers/visual_explainer_model_validation_pipeline.html', title: '🧪 05 Model Cross-Validation & Optimization', desc: 'Hyperparameter optimization, purged k-fold cross-validation, and metrics tracking', icon: '🧪', tags: 'validation optimization cross validation metrics' },
      { id: 'visual-explainer', targetUrl: 'views/explainers/visual_explainer_event_stream_analytics.html', title: '📈 06 High-Throughput Event Analytics', desc: 'Stream aggregation, sliding window analytics, and real-time metric counters', icon: '📈', tags: 'analytics event stream sliding window metrics' },
      { id: 'visual-explainer', targetUrl: 'views/explainers/visual_explainer_dataops_rate_limiting.html', title: '🛑 07 DataOps Ingestion & Rate Limiting', desc: 'Multiplexed stream connectors, idempotent upsert, gap backfill, and adaptive rate limiting', icon: '🛑', tags: 'dataops rate limit backfill ingestion' },
      { id: 'visual-explainer', targetUrl: 'views/explainers/visual_explainer_frontend_multiplexing.html', title: '🎛️ 08 Frontend Multiplexing & Reactive Store', desc: 'Multi-pane layout manager, reactive state store, and canvas rendering engine', icon: '🎛️', tags: 'frontend state layout canvas store' }
];
})();
