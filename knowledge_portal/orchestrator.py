"""
Parallel 3-Wave DAG Rebuild Orchestrator with Incremental File-Hash Cache (ADR-083 Sprint 1).
100% Python standard library, zero external dependencies.

Waves:
  - Wave A (Core Graph & Search): save graph-prev.json -> PolyglotScanner -> omni-search-index.json + FTS5 SQLite
  - Wave B (Parallel Independent Generators): ThreadPoolExecutor(max_workers=min(4, cpu_count))
  - Wave C (Aggregators & Synthesis): vertical_slices -> arch_health -> compliance -> mission_control -> llms_txt
"""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from collections.abc import Callable

from knowledge_portal.core import astcache, prefetch
from knowledge_portal.core.log import get_logger
from knowledge_portal.core.paths import portal_dir_for
from knowledge_portal.core.freshness import (
    FileHashCache,
    atomic_write_text,
    clear_git_cache,
    get_git_branch,
    get_git_head_sha,
    stamp_json_file,
)

_log = get_logger(__name__)

# Legacy graph views still load these via <script src="../data/*.js">; keep them even when emit_js=False.
_ESSENTIAL_JS_FILES: frozenset[str] = frozenset(
    {
        "config.js",
        "graph_viz.js",
        "graph_labels.js",
        "process_flows.js",
        "views_manifest.js",
    }
)

_CODE_EXTS: set[str] = {".py", ".ts", ".tsx", ".js", ".jsx", ".vue", ".go", ".rs", ".java", ".cs", ".rb", ".php"}
_DOC_EXTS: set[str] = {".md", ".mdx", ".rst", ".txt"}
_CONFIG_EXTS: set[str] = {".yml", ".yaml", ".json", ".toml", ".ini", ".cfg", ".conf", ".env.example"}
_SQL_EXTS: set[str] = {".sql"}
_DEP_FILENAMES: set[str] = {
    "pyproject.toml",
    "requirements.txt",
    "package.json",
    "package-lock.json",
    "cargo.toml",
    "go.mod",
    "dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "compose.yaml",
}


def save_prev_graph_snapshot(data_dir: Path) -> bool:
    """Save compact graph-prev.json snapshot BEFORE overwriting graph.json so arch-diff is real."""
    curr = data_dir / "graph.json"
    if not curr.is_file():
        return False
    try:
        g = json.loads(curr.read_text(encoding="utf-8"))
        mods = sorted(
            {
                str(n.get("path") or n.get("id") or "").replace("\\", "/")
                for n in (g.get("nodes") or [])
                if isinstance(n, dict)
                and (n.get("path") or n.get("id"))
                and "frozen/" not in str(n.get("path") or "").lower()
            }
        )
        edges = [
            {"source": str(e.get("source", "")), "target": str(e.get("target", ""))}
            for e in (g.get("edges") or g.get("links") or [])
            if isinstance(e, dict) and e.get("source") and e.get("target")
        ]
        atomic_write_text(
            data_dir / "graph-prev.json",
            json.dumps({"saved_at": time.time(), "modules": mods, "edges": edges}),
        )
        return True
    except (OSError, json.JSONDecodeError, TypeError):
        return False


def prune_optional_js_wrappers(data_dir: Path) -> int:
    """Remove redundant window.*_DATA .js wrappers when emit_js=False (keeps essential graph .js)."""
    removed = 0
    if not data_dir.is_dir():
        return 0
    for f in data_dir.glob("*.js"):
        if f.name in _ESSENTIAL_JS_FILES:
            continue
        try:
            f.unlink()
            removed += 1
        except OSError:
            _log.debug("could not remove %s", f, exc_info=True)
    return removed


def _stamp_outputs(
    outputs: list[Path],
    project_dir: Path,
    *,
    git_head_sha: str,
    git_branch: str,
    cache_hit: bool = False,
) -> None:
    for p in outputs:
        if p.suffix.lower() == ".json" and p.is_file():
            stamp_json_file(
                p,
                project_dir,
                git_head_sha=git_head_sha,
                git_branch=git_branch,
                cache_hit=cache_hit,
            )


def _needs_meta_refresh(outputs: list[Path], git_head_sha: str) -> bool:
    for p in outputs:
        if p.suffix.lower() != ".json" or not p.is_file():
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                meta = raw.get("_meta")
                if not isinstance(meta, dict) or meta.get("git_head_sha") != git_head_sha:
                    return True
        except (OSError, json.JSONDecodeError):
            return True
    return False


