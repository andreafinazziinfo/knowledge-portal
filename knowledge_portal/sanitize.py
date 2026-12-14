"""Zero-Proprietary Sanitization Audit (security gate).

Scans a directory tree for private tokens, internal IPs, private keys and hardcoded
secrets before open-source publication.

The list of protected keywords is deliberately NOT stored in plain text in the repository.
It is supplied from:

* ``SANITIZE_KEYWORDS`` (comma-separated) and/or ``SANITIZE_KEYWORDS_FILE``
  (one keyword per line or comma-separated; default ``.sanitize-keywords`` when present,
  which is gitignored), matched as case-insensitive substrings; and
* a committed file of SHA-256 hashes of normalised (lowercase) tokens
  (``knowledge_portal/data/sanitize_hashes.txt``, override with ``SANITIZE_HASHES_FILE``).
  Every scanned file is tokenised, each token and each contiguous sub-token sequence is
  hashed and compared with that set.

Findings are reported by file, line and hash prefix only, so CI logs never echo the
protected values.

Usage: ``python verify_sanitization.py [PATH]`` / ``knowledge-portal audit [PATH]``;
``--hash`` prints hashes for the configured keywords (to extend the committed file).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path
from typing import Dict, FrozenSet, Iterable, List, Optional, Set, Tuple

DEFAULT_HASHES_FILE = Path(__file__).resolve().parent / "data" / "sanitize_hashes.txt"
DEFAULT_KEYWORDS_FILENAME = ".sanitize-keywords"

# Sensitive regex patterns (IPs, private keys, API secrets)
FORBIDDEN_PATTERNS = [
    (r"\b192\.168\.\d{1,3}\.\d{1,3}\b", "Internal Homelab IPv4 (192.168.x.x)"),
    (r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", "Private Class A IPv4 (10.x.x.x)"),
    (
        r"(?i)(api[_-]?key|secret[_-]?key|jwt[_-]?secret)\s*[:=]\s*[\"\x27][a-zA-Z0-9_\-]{8,}[\"\x27]",
        "Hardcoded API Key / Secret",
    ),
    (r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----", "Private Key Header"),
]

ALLOWED_EXTENSIONS = {
    ".py", ".html", ".js", ".css", ".json", ".md", ".yaml", ".yml",
    ".toml", ".sh", ".txt", ".svg", ".ts",
}

IGNORE_DIRS = {".git", "__pycache__", ".pytest_cache", "venv", ".venv", "node_modules", "vendor"}

_TOKEN_RE = re.compile(r"[a-z0-9_.\-/]+")
_SPLIT_RE = re.compile(r"([._\-/]+)")
_MAX_PARTS = 16


def hash_token(token: str) -> str:
    return hashlib.sha256(token.strip().lower().encode("utf-8")).hexdigest()


def load_hashes(path: Optional[Path] = None) -> Dict[str, FrozenSet[str]]:
    """Return {sha256: allowed basenames}. Lines: ``<hash> [name1,name2]``; ``#`` comments."""
    if path is None:
        env = os.environ.get("SANITIZE_HASHES_FILE")
        path = Path(env) if env else DEFAULT_HASHES_FILE
    result: Dict[str, FrozenSet[str]] = {}
    if not path.is_file():
        return result
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split(None, 1)
        digest = parts[0].lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            continue
        allowed: Set[str] = set()
        if len(parts) > 1:
            allowed = {p.strip() for p in parts[1].split(",") if p.strip()}
        result[digest] = frozenset(allowed)
    return result


def load_keywords(root: Optional[Path] = None) -> List[str]:
    """Plain-text keywords from the environment / private (gitignored) file."""
    found: List[str] = []

    def add(blob: str) -> None:
        for chunk in re.split(r"[,\n]", blob):
            chunk = chunk.strip().lower()
            if chunk and not chunk.startswith("#"):
                found.append(chunk)

    add(os.environ.get("SANITIZE_KEYWORDS", ""))
    kw_file = os.environ.get("SANITIZE_KEYWORDS_FILE")
    candidates = [Path(kw_file)] if kw_file else [Path(DEFAULT_KEYWORDS_FILENAME)]
    if not kw_file and root is not None:
        candidates.append(root / DEFAULT_KEYWORDS_FILENAME)
    for cand in candidates:
        if cand.is_file():
            add(cand.read_text(encoding="utf-8", errors="replace"))
            break
    return sorted(set(found))


