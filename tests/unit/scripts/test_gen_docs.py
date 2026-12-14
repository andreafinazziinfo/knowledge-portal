"""The committed API/MCP reference docs must match what scripts/gen_docs.py generates."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "gen_docs.py"


def test_generated_docs_are_up_to_date():
    proc = subprocess.run([sys.executable, str(SCRIPT), "--check"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_openapi_is_valid_json_with_paths():
    doc = json.loads((ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))
    assert doc["openapi"].startswith("3.1")
    assert "/api/search" in doc["paths"] and "post" in doc["paths"]["/api/codemode"]
