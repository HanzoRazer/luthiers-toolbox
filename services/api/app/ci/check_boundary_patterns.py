from __future__ import annotations

"""
Boundary Pattern Checker (ToolBox API) — Fence-Aware Edition
-------------------------------------------------------------

Purpose:
  Enforce pattern-based architectural boundaries defined in FENCE_REGISTRY.json.
  Implements 3 pattern-based fences:
    3. operation_lane_boundary - Operation lane isolation
    6. frontend_sdk_boundary   - Frontend SDK contract enforcement
    8. legacy_deprecation      - Legacy API deprecation tracking

Usage:
  cd services/api
  python -m app.ci.check_boundary_patterns
  python -m app.ci.check_boundary_patterns --write-baseline app/ci/fence_patterns_baseline.json
  python -m app.ci.check_boundary_patterns --baseline app/ci/fence_patterns_baseline.json

Exit codes:
  0 = ok
  2 = violations found
  3 = configuration / runtime error

Baseline mode:
  --write-baseline: captures current violations to JSON and exits 0
  --baseline: fails only on NEW violations compared to the baseline
  (This is the recommended posture for brownfield enforcement.)
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple


# --- Configuration: Pattern Definitions ------------------------------------

# Files to skip (generated, vendored, etc.)
SKIP_FILE_PATTERNS: Tuple[str, ...] = (
    "*/__pycache__/*",
    "*/.venv/*",
    "*/site-packages/*",
    "*/tests/*",
)


# --- Fence 3: operation_lane_boundary --------------------------------------
# Pattern-based check for OPERATION lane isolation

OPERATION_LANE_PATHS: Tuple[str, ...] = (
    "app/saw_lab",
)

OPERATION_LANE_FORBIDDEN_PATTERNS: List[Tuple[str, str]] = [
    # (regex, reason)
    (r"from app\.workflow", "OPERATION lane must not import workflow orchestration"),
    (r"import app\.workflow", "OPERATION lane must not import workflow orchestration"),
]


# --- Fence 6: frontend_sdk_boundary ----------------------------------------
# Pattern-based check for frontend SDK contract

FRONTEND_SDK_PATHS: Tuple[str, ...] = (
    "../../packages/client/src",  # Relative to services/api
)

FRONTEND_SDK_FORBIDDEN_PATTERNS: List[Tuple[str, str]] = [
    # (regex, reason)
    (r"/api/rmos/runs\b", "Frontend must use runs_v2 SDK (getRun from @/sdk/rmos/runs), not legacy /api/rmos/runs"),
    (r"fetchRun\(", "Use getRun() from @/sdk/rmos/runs instead of deprecated fetchRun()"),
]


# --- Fence 8: legacy_deprecation -------------------------------------------
# Track usage of deprecated APIs

LEGACY_SCAN_PATHS: Tuple[str, ...] = (
    "app/routers",
    "app/services",
)

LEGACY_DEPRECATED_PATTERNS: List[Tuple[str, str]] = [
    # (regex, reason)
    (r"from app\.rmos\.runs import", "Use app.rmos.runs_v2 instead of legacy runs"),
    (r"from app\.rmos\.runs\.store import", "Use app.rmos.runs_v2.store instead"),
]

# Budget for legacy deprecation (fail if exceeded)
LEGACY_BUDGET_MAX = 50


# --- Data structures -------------------------------------------------------

@dataclass(frozen=True)
class PatternViolation:
    """Single pattern-based violation."""
    fence: str
    file: Path
    line: int
    pattern: str
    excerpt: str
    reason: str


# --- Helpers ---------------------------------------------------------------

def _repo_root_from_cwd() -> Path:
    """
    Expected execution: services/api as cwd, with app/ present.
    If not, we still try to locate an 'app' directory upward.
    """
    cwd = Path.cwd().resolve()
    for p in [cwd] + list(cwd.parents):
        if (p / "app").is_dir():
            return p
    raise RuntimeError("Could not locate services/api root (missing app/). Run from services/api.")


def _true_repo_root() -> Path:
    """Find the actual repository root.

    Prefer the ``.git`` marker, which exists ONLY at the true repo root. A
    ``pyproject.toml`` is NOT a reliable root marker here: subprojects carry
    their own (e.g. ``services/api/pyproject.toml``). Keying off the first
    ``pyproject.toml`` walking up from ``services/api`` returns ``services/api``
    as the "root", so sibling trees reached via ``../../packages/client`` cannot
    be relativized — ``_relpath`` then falls back to an absolute path with
    unresolved ``..`` segments that NEVER match the committed baseline keys
    (which are repo-root-relative, e.g. ``packages/client/src/...``). That makes
    the baseline ratchet structurally non-functional: every violation reads as
    "new". So: ``.git`` first, ``pyproject.toml`` only as a fallback and only
    the OUTERMOST one (so a subproject pyproject does not shadow the real root).
    """
    cwd = Path.cwd().resolve()
    candidates = [cwd] + list(cwd.parents)
    # First choice: the directory containing .git (the canonical repo root).
    for p in candidates:
        if (p / ".git").exists():
            return p
    # Fallback: outermost pyproject.toml (topmost wins, so a subproject's
    # pyproject does not shadow the real root).
    for p in reversed(candidates):
        if (p / "pyproject.toml").exists():
            return p
    # Final fallback: assume services/api is two levels deep.
    return _repo_root_from_cwd().parent.parent


def _relpath(path: Path) -> str:
    """Convert path to a stable repo-root-relative POSIX string for baseline keys.

    Uses the TRUE repo root (not services/api) as the base so that paths like
    ``packages/client/...`` are properly relativized. The path is resolved
    first so embedded ``..`` segments (the scan dirs are built as
    ``services/api/../../packages/client/src``) collapse before relativization.
    """
    resolved = path.resolve()
    root = _true_repo_root().resolve()
    try:
        return str(resolved.relative_to(root)).replace("\\", "/")
    except ValueError:  # WP-1: narrowed from except Exception
        # Defensive fallback: never emit an unresolved "../.." path (it would
        # not match the baseline). Anchor on a known top-level segment if one
        # is present in the resolved path; otherwise use the resolved absolute.
        s = str(resolved).replace("\\", "/")
        for anchor in ("/packages/", "/services/", "/scripts/", "/contracts/"):
            idx = s.find(anchor)
            if idx != -1:
                return s[idx + 1:]
        return s


def _match_skip(path: Path) -> bool:
    s = str(path).replace("\\", "/")
    for pat in SKIP_FILE_PATTERNS:
        if pat.strip("*") in s:
            return True
    return False


def _iter_python_files(base_dir: Path) -> List[Path]:
    """Iterate Python files in directory, skipping ignored patterns."""
    files = []
    if not base_dir.exists():
        return files
    for p in base_dir.rglob("*.py"):
        if _match_skip(p):
            continue
        files.append(p)
    return files


def _scan_file_for_patterns(
    py_file: Path,
    patterns: List[Tuple[str, str]],
    fence: str,
) -> List[PatternViolation]:
    """Scan a single file for pattern violations."""
    violations = []
    try:
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        lines = content.splitlines()

        for i, line in enumerate(lines, 1):
            for regex, reason in patterns:
                if re.search(regex, line):
                    violations.append(PatternViolation(
                        fence=fence,
                        file=py_file,
                        line=i,
                        pattern=regex,
                        excerpt=line.strip()[:80],
                        reason=reason,
                    ))
    except OSError:  # WP-1: narrowed from except Exception
        pass
    return violations


# --- Fence Scanners --------------------------------------------------------

def scan_operation_lane_boundary(repo_root: Path) -> List[PatternViolation]:
    """Fence 3: Check OPERATION lane isolation patterns."""
    violations = []

    for path_prefix in OPERATION_LANE_PATHS:
        scan_dir = repo_root / path_prefix
        for py_file in _iter_python_files(scan_dir):
            violations.extend(_scan_file_for_patterns(
                py_file,
                OPERATION_LANE_FORBIDDEN_PATTERNS,
                "operation_lane_boundary",
            ))

    return violations


def scan_frontend_sdk_boundary(repo_root: Path) -> List[PatternViolation]:
    """Fence 6: Check frontend SDK contract patterns."""
    violations = []

    for path_prefix in FRONTEND_SDK_PATHS:
        scan_dir = repo_root / path_prefix
        if not scan_dir.exists():
            continue

        # Scan TypeScript/JavaScript files for frontend
        for ext in ("*.ts", "*.tsx", "*.js", "*.jsx", "*.vue"):
            for f in scan_dir.rglob(ext):
                if _match_skip(f):
                    continue
                try:
                    content = f.read_text(encoding="utf-8", errors="ignore")
                    lines = content.splitlines()

                    for i, line in enumerate(lines, 1):
                        for regex, reason in FRONTEND_SDK_FORBIDDEN_PATTERNS:
                            if re.search(regex, line):
                                violations.append(PatternViolation(
                                    fence="frontend_sdk_boundary",
                                    file=f,
                                    line=i,
                                    pattern=regex,
                                    excerpt=line.strip()[:80],
                                    reason=reason,
                                ))
                except OSError:  # WP-1: narrowed from except Exception
                    pass

    return violations


def scan_legacy_deprecation(repo_root: Path) -> Tuple[List[PatternViolation], int]:
    """Fence 8: Track legacy API deprecation usage.

    Returns:
        Tuple of (violations, total_count)
    """
    violations = []

    for path_prefix in LEGACY_SCAN_PATHS:
        scan_dir = repo_root / path_prefix
        for py_file in _iter_python_files(scan_dir):
            violations.extend(_scan_file_for_patterns(
                py_file,
                LEGACY_DEPRECATED_PATTERNS,
                "legacy_deprecation",
            ))

    return violations, len(violations)


# --- Baseline Support ------------------------------------------------------

def _violation_key(v: PatternViolation) -> str:
    """Stable identity key for a pattern violation.

    Key is ``fence|path|line|pattern`` ONLY; the baseline compare drops the
    line and counts per ``fence|path|pattern`` (POCKET-R5b). The ``reason`` is a
    human-readable description, NOT part of a violation's identity — including
    it meant that editing a fence's message text re-flagged every baselined
    violation as "new" (the gate would lie on any message improvement; this is
    exactly what happened when PR #114 reworded the messages without
    regenerating the baseline). Keys are stable against message edits now.
    """
    return f"{v.fence}|{_relpath(v.file)}|{v.line}|{v.pattern}"


def _serialize(violations: List[PatternViolation]) -> dict:
    """Serialize violations to baseline format."""
    return {
        "version": 1,
        "patterns": sorted({_violation_key(v) for v in violations}),
    }


def _load_baseline(path: Path) -> dict:
    """Load baseline JSON file."""
    obj = json.loads(path.read_text(encoding="utf-8"))
    if obj.get("version") != 1:
        raise RuntimeError(f"Unsupported baseline format: {path}")
    obj.setdefault("patterns", [])
    return obj


# --- Reporting -------------------------------------------------------------

def _print_report(violations: List[PatternViolation], legacy_count: int) -> None:
    """Print violation report."""
    print("\n" + "=" * 60)
    print("BOUNDARY PATTERN VIOLATIONS")
    print("=" * 60 + "\n")

    if violations:
        for v in violations:
            rel = _relpath(v.file)
            print(f"  {rel}:{v.line}")
            print(f"    fence:   {v.fence}")
            print(f"    pattern: {v.pattern}")
            print(f"    excerpt: {v.excerpt}")
            print(f"    reason:  {v.reason}")
            print()

    print("-" * 60)
    print(f"Total violations: {len(violations)}")
    if legacy_count > 0:
        print(f"Legacy deprecation count: {legacy_count} (budget: {LEGACY_BUDGET_MAX})")
    print("-" * 60)

    print("\nEnforced fences (pattern-based):")
    print("  3. operation_lane_boundary - OPERATION lane isolation")
    print("  6. frontend_sdk_boundary   - Frontend SDK contract")
    print("  8. legacy_deprecation      - Legacy API tracking")
    print()


# --- CLI -------------------------------------------------------------------

def _parse_args(argv: List[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="python -m app.ci.check_boundary_patterns",
        description="Pattern-based boundary checker for ToolBox API",
    )
    p.add_argument(
        "--baseline",
        type=str,
        default=None,
        help="Path to baseline JSON. If provided, fail only on NEW violations vs baseline.",
    )
    p.add_argument(
        "--write-baseline",
        type=str,
        default=None,
        help="Write current violations to baseline JSON and exit 0.",
    )
    return p.parse_args(argv)


def main() -> int:
    try:
        args = _parse_args(sys.argv[1:])
        repo_root = _repo_root_from_cwd()
    except Exception as e:  # WP-1: keep broad — top-level CLI catch wraps arg parsing + repo root discovery  # AUDITED 2026-03
        print(f"Pattern scanner error: {e}", file=sys.stderr)
        return 3

    # Run all pattern scans
    violations: List[PatternViolation] = []
    violations.extend(scan_operation_lane_boundary(repo_root))
    violations.extend(scan_frontend_sdk_boundary(repo_root))
    legacy_vs, legacy_count = scan_legacy_deprecation(repo_root)
    violations.extend(legacy_vs)

    current = _serialize(violations)

    # Write-baseline mode (always exit 0)
    if args.write_baseline:
        path = Path(args.write_baseline)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Wrote pattern baseline: {path}")
        print(f"  patterns: {len(current['patterns'])}")
        return 0

    # Baseline compare mode (fail only on NEW)
    if args.baseline:
        bpath = Path(args.baseline)
        if not bpath.exists():
            print(f"Baseline not found: {bpath}", file=sys.stderr)
            print("Tip: generate it with --write-baseline <path>", file=sys.stderr)
            return 3

        try:
            baseline = _load_baseline(bpath)
        except (OSError, json.JSONDecodeError, ValueError) as e:  # WP-1: narrowed from except Exception
            print(f"Failed to read baseline {bpath}: {e}", file=sys.stderr)
            return 3

        from .fence_counts import count_delta

        delta = count_delta(current.get("patterns", []), baseline.get("patterns", []))
        new = delta.over_keys
        resolved = delta.resolved

        if new:
            print("\n" + "=" * 60)
            print("NEW PATTERN VIOLATIONS (since baseline)")
            print("=" * 60 + "\n")
            for s in sorted(new)[:200]:
                print(f"  - {s}")
            if len(new) > 200:
                print(f"  ... ({len(new) - 200} more)")
            print()
            return 2

        print("Boundary pattern check: OK (baseline mode)")
        if resolved:
            print(f"  resolved since baseline: {resolved}")
        return 0

    # Default strict mode
    budget_violation = legacy_count > LEGACY_BUDGET_MAX

    if violations or budget_violation:
        _print_report(violations, legacy_count)
        if budget_violation:
            print(f"ERROR: Legacy deprecation budget exceeded ({legacy_count} > {LEGACY_BUDGET_MAX})")
        return 2

    print("Boundary pattern check: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
