from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.call_graph import generate_call_graph


def test_call_graph_extraction_chains_and_p4_gate(tmp_path: Path):
    repo = tmp_path / "cg_repo"
    data_dir = tmp_path / "data"
    (repo / "api").mkdir(parents=True)
    (repo / "svc").mkdir(parents=True)
    (repo / "core" / "frozen").mkdir(parents=True)

    (repo / "svc" / "orders.py").write_text(
        '''def save_order(db, order_id: int) -> dict:
    db.execute("INSERT INTO orders_tbl VALUES (?)", (order_id,))
    return {"id": order_id}
''',
        encoding="utf-8",
    )
    (repo / "api" / "routes.py").write_text(
        '''@router.post("/orders")
def create_order(db, oid: int) -> dict:
    return save_order(db, oid)
''',
        encoding="utf-8",
    )
    (repo / "core" / "frozen" / "secret.py").write_text(
        "def hidden_fn(): return 42\n",
        encoding="utf-8",
    )

    cg = generate_call_graph(repo, data_dir)
    assert cg["summary"]["total_symbols"] == 2
    assert cg["summary"]["total_call_edges"] == 1
    assert cg["summary"]["route_entries"] == 1
    assert len(cg["chains"]) == 1
    chain = cg["chains"][0]
    assert chain["label"] == "POST /orders"
    assert "orders_tbl" in chain["db_tables"]
    assert len(chain["steps"]) == 2
    assert all("frozen" not in k for k in cg["symbols"])
    assert (data_dir / "call-graph.json").exists()
