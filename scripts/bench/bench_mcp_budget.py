#!/usr/bin/env python3
"""MCP token-budget benchmark and counts (stdlib only).

For every MCP tool whose input schema exposes `detail`, call it through
`handle_jsonrpc_request` (tools/call) with detail="summary" and detail="full",
on two projects:
  (i)  sample_project/
  (ii) the repository's own source (scanned first into a temp data dir).
Response size = len(text) of the JSON-RPC `content[0].text` (UTF-8 bytes also
reported). Token estimate = the project's own estimator
(`knowledge_portal.mcp_tools.budget_core.estimate_tokens`, ceil(len/3.8)), applied to the
returned text. Also reports MCP tool/resource counts (normal and --code-mode),
HTML view count, graph-studio mode count and runtime dependencies.

Usage:
    python scripts/bench/bench_mcp_budget.py [--json out.json] [--md out.md]
Deterministic apart from tools that read git state (git_dag, pr_context).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from knowledge_portal.mcp.engine import PortalMcpEngine  # noqa: E402
from knowledge_portal.mcp.transport import handle_jsonrpc_request  # noqa: E402

TOOL_ARGS = {
    "portal_search": {"query": "service"},
    "portal_impact": {"target": "app"},
}


def est(text: str) -> int:
    return math.ceil(len(text) / 3.8) if text else 0


def scan(path: Path, out: Path) -> None:
    subprocess.run(
        [sys.executable, "-m", "knowledge_portal.cli", "scan", str(path), "--output", str(out)],
        cwd=ROOT,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def call(engine, name, args):
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    resp = handle_jsonrpc_request(engine, req)
    return resp["result"]["content"][0]["text"], resp["result"].get("isError", False)


def rpc(engine, method, code_mode=False):
    return handle_jsonrpc_request(engine, {"jsonrpc": "2.0", "id": 1, "method": method}, code_mode=code_mode)["result"]


def bench_project(label, project: Path, data: Path):
    engine = PortalMcpEngine(project_dir=project, data_dir=data)
    tools = [t for t in rpc(engine, "tools/list")["tools"] if "detail" in t["inputSchema"].get("properties", {})]
    rows = []
    for t in tools:
        name = t["name"]
        base = TOOL_ARGS.get(name, {})
        s_text, s_err = call(engine, name, {**base, "detail": "summary"})
        f_text, f_err = call(engine, name, {**base, "detail": "full"})
        s_tok, f_tok = est(s_text), est(f_text)
        rows.append(
            {
                "tool": name,
                "summary_bytes": len(s_text.encode()),
                "full_bytes": len(f_text.encode()),
                "summary_tokens": s_tok,
                "full_tokens": f_tok,
                "error": bool(s_err or f_err),
                "reduction_pct": round(100 * (1 - s_tok / f_tok), 1) if f_tok else None,
            }
        )
    ok = [r for r in rows if not r["error"] and r["full_tokens"]]
    tot_s, tot_f = sum(r["summary_tokens"] for r in ok), sum(r["full_tokens"] for r in ok)
    return {
        "label": label,
        "rows": rows,
        "total_summary_tokens": tot_s,
        "total_full_tokens": tot_f,
        "total_reduction_pct": round(100 * (1 - tot_s / tot_f), 1) if tot_f else None,
        "tools_measured": len(ok),
    }


def counts():
    with tempfile.TemporaryDirectory() as td:
        eng = PortalMcpEngine(project_dir=ROOT, data_dir=Path(td))
        out = {
            "tools_normal": len(rpc(eng, "tools/list")["tools"]),
            "tools_code_mode": len(rpc(eng, "tools/list", True)["tools"]),
            "resources_normal": len(rpc(eng, "resources/list")["resources"]),
            "resources_code_mode": len(rpc(eng, "resources/list", True)["resources"]),
            "tools_with_detail": sum(
                1 for t in rpc(eng, "tools/list")["tools"] if "detail" in t["inputSchema"].get("properties", {})
            ),
            "code_mode_schema_tokens": est(json.dumps(rpc(eng, "tools/list", True)["tools"])),
            "normal_schema_tokens": est(json.dumps(rpc(eng, "tools/list")["tools"])),
        }
    out["html_views"] = len(list((ROOT / "template" / "views").glob("*.html")))
    gs = (ROOT / "template" / "views" / "graph-studio.html").read_text(encoding="utf-8")
    block = re.search(r"const MODES = \{(.*?)\n    \};", gs, re.S).group(1)
    out["graph_studio_modes"] = len(re.findall(r"^\s*'[\w-]+':\s*\{", block, re.M))
    py = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r"^dependencies\s*=\s*\[(.*?)\]", py, re.M | re.S)
    deps = [d.strip().strip('"') for d in m.group(1).split(",") if d.strip()]
    out["runtime_dependencies"] = deps
    return out


def render_md(res):
    lines = []
    for p in res["projects"]:
        lines += [
            f"#### {p['label']}",
            "",
            "| Tool | summary bytes | full bytes | summary tok | full tok | reduction |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for r in p["rows"]:
            red = f"{r['reduction_pct']}%" if r["reduction_pct"] is not None else "n/a"
            err = " (error)" if r["error"] else ""
            lines.append(
                f"| `{r['tool']}`{err} | {r['summary_bytes']} | {r['full_bytes']} | "
                f"{r['summary_tokens']} | {r['full_tokens']} | {red} |"
            )
        lines += [
            "",
            f"Total over {p['tools_measured']} tools: {p['total_summary_tokens']} vs "
            f"{p['total_full_tokens']} tokens, **{p['total_reduction_pct']}% reduction**.",
            "",
        ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--md")
    a = ap.parse_args()
    res = {"projects": [], "counts": counts()}
    with tempfile.TemporaryDirectory() as td:
        for label, path in (("sample_project", ROOT / "sample_project"), ("repository source (self-scan)", ROOT)):
            out = Path(td) / re.sub(r"\W+", "_", label)
            scan(path, out)
            res["projects"].append(bench_project(label, path, out))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    md = render_md(res)
    if a.md:
        Path(a.md).write_text(md + "\n", encoding="utf-8")
    print(md)
    print(json.dumps(res["counts"], indent=2))


if __name__ == "__main__":
    main()
