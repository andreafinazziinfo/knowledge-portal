from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.compliance_evidence import generate_compliance_evidence
from knowledge_portal.generators.iac_topology import generate_iac_topology


def test_nginx_rel_path_parser_and_compliance_evidence(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    data = tmp_path / "data"
    nginx_dir = proj / "frontend" / "nginx"
    nginx_dir.mkdir(parents=True)

    (nginx_dir / "default.conf").write_text(
        """
upstream api_backend {
    server backend:8000;
}
server {
    listen 80;
    server_name example.local;
    include /etc/nginx/conf.d/security-headers.conf;
    location /api/ {
        proxy_pass http://api_backend;
    }
    location /assets/ {
        include /etc/nginx/conf.d/security-headers.conf;
        add_header Cache-Control "public, max-age=31536000";
        try_files $uri =404;
    }
    gzip on;
}
""",
        encoding="utf-8",
    )
    (nginx_dir / "security-headers.conf").write_text(
        """
add_header Content-Security-Policy "default-src 'self';" always;
add_header Strict-Transport-Security "max-age=63072000; includeSubDomains" always;
add_header X-Frame-Options "SAMEORIGIN" always;
add_header X-Content-Type-Options "nosniff" always;
""",
        encoding="utf-8",
    )

    iac = generate_iac_topology(proj, data)
    assert iac["summary"]["nginx_configs"] == 2
    assert iac["summary"]["nginx_locations_count"] == 2
    assert iac["summary"]["nginx_security_headers_count"] >= 4
    sec_hdrs = set(iac["nginx_security_headers"])
    assert {"Content-Security-Policy", "Strict-Transport-Security", "X-Frame-Options", "X-Content-Type-Options"} <= sec_hdrs

    default_entry = next(n for n in iac["nginx_proxies"] if n["file"].endswith("default.conf"))
    assert "80" in default_entry["listen"]
    assert "api_backend" in default_entry["upstreams"]
    assert any(loc["path"] == "/api/" for loc in default_entry["locations"])

    comp = generate_compliance_evidence(proj, data)
    assert comp["summary"]["nginx_configs"] == 2
    assert "Content-Security-Policy" in comp["summary"]["nginx_security_headers"]
    a89 = next(c for c in comp["controls"] if c["control_id"] == "A.8.9")
    assert "nginx_configs=2" in a89["evidence"]
