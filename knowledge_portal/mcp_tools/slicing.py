"""BM25-lite + PageRank `slice_for_task` context slicer."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from knowledge_portal.mcp_tools.budget_core import _load_or_generate, _truncate_to_token_cap, estimate_tokens

_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "when",
        "where",
        "what",
        "how",
        "fix",
        "add",
        "update",
        "make",
        "need",
        "use",
        "using",
        "file",
        "code",
        "check",
        "run",
        "all",
        "are",
        "was",
        "were",
        "will",
        "can",
        "not",
    }
)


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
    """Split text into lower-case identifier tokens (underscore parts and whole words, stopwords removed)."""
    raw = re.findall(r"[a-zA-Z0-9_]{2,}", (text or "").lower())
    tokens: list[str] = []
    for tok in raw:
        parts = [p for p in tok.split("_") if len(p) >= 2 and p not in _STOPWORDS]
        tokens.extend(parts)
        if tok not in _STOPWORDS and tok not in parts:
            tokens.append(tok)
    return tokens


def _add_edges(edges: Any, adj: dict[str, set[str]], rev_adj: dict[str, set[str]]) -> None:
    """Add valid ``source -> target`` edges to the forward and reverse adjacency maps."""
    for e in edges:
        if isinstance(e, dict) and e.get("source") and e.get("target"):
            s = str(e["source"]).replace("\\", "/")
            t = str(e["target"]).replace("\\", "/")
            if s != t:
                adj[s].add(t)
                rev_adj[t].add(s)


def _build_adjacency(graph: Any, vs_data: Any) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Dependency graph (+ cross-stack edges from vertical-slices.json) and its reverse."""
    adj: dict[str, set[str]] = defaultdict(set)
    rev_adj: dict[str, set[str]] = defaultdict(set)
    _add_edges((graph.get("edges") or graph.get("links") or []) if isinstance(graph, dict) else [], adj, rev_adj)
    _add_edges((vs_data.get("cross_stack_edges") or []) if isinstance(vs_data, dict) else [], adj, rev_adj)
    return adj, rev_adj


def _card_blob(path: str, card: dict[str, Any]) -> str:
    """Concatenate a module card's searchable fields into one lower-case string."""
    return " ".join(
        [
            path,
            str(card.get("role", "")),
            str(card.get("purpose", "")),
            " ".join(card.get("exports") or []),
            " ".join(card.get("routes") or []),
            " ".join(card.get("tables_touched") or []),
        ]
    ).lower()


def _score_cards(
    cards: dict[str, dict[str, Any]],
    q_tokens: list[str],
    focus: list[str],
    pr: dict[str, float],
) -> list[tuple[float, str]]:
    """BM25-lite scoring over module cards, boosted by PageRank; sorted best-first."""
    max_pr = max(pr.values()) if pr else 1.0
    q_bigrams = [f"{q_tokens[i]}_{q_tokens[i + 1]}" for i in range(len(q_tokens) - 1)]
    df: Counter[str] = Counter()
    doc_blobs: dict[str, str] = {}
    for path, card in cards.items():
        blob = _card_blob(path, card)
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
    return scored


def _neighbors_one_hop(
    scored: list[tuple[float, str]],
    adj: dict[str, set[str]],
    rev_adj: dict[str, set[str]],
    cards: dict[str, dict[str, Any]],
) -> list[str]:
    """1-hop neighbor boost for the top 3 seeds."""
    top_seeds = [p for _, p in scored[:3]]
    neighbors: list[str] = []
    for seed in top_seeds:
        for nb in sorted(adj.get(seed, set()) | rev_adj.get(seed, set())):
            if nb in cards and nb not in top_seeds and nb not in neighbors:
                neighbors.append(nb)
            if len(neighbors) >= 6:
                break
    return neighbors


