"""BM25-lite + PageRank `slice_for_task` context slicer."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from knowledge_portal.mcp_tools.budget_core import _load_or_generate, _truncate_to_token_cap, estimate_tokens

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "when", "where",
    "what", "how", "fix", "add", "update", "make", "need", "use", "using", "file",
    "code", "check", "run", "all", "are", "was", "were", "will", "can", "not",
})


# ── Deterministic PageRank (15 LOC, Aider RepoMap inspired) ──────────────────

def compute_pagerank(adj: dict[str, set[str]], iterations: int = 12, damping: float = 0.85) -> dict[str, float]:
    """Deterministic 15-LOC PageRank over module dependency graph."""
    nodes = sorted(set(adj.keys()) | {t for targets in adj.values() for t in targets})
    n = len(nodes)
    if n == 0:
        return {}
    ranks: dict[str, float] = {u: 1.0 / n for u in nodes}
    in_edges: dict[str, list[str]] = defaultdict(list)
    out_deg: dict[str, int] = {}
    for u, targets in adj.items():
        out_deg[u] = len(targets)
        for v in targets:
            in_edges[v].append(u)
    base = (1.0 - damping) / n
    for _ in range(iterations):
        nxt: dict[str, float] = {}
        for v in nodes:
            s = sum(ranks[u] / out_deg[u] for u in in_edges.get(v, ()) if out_deg.get(u, 0) > 0)
            nxt[v] = base + damping * s
        ranks = nxt
    return ranks


def _tokenize(text: str) -> list[str]:
    raw = re.findall(r"[a-zA-Z0-9_]{2,}", (text or "").lower())
    tokens: list[str] = []
    for tok in raw:
        parts = [p for p in tok.split("_") if len(p) >= 2 and p not in _STOPWORDS]
        tokens.extend(parts)
        if tok not in _STOPWORDS and tok not in parts:
            tokens.append(tok)
    return tokens


def slice_for_task(
    engine: Any,
    task: str,
    max_tokens: int = 2000,
    focus_paths: list[str] | None = None,
    module_cards_gen: Any = None,
    test_oracle_gen: Any = None,
) -> dict[str, Any]:
    """Deterministic BM25-lite + PageRank + Active-ADR + 1-hop + Greedy Token-Budget Slicer."""
    budget = max(400, min(int(max_tokens or 2000), 12000))
    focus = [str(p).replace("\\", "/").strip() for p in (focus_paths or []) if str(p).strip()]

    cards_data = _load_or_generate(engine, "module-cards.json", module_cards_gen) if module_cards_gen else (engine._load_json("module-cards.json") or {})
    oracle_data = _load_or_generate(engine, "test-oracle.json", test_oracle_gen) if test_oracle_gen else (engine._load_json("test-oracle.json") or {})
    raw_cards = cards_data.get("cards") if isinstance(cards_data, dict) else None
    cards: dict[str, dict[str, Any]] = raw_cards if isinstance(raw_cards, dict) else {}

    # Build dependency graph & PageRank (+ cross-stack edges from vertical-slices.json)
    graph = engine._load_json("graph.json") or {}
    vs_data = engine._load_json("vertical-slices.json") or {}
    async_data = engine._load_json("async-topology.json") or {}
    adj: dict[str, set[str]] = defaultdict(set)
    rev_adj: dict[str, set[str]] = defaultdict(set)
    for e in (graph.get("edges") or graph.get("links") or []) if isinstance(graph, dict) else []:
        if isinstance(e, dict) and e.get("source") and e.get("target"):
            s = str(e["source"]).replace("\\", "/")
            t = str(e["target"]).replace("\\", "/")
            if s != t:
                adj[s].add(t)
                rev_adj[t].add(s)
    for e in (vs_data.get("cross_stack_edges") or []) if isinstance(vs_data, dict) else []:
        if isinstance(e, dict) and e.get("source") and e.get("target"):
            s = str(e["source"]).replace("\\", "/")
            t = str(e["target"]).replace("\\", "/")
            if s != t:
                adj[s].add(t)
                rev_adj[t].add(s)
    pr = compute_pagerank(adj)
    max_pr = max(pr.values()) if pr else 1.0

    # BM25-lite scoring over module cards
    q_tokens = _tokenize(task)
    q_bigrams = [f"{q_tokens[i]}_{q_tokens[i + 1]}" for i in range(len(q_tokens) - 1)]
    df: Counter[str] = Counter()
    doc_blobs: dict[str, str] = {}
    for path, card in cards.items():
        blob = " ".join([
            path,
            str(card.get("role", "")),
            str(card.get("purpose", "")),
            " ".join(card.get("exports") or []),
            " ".join(card.get("routes") or []),
            " ".join(card.get("tables_touched") or []),
        ]).lower()
        doc_blobs[path] = blob
        seen_t = set(_tokenize(blob))
        for t in q_tokens:
            if t in seen_t:
                df[t] += 1

    n_docs = max(1, len(cards))
    scored: list[tuple[float, str]] = []
    for path, blob in doc_blobs.items():
        score = 0.0
        for fp in focus:
            if fp.lower() in path.lower():
                score += 12.0
        for t in q_tokens:
            if t in blob:
                idf = math.log(1.0 + (n_docs - df[t] + 0.5) / (df[t] + 0.5))
                tf = blob.count(t)
                score += idf * (1.0 + math.log(1.0 + tf))
                if t in path.lower():
                    score += 1.5
        for bg in q_bigrams:
            if bg in blob:
                score += 2.0
        if score > 0 or focus:
            pr_norm = (pr.get(path, 0.0) / max_pr) if max_pr > 0 else 0.0
            score += pr_norm * 2.5
            scored.append((round(score, 3), path))

    scored.sort(key=lambda x: (-x[0], x[1]))

    # 1-hop neighbor boost for top 3 seeds
    top_seeds = [p for _, p in scored[:3]]
    neighbors_1hop: list[str] = []
    for seed in top_seeds:
        for nb in sorted(adj.get(seed, set()) | rev_adj.get(seed, set())):
            if nb in cards and nb not in top_seeds and nb not in neighbors_1hop:
                neighbors_1hop.append(nb)
            if len(neighbors_1hop) >= 6:
                break

    # Active ADR filter (exclude SUPERSEDED / DEPRECATED)
    adr_raw = engine._load_json("adr-graph.json") or {}
    active_adrs: list[dict[str, str]] = []
    for n in (adr_raw.get("nodes") or []) if isinstance(adr_raw, dict) else []:
        if not isinstance(n, dict):
            continue
        st = str(n.get("status") or "").strip().upper()
        if st in ("SUPERSEDED", "DEPRECATED"):
            continue
        adr_blob = f"{n.get('id', '')} {n.get('title', '')} {n.get('domain', '')}".lower()
        if any(t in adr_blob for t in q_tokens):
            active_adrs.append({
                "id": str(n.get("id", "")),
                "title": str(n.get("title", ""))[:75],
                "status": str(n.get("status", "Accepted")),
            })
            if len(active_adrs) >= 4:
                break

    # Match top vertical slices & async hooks relevant to the task
    matched_slices: list[dict[str, Any]] = []
    for sl in (vs_data.get("slices") or []) if isinstance(vs_data, dict) else []:
        if not isinstance(sl, dict):
            continue
        sl_blob = f"{sl.get('id', '')} {sl.get('feature', '')} {((sl.get('layers') or {}).get('backend_route') or {}).get('file', '')}".lower()
        if any(t in sl_blob for t in q_tokens) or any(fp.lower() in sl_blob for fp in focus):
            matched_slices.append({
                "id": sl.get("id"),
                "backend": ((sl.get("layers") or {}).get("backend_route") or {}).get("file"),
                "stores": ((sl.get("layers") or {}).get("stores") or [])[:2],
                "tables": (((sl.get("layers") or {}).get("storage") or {}).get("db_tables") or [])[:3],
            })
            if len(matched_slices) >= 3:
                break

    matched_async: list[dict[str, Any]] = []
    if isinstance(async_data, dict):
        for t_item in (async_data.get("celery_tasks") or []):
            if not isinstance(t_item, dict):
                continue
            tb = f"{t_item.get('name', '')} {t_item.get('function', '')} {t_item.get('queue', '')} {t_item.get('file', '')}".lower()
            if any(t in tb for t in q_tokens):
                matched_async.append({"kind": "celery_task", "name": t_item.get("function") or t_item.get("name"), "queue": t_item.get("queue")})
                if len(matched_async) >= 3:
                    break
        for ps in (async_data.get("pubsub_channels") or []):
            if not isinstance(ps, dict):
                continue
            if any(t in str(ps.get("channel", "")).lower() for t in q_tokens):
                matched_async.append({"kind": "pubsub", "channel": ps.get("channel")})
                if len(matched_async) >= 5:
                    break

    # Match relevant data contracts (schema drift & DB R/W)
    dc_data = engine._load_json("data-contracts.json") or {}
    matched_contracts: list[dict[str, Any]] = []
    if isinstance(dc_data, dict):
        for dr in (dc_data.get("schema_drift") or []):
            if not isinstance(dr, dict):
                continue
            dr_blob = f"{dr.get('pydantic_model', '')} {dr.get('pydantic_file', '')} {dr.get('ts_type', '')} {dr.get('ts_file', '')}".lower()
            if any(t in dr_blob for t in q_tokens) or any(fp.lower() in dr_blob for fp in focus):
                matched_contracts.append({
                    "kind": "schema_drift",
                    "pydantic": dr.get("pydantic_model"),
                    "ts": dr.get("ts_type"),
                    "missing_in_ts": (dr.get("missing_in_ts") or [])[:3],
                })
                if len(matched_contracts) >= 3:
                    break
        for tbl in (dc_data.get("db_rw_matrix") or []):
            if not isinstance(tbl, dict):
                continue
            t_blob = f"{tbl.get('table', '')} {' '.join(tbl.get('readers') or [])} {' '.join(tbl.get('writers') or [])}".lower()
            if any(t in t_blob for t in q_tokens) or any(fp.lower() in t_blob for fp in focus):
                matched_contracts.append({
                    "kind": "db_rw",
                    "table": tbl.get("table"),
                    "readers": tbl.get("readers_count"),
                    "writers": tbl.get("writers_count"),
                })
                if len(matched_contracts) >= 5:
                    break

    # Greedy Token-Budget Packing
    s2t = oracle_data.get("source_to_tests") if isinstance(oracle_data, dict) else {}
    packed_cards: list[dict[str, Any]] = []
    fast_tests: list[str] = []
    risk_flags: list[str] = []
    truncated_count = 0

    result: dict[str, Any] = {
        "task": task,
        "budget_limit_tokens": budget,
        "budget_used_tokens": 0,
        "active_adrs": active_adrs,
        "vertical_slices": matched_slices,
        "async_hooks": matched_async,
        "data_contracts": matched_contracts,
        "selected_modules": packed_cards,
        "neighbors_1hop": neighbors_1hop[:5],
        "fast_tests": fast_tests,
        "risk_flags": risk_flags,
        "invariants": ["P4_FROZEN_GATE", "NO_UI_TO_DB", "ZERO_CIRCULAR_DEPS", "AUTH_ON_MUTATING_API"],
        "truncated_candidates_count": 0,
    }

    for score, path in scored[:40]:
        entry = {"path": path, "score": score, **cards[path]}
        packed_cards.append(entry)
        for t_item in (s2t.get(path) or []) if isinstance(s2t, dict) else []:
            t_path = str(t_item.get("test", "")) if isinstance(t_item, dict) else ""
            if t_path and t_path not in fast_tests and len(fast_tests) < 5:
                fast_tests.append(t_path)
        for rf in cards[path].get("risk_flags") or []:
            tag = f"{Path(path).name}:{rf}"
            if tag not in risk_flags and len(risk_flags) < 6:
                risk_flags.append(tag)
        if estimate_tokens(result) > budget:
            packed_cards.pop()
            truncated_count += 1
            if len(packed_cards) >= 1:
                break

    result["truncated_candidates_count"] = truncated_count + max(0, len(scored) - 40)
    result["budget_used_tokens"] = estimate_tokens(result)
    if result["budget_used_tokens"] > budget:
        result = _truncate_to_token_cap(result, cap=budget)
        result["budget_used_tokens"] = estimate_tokens(result)
    return result