_StepSpec = tuple[str, str, list[Path], Callable[[], Any]]


class _RebuildRun:
    """State of one rebuild: paths, git info, bucket hashes and the cache hit/miss bookkeeping."""

    def __init__(
        self,
        project_dir: Path,
        data_dir: Path,
        portal_root: Path,
        *,
        classic: bool,
        use_cache: bool,
        workers: int,
        project_name: str | None,
    ) -> None:
        self.project_dir, self.data_dir, self.portal_root = project_dir, data_dir, portal_root
        self.classic, self.use_cache, self.workers, self.project_name = classic, use_cache, workers, project_name
        clear_git_cache()
        self.git_sha = get_git_head_sha(project_dir, use_cache=True)
        self.git_branch = get_git_branch(project_dir, use_cache=True)
        self.cache = FileHashCache(portal_root / ".portal-cache.json")
        snapshot = self.cache.compute_project_snapshot(project_dir)
        # Pre-compute bucket hashes deterministically
        bucket = self.cache.hash_snapshot_bucket
        self.h_code = bucket(snapshot, extensions=_CODE_EXTS | _SQL_EXTS)
        self.h_docs = bucket(snapshot, extensions=_DOC_EXTS)
        self.h_cfg = bucket(snapshot, extensions=_CONFIG_EXTS, filenames=_DEP_FILENAMES)
        self.h_all = bucket(snapshot)
        self.h_git = bucket(snapshot, extra_salt=f"git:{self.git_sha}:{self.git_branch}")
        self.steps_meta: dict[str, dict[str, Any]] = {}
        self.cache_hits = 0
        self.cache_misses = 0
        self.scan_dirty = False
        self.scan_stats: Any = None
        self.indexed_docs: Any = 0
        self.wave_b_dirty = False
        self.wave_b_results: dict[str, tuple[bool, float]] = {}

    def _stamp(self, outputs: list[Path], *, cache_hit: bool) -> None:
        """Stamp ``_meta`` into the JSON outputs of a step."""
        _stamp_outputs(
            outputs, self.project_dir, git_head_sha=self.git_sha, git_branch=self.git_branch, cache_hit=cache_hit
        )

    def run_step(
        self,
        name: str,
        wave: str,
        bucket_hash: str,
        required_outputs: list[Path],
        fn: Callable[[], Any],
        *,
        force: bool = False,
    ) -> tuple[bool, Any]:
        """Run ``fn`` unless its cached outputs are clean; returns (ran, result)."""
        st0 = time.perf_counter()
        if self.use_cache and not force and not self.cache.is_dirty(name, bucket_hash, required_outputs):
            if _needs_meta_refresh(required_outputs, self.git_sha):
                self._stamp(required_outputs, cache_hit=True)
            self.steps_meta[name] = {
                "wave": wave,
                "cache_hit": True,
                "elapsed_sec": round(time.perf_counter() - st0, 4),
            }
            self.cache_hits += 1
            return False, None

        res = fn()
        self._stamp(required_outputs, cache_hit=False)
        self.cache.mark_clean(name, bucket_hash)
        self.steps_meta[name] = {"wave": wave, "cache_hit": False, "elapsed_sec": round(time.perf_counter() - st0, 4)}
        self.cache_misses += 1
        return True, res

    # ── WAVE A: Core Graph + Search Index + FTS5 ──────────────────────────────
    def wave_a(self) -> None:
        """Scan the codebase, then build the omni search index and FTS5 database."""
        data_dir, project_dir = self.data_dir, self.project_dir

        def _scan() -> dict[str, Any]:
            save_prev_graph_snapshot(data_dir)
            if self.classic:
                from knowledge_portal.scanner.python_ast import scan_codebase

                return scan_codebase(project_dir, data_dir)
            from knowledge_portal.scanner.polyglot import scan_polyglot_codebase

            return scan_polyglot_codebase(project_dir, data_dir)

        scan_outputs = [
            data_dir / "graph.json",
            data_dir / "db-schema.json",
            data_dir / "process-flows.json",
            data_dir / "views-manifest.json",
        ]
        self.scan_dirty, self.scan_stats = self.run_step("core_graph", "A", self.h_code, scan_outputs, _scan)

        def _search() -> int:
            from knowledge_portal.indexer.fts_engine import FtsSearchEngine
            from knowledge_portal.indexer.search_index import generate_search_index

            cnt = generate_search_index(project_dir, data_dir / "omni-search-index.json")
            FtsSearchEngine(data_dir).search("portal", limit=1)
            return cnt

        search_outputs = [data_dir / "omni-search-index.json", data_dir / "omni-search.fts.sqlite"]
        _, self.indexed_docs = self.run_step(
            "search_fts",
            "A",
            f"{self.h_docs}:{self.h_code}",
            search_outputs,
            _search,
            force=self.scan_dirty,
        )

    # ── WAVE B: Parallel Independent Generators ───────────────────────────────
    def _wave_b_specs(self) -> list[_StepSpec]:
        """(name, bucket hash, outputs, generator call) for every independent generator."""
        from knowledge_portal.generators.adr_graph import generate_adr_graph
        from knowledge_portal.generators.agent_instructions_audit import generate_agent_instructions_audit
        from knowledge_portal.generators.ai_registry import generate_ai_registry
        from knowledge_portal.generators.api_catalog import generate_api_catalog
        from knowledge_portal.generators.async_topology import generate_async_topology
        from knowledge_portal.generators.call_graph import generate_call_graph
        from knowledge_portal.generators.config_matrix import generate_config_matrix
        from knowledge_portal.generators.cve_ingestor import generate_cve_report
        from knowledge_portal.generators.data_contracts import generate_data_contracts
        from knowledge_portal.generators.git_dag import generate_git_dag
        from knowledge_portal.generators.iac_topology import generate_iac_topology
        from knowledge_portal.generators.module_cards import generate_module_cards
        from knowledge_portal.generators.ownership import generate_ownership_map
        from knowledge_portal.generators.runtime_modes import generate_runtime_modes
        from knowledge_portal.generators.sarif_ingestor import generate_sarif_findings
        from knowledge_portal.generators.stack_inventory import generate_stack_inventory
        from knowledge_portal.generators.test_oracle import generate_test_oracle

        p, d = self.project_dir, self.data_dir
        h_code, h_docs, h_cfg, h_all = self.h_code, self.h_docs, self.h_cfg, self.h_all
        return [
            ("stack_inventory", h_cfg, [d / "stack-ecosystem.json"], lambda: generate_stack_inventory(p, d)),
            ("cve_report", h_cfg, [d / "cve-report.json"], lambda: generate_cve_report(p, d)),
            ("sarif_findings", h_cfg, [d / "sarif-findings.json"], lambda: generate_sarif_findings(p, d)),
            ("api_catalog", h_code, [d / "api-catalog.json"], lambda: generate_api_catalog(p, d)),
            (
                "call_graph",
                h_code,
                [d / "call-graph.json", d / "dead-code.json"],
                lambda: generate_call_graph(p, d),
            ),
            ("async_topology", h_code, [d / "async-topology.json"], lambda: generate_async_topology(p, d)),
            ("data_contracts", h_code, [d / "data-contracts.json"], lambda: generate_data_contracts(p, d)),
            ("runtime_modes", h_code, [d / "runtime-modes.json"], lambda: generate_runtime_modes(p, d)),
            ("ownership", h_all, [d / "ownership.json"], lambda: generate_ownership_map(p, d)),
            (
                "config_matrix",
                f"{h_cfg}:{h_code}",
                [d / "config-matrix.json"],
                lambda: generate_config_matrix(p, d),
            ),
            ("iac_topology", h_cfg, [d / "iac-topology.json"], lambda: generate_iac_topology(p, d)),
            ("ai_registry", f"{h_code}:{h_docs}", [d / "ai-registry.json"], lambda: generate_ai_registry(p, d)),
            ("git_dag", self.h_git, [d / "git-dag.json"], lambda: generate_git_dag(p, d)),
            ("adr_graph", h_docs, [d / "adr-graph.json"], lambda: generate_adr_graph(p, d)),
            ("test_oracle", h_code, [d / "test-oracle.json"], lambda: generate_test_oracle(p, d)),
            ("module_cards", h_code, [d / "module-cards.json"], lambda: generate_module_cards(p, d)),
            (
                "agent_instructions_audit",
                h_docs,
                [d / "agent-instructions-audit.json"],
                lambda: generate_agent_instructions_audit(p, d),
            ),
        ]

    def _exec_wave_b(self, spec: _StepSpec) -> tuple[str, bool, float]:
        """Run one Wave B generator if dirty; returns (name, ran, elapsed)."""
        name, bhash, req_out, fn = spec
        st0 = time.perf_counter()
        if self.use_cache and not self.cache.is_dirty(name, bhash, req_out):
            if _needs_meta_refresh(req_out, self.git_sha):
                self._stamp(req_out, cache_hit=True)
            return name, False, round(time.perf_counter() - st0, 4)
        fn()
        self._stamp(req_out, cache_hit=False)
        return name, True, round(time.perf_counter() - st0, 4)

    def _prefetch_audit(self) -> None:
        """Compute the heavy, project-only audit analyzers in a forked child while Waves A/B run.

        Only started when ``arch_health`` will really run (cold scan or dirty cache), so warm scans pay nothing.
        Results are consumed through ``prefetch.take`` and are identical to inline computation.
        """
        d, h_code = self.data_dir, self.h_code
        outputs = [d / "arch-health.json", d / "arch-diff.json"]
        will_run = (
            self.scan_dirty
            or not self.use_cache
            or self.cache.is_dirty("arch_health", f"{h_code}:{self.git_sha}", outputs)
        )
        if not will_run or self.workers < 2 or not self.project_dir.exists():
            return
        from knowledge_portal.generators.audit.clones import analyze_semantic_clones
        from knowledge_portal.generators.audit.metrics import analyze_code_complexity_and_ai_readiness
        from knowledge_portal.generators.audit.security import analyze_extended_health_checks
        from knowledge_portal.generators.migration_sre import analyze_migration_and_sre

        pdir = self.project_dir.resolve()
        prefetch.start(
            {
                f"complexity:{pdir}": lambda: analyze_code_complexity_and_ai_readiness(pdir),
                f"extended:{pdir}": lambda: analyze_extended_health_checks(pdir),
                f"migration_sre:{pdir}": lambda: analyze_migration_and_sre(pdir),
                f"clones:{pdir}": lambda: analyze_semantic_clones(pdir),
            }
        )

    def wave_b(self) -> None:
        """Run the independent generators (in parallel when ``workers > 1``) and record their results."""
        specs = self._wave_b_specs()
        if self.workers > 1:
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                futs = {pool.submit(self._exec_wave_b, spec): spec for spec in specs}
                for fut in as_completed(futs):
                    name, ran, elapsed = fut.result()
                    self.wave_b_results[name] = (ran, elapsed)
        else:
            for spec in specs:
                name, ran, elapsed = self._exec_wave_b(spec)
                self.wave_b_results[name] = (ran, elapsed)

        # Record Wave B results in deterministic spec order
        for name, bhash, _req_out, _fn in specs:
            ran, elapsed = self.wave_b_results[name]
            self.steps_meta[name] = {"wave": "B", "cache_hit": not ran, "elapsed_sec": elapsed}
            if ran:
                self.cache.mark_clean(name, bhash)
                self.cache_misses += 1
                self.wave_b_dirty = True
            else:
                self.cache_hits += 1

    def _b_ran(self, name: str) -> bool:
        """Whether Wave B generator ``name`` actually ran in this rebuild."""
        return self.wave_b_results.get(name, (False, 0.0))[0]

    # ── WAVE C: Aggregators & Synthesis ───────────────────────────────────────
    def wave_c(self) -> None:
        """Run the dependent aggregators, forcing re-runs when an upstream step changed."""
        from knowledge_portal.generators.arch_health import generate_arch_health
        from knowledge_portal.generators.compliance_evidence import generate_compliance_evidence
        from knowledge_portal.generators.llms_txt import generate_llms_manifests
        from knowledge_portal.generators.mission_control import generate_mission_control
        from knowledge_portal.generators.vertical_slices import generate_vertical_slices

        p, d, h_code, git_sha = self.project_dir, self.data_dir, self.h_code, self.git_sha
        vs_dirty, _ = self.run_step(
            "vertical_slices",
            "C",
            h_code,
            [d / "vertical-slices.json"],
            lambda: generate_vertical_slices(p, d),
            force=self.scan_dirty or self._b_ran("api_catalog") or self._b_ran("call_graph"),
        )
        ah_dirty, _ = self.run_step(
            "arch_health",
            "C",
            f"{h_code}:{git_sha}",
            [d / "arch-health.json", d / "arch-diff.json"],
            lambda: generate_arch_health(d, project_dir=p),
            force=self.scan_dirty,
        )
        ce_dirty, _ = self.run_step(
            "compliance_evidence",
            "C",
            f"{self.h_cfg}:{h_code}",
            [d / "compliance-evidence.json"],
            lambda: generate_compliance_evidence(p, d),
            force=ah_dirty or self._b_ran("iac_topology"),
        )
        any_upstream_dirty = self.scan_dirty or self.wave_b_dirty or vs_dirty or ah_dirty or ce_dirty
        mc_dirty, _ = self.run_step(
            "mission_control",
            "C",
            f"{self.h_all}:{git_sha}",
            [d / "mission-control.json"],
            lambda: generate_mission_control(p, d),
            force=any_upstream_dirty,
        )
        self.run_step(
            "llms_txt",
            "C",
            f"{self.h_all}:{git_sha}",
            [self.portal_root / "llms.txt", self.portal_root / "llms-full.txt"],
            lambda: generate_llms_manifests(p, d, self.portal_root, project_name=self.project_name),
            force=any_upstream_dirty or mc_dirty,
        )

    def graph_stats(self) -> dict[str, Any]:
        """Totals for the summary: from the scanner's stats, else read back from graph.json."""
        if isinstance(self.scan_stats, dict) and self.scan_stats:
            return self.scan_stats
        graph_file = self.data_dir / "graph.json"
        if not graph_file.is_file():
            return {}
        try:
            g = json.loads(graph_file.read_text(encoding="utf-8"))
            nodes = g.get("nodes") or []
            return {
                "total_files": len({n.get("path") for n in nodes if isinstance(n, dict) and n.get("path")}),
                "total_nodes": len(nodes),
                "total_edges": len(g.get("edges") or g.get("links") or []),
            }
        except (OSError, json.JSONDecodeError):
            return {"total_files": 0, "total_nodes": 0, "total_edges": 0}


