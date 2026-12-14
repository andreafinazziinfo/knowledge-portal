"""Report-style queries over generated JSON artifacts."""

from __future__ import annotations

import json
from typing import Any

from knowledge_portal.mcp.engine_arch import ArchQueries


class ReportQueries(ArchQueries):
    """Report-style queries over generated JSON artifacts."""

    def config_matrix(self, drift_only: bool = False) -> dict[str, Any]:
        """Return the configuration matrix; ``drift_only`` keeps only variables that are not OK."""
        from knowledge_portal.generators.config_matrix import generate_config_matrix

        f = self.data_dir / "config-matrix.json"
        data = self._read_json_object(f) if f.exists() else generate_config_matrix(self.project_dir, self.data_dir)
        if drift_only:
            data = {**data, "variables": [v for v in (data.get("variables") or []) if v.get("status") != "OK"]}
        return data

    def iac_topology(self) -> dict[str, Any]:
        """Return the infrastructure-as-code topology."""
        from knowledge_portal.generators.iac_topology import generate_iac_topology

        f = self.data_dir / "iac-topology.json"
        return self._read_json_object(f) if f.exists() else generate_iac_topology(self.project_dir, self.data_dir)

    def ai_registry(self) -> dict[str, Any]:
        """Return the registry of AI/LLM usage found in the project."""
        from knowledge_portal.generators.ai_registry import generate_ai_registry

        f = self.data_dir / "ai-registry.json"
        return self._read_json_object(f) if f.exists() else generate_ai_registry(self.project_dir, self.data_dir)

    def compliance_posture(self, framework: str = "all") -> dict[str, Any]:
        """Return compliance evidence, optionally for one framework."""
        from knowledge_portal.generators.compliance_evidence import generate_compliance_evidence

        f = self.data_dir / "compliance-evidence.json"
        data = (
            self._read_json_object(f) if f.exists() else generate_compliance_evidence(self.project_dir, self.data_dir)
        )
        fw = (framework or "all").strip().upper()
        if fw != "ALL":
            data = {**data, "controls": [c for c in (data.get("controls") or []) if c.get("framework") == fw]}
        return data

    def cve_report(self) -> dict[str, Any]:
        """Return the CVE report correlated with the SBOM."""
        from knowledge_portal.generators.cve_ingestor import generate_cve_report

        f = self.data_dir / "cve-report.json"
        return self._read_json_object(f) if f.exists() else generate_cve_report(self.project_dir, self.data_dir)

    def dead_code(self) -> dict[str, Any]:
        """Return the symbol-level dead code report."""
        from knowledge_portal.generators.call_graph import generate_call_graph

        f = self.data_dir / "dead-code.json"
        if f.exists():
            return self._read_json_object(f)
        return generate_call_graph(self.project_dir, self.data_dir).get("dead_code") or {}

    def quality_telemetry(self) -> dict[str, Any]:
        """Return unified coverage / lint / type-check telemetry."""
        from knowledge_portal.generators.quality_telemetry import analyze_quality_telemetry

        f = self.data_dir / "quality-telemetry.json"
        return self._read_json_object(f) if f.exists() else analyze_quality_telemetry(self.project_dir, self.data_dir)

    def git_dag(self, refresh: bool = False, include_gh: bool = True) -> dict[str, Any]:
        """Return the git / stacked-PR DAG (``refresh`` regenerates it)."""
        from knowledge_portal.generators.git_dag import generate_git_dag

        f = self.data_dir / "git-dag.json"
        if not refresh and f.exists():
            try:
                return self._read_json_object(f)
            except (OSError, json.JSONDecodeError):
                pass
        return generate_git_dag(self.project_dir, self.data_dir, include_gh=include_gh)

    def adr_graph(self, domain: str = "", status: str = "") -> dict[str, Any]:
        """Return the ADR decision graph, optionally filtered by domain and status."""
        from knowledge_portal.generators.adr_graph import generate_adr_graph

        f = self.data_dir / "adr-graph.json"
        if f.exists():
            try:
                data = self._read_json_object(f)
            except (OSError, json.JSONDecodeError):
                data = generate_adr_graph(self.project_dir, self.data_dir)
        else:
            data = generate_adr_graph(self.project_dir, self.data_dir)

        dom = (domain or "").strip().lower()
        st = (status or "").strip().lower()
        if dom or st:
            nodes = [
                n
                for n in (data.get("nodes") or [])
                if (not dom or str(n.get("domain", "")).lower() == dom)
                and (not st or str(n.get("status", "")).lower() == st)
            ]
            kept = {n.get("id") for n in nodes}
            edges = [e for e in (data.get("edges") or []) if e.get("source") in kept and e.get("target") in kept]
            return {**data, "nodes": nodes, "edges": edges, "filtered": True}
        return data

    def mission_control(self, refresh: bool = False) -> dict[str, Any]:
        """Return the executive mission-control dashboard (``refresh`` regenerates it)."""
        from knowledge_portal.generators.mission_control import generate_mission_control

        f = self.data_dir / "mission-control.json"
        if not refresh and f.exists():
            try:
                return self._read_json_object(f)
            except (OSError, json.JSONDecodeError):
                pass
        return generate_mission_control(self.project_dir, self.data_dir)

    def deep_audit(self) -> dict[str, Any]:
        """Combine dead code, telemetry, migration, frontend and clone findings into one audit."""
        rep = self.health_audit()
        hv4 = rep.get("health_v4") or {}
        return {
            "dead_code_symbols": hv4.get("dead_code_symbols") or self.dead_code(),
            "quality_telemetry": hv4.get("quality_telemetry") or self.quality_telemetry(),
            "migration_sre": hv4.get("migration_sre") or {},
            "frontend_hygiene": hv4.get("frontend_hygiene") or {},
            "semantic_clones": hv4.get("semantic_clones") or {},
        }
