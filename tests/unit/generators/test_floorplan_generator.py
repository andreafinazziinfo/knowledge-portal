"""
Unit Tests for Declarative Floorplan Generator
"""

import re
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from knowledge_portal.generators.floorplan import (
    generate_floorplan_from_yaml,
    parse_yaml_zero_dep,
)


class TestFloorplanGenerator(unittest.TestCase):
    def test_parse_yaml_zero_dep(self):
        sample_yaml = """
        title: "Test Architecture"
        description: "Sample test system"
        layers:
          - id: "frontend"
            name: "Layer 1: Frontend"
            color: "#38bdf8"
            services:
              - id: "web-ui"
                name: "React Web"
                desc: "Customer UI"
                status: "active"
          - id: "backend"
            name: "Layer 2: Backend"
            color: "#10b981"
            services:
              - id: "api-srv"
                name: "FastAPI"
                desc: "REST API"
                status: "dev"
        connections:
          - from: "frontend"
            to: "backend"
        """
        res = parse_yaml_zero_dep(sample_yaml)
        self.assertEqual(res.get("title"), "Test Architecture")
        self.assertEqual(len(res.get("layers", [])), 2)
        self.assertEqual(res["layers"][0]["id"], "frontend")
        self.assertEqual(len(res["layers"][0]["services"]), 1)
        self.assertEqual(res["layers"][0]["services"][0]["id"], "web-ui")
        self.assertEqual(res["layers"][0]["services"][0].get("status"), "active")
        self.assertEqual(res["layers"][1]["services"][0].get("status"), "dev")
        self.assertEqual(len(res.get("connections", [])), 1)
        self.assertEqual(res["connections"][0]["from"], "frontend")
        self.assertEqual(res["connections"][0]["to"], "backend")

    def test_generate_floorplan_from_yaml_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            yaml_file = tmp_path / "architecture.yaml"
            yaml_file.write_text("""
            title: "Enterprise Core"
            layers:
              - id: "gateway"
                name: "API Gateway"
                color: "#0284c7"
                services:
                  - id: "kong"
                    name: "Kong Proxy"
                    desc: "Routing"
                    status: "active"
              - id: "data"
                name: "Database"
                color: "#10b981"
                services:
                  - id: "postgres"
                    name: "PostgreSQL"
                    desc: "Storage"
                    status: "frozen"
            connections:
              - from: "gateway"
                to: "data"
            """, encoding="utf-8")

            out_html = tmp_path / "floorplan.html"
            result_path = generate_floorplan_from_yaml(yaml_file, out_html)

            self.assertTrue(result_path.exists())
            content = result_path.read_text(encoding="utf-8")
            self.assertIn("Enterprise Core", content)
            self.assertIn('id="layer-gateway"', content)
            self.assertIn('id="svc-kong"', content)
            self.assertIn('id="svc-postgres"', content)
            self.assertIn('data-status="active"', content)
            self.assertIn('data-status="frozen"', content)
            self.assertIn('id="fp-search"', content)
            self.assertIn('class="layer-pill', content)
            self.assertIn("status-badge", content)
            self.assertIn("<svg", content)
            self.assertIn("</svg>", content)

    def test_generate_floorplan_fallback_on_empty_or_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            missing_file = tmp_path / "non_existent.yaml"
            out_html = tmp_path / "floorplan_fallback.html"

            result_path = generate_floorplan_from_yaml(missing_file, out_html)
            self.assertTrue(result_path.exists())
            content = result_path.read_text(encoding="utf-8")
            self.assertIn("System Architecture Overview", content)
            self.assertIn("<svg", content)


REPO = Path(__file__).resolve().parents[3]

EVIL_YAML = """
title: "'\\"><img src=x onerror=alert(1)></title><script>alert(1)</script>"
description: "');alert(1);//</script><img src=x onerror=alert(2)>"
layers:
  - id: "l1'\\"><img src=x onerror=alert(3)>"
    name: "');alert(1);//</script><svg onload=alert(4)>"
    color: "javascript:alert(5)"
    services:
      - id: "s1');alert(6);//"
        name: "'\\"><img src=x onerror=alert(7)>"
        desc: "</script><img src=x onerror=alert(8)>"
        status: "'\\"><img src=x onerror=alert(9)>"
  - id: "l2"
    name: "ok"
    color: "red;background:url(javascript:alert(10))"
    services:
      - id: "s2"
        name: "n"
connections:
  - from: "l1'\\"><img src=x onerror=alert(3)>"
    to: "l2"
"""


class TestFloorplanHardening(unittest.TestCase):
    def test_regenerated_output_matches_committed_view(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "floorplan.html"
            generate_floorplan_from_yaml(REPO / "architecture.yaml", out)
            committed = (REPO / "template" / "views" / "floorplan.html").read_text(encoding="utf-8")
            self.assertEqual(out.read_text(encoding="utf-8"), committed)

    def test_malicious_yaml_is_neutralised(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            y = tmp / "architecture.yaml"
            y.write_text(EVIL_YAML, encoding="utf-8")
            out = tmp / "floorplan.html"
            generate_floorplan_from_yaml(y, out)
            html = out.read_text(encoding="utf-8")
            self.assertNotIn("<img", html)
            self.assertNotIn("<svg onload", html)
            self.assertNotIn("javascript:", html)
            bad: list = []

            class _P(HTMLParser):
                def handle_starttag(self, tag, attrs):
                    bad.extend((tag, k) for k, _ in attrs if k.lower().startswith("on"))
                    bad.extend((tag, "img") for _ in [0] if tag == "img")

            _P().feed(html)
            self.assertEqual(bad, [], "on*= attribute or <img> element present")
            scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I)
            self.assertEqual(len(scripts), 3)
            for attrs, body in scripts:
                self.assertIn("src=", attrs)
                self.assertEqual(body.strip(), "")
            self.assertEqual(html.count("</script>"), 3)
            self.assertIn('lang="en"', html)
            # invalid colours fall back to the default
            self.assertIn('data-color="#38bdf8"', html)
            self.assertNotIn("red;background", html)
            # payload text survives only in escaped form
            self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)
            self.assertIn("&#x27;", html)


if __name__ == "__main__":
    unittest.main()
