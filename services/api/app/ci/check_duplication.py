#!/usr/bin/env python3
"""
Duplication Detection Gate

Detects duplicate code blocks using AST-based hashing.
Lighter weight than jscpd, pure Python, no npm required.

Usage:
    python -m app.ci.check_duplication [--threshold N] [--min-lines N] [--json]
                                       [--root PATH] [--max-unparseable N]

The scan root is ``services/api``, found from this file's own location. It does
not depend on the working directory (F051): a nested ``services/api`` created
by an earlier step used to redirect the scan to an empty tree, which reported
``OK: 0 clone groups``.

Exit codes:
    0 = OK (duplicates under threshold)
    1 = Too many duplicates
    2 = The scan cannot be trusted: no ``app`` package under the root, zero
        files found, zero files parsed (every file found was unparseable,
        whatever ``--max-unparseable`` allows), or more unparseable files than
        ``--max-unparseable``

Counts: ``files`` is how many were found, ``parsed`` how many were read and
measured, ``unparseable`` the rest. ``files = parsed + unparseable``.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Directory names that are never source. Matched against whole path
# components: a substring match on "build" used to drop 60 real files such as
# ``app/cam/pocket_program_builder.py``.
EXCLUDED_DIRS = frozenset({
    "venv", ".venv", "__pycache__", ".git", "node_modules",
    "site-packages", ".eggs", "build", "dist",
})

EXIT_UNTRUSTED = 2


class ScanError(Exception):
    """The scan cannot be trusted; ``main`` turns this into exit 2."""


@dataclass
class Scan:
    root: Path
    files: int = 0
    excluded: int = 0
    unparseable: List[str] = field(default_factory=list)
    duplicates: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)

    @property
    def parsed(self) -> int:
        """Files read and parsed. An empty or comment-only file counts: it was measured."""
        return self.files - len(self.unparseable)


def default_root() -> Path:
    """``services/api``: two levels above ``app/ci``. Never the working directory."""
    return Path(__file__).resolve().parents[2]


def resolve_root(root: Optional[str]) -> Path:
    path = Path(root).resolve() if root else default_root()
    if not (path / "app").is_dir():
        raise ScanError(f"scan root has no app/ package: {path}")
    return path


def _is_excluded(rel: Path) -> bool:
    return any(part in EXCLUDED_DIRS for part in rel.parts[:-1])


def _find_python_files(root: Path) -> Tuple[List[Path], int]:
    """Python files under root, and how many were excluded by directory name."""
    files: List[Path] = []
    excluded = 0
    for pyfile in sorted(root.rglob("*.py")):
        if _is_excluded(pyfile.relative_to(root)):
            excluded += 1
            continue
        files.append(pyfile)
    return files, excluded


def _normalize_ast(node: ast.AST) -> str:
    """Normalize AST node to string, ignoring variable names."""
    try:
        return ast.dump(node, annotate_fields=False)
    except (TypeError, RecursionError):  # WP-1: AST normalize
        return ""


def _extract_blocks(code: str, min_lines: int = 6) -> List[Tuple[int, int, str]]:
    """Extract code blocks (functions, classes) from source. Raises SyntaxError."""
    blocks = []
    tree = ast.parse(code)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = node.lineno
            end = getattr(node, 'end_lineno', start + 10) or start + 10

            if end - start >= min_lines:
                # Hash the normalized AST structure
                node_str = _normalize_ast(node)
                block_hash = hashlib.sha256(node_str.encode()).hexdigest()[:12]
                blocks.append((start, end, block_hash))
    return blocks


def scan(root: Path, min_lines: int = 6) -> Scan:
    """Hash every block under root. Files that cannot be read or parsed are listed, not hidden."""
    result = Scan(root=root)
    files, result.excluded = _find_python_files(root)
    hash_to_locations: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for pyfile in files:
        rel_path = pyfile.relative_to(root).as_posix()
        result.files += 1
        try:
            blocks = _extract_blocks(pyfile.read_text(encoding="utf-8"), min_lines)
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
            result.unparseable.append(rel_path)
            continue
        for start, end, block_hash in blocks:
            hash_to_locations[block_hash].append({
                "file": rel_path,
                "start": start,
                "end": end,
                "lines": end - start,
            })

    # Only duplicates (2+ occurrences)
    result.duplicates = {
        h: locs for h, locs in hash_to_locations.items()
        if len(locs) >= 2
    }
    return result


def find_duplicates(
    root: Path,
    min_lines: int = 6,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Find duplicate code blocks across Python files.

    Returns dict mapping hash -> list of locations.
    """
    return scan(root, min_lines).duplicates