def _active_adrs(adr_raw: Any, q_tokens: list[str]) -> list[dict[str, str]]:
    """Active ADR filter (exclude SUPERSEDED / DEPRECATED)."""
    active: list[dict[str, str]] = []
    for n in (adr_raw.get("nodes") or []) if isinstance(adr_raw, dict) else []:
        if not isinstance(n, dict):
            continue
        st = str(n.get("status") or "").strip().upper()
        if st in ("SUPERSEDED", "DEPRECATED"):
            continue
        adr_blob = f"{n.get('id', '')} {n.get('title', '')} {n.get('domain', '')}".lower()
        if any(t in adr_blob for t in q_tokens):
            active.append(
                {
                    "id": str(n.get("id", "")),
                    "title": str(n.get("title", ""))[:75],
                    "status": str(n.get("status", "Accepted")),
                }
            )
            if len(active) >= 4:
                break
    return active


def _matched_slices(vs_data: Any, q_tokens: list[str], focus: list[str]) -> list[dict[str, Any]]:
    """Return the vertical-slice entries that mention any query token."""
    matched: list[dict[str, Any]] = []
    for sl in (vs_data.get("slices") or []) if isinstance(vs_data, dict) else []:
        if not isinstance(sl, dict):
            continue
        layers = sl.get("layers") or {}
        sl_blob = (
            f"{sl.get('id', '')} {sl.get('feature', '')} {(layers.get('backend_route') or {}).get('file', '')}".lower()
        )
        if any(t in sl_blob for t in q_tokens) or any(fp.lower() in sl_blob for fp in focus):
            matched.append(
                {
                    "id": sl.get("id"),
                    "backend": (layers.get("backend_route") or {}).get("file"),
                    "stores": (layers.get("stores") or [])[:2],
                    "tables": ((layers.get("storage") or {}).get("db_tables") or [])[:3],
                }
            )
            if len(matched) >= 3:
                break
    return matched


def _matched_async(async_data: Any, q_tokens: list[str]) -> list[dict[str, Any]]:
    """Return the async-topology entries that mention any query token."""
    matched: list[dict[str, Any]] = []
    if not isinstance(async_data, dict):
        return matched
    for t_item in async_data.get("celery_tasks") or []:
        if not isinstance(t_item, dict):
            continue
        tb = f"{t_item.get('name', '')} {t_item.get('function', '')} {t_item.get('queue', '')} {t_item.get('file', '')}".lower()
        if any(t in tb for t in q_tokens):
            matched.append(
                {
                    "kind": "celery_task",
                    "name": t_item.get("function") or t_item.get("name"),
                    "queue": t_item.get("queue"),
                }
            )
            if len(matched) >= 3:
                break
    for ps in async_data.get("pubsub_channels") or []:
        if not isinstance(ps, dict):
            continue
        if any(t in str(ps.get("channel", "")).lower() for t in q_tokens):
            matched.append({"kind": "pubsub", "channel": ps.get("channel")})
            if len(matched) >= 5:
                break
    return matched


def _matched_contracts(dc_data: Any, q_tokens: list[str], focus: list[str]) -> list[dict[str, Any]]:
    """Relevant data contracts (schema drift & DB R/W)."""
    matched: list[dict[str, Any]] = []
    if not isinstance(dc_data, dict):
        return matched

    def _hit(blob: str) -> bool:
        return any(t in blob for t in q_tokens) or any(fp.lower() in blob for fp in focus)

    for dr in dc_data.get("schema_drift") or []:
        if not isinstance(dr, dict):
            continue
        dr_blob = f"{dr.get('pydantic_model', '')} {dr.get('pydantic_file', '')} {dr.get('ts_type', '')} {dr.get('ts_file', '')}".lower()
        if _hit(dr_blob):
            matched.append(
                {
                    "kind": "schema_drift",
                    "pydantic": dr.get("pydantic_model"),
                    "ts": dr.get("ts_type"),
                    "missing_in_ts": (dr.get("missing_in_ts") or [])[:3],
                }
            )
            if len(matched) >= 3:
                break
    for tbl in dc_data.get("db_rw_matrix") or []:
        if not isinstance(tbl, dict):
            continue
        t_blob = (
            f"{tbl.get('table', '')} {' '.join(tbl.get('readers') or [])} {' '.join(tbl.get('writers') or [])}".lower()
        )
        if _hit(t_blob):
            matched.append(
                {
                    "kind": "db_rw",
                    "table": tbl.get("table"),
                    "readers": tbl.get("readers_count"),
                    "writers": tbl.get("writers_count"),
                }
            )
            if len(matched) >= 5:
                break
    return matched


