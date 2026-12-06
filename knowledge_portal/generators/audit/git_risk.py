"""Git crime scene (read-only git log): hotspots (churn x complexity), temporal coupling, bus factor."""

from __future__ import annotations

import ast
import math
import subprocess
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.audit._common import _is_ignored_path

logger = get_logger(__name__)


def _is_src_test_pair(path_a: str, path_b: str) -> bool:
    """Return True if (path_a, path_b) is an obvious production<->test file pair."""
    na = path_a.replace("\\", "/").lower()
    nb = path_b.replace("\\", "/").lower()
    test_tokens = ("/tests/", "/test/", "test_", ".test.", ".spec.", "_test.")
    a_is_test = any(t in na for t in test_tokens)
    b_is_test = any(t in nb for t in test_tokens)
    if a_is_test == b_is_test:
        return False
    src_p, tst_p = (nb, na) if a_is_test else (na, nb)
    src_stem = Path(src_p).stem
    tst_stem = Path(tst_p).stem
    if not src_stem:
        return False
    if tst_stem in (f"test_{src_stem}", f"{src_stem}_test", f"{src_stem}.test", f"{src_stem}.spec"):
        return True
    return len(src_stem) >= 3 and src_stem in tst_stem


def _build_direct_import_pairs(graph_data: dict[str, Any] | None) -> set[tuple[str, str]]:
    """Build undirected set of normalized file-path pairs directly connected in graph.json."""
    if not isinstance(graph_data, dict):
        return set()
    id_to_path: dict[str, str] = {}
    for n in graph_data.get("nodes") or []:
        if isinstance(n, dict) and n.get("id") is not None:
            nid = str(n["id"])
            raw = str(n.get("path") or n.get("label") or nid).replace("\\", "/").lstrip("./").lower()
            id_to_path[nid] = raw
    pairs: set[tuple[str, str]] = set()
    for e in graph_data.get("edges") or graph_data.get("links") or []:
        if not isinstance(e, dict):
            continue
        s_raw = str(e.get("source", ""))
        t_raw = str(e.get("target", ""))
        sp = id_to_path.get(s_raw, s_raw.replace("\\", "/").lstrip("./").lower())
        tp = id_to_path.get(t_raw, t_raw.replace("\\", "/").lstrip("./").lower())
        if sp and tp and sp != tp:
            a, b = (sp, tp) if sp < tp else (tp, sp)
            pairs.add((a, b))
    return pairs


def _fast_file_max_mccabe(project_dir: Path, rel_path: str) -> int:
    """Compute max function McCabe complexity for a Python file (fallback 1)."""
    if not rel_path.endswith(".py"):
        return 1
    fpath = project_dir / rel_path
    if not fpath.is_file():
        return 1
    try:
        tree = ast.parse(fpath.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, SyntaxError, ValueError):
        return 1
    max_cc = 1
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            cc = 1
            for sub in ast.walk(node):
                if isinstance(
                    sub, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.comprehension)
                ):
                    cc += 1
                elif isinstance(sub, ast.BoolOp):
                    cc += max(0, len(sub.values) - 1)
            if cc > max_cc:
                max_cc = cc
    return max_cc


