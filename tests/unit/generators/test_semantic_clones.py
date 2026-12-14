from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.audit_analyzers import analyze_semantic_clones


# ── P2.2: AST-Normalized Semantic Code Clones ────────────────────────────────
def test_p2_2_ast_semantic_clones(tmp_path: Path) -> None:
    proj = tmp_path / "repo"
    (proj / "pkg").mkdir(parents=True)

    (proj / "pkg" / "mod_a.py").write_text(
        """
def process_orders(items, tax_rate):
    \"\"\"Compute total for orders.\"\"\"
    total = 0.0
    count = 0
    for item in items:
        if item > 0:
            val = item * tax_rate
            total += val
            count += 1
    if count == 0:
        return 0.0
    return total / count
""",
        encoding="utf-8",
    )
    (proj / "pkg" / "mod_b.py").write_text(
        """
def compute_invoices(records, fee_pct):
    \"\"\"Different docstring and identifiers, identical AST.\"\"\"
    acc = 1.0
    seen = 1
    for rec in records:
        if rec > 10:
            chunk = rec * fee_pct
            acc += chunk
            seen += 2
    if seen == 99:
        return 9.9
    return acc / seen
""",
        encoding="utf-8",
    )

    res = analyze_semantic_clones(proj, min_statements=8)
    assert res["method"] == "python_ast_normalized_v1"
    assert res["clone_groups_count"] == 1
    assert res["duplicated_functions_count"] == 2
    names = {f["name"] for f in res["top_clones"][0]["functions"]}
    assert names == {"process_orders", "compute_invoices"}