def calculate_stats(duplicates: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Calculate duplication statistics."""
    total_clones = len(duplicates)
    total_instances = sum(len(locs) for locs in duplicates.values())
    total_duplicate_lines = sum(
        sum(loc["lines"] for loc in locs[1:])  # Count all but first occurrence
        for locs in duplicates.values()
    )

    return {
        "clone_groups": total_clones,
        "total_instances": total_instances,
        "duplicate_lines": total_duplicate_lines,
    }


def summary_line(result: Scan, groups: int, threshold: int) -> str:
    return (
        f"root={result.root.as_posix()} files={result.files} parsed={result.parsed} "
        f"excluded={result.excluded} "
        f"unparseable={len(result.unparseable)} groups={groups} threshold={threshold}"
    )


def trust_problem(result: Scan, max_unparseable: Optional[int]) -> Optional[str]:
    """Why this scan must not be reported as a pass, or None."""
    if result.files == 0:
        return f"scanned 0 files under {result.root.as_posix()}"
    if result.parsed == 0:
        # Not capped by --max-unparseable: a scan that read nothing measured nothing.
        return (
            f"parsed 0 of {result.files} files under {result.root.as_posix()}: "
            f"every file found is unparseable: {', '.join(result.unparseable)}"
        )
    if max_unparseable is not None and len(result.unparseable) > max_unparseable:
        return (
            f"{len(result.unparseable)} unparseable file(s) exceeds "
            f"--max-unparseable {max_unparseable}: {', '.join(result.unparseable)}"
        )
    return None


def _fail_untrusted(message: str, as_json: bool, extra: Optional[Dict[str, Any]] = None) -> int:
    if as_json:
        print(json.dumps({"error": message, "passed": False, **(extra or {})}, indent=2))
    else:
        print(f"FAIL: {message}")
    return EXIT_UNTRUSTED


def _print_text(result: Scan, stats: Dict[str, Any], threshold: int, top: int) -> None:
    print("=" * 60)
    print("DUPLICATION ANALYSIS")
    print("=" * 60)
    print(summary_line(result, stats["clone_groups"], threshold))
    print(f"Clone groups: {stats['clone_groups']}")
    print(f"Total instances: {stats['total_instances']}")
    print(f"Duplicate lines: {stats['duplicate_lines']}")
    print(f"Threshold: {threshold}")
    print()

    if result.unparseable:
        print(f"Unparseable files, not measured ({len(result.unparseable)}):")
        for rel in result.unparseable:
            print(f"  {rel}")
        print()

    if result.duplicates:
        print(f"Top {top} duplicates:")
        print("-" * 40)
        sorted_dups = sorted(result.duplicates.items(), key=lambda x: -len(x[1]))
        for h, locs in sorted_dups[:top]:
            print(f"  [{h}] {len(locs)} copies:")
            for loc in locs[:3]:
                print(f"    {loc['file']}:{loc['start']}-{loc['end']} ({loc['lines']} lines)")
            if len(locs) > 3:
                print(f"    ... and {len(locs) - 3} more")
        print()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Check for code duplication")
    parser.add_argument("--threshold", type=int, default=50, help="Max allowed clone groups")
    parser.add_argument("--min-lines", type=int, default=6, help="Min lines for a block")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    parser.add_argument("--top", type=int, default=10, help="Show top N duplicates")
    parser.add_argument("--root", default=None, help="Scan root (default: services/api, from this file's location)")
    parser.add_argument("--max-unparseable", type=int, default=None,
                        help="Exit 2 when more files than this cannot be parsed (default: report only)")
    args = parser.parse_args(argv)

    try:
        root = resolve_root(args.root)
    except ScanError as exc:
        return _fail_untrusted(str(exc), args.json)

    result = scan(root, min_lines=args.min_lines)
    stats = calculate_stats(result.duplicates)
    scan_info = {
        "root": root.as_posix(),
        "files": result.files,
        "parsed": result.parsed,
        "excluded": result.excluded,
        "unparseable": result.unparseable,
        "groups": stats["clone_groups"],
    }

    problem = trust_problem(result, args.max_unparseable)
    if problem:
        if not args.json:
            print(summary_line(result, stats["clone_groups"], args.threshold))
        return _fail_untrusted(problem, args.json, scan_info)

    passed = stats["clone_groups"] <= args.threshold
    if args.json:
        output = {
            **scan_info,
            "stats": stats,
            "threshold": args.threshold,
            "passed": passed,
            "group_hashes": sorted(result.duplicates),
            "duplicates": [
                {"hash": h, "count": len(locs), "locations": locs}
                for h, locs in sorted(result.duplicates.items(), key=lambda x: -len(x[1]))[:args.top]
            ]
        }
        print(json.dumps(output, indent=2))
    else:
        _print_text(result, stats, args.threshold, args.top)
        if passed:
            print(f"OK: {stats['clone_groups']} clone groups within threshold {args.threshold}")
        else:
            print(f"FAIL: {stats['clone_groups']} clone groups exceeds threshold {args.threshold}")

    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