def run_portal_rebuild(
    project_dir: Path,
    data_dir: Path,
    *,
    portal_dir: Path | None = None,
    template_dir: Path | None = None,
    classic: bool = False,
    use_cache: bool = True,
    parallel: bool = True,
    max_workers: int | None = None,
    emit_js: bool = False,
    project_name: str | None = None,
) -> dict[str, Any]:
    """
    Execute the full 3-Wave DAG portal rebuild with incremental file-hash caching and `_meta` stamping.
    """
    t0 = time.perf_counter()
    project_dir = Path(project_dir).resolve()
    data_dir = Path(data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    # portal_dir holds llms*.txt and the incremental cache; ``template_dir`` is a deprecated alias.
    chosen_portal = portal_dir if portal_dir is not None else template_dir
    portal_root = Path(chosen_portal).resolve() if chosen_portal else portal_dir_for(data_dir)
    workers = max(1, min(int(max_workers or min(4, os.cpu_count() or 2)), 8)) if parallel else 1

    run = _RebuildRun(
        project_dir,
        data_dir,
        portal_root,
        classic=classic,
        use_cache=use_cache,
        workers=workers,
        project_name=project_name,
    )
    astcache.clear()  # shared AST cache is scan-scoped: files may have changed since the last run
    try:
        run.wave_a()
        run._prefetch_audit()
        run.wave_b()
        run.wave_c()
    finally:
        prefetch.shutdown()
        astcache.clear()

    pruned_js = 0
    if not emit_js:
        pruned_js = prune_optional_js_wrappers(data_dir)

    run.cache.set_git_head_sha(run.git_sha)
    run.cache.save()

    graph_stats = run.graph_stats()
    return {
        "ok": True,
        "elapsed_sec": round(time.perf_counter() - t0, 3),
        "git_head_sha": run.git_sha,
        "git_branch": run.git_branch,
        "workers": workers,
        "parallel": parallel,
        "use_cache": use_cache,
        "emit_js": emit_js,
        "pruned_js": pruned_js,
        "cache_hits": run.cache_hits,
        "cache_misses": run.cache_misses,
        "total_files": graph_stats.get("total_files", 0),
        "total_nodes": graph_stats.get("total_nodes", 0),
        "total_edges": graph_stats.get("total_edges", 0),
        "indexed_docs": run.indexed_docs or 0,
        "steps": run.steps_meta,
    }