def line_token_hashes(line: str) -> Iterable[str]:
    """Yield the hash of every token and contiguous sub-token window of ``line``."""
    for tok in _TOKEN_RE.findall(line.lower()):
        pieces = _SPLIT_RE.split(tok)  # alternating part, separator, part...
        words = pieces[0::2]
        seps = pieces[1::2]
        n = len(words)
        if n > _MAX_PARTS * 4:
            continue
        for i in range(n):
            if not words[i]:
                continue
            acc = words[i]
            yield hashlib.sha256(acc.encode()).hexdigest()
            for j in range(i + 1, min(n, i + _MAX_PARTS)):
                acc += seps[j - 1] + words[j]
                yield hashlib.sha256(acc.strip("._-/").encode()).hexdigest()


def audit_directory(
    root_dir: Path,
    hashes: Optional[Dict[str, FrozenSet[str]]] = None,
    keywords: Optional[List[str]] = None,
    quiet: bool = False,
) -> bool:
    hashes = load_hashes() if hashes is None else hashes
    keywords = load_keywords(root_dir) if keywords is None else keywords
    violations: List[Tuple[str, int, str]] = []
    scanned_files = 0
    clean_files = 0

    if not quiet:
        print(f"\n[Audit] Scanning directory: {root_dir.resolve()}")
        print(
            f"[Audit] {len(hashes)} hashed tokens, {len(keywords)} local keywords, "
            f"{len(FORBIDDEN_PATTERNS)} regex rules\n"
        )

    for dirpath, dirnames, filenames in os.walk(root_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORE_DIRS)
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            if fpath.suffix.lower() not in ALLOWED_EXTENSIONS:
                continue
            scanned_files += 1
            rel_path = str(fpath.relative_to(root_dir))
            try:
                content = fpath.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                violations.append((rel_path, 0, f"Error reading file: {exc}"))
                continue

            before = len(violations)
            for lineno, line in enumerate(content.splitlines(), 1):
                lower = line.lower()
                reported: Set[str] = set()
                for digest in line_token_hashes(line):
                    if digest in hashes and digest not in reported:
                        if fpath.name in hashes[digest]:
                            continue
                        reported.add(digest)
                        violations.append(
                            (rel_path, lineno, f"Protected token detected (sha256:{digest[:12]})")
                        )
                for kw in keywords:
                    if kw in lower:
                        violations.append(
                            (rel_path, lineno, f"Protected keyword detected (sha256:{hash_token(kw)[:12]})")
                        )
                for pattern, desc in FORBIDDEN_PATTERNS:
                    if re.search(pattern, line):
                        violations.append((rel_path, lineno, f"{desc} detected"))
            if len(violations) == before:
                clean_files += 1

    if not quiet:
        print("=" * 70)
        print("Audit Summary:")
        print(f"   Files Scanned: {scanned_files}")
        print(f"   Clean Files:   {clean_files}")
        print(f"   Violations:    {len(violations)}")
        print("=" * 70)
        if violations:
            print("\nFAILED! Proprietary leaks or sensitive tokens found:")
            for file, line_no, msg in violations[:30]:
                print(f"   - {file}:{line_no} -> {msg}")
            if len(violations) > 30:
                print(f"   ... and {len(violations) - 30} more violations.")
        else:
            print("\nPASSED! No protected tokens or sensitive patterns detected.\n")
    return not violations


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="verify_sanitization", description="Zero-Proprietary Sanitization Audit")
    parser.add_argument("path", nargs="?", default=".", help="Directory to audit")
    parser.add_argument(
        "--hash",
        action="store_true",
        help="Print SHA-256 hashes of the configured keywords (SANITIZE_KEYWORDS / .sanitize-keywords) and exit",
    )
    args = parser.parse_args(argv)
    if args.hash:
        for kw in load_keywords(Path(args.path)):
            print(hash_token(kw))
        return 0
    root = Path(args.path)
    if not root.is_dir():
        print(f"error: not a directory: {root}", file=sys.stderr)
        return 2
    return 0 if audit_directory(root) else 1


if __name__ == "__main__":
    sys.exit(main())
