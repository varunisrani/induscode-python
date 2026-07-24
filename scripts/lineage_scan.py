#!/usr/bin/env python3
"""Clean-room lineage gate: fail if any upstream "pi" marker appears in
src/induscode.

Python re-derivation of the TS agent gate
(indus-code-rebuild/scripts/lineage-scan.mjs), modeled on the framework's
gate (indusagi-python-rebuild/scripts/lineage_scan.py). Walks the package
sources and exits 1 on any hit. Test files are EXCLUDED on purpose: tests may
legitimately quote markers to assert their ABSENCE. The installed framework
(indusagi) is a separate package and is not scanned here.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "induscode"

# Markers that would betray a copy-paste from the upstream coding agent. Kept
# as word-boundary regexes so ordinary English ("pillar", "epic") never trips.
# The hyphenated TS package names are joined by their snake_case Python-
# identifier re-derivations: a Python port snake_cases module/import names, so
# banning only the hyphenated spellings would give false confidence.
MARKERS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"@mariozechner\b",
        r"\bmariozechner\b",
        r"\bpi-mono\b",
        r"\bpi_mono\b",
        r"\bpi-ai\b",
        r"\bpi_ai\b",
        r"\bpi-agent\b",
        r"\bpi_agent\b",
        r"\bpi-tui\b",
        r"\bpi_tui\b",
        r"\bpi-mcp\b",
        r"\bpi_mcp\b",
        r"\bpi-coding-agent\b",
        r"\bpi_coding_agent\b",
        r"\bpi_repos\b",
        r"from\s+[\"']@mariozechner",
    )
]

SCAN_SUFFIXES = {".py", ".pyi", ".md", ".json", ".toml"}


def is_test_file(path: Path) -> bool:
    name = path.name
    return name.startswith("test_") or name.endswith("_test.py")


def iter_files(root: Path):
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in SCAN_SUFFIXES:
            continue
        if "__pycache__" in path.relative_to(root).parts:
            continue
        if is_test_file(path):
            continue
        yield path


def main() -> int:
    if not ROOT.is_dir():
        print(f"lineage_scan: source root not found: {ROOT}", file=sys.stderr)
        return 2

    hits: list[str] = []
    for path in iter_files(ROOT):
        text = path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            for marker in MARKERS:
                if marker.search(line):
                    hits.append(f"{path.relative_to(ROOT)}:{lineno}: {line.strip()}")
                    break

    if hits:
        print(f"lineage_scan: FAIL — {len(hits)} upstream marker(s):", file=sys.stderr)
        for hit in hits:
            print(f"  {hit}", file=sys.stderr)
        return 1
    print("lineage_scan: PASS — no upstream markers in non-test source.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
