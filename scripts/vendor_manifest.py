#!/usr/bin/env python3
"""Vendored front-end asset manifest (stdlib only).

Walks ``template/assets`` and ``template/vendor``, records path, SHA-256 and size of every
.js/.css/.wasm/.woff/.woff2/.ttf/.ico file, plus best-effort library name, version and
license, grouped by library, into ``template/vendor/MANIFEST.json``.

    python scripts/vendor_manifest.py --write             # (re)generate the manifest
    python scripts/vendor_manifest.py --check             # verify hashes + completeness (CI)
    python scripts/vendor_manifest.py --cyclonedx out.json  # minimal CycloneDX 1.5 component list

Output is deterministic (sorted, no timestamps).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

SCAN_DIRS = ("template/assets", "template/vendor")
MANIFEST_REL = "template/vendor/MANIFEST.json"
EXTENSIONS = {".js", ".css", ".wasm", ".woff", ".woff2", ".ttf", ".ico"}
HEADER_BYTES = 8192

# (path regex, library name, default license, grouped by directory?)
_RULES: list[tuple[str, str, str, str | None]] = [
    (r"^template/vendor/katex/", "KaTeX", "MIT", "template/vendor/katex"),
    (r"^template/vendor/perspective/", "Perspective", "Apache-2.0", "template/vendor/perspective"),
    (r"(^|/)purify[^/]*$", "DOMPurify", "Apache-2.0 OR MPL-2.0", None),
    (r"(^|/)d3[.\w-]*\.js$", "d3", "ISC", None),
    (r"(^|/)mermaid[^/]*$", "mermaid", "MIT", None),
    (r"(^|/)vis-network[^/]*$", "vis-network", "Apache-2.0 OR MIT", None),
    (r"(^|/)3d-force-graph[^/]*$", "3d-force-graph", "MIT", None),
    (r"(^|/)force-graph[^/]*$", "force-graph", "MIT", None),
    (r"(^|/)marked[^/]*$", "marked", "MIT", None),
    (r"(^|/)font-awesome[^/]*$", "font-awesome (local icon stylesheet)", "Apache-2.0", None),
    (r"(^|/)scalar[^/]*$", "scalar api-reference", "MIT", None),
]

_GENERIC_VERSION = re.compile(
    r"(?:@version\s+|\bversion\s*[:=]?\s*|\bv)[\"']?v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)", re.I
)
_VERSION_PATTERNS: dict[str, re.Pattern] = {
    "DOMPurify": re.compile(r"DOMPurify\s+v?(\d+\.\d+\.\d+)"),
    "KaTeX": re.compile(r"version:\"(\d+\.\d+\.\d+)\""),
    "scalar api-reference": re.compile(r"@scalar/api-reference@(\d+\.\d+\.\d+)"),
    "marked": re.compile(r"marked v(\d+\.\d+\.\d+)"),
    "d3": re.compile(r"d3js\.org v(\d+\.\d+\.\d+)"),
    "3d-force-graph": re.compile(r"Version (\d+\.\d+\.\d+)"),
    "force-graph": re.compile(r"Version (\d+\.\d+\.\d+)"),
    "vis-network": re.compile(r"@version\s+(\d+\.\d+\.\d+)"),
}
_LICENSE_HINT = re.compile(r"\b(MIT|Apache[- ]2\.0|ISC|BSD-[23]-Clause|MPL-2\.0)\b", re.I)


def sha256_file(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def _classify(rel: str) -> tuple[str, str, str]:
    """Return (library name, default license, group key) for a relative path."""
    for pattern, name, lic, group in _RULES:
        if re.search(pattern, rel):
            return name, lic, group or rel
    stem = rel.rsplit("/", 1)[-1]
    return f"unknown:{stem}", "unknown", rel


def _detect_version(name: str, text: str) -> str | None:
    pat = _VERSION_PATTERNS.get(name)
    if pat:
        m = pat.search(text)
        if m:
            return m.group(1)
    m = _GENERIC_VERSION.search(text[:HEADER_BYTES])
    return m.group(1) if m else None


def scan(root: Path) -> list[dict]:
    """Return the manifest's library list for ``root`` (deterministic)."""
    entries: list[dict] = []
    for base in SCAN_DIRS:
        base_dir = root / base
        if not base_dir.is_dir():
            continue
        for path in sorted(base_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
                continue
            rel = path.relative_to(root).as_posix()
            digest, size = sha256_file(path)
            name, lic, group = _classify(rel)
            version = None
            if path.suffix.lower() in {".js", ".css"}:
                text = path.read_bytes().decode("utf-8", errors="replace")
                version = _detect_version(name, text if name in _VERSION_PATTERNS else text[:HEADER_BYTES])
                hint = _LICENSE_HINT.search(text[:HEADER_BYTES])
                if hint and lic == "unknown":
                    lic = hint.group(1)
            entries.append(
                {
                    "path": rel,
                    "sha256": digest,
                    "size": size,
                    "_name": name,
                    "_license": lic,
                    "_group": group,
                    "_version": version,
                }
            )

    # Share the detected version across all files of one group (e.g. KaTeX fonts).
    group_version: dict[str, str | None] = {}
    for e in entries:
        if e["_version"] and not group_version.get(e["_group"]):
            group_version[e["_group"]] = e["_version"]

    libs: dict[tuple[str, str | None, str, str], list[dict]] = {}
    for e in entries:
        version = group_version.get(e["_group"])
        key = (e["_name"], version, e["_license"], e["_group"] if e["_name"].startswith("unknown:") else "")
        libs.setdefault(key, []).append({"path": e["path"], "sha256": e["sha256"], "size": e["size"]})

    # Merge groups that share (name, version, license) so each library appears once.
    merged: dict[tuple[str, str | None, str], list[dict]] = {}
    for (name, version, lic, _), files in libs.items():
        merged.setdefault((name, version, lic), []).extend(files)

    result = []
    for name, version, lic in sorted(merged, key=lambda k: (k[0], k[1] or "", k[2])):
        files = sorted(merged[(name, version, lic)], key=lambda f: f["path"])
        result.append({"name": name, "version": version, "license": lic, "files": files})
    return result


def build_manifest(root: Path) -> dict:
    return {"schema": 1, "generator": "scripts/vendor_manifest.py", "libraries": scan(root)}


def _flatten(manifest: dict) -> dict[str, tuple[str, int]]:
    out: dict[str, tuple[str, int]] = {}
    for lib in manifest.get("libraries", []):
        for f in lib.get("files", []):
            out[f["path"]] = (f["sha256"], f["size"])
    return out


def dump(manifest: dict) -> str:
    return json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def check(root: Path, manifest_path: Path) -> int:
    if not manifest_path.is_file():
        print(f"vendor-manifest: {manifest_path} is missing; run scripts/vendor_manifest.py --write", file=sys.stderr)
        return 1
    recorded = _flatten(json.loads(manifest_path.read_text(encoding="utf-8")))
    current = _flatten(build_manifest(root))
    problems: list[str] = [f"NOT LISTED   {path}" for path in sorted(current.keys() - recorded.keys())]
    problems += [f"MISSING FILE {path}" for path in sorted(recorded.keys() - current.keys())]
    problems += [
        f"HASH CHANGED {path} (expected {recorded[path][0][:12]}, got {current[path][0][:12]})"
        for path in sorted(current.keys() & recorded.keys())
        if current[path] != recorded[path]
    ]
    if problems:
        print("vendor-manifest: MISMATCH")
        for p in problems:
            print("  " + p)
        print("If the change is intentional, regenerate: python scripts/vendor_manifest.py --write")
        return 1
    print(f"vendor-manifest: OK ({len(current)} files verified)")
    return 0


def cyclonedx(manifest: dict) -> dict:
    components = []
    for lib in manifest["libraries"]:
        name, version = lib["name"], lib["version"]
        comp: dict = {
            "type": "library",
            "bom-ref": f"{name}@{version or 'unknown'}",
            "name": name,
            "properties": [{"name": "kp:file-count", "value": str(len(lib["files"]))}],
        }
        if version:
            comp["version"] = version
        lic = lib["license"]
        if lic != "unknown":
            comp["licenses"] = [{"expression": lic}] if " OR " in lic else [{"license": {"id": lic}}]
        if len(lib["files"]) == 1:
            comp["hashes"] = [{"alg": "SHA-256", "content": lib["files"][0]["sha256"]}]
        components.append(comp)
    return {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1, "components": components}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent, help="repository root")
    parser.add_argument("--manifest", type=Path, default=None, help=f"manifest path (default <root>/{MANIFEST_REL})")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="generate the manifest")
    group.add_argument("--check", action="store_true", help="verify hashes and completeness (exit 1 on mismatch)")
    group.add_argument("--cyclonedx", metavar="OUT", type=Path, help="write a minimal CycloneDX 1.5 component list")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    manifest_path = args.manifest or (root / MANIFEST_REL)

    if args.check:
        return check(root, manifest_path)
    manifest = build_manifest(root)
    if args.write:
        manifest_path.write_text(dump(manifest), encoding="utf-8")
        print(f"wrote {manifest_path} ({sum(len(lib['files']) for lib in manifest['libraries'])} files)")
    else:
        args.cyclonedx.write_text(json.dumps(cyclonedx(manifest), indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {args.cyclonedx}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
