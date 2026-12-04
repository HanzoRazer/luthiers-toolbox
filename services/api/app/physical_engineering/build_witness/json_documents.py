"""Reading one package JSON document into findings.

Every reader of package JSON goes through ``strict_json``: a repeated key is
refused, and every pair is still scanned for prohibited claims.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.physical_engineering.build_witness import strict_json
from app.physical_engineering.build_witness.authority import scan as scan_authority
from app.physical_engineering.build_witness.findings import Finding, finding


def parse_json_text(text: str, name: str, findings: list[Finding], *, report: bool = True) -> object | None:
    """Parse one package JSON document, or None after recording why not.

    A repeated key is refused (``duplicate_key``), but every pair is still
    scanned, so a claim behind a later duplicate is an authority finding.
    ``report=False`` scans without the malformed finding, for a document
    another check refuses.
    """
    try:
        return strict_json.loads(text)
    except strict_json.DuplicateKeyError as exc:
        if report:
            findings.append(finding("malformed", "duplicate_key", f"{name}: {exc}; the document is ambiguous"))
        try:
            scan_authority(strict_json.loads_all_pairs(text), name, findings)
        except (json.JSONDecodeError, RecursionError):  # pragma: no cover - parsed once already
            pass
        return None
    except (json.JSONDecodeError, RecursionError):
        if report:
            findings.append(finding("malformed", "unscannable_document", name + " is not JSON; it was not checked for claims"))
        return None


def read_json_document(path: Path, findings: list[Finding]) -> object | None:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        findings.append(finding("malformed", "schema_version", path.name + " is not UTF-8 JSON"))
        return None
    try:
        return strict_json.loads(text)
    except strict_json.DuplicateKeyError:
        return parse_json_text(text, path.name, findings)  # records duplicate_key and scans every pair
    except (json.JSONDecodeError, RecursionError):
        findings.append(finding("malformed", "schema_version", path.name + " is not UTF-8 JSON"))
        return None
