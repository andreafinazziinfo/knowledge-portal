from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.iac_topology import generate_iac_topology


def test_iac_topology_docker_compose_nginx_and_gh_actions(tmp_path: Path):
    repo = tmp_path / "iac_repo"
    data_dir = tmp_path / "data"
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / "Dockerfile").write_text("FROM python:latest\nEXPOSE 8000\nCMD [\"python\"]\n", encoding="utf-8")
    (repo / "docker-compose.yml").write_text(
        "services:\n  api:\n    image: myapp:1.0\n    ports:\n      - '8000:8000'\n    depends_on:\n      - db\n",
        encoding="utf-8",
    )
    (repo / "nginx.conf").write_text("server { listen 80; location / { proxy_pass http://127.0.0.1:8000; } }\n", encoding="utf-8")
    (repo / ".github" / "workflows" / "ci.yml").write_text("jobs:\n  test:\n    steps:\n      - uses: actions/checkout@v4\n", encoding="utf-8")

    res = generate_iac_topology(repo, data_dir)
    assert res["summary"]["dockerfiles"] == 1
    assert res["summary"]["compose_services"] == 1
    assert res["summary"]["nginx_configs"] == 1
    assert res["summary"]["ci_workflows"] == 1
    rules = {m["rule"] for m in res["misconfigs"]}
    assert {"DOCKER_UNPINNED_BASE", "DOCKER_ROOT_USER", "GHA_UNPINNED_ACTION"} <= rules
