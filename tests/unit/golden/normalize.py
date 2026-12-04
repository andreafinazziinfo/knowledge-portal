"""Normalisation of generator output so snapshots are stable across machines, runs and Python versions."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

VOLATILE_KEY = re.compile(
    r"(^|_)(generated|created|updated|modified|scanned|stamped|built)(_at|_on)?$|timestamp|(^|_)ts$|_at$|elapsed|duration|"
    r"(_|^)(sec|secs|ms|seconds)$|mtime|^_meta$|git_head|head_sha|^uptime|cpu_pct|pid$|cache_hit|^took",
    re.IGNORECASE,
)
SHA40 = re.compile(r"\b[0-9a-f]{40}\b")
ISO_TS = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?")
TMP_HINTS = re.compile(r"(/tmp|/var/folders|/private/var|[A-Za-z]:[\\/]Users)[^\s\"']*pytest-of-[^\s\"']*")
EPOCH_LO, EPOCH_HI = 1_400_000_000, 4_000_000_000

# Large files are stored as a digest plus a few key fields so fixtures stay small.
MAX_FIXTURE_BYTES = 12_000
KEY_FIELDS = ("summary", "total_nodes", "total_edges", "version", "schema_version", "count", "score", "grade")


def normalize(value: Any, roots: list[str], key: str = "") -> Any:
    if VOLATILE_KEY.search(key) and not isinstance(value, (dict, list)):
        return "<volatile>"
    if VOLATILE_KEY.search(key) and isinstance(value, dict) and key == "_meta":
        return "<meta>"
    if isinstance(value, dict):
        return {k: normalize(v, roots, k) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [normalize(v, roots, key) for v in value]
    if isinstance(value, float):
        if EPOCH_LO < value < EPOCH_HI:
            return "<epoch>"
        return round(value, 4)
    if isinstance(value, int) and not isinstance(value, bool) and EPOCH_LO < value < EPOCH_HI:
        return "<epoch>"
    if isinstance(value, str):
        out = value
        for root in sorted(roots, key=len, reverse=True):
            out = out.replace(root, "<ROOT>").replace(root.replace("\\", "/"), "<ROOT>")
        out = TMP_HINTS.sub("<TMP>", out)
        out = SHA40.sub("<SHA>", out)
        out = ISO_TS.sub("<TS>", out)
        return out.replace("\\", "/") if "<ROOT>" in out else out
    return value


def canonical(value: Any) -> str:
    return json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def snapshot_for(path: Path, roots: list[str]) -> str:
    data = normalize(json.loads(path.read_text(encoding="utf-8")), roots)
    full = canonical(data)
    if len(full.encode("utf-8")) <= MAX_FIXTURE_BYTES:
        return full
    digest = hashlib.sha256(canonical(data).encode("utf-8")).hexdigest()
    key_fields = {k: data[k] for k in KEY_FIELDS if isinstance(data, dict) and k in data}
    top = {k: (len(v) if isinstance(v, (list, dict)) else "scalar") for k, v in data.items()} if isinstance(data, dict) else {}
    return canonical({"_digest_sha256": digest, "_size_bytes": len(full.encode("utf-8")), "key_fields": key_fields, "top_level": top})