def _collect_fast_tests(s2t: Any, path: str, fast_tests: list[str]) -> None:
    """Append up to five tests mapped to ``path`` to ``fast_tests`` (no duplicates)."""
    for t_item in (s2t.get(path) or []) if isinstance(s2t, dict) else []:
        t_path = str(t_item.get("test", "")) if isinstance(t_item, dict) else ""
        if t_path and t_path not in fast_tests and len(fast_tests) < 5:
            fast_tests.append(t_path)


def _collect_risk_flags(path: str, card: dict[str, Any], risk_flags: list[str]) -> None:
    """Append up to six ``file:flag`` tags from the card to ``risk_flags`` (no duplicates)."""
    for rf in card.get("risk_flags") or []:
        tag = f"{Path(path).name}:{rf}"
        if tag not in risk_flags and len(risk_flags) < 6:
            risk_flags.append(tag)


def _pack_modules(
    result: dict[str, Any],
    scored: list[tuple[float, str]],
    cards: dict[str, dict[str, Any]],
    s2t: Any,
    budget: int,
) -> int:
    """Greedy token-budget packing into result['selected_modules']; returns truncated count."""
    packed_cards = result["selected_modules"]
    truncated_count = 0
    for score, path in scored[:40]:
        packed_cards.append({"path": path, "score": score, **cards[path]})
        _collect_fast_tests(s2t, path, result["fast_tests"])
        _collect_risk_flags(path, cards[path], result["risk_flags"])
        if estimate_tokens(result) > budget:
            packed_cards.pop()
            truncated_count += 1
            if len(packed_cards) >= 1:
                break
    return truncated_count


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

    cards_data = (
        _load_or_generate(engine, "module-cards.json", module_cards_gen)
        if module_cards_gen
        else (engine._load_json("module-cards.json") or {})
    )
    oracle_data = (
        _load_or_generate(engine, "test-oracle.json", test_oracle_gen)
        if test_oracle_gen
        else (engine._load_json("test-oracle.json") or {})
    )
    raw_cards = cards_data.get("cards") if isinstance(cards_data, dict) else None
    cards: dict[str, dict[str, Any]] = raw_cards if isinstance(raw_cards, dict) else {}

    vs_data = engine._load_json("vertical-slices.json") or {}
    adj, rev_adj = _build_adjacency(engine._load_json("graph.json") or {}, vs_data)
    pr = compute_pagerank(adj)

    q_tokens = _tokenize(task)
    scored = _score_cards(cards, q_tokens, focus, pr)
    neighbors_1hop = _neighbors_one_hop(scored, adj, rev_adj, cards)

    result: dict[str, Any] = {
        "task": task,
        "budget_limit_tokens": budget,
        "budget_used_tokens": 0,
        "active_adrs": _active_adrs(engine._load_json("adr-graph.json") or {}, q_tokens),
        "vertical_slices": _matched_slices(vs_data, q_tokens, focus),
        "async_hooks": _matched_async(engine._load_json("async-topology.json") or {}, q_tokens),
        "data_contracts": _matched_contracts(engine._load_json("data-contracts.json") or {}, q_tokens, focus),
        "selected_modules": [],
        "neighbors_1hop": neighbors_1hop[:5],
        "fast_tests": [],
        "risk_flags": [],
        "invariants": ["P4_FROZEN_GATE", "NO_UI_TO_DB", "ZERO_CIRCULAR_DEPS", "AUTH_ON_MUTATING_API"],
        "truncated_candidates_count": 0,
    }

    s2t = oracle_data.get("source_to_tests") if isinstance(oracle_data, dict) else {}
    truncated_count = _pack_modules(result, scored, cards, s2t, budget)

    result["truncated_candidates_count"] = truncated_count + max(0, len(scored) - 40)
    result["budget_used_tokens"] = estimate_tokens(result)
    if result["budget_used_tokens"] > budget:
        result = _truncate_to_token_cap(result, cap=budget)
        result["budget_used_tokens"] = estimate_tokens(result)
    return result
