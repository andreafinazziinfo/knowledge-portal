from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.data_contracts import generate_data_contracts
from knowledge_portal.mcp_server import PortalMcpEngine


def test_proto_wire_contracts_and_mcp_portal_contract_proto(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    data = tmp_path / "data"
    proto_dir = proj / "proto"
    proto_dir.mkdir(parents=True)

    (proto_dir / "orders.proto").write_text(
        """
syntax = "proto3";
package acme.orders.v1;

import "common.proto";

enum OrderSide {
    ORDER_SIDE_UNSPECIFIED = 0;
    ORDER_SIDE_BUY = 1;
    ORDER_SIDE_SELL = 2;
}

message CreateOrderReq {
    string symbol = 1;
    OrderSide side = 2;
    double quantity = 3;
}

message CreateOrderRes {
    string order_id = 1;
    bool accepted = 2;
}

service OrderGateway {
    rpc CreateOrder (CreateOrderReq) returns (CreateOrderRes);
}
""",
        encoding="utf-8",
    )

    contracts = generate_data_contracts(proj, data)
    assert contracts["summary"]["proto_files_count"] == 1
    assert contracts["summary"]["proto_messages_count"] == 2
    assert contracts["summary"]["proto_enums_count"] == 1
    assert contracts["summary"]["proto_rpcs_count"] == 1
    assert contracts["proto_contracts"][0]["package"] == "acme.orders.v1"

    engine = PortalMcpEngine(project_dir=proj, data_dir=data)
    res = engine.contract(kind="proto", query="CreateOrder", detail="summary")
    assert res["summary"]["proto_messages_count"] == 2
    assert len(res["proto_contracts"]) == 1
    assert any(m["name"] == "CreateOrderReq" for m in res["proto_contracts"][0]["messages"])
