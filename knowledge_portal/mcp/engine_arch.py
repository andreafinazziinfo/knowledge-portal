"""Architecture health, context packs, invariants and mission packs."""

from __future__ import annotations

from typing import Any

from knowledge_portal.generators.arch_health import compute_arch_health
from knowledge_portal.mcp.engine_graph import GraphQueries


class ArchQueries(GraphQueries):
    """Architecture health, context packs, invariants and mission packs."""

    def health_audit(self) -> dict[str, Any]:
        """Return architectural health audit (cycles, orphans, god-files, layer violations)."""
        cached = self._load_json("arch-health.json")
        if isinstance(cached, dict) and "summary" in cached:
            return cached
        graph = self._load_json("graph.json")
        if isinstance(graph, dict):
            return compute_arch_health(graph)
        return compute_arch_health({})

    @staticmethod
    def _context_hits(hits: list[dict[str, Any]]) -> list[str]:
        """Markdown lines for the top search hits."""
        lines = ["## Top Matches (FTS5 BM25)"]
        if hits:
            lines.extend(
                f"- `{h.get('path') or h.get('name')}` [{h.get('category', 'item')}]: {h.get('subtitle', '')}"
                for h in hits[:8]
            )
        else:
            lines.append("- No direct index matches.")
        lines.append("")
        return lines

    @staticmethod
    def _context_blast(impact_res: dict[str, Any]) -> list[str]:
        """Markdown lines for the blast radius (empty when nothing matched)."""
        if not (impact_res and impact_res.get("matched_nodes")):
            return []
        c = impact_res.get("counts") or {}
        lines = [
            f"## Blast Radius (Risk: {impact_res.get('risk', 'UNKNOWN')})",
            f"- Direct callers (d=1): {c.get('d1', 0)} | Indirect (d=2): {c.get('d2', 0)} | Total: {c.get('total', 0)}",
        ]
        lines.extend(
            f"  - d=1 `{item.get('path') or item.get('id')}`"
            for item in (impact_res.get("by_depth") or {}).get("d1", [])[:10]
        )
        lines.append("")
        return lines

    @staticmethod
    def _context_flows(flows_res: dict[str, Any]) -> list[str]:
        """Markdown lines for related execution flows (empty when none)."""
        fls = flows_res.get("flows") or [] if isinstance(flows_res, dict) else []
        if not fls:
            return []
        lines = ["## Related Execution Flows"]
        lines.extend(
            f"- **{fl.get('name') or fl.get('id', 'Flow')}**: {fl.get('description', '')}"
            for fl in fls[:5]
            if isinstance(fl, dict)
        )
        lines.append("")
        return lines

    def context_pack(self, topic: str, max_tokens: int = 4000) -> dict[str, Any]:
        """Single-call compressed Markdown briefing fusing search, impact, flows, schema, and health."""
        q = (topic or "").strip()
        budget_tokens = max(400, min(int(max_tokens or 4000), 16000))
        budget_chars = budget_tokens * 4

        search_res = self.search(q, limit=8)
        impact_res = self.impact(q, max_depth=2) if q else {}
        flows_res = self.process_flow(q, limit=5) if q else {}
        health_res = self.health_audit()

        sections: list[str] = [f"# Context Pack: {q or 'Repository Overview'}", ""]
        sections.extend(self._context_hits(search_res.get("results") or []))
        sections.extend(self._context_blast(impact_res))
        sections.extend(self._context_flows(flows_res))

        # Architectural Health Snapshot
        h_sum = health_res.get("summary") or {}
        sections.append("## Architectural Health")
        sections.append(
            f"- Score: {h_sum.get('health_score', 'N/A')}/100 (Grade {h_sum.get('grade', 'N/A')}) | "
            f"Cycles: {h_sum.get('cycle_count', 0)} | Orphans: {h_sum.get('orphan_count', 0)} | "
            f"Layer Violations: {h_sum.get('layer_violation_count', 0)}"
        )

        markdown = "\n".join(sections)
        truncated = len(markdown) > budget_chars
        if truncated:
            markdown = markdown[:budget_chars] + "\n... [TRUNCATED TO TOKEN BUDGET]"

        return {
            "topic": q,
            "max_tokens": budget_tokens,
            "estimated_tokens": max(1, len(markdown) // 4),
            "truncated": truncated,
            "markdown": markdown,
        }

    def api_catalog(self, query: str = "") -> dict[str, Any]:
        """List discovered HTTP/WS endpoints (filtered by ``query``), capped at 50."""
        from knowledge_portal.generators.api_catalog import generate_api_catalog

        ep_file = self.data_dir / "api-catalog.json"
        if ep_file.exists():
            data = self._read_json_object(ep_file)
        else:
            data = generate_api_catalog(self.project_dir, self.data_dir)
        q = (query or "").strip().lower()
        if q:
            eps = [
                e
                for e in (data.get("endpoints") or [])
                if q
                in f"{e.get('method', '')} {e.get('path', '')} {e.get('tag', '')} {e.get('handler', '')} {e.get('file', '')}".lower()
            ]
            return {"query": query, "count": len(eps), "endpoints": eps[:50]}
        return {
            "summary": data.get("summary", {}),
            "tags": data.get("tags", []),
            "endpoints": (data.get("endpoints") or [])[:50],
        }

    def arch_diff(self) -> dict[str, Any]:
        """Return the architecture snapshot delta (cached arch-diff.json or freshly generated)."""
        from knowledge_portal.generators.arch_health import generate_arch_diff

        diff_file = self.data_dir / "arch-diff.json"
        if diff_file.exists():
            return self._read_json_object(diff_file)
        return generate_arch_diff(self.data_dir)

    def call_graph(self, symbol: str = "", max_depth: int = 3) -> dict[str, Any]:
        """Return call-graph chains, or the symbols matching ``symbol``."""
        from knowledge_portal.generators.call_graph import generate_call_graph

        cg_file = self.data_dir / "call-graph.json"
        data = (
            self._read_json_object(cg_file)
            if cg_file.exists()
            else generate_call_graph(self.project_dir, self.data_dir)
        )
        q = (symbol or "").strip().lower()
        if not q:
            return {"summary": data.get("summary", {}), "chains": (data.get("chains") or [])[:25]}
        syms = data.get("symbols") or {}
        matches = [
            v
            for k, v in syms.items()
            if q in k.lower() or q in str(v.get("name", "")).lower() or q in str(v.get("route") or "").lower()
        ][:15]
        return {"query": symbol, "count": len(matches), "matches": matches}

    def ownership(self) -> dict[str, Any]:
        """Return the CODEOWNERS / contributor ownership map."""
        from knowledge_portal.generators.ownership import generate_ownership_map

        ow_file = self.data_dir / "ownership.json"
        if ow_file.exists():
            return self._read_json_object(ow_file)
        return generate_ownership_map(self.project_dir, self.data_dir)

    def invariants(self) -> dict[str, Any]:
        """Return the built-in architectural invariants plus any custom portal-rules.yaml."""
        rules_file = self.project_dir / "portal-rules.yaml"
        custom_raw = rules_file.read_text(encoding="utf-8", errors="ignore")[:4000] if rules_file.is_file() else None
        return {
            "schema_version": "1.0",
            "rules_file": "portal-rules.yaml" if custom_raw else None,
            "custom_yaml": custom_raw,
            "builtin_invariants": [
                {
                    "id": "P4_FROZEN_GATE",
                    "severity": "CRITICAL",
                    "rule": "Never modify or index files under any `frozen/` directory.",
                },
                {
                    "id": "NO_UI_TO_DB",
                    "severity": "HIGH",
                    "rule": "Frontend/UI layers must not import database/storage repositories directly.",
                },
                {
                    "id": "ZERO_CIRCULAR_DEPS",
                    "severity": "HIGH",
                    "rule": "No circular dependency cycles (Tarjan SCC) across modules.",
                },
                {
                    "id": "AUTH_ON_MUTATING_API",
                    "severity": "HIGH",
                    "rule": "Mutating HTTP routes (POST/PUT/PATCH/DELETE) require explicit auth dependencies unless explicitly public.",
                },
            ],
        }

    def validate_change(self, paths: list[str]) -> dict[str, Any]:
        """Check a set of changed paths against the invariants and report impact and violations."""
        violations: list[dict[str, str]] = []
        warnings: list[dict[str, Any]] = []
        for raw_p in paths:
            p = str(raw_p).replace("\\", "/")
            if "frozen/" in p.lower() or p.lower().startswith("frozen/"):
                violations.append(
                    {
                        "rule": "P4_FROZEN_GATE",
                        "path": p,
                        "detail": "Blocked: modifications inside frozen/ are forbidden.",
                    }
                )
                continue
            imp = self.impact(p, max_depth=2)
            if imp.get("risk") in ("HIGH", "CRITICAL"):
                warnings.append(
                    {
                        "rule": "HIGH_BLAST_RADIUS",
                        "path": p,
                        "risk": imp.get("risk"),
                        "impacted": (imp.get("counts") or {}).get("total", 0),
                    }
                )
        return {"allowed": len(violations) == 0, "violations": violations, "warnings": warnings}

    def mission_pack(self, task: str, max_tokens: int = 6000) -> dict[str, Any]:
        """Build a token-budgeted briefing for a task from search, impact, flows and health."""
        q = (task or "").strip()
        budget_tokens = max(600, min(int(max_tokens or 6000), 16000))
        budget_chars = budget_tokens * 4
        from knowledge_portal.indexer.fts_engine import FtsSearchEngine

        fts = FtsSearchEngine(self.data_dir)
        hits = fts.search(q, limit=8, expand_graph=True)
        top_paths = [str(h.get("path") or "") for h in hits if h.get("path")][:5]
        primary = top_paths[0] if top_paths else q
        imp = self.impact(primary, max_depth=2)
        cg = self.call_graph(primary)
        health = self.health_audit()
        inv = self.invariants()
        validation = self.validate_change(top_paths)

        lines = [
            f"# AI Mission Pack: {q}",
            "",
            "## 1. Key Target Files (Hybrid FTS5 + 1-Hop Graph)",
            *[
                f"- `{h.get('path') or h.get('name')}` ({h.get('category', 'item')}){' [1-hop]' if h.get('graph_expanded') else ''}"
                for h in hits[:8]
            ],
            "",
            f"## 2. Blast Radius for `{primary}` (Risk: {imp.get('risk', 'LOW')})",
            f"- Direct callers (d=1): `{(imp.get('counts') or {}).get('d1', 0)}` · Indirect (d=2): `{(imp.get('counts') or {}).get('d2', 0)}`",
            "",
            "## 3. Symbol Call-Graph Matches",
            *[
                f"- `{m.get('id')}` (`{m.get('signature')}`) → callees: `{len(m.get('callees') or [])}`, db: `{m.get('db_tables') or []}`"
                for m in (cg.get("matches") or [])[:5]
            ],
            "",
            "## 4. Invariants & Pre-Flight Validation",
            f"- Pre-flight allowed: `{validation['allowed']}` · Violations: `{len(validation['violations'])}` · High-Risk Warnings: `{len(validation['warnings'])}`",
            *[f"- **{r['id']}**: {r['rule']}" for r in inv["builtin_invariants"]],
            "",
            "## 5. Architecture Health Snapshot",
            f"- Score: `{(health.get('summary') or {}).get('health_score', 'N/A')}/100` (Grade `{(health.get('summary') or {}).get('grade', '-')}`)",
        ]
        md = "\n".join(lines)
        truncated = len(md) > budget_chars
        if truncated:
            md = md[:budget_chars] + "\n... [TRUNCATED TO TOKEN BUDGET]"
        return {
            "task": q,
            "target_files": top_paths,
            "estimated_tokens": max(1, len(md) // 4),
            "truncated": truncated,
            "validation": validation,
            "markdown": md,
        }

    def pr_context(self, base: str = "main") -> dict[str, Any]:
        """Summarise the files changed against ``base`` with their blast radius."""
        from knowledge_portal.generators.doc_drift import detect_doc_drift, render_pr_comment_markdown

        try:
            drift = detect_doc_drift(self.project_dir, base=base)
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "code": "invalid_git_argument"}
        health = self.health_audit()
        return {**drift, "pr_comment_markdown": render_pr_comment_markdown(drift, health_report=health)}