def _run_git_log(project_dir: Path, days: int) -> str | None:
    """Return ``git log --numstat`` output for the window, or None when git is unavailable or fails."""
    try:
        proc = subprocess.run(  # nosec B603 B607  # noqa: S603  # fixed git argv, no shell, read-only
            [  # noqa: S607
                "git",
                "-C",
                str(project_dir),
                "log",
                f"--since={days} days ago",
                "--numstat",
                "--format=COMMIT|%an|%at",
                "-n",
                "400",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            return None
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("git log unavailable: %s", exc)
        return None
    return proc.stdout


def _parse_git_numstat(stdout: str) -> tuple[Counter[str], Counter[str], dict[str, set[str]], Counter[tuple[str, str]]]:
    """Parse the log into per-file commit/churn/author counters and co-change pair counts."""
    file_commits: Counter[str] = Counter()
    file_churn: Counter[str] = Counter()
    file_authors: dict[str, set[str]] = defaultdict(set)
    pair_counts: Counter[tuple[str, str]] = Counter()

    cur_author = "unknown"
    cur_files: list[str] = []

    def _flush_commit() -> None:
        if 2 <= len(cur_files) <= 15:
            for a, b in combinations(sorted(set(cur_files)), 2):
                pair_counts[(a, b)] += 1

    for line in stdout.splitlines():
        if line.startswith("COMMIT|"):
            _flush_commit()
            parts = line.split("|")
            cur_author = parts[1] if len(parts) > 1 else "unknown"
            cur_files = []
            continue
        if "\t" not in line:
            continue
        cols = line.split("\t")
        if len(cols) < 3:
            continue
        add_s, del_s, fpath = cols[0], cols[1], cols[2].replace("\\", "/")
        if _is_ignored_path(fpath):
            continue
        churn = (int(add_s) if add_s.isdigit() else 0) + (int(del_s) if del_s.isdigit() else 0)
        file_commits[fpath] += 1
        file_churn[fpath] += churn
        file_authors[fpath].add(cur_author)
        cur_files.append(fpath)
    _flush_commit()
    return file_commits, file_churn, file_authors, pair_counts


def _hidden_temporal_coupling(
    pair_counts: Counter[tuple[str, str]], file_commits: Counter[str], direct_edges: set[tuple[str, str]]
) -> list[dict[str, Any]]:
    """Strongly co-changing file pairs without a direct import edge (and not a src/test pair)."""
    hidden_temporal_coupling: list[dict[str, Any]] = []
    for (a, b), cnt in pair_counts.most_common(40):
        if cnt < 3:
            continue
        an = a.replace("\\", "/").lstrip("./").lower()
        bn = b.replace("\\", "/").lstrip("./").lower()
        pair_key = (an, bn) if an < bn else (bn, an)
        if pair_key in direct_edges:
            continue
        if _is_src_test_pair(an, bn):
            continue
        denom = max(1, min(file_commits.get(a, cnt), file_commits.get(b, cnt)))
        strength = round(min(1.0, cnt / denom), 2)
        hidden_temporal_coupling.append(
            {
                "file_a": a,
                "file_b": b,
                "co_changes": cnt,
                "coupling_strength": strength,
                "coupling_ratio_pct": round(strength * 100.0, 1),
                "has_direct_import": False,
            }
        )
        if len(hidden_temporal_coupling) >= 20:
            break
    return hidden_temporal_coupling


def analyze_git_crime_scene(
    project_dir: Path,
    days: int = 90,
    *,
    complexity: dict[str, Any] | None = None,
    graph_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read-only git log analysis: Churn Hotspots, CodeScene Risk (churn x max_mccabe), Hidden Temporal Coupling, and Bus Factor."""
    project_dir = Path(project_dir).resolve()
    empty_res: dict[str, Any] = {
        "available": False,
        "hotspots": [],
        "temporal_coupling": [],
        "hidden_temporal_coupling": [],
        "hidden_temporal_coupling_count": 0,
        "max_codescene_risk": 0.0,
        "top_codescene_hotspots": [],
        "bus_factor_risks": [],
    }
    if not (project_dir / ".git").exists():
        return empty_res

    stdout = _run_git_log(project_dir, days)
    if stdout is None:
        return empty_res

    file_commits, file_churn, file_authors, pair_counts = _parse_git_numstat(stdout)

    # Build path -> max_mccabe lookup from complexity report
    mccabe_by_path: dict[str, int] = {}
    for cf in (complexity or {}).get("top_complex_files") or []:
        if isinstance(cf, dict) and cf.get("path"):
            cpath = str(cf["path"]).replace("\\", "/").lstrip("./")
            worst = cf.get("worst_fn") or {}
            mc_val = int(worst.get("mccabe") or cf.get("mccabe") or 1)
            mccabe_by_path[cpath] = max(1, mc_val)

    hotspots: list[dict[str, Any]] = []
    for p, c in file_commits.most_common(25):
        p_norm = p.replace("\\", "/").lstrip("./")
        churn_90d = int(file_churn[p])
        max_mc = mccabe_by_path.get(p_norm)
        if max_mc is None:
            max_mc = _fast_file_max_mccabe(project_dir, p_norm)
        cs_risk = round(float(churn_90d * max_mc), 1)
        hotspots.append(
            {
                "path": p,
                "commits": c,
                "lines_churned": churn_90d,
                "authors": len(file_authors[p]),
                "max_mccabe": max_mc,
                "codescene_risk": cs_risk,
                "hotspot_score": round(c * math.log1p(churn_90d), 1),
            }
        )
    hotspots.sort(key=lambda h: -float(h["hotspot_score"]))

    temporal_coupling = [
        {"file_a": a, "file_b": b, "co_changes": cnt} for (a, b), cnt in pair_counts.most_common(20) if cnt >= 3
    ]

    direct_edges = _build_direct_import_pairs(graph_data)
    hidden_temporal_coupling = _hidden_temporal_coupling(pair_counts, file_commits, direct_edges)

    bus_risks = [
        {"path": h["path"], "commits": h["commits"], "authors": h["authors"]}
        for h in hotspots
        if int(h["authors"]) == 1 and int(h["commits"]) >= 4
    ][:15]

    top_cs_hotspots = sorted(hotspots, key=lambda h: -float(h["codescene_risk"]))[:10]
    max_cs_risk = float(top_cs_hotspots[0]["codescene_risk"]) if top_cs_hotspots else 0.0

    return {
        "available": True,
        "window_days": days,
        "hotspots": hotspots[:20],
        "temporal_coupling": temporal_coupling,
        "hidden_temporal_coupling": hidden_temporal_coupling,
        "hidden_temporal_coupling_count": len(hidden_temporal_coupling),
        "max_codescene_risk": max_cs_risk,
        "top_codescene_hotspots": top_cs_hotspots,
        "bus_factor_risks": bus_risks,
    }
