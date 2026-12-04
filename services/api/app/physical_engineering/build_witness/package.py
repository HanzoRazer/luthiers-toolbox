"""Ingest and verify an external witness package.

The evidence seal (WITNESS-MANIFEST.json + SHA256SUMS) covers the root
records and ``raw/``. Ingest anchors the manifest digest in the ledger before
writing it; a witness is never resealed with different bytes. Generated
products (``derived/observations.json``, ``reports/WITNESS-REPORT.md``) sit
outside the seal; see layout.py and derived_check.py.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from app.physical_engineering.build_witness import strict_json
from app.physical_engineering.build_witness.create import (  # noqa: F401 - re-export
    create_package,
    reservation_path,
)
from app.physical_engineering.build_witness.derived_check import check_derived
from app.physical_engineering.build_witness.findings import (
    Finding,
    PackageError,
    exit_code,
    finding,
)
from app.physical_engineering.build_witness.ids import is_identifier
from app.physical_engineering.build_witness.layout import misplaced_files, sealed_files
from app.physical_engineering.build_witness.paths import (
    MANIFEST_NAME,
    SUMS_NAME,
    PathPolicyError,
    evidence_files,
    media_type,
    normalize_relative,
    sha256_file,
)
from app.physical_engineering.build_witness.repository import (
    LedgerError,
    LedgerIOError,
    WitnessRepository,
)
from app.physical_engineering.build_witness.schema_check import (
    WITNESS_MANIFEST,
    schema_findings,
)
from app.physical_engineering.build_witness.validate import (
    load_package_docs,
    stored_states,
)
from app.physical_engineering.build_witness.vocabulary import (
    BUILD_RESPONSE_OBSERVED,
    CALIBRATION_UNVERIFIED,
    CAPTURE_COMPLETE,
    CAPTURE_INCOMPLETE,
    INTEGRITY_VERIFIED,
    METHOD_REVIEW_PENDING,
    SEAL_UNANCHORED,
)

__all__ = ["PackageError", "create_package", "default_ledger", "ingest_package", "verify_package"]

LEDGER_DIR_NAME = "pem-witness-ledger"


def default_ledger(package: Path) -> WitnessRepository:
    """The ledger ``create`` uses by default: a sibling of the package."""
    return WitnessRepository(Path(package).parent / LEDGER_DIR_NAME)


def ingest_package(package: Path, *, replace: bool = False, repository: WitnessRepository | None = None) -> dict:
    """Seal the evidence once.

    ``replace`` re-runs ingest on an already sealed package; it succeeds only
    if the manifest it would write is byte-identical to the one sealed. The
    first manifest digest is anchored in the ledger before it is written.
    """
    package = Path(package)
    repository = repository or default_ledger(package)
    try:
        return _ingest(package, replace, repository)
    except PathPolicyError as exc:
        raise PackageError(exc.args[0], 2) from exc
    except OSError as exc:
        raise PackageError(f"could not read or write the package: {exc}", 3) from exc


# Findings that mean a document cannot be read one way only, or was not
# checked for claims. Sealing it would seal something the verifier never saw.
_UNSEALABLE = frozenset({"duplicate_key", "unscannable_document", "document_too_large"})


def _ingest(package: Path, replace: bool, repository: WitnessRepository) -> dict:
    files = evidence_files(package)
    misplaced = misplaced_files(files)
    if misplaced:
        raise PackageError("files outside the evidence layout: " + ", ".join(misplaced), 2)
    manifest_path = package / MANIFEST_NAME
    if manifest_path.exists() and not replace:
        raise PackageError("manifest already exists; the evidence is sealed")
    docs, findings = load_package_docs(package)
    if any(item.severity == "authority" for item in findings):
        raise PackageError("prohibited authority claim", 4)
    unsealable = [item.message for item in findings if item.code in _UNSEALABLE]
    if unsealable:
        raise PackageError("refusing to seal a document that was not fully checked: " + unsealable[0], 1)
    payload = _manifest_payload(package, sealed_files(files), docs, findings)
    problems = schema_findings(WITNESS_MANIFEST, payload, MANIFEST_NAME)
    if problems:
        raise PackageError("refusing to write a manifest that breaks its schema: " + problems[0].message)
    witness_id = (docs.get("build") or {}).get("witness_id")
    if not is_identifier(witness_id) or not witness_id.startswith("pem_witness_"):
        # The id names the ledger entry; anything else must never become a path.
        raise PackageError("BUILD-RECORD.json witness_id is not a witness identifier; nothing was sealed", 1)
    predecessor = (docs.get("build") or {}).get("supersedes_witness_id")
    if predecessor is not None:
        if predecessor == witness_id:
            raise PackageError("a witness cannot supersede itself", 1)
        try:
            # Grammar is the schema's finding; a well-formed id must name a published witness.
            published = not is_identifier(predecessor) or repository.published_path(predecessor) is not None
        except LedgerError as exc:
            raise PackageError(str(exc), 3 if isinstance(exc, LedgerIOError) else 1) from exc
        if not published:
            raise PackageError(f"supersedes_witness_id {predecessor} is not a witness published in this ledger", 1)
    body = json.dumps(payload, indent=2) + "\n"
    if manifest_path.exists() and manifest_path.read_bytes() != body.encode("utf-8"):
        raise PackageError(
            "the evidence is sealed and would seal differently now; the original package stays immutable. "
            "A correction needs a new witness that supersedes this one",
            2,
        )
    try:
        repository.seal(payload["witness_id"], hashlib.sha256(body.encode("utf-8")).hexdigest())
    except LedgerIOError as exc:
        raise PackageError(str(exc), 3) from exc
    except LedgerError as exc:
        raise PackageError(str(exc), 2) from exc
    _publish_manifest(package, payload, body)
    return payload


def verify_package(package: Path, *, repository: WitnessRepository | None = None) -> dict:
    package = Path(package)
    findings: list[Finding] = []
    docs: dict = {}
    manifest_checked = False
    anchored = False
    try:
        if package.is_symlink():
            findings.append(finding("integrity", "symlink_directory", "package root is a symlink"))
        elif not package.is_dir():
            findings.append(finding("io", "not_a_directory", "package path is not a directory"))
        else:
            manifest_checked, anchored = _verify_contents(package, repository or default_ledger(package), docs, findings)
    except PathPolicyError as exc:
        findings.append(finding("integrity", exc.code, str(exc)))
    except OSError as exc:
        findings.append(finding("io", "os_error", str(exc)))
    except Exception as exc:  # noqa: BLE001 - a verifier must not crash on package contents
        # Fail closed: an input the checks did not anticipate is "could not
        # be checked" (exit 3), never a pass and never a traceback.
        findings.append(finding("io", "verifier_error", f"{type(exc).__name__}: {exc}"))
    code = exit_code(findings)
    # integrity_ok: a manifest that was present, well formed, bound to this
    # record, and matched every file. INTEGRITY_VERIFIED additionally needs
    # the ledger to show that manifest is the witness's first seal; without
    # the ledger the result says SEAL_UNANCHORED instead.
    integrity_ok = manifest_checked and not any(item.severity in {"integrity", "io"} for item in findings)
    seal_anchored = integrity_ok and anchored
    states = _output_states(code, integrity_ok, seal_anchored, _calibration_unverified(docs))
    record = docs.get("build")
    witness_id = record.get("witness_id") if isinstance(record, dict) else None
    return {
        "cam_authorized": False,
        "capture_complete": code == 0,
        "exit_code": code,
        "findings": [item.as_dict() for item in findings],
        "integrity_ok": integrity_ok and code != 4,
        "machine_executable": False,
        "material_property_witness": False,
        "production_ready": False,
        "scientific_approval": False,
        "seal_anchored": seal_anchored and code != 4,
        "states": states,
        "witness_id": witness_id,
    }


def _verify_contents(package: Path, repository: WitnessRepository, docs: dict, findings: list[Finding]) -> tuple[bool, bool]:
    """Run every check. Returns (manifest checked, seal anchored in the ledger)."""
    files = evidence_files(package)
    for relative in misplaced_files(files):
        findings.append(finding("integrity", "misplaced_file", "file outside the evidence layout: " + relative))
    loaded_docs, loaded = load_package_docs(package)
    docs.update(loaded_docs)
    findings.extend(loaded)
    findings.extend(_check_lineage(docs))
    manifest_findings, listed = _check_manifest(package, sealed_files(files), docs)
    findings.extend(manifest_findings)
    manifest_checked = not manifest_findings
    anchored = False
    if manifest_checked:
        findings.extend(_check_references(docs.get("evidence_refs") or set(), listed))
        ledger_findings, anchored = _check_ledger(package, repository, docs)
        findings.extend(ledger_findings)
    evidence_ok = manifest_checked and not any(item.severity != "warning" for item in findings)
    _, derived_findings = check_derived(package, docs, listed, evidence_ok)
    findings.extend(derived_findings)
    return manifest_checked, anchored


def trusted_derived(package: Path, docs: dict) -> dict | None:
    """The derived document after every derived check, or PackageError."""
    _, listed = _check_manifest(package, sealed_files(evidence_files(package)), docs)
    payload, findings = check_derived(package, docs, listed, evidence_ok=True)
    if findings:
        raise PackageError(findings[0].message, 2)
    return payload


def _check_references(refs: set[str], listed: dict[str, dict]) -> list[Finding]:
    """Every evidence file a record points to must be sealed by name."""
    found = []
    for ref in sorted(refs):
        try:
            relative = normalize_relative(ref)
        except PathPolicyError:
            continue  # reported by the record checks
        if relative not in listed:
            found.append(finding("integrity", "unsealed_reference", "referenced evidence is not in the manifest: " + ref))
    return found


def _check_ledger(package: Path, repository: WitnessRepository, docs: dict) -> tuple[list[Finding], bool]:
    """Compare the manifest with the ledger's first seal, and check lineage.

    Returns the findings and whether the seal is anchored. With no ledger
    the files can still match the included manifest, but nothing shows that
    manifest is the first seal: a warning, and the seal is not anchored.
    """
    build = docs.get("build") or {}
    witness_id = build.get("witness_id")
    state = _ledger_state(repository.root)
    if state is not None:
        return [finding("io", "ledger_unreadable", state)], False
    if not repository.root.is_dir():
        return [
            finding(
                "warning",
                "ledger_unavailable",
                f"no ledger at {repository.root}; the files match the included manifest, "
                "but it was not compared with the first seal (SEAL_UNANCHORED)",
            )
        ], False
    if not is_identifier(witness_id):
        return [finding("integrity", "seal_not_anchored", "the record has no witness identifier to look up in the ledger")], False
    try:
        digest = repository.sealed_digest(witness_id)
        predecessor = build.get("supersedes_witness_id")
        # A malformed id is a record schema finding; a well-formed one must be published.
        predecessor_published = not is_identifier(predecessor) or repository.published_path(predecessor) is not None
    except LedgerError as exc:
        return [finding("io", "ledger_unreadable", str(exc))], False
    found = []
    if digest is None:
        found.append(finding("integrity", "seal_not_anchored", "the ledger has no seal for this witness"))
    elif digest != sha256_file(package / MANIFEST_NAME):
        found.append(finding("integrity", "seal_mismatch", "the manifest is not the one first sealed for this witness"))
    if not predecessor_published:
        found.append(
            finding("integrity", "unknown_predecessor", f"supersedes_witness_id {predecessor} is not a witness published in this ledger")
        )
    return found, not found


def _ledger_state(root: Path) -> str | None:
    """None when the ledger is absent or a readable directory; else why it cannot be read.

    Only a ledger path that does not exist at all is portable verification.
    A path that exists but is not a readable directory is a broken ledger,
    not a missing one, and must never pass as SEAL_UNANCHORED.
    """
    try:
        root.stat()
    except FileNotFoundError:
        if root.is_symlink():
            return f"the ledger path {root} is a dangling link"
        return None
    except OSError as exc:
        return f"cannot read the ledger at {root}: {exc}"
    if not root.is_dir():
        return f"the ledger path {root} exists but is not a directory"
    try:
        with os.scandir(root) as entries:
            next(entries, None)
    except OSError as exc:
        return f"cannot read the ledger at {root}: {exc}"
    return None


def _check_lineage(docs: dict) -> list[Finding]:
    """A witness can never supersede itself, with or without a ledger."""
    build = docs.get("build")
    if not isinstance(build, dict):
        return []
    witness_id = build.get("witness_id")
    if witness_id is not None and build.get("supersedes_witness_id") == witness_id:
        return [finding("integrity", "self_supersession", f"witness {witness_id} names itself in supersedes_witness_id")]
    return []


def _authority_states() -> list[str]:
    return ["REFERENCE_COMPARISON_BLOCKED", "SCIENTIFIC_INTERPRETATION_PENDING"]


def _output_states(code: int, integrity_ok: bool, seal_anchored: bool, calibration_unverified: bool) -> list[str]:
    if code == 4:
        return _authority_states()
    states = [METHOD_REVIEW_PENDING, "REFERENCE_COMPARISON_BLOCKED", "SCIENTIFIC_INTERPRETATION_PENDING"]
    # Bytes matching the included manifest is not the same as that manifest
    # being the witness's first seal. Only the ledger shows the second.
    integrity_state = INTEGRITY_VERIFIED if seal_anchored else SEAL_UNANCHORED
    if code == 0:
        states.extend([CAPTURE_COMPLETE, BUILD_RESPONSE_OBSERVED, integrity_state])
    elif integrity_ok and code == 1:
        states.extend([CAPTURE_INCOMPLETE, integrity_state])
    else:
        states.append(CAPTURE_INCOMPLETE)
    if calibration_unverified and code in (0, 1):
        states.append(CALIBRATION_UNVERIFIED)
    return sorted(set(states))


def _calibration_unverified(docs: dict) -> bool:
    return bool(docs.get("calibration_unverified", True))


def _check_manifest(package: Path, files: list[str], docs: dict) -> tuple[list[Finding], dict[str, dict]]:
    path = package / MANIFEST_NAME
    sums = package / SUMS_NAME
    if not path.is_file() or not sums.is_file():
        return [finding("malformed", "missing_manifest", "manifest or SHA256SUMS is absent")], {}
    try:
        manifest = strict_json.loads(path.read_text(encoding="utf-8"))
        sums_text = sums.read_text(encoding="utf-8")
    except strict_json.DuplicateKeyError as exc:
        return [finding("integrity", "duplicate_key", f"{MANIFEST_NAME}: {exc}; the manifest is ambiguous")], {}
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        return [finding("malformed", "schema_version", "manifest is not UTF-8 JSON")], {}
    if not isinstance(manifest, dict):
        return [finding("malformed", "schema_version", "manifest is not an object")], {}
    findings = _check_manifest_metadata(manifest, docs)
    inventory, listed = _compare_inventory(package, files, manifest, sums_text)
    findings.extend(inventory)
    return findings, listed


def _check_manifest_metadata(manifest: dict, docs: dict) -> list[Finding]:
    """Apply the published manifest schema and bind the manifest to the record.

    A manifest that does not follow its own schema, or names a different
    witness than BUILD-RECORD.json, does not establish integrity.
    """
    findings = schema_findings(WITNESS_MANIFEST, manifest, MANIFEST_NAME, severity="integrity", code="manifest_schema")
    record = docs.get("build") if isinstance(docs.get("build"), dict) else {}
    if manifest.get("witness_id") != record.get("witness_id"):
        findings.append(finding("integrity", "identity_mismatch", "manifest witness_id does not match BUILD-RECORD.json"))
    return findings


def _compare_inventory(package: Path, files: list[str], manifest: dict, sums_text: str) -> tuple[list[Finding], dict]:
    findings: list[Finding] = []
    entries = manifest.get("files")
    if not isinstance(entries, list):
        return [finding("malformed", "schema_version", "manifest files must be a list")], {}
    listed: dict[str, dict] = {}
    folded: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            findings.append(finding("integrity", "digest_mismatch", "manifest entry is not an object"))
            continue
        try:
            relative = normalize_relative(entry.get("path"))
        except PathPolicyError as exc:
            findings.append(finding("integrity", exc.code, str(exc)))
            continue
        if relative.casefold() in folded:
            # A later entry must not silently replace an earlier one.
            findings.append(finding("integrity", "duplicate_entry", "manifest lists a path twice: " + relative))
            continue
        folded.add(relative.casefold())
        listed[relative] = entry
    if sorted(listed) != files:
        extra = sorted(set(files) - set(listed))
        missing = sorted(set(listed) - set(files))
        if extra:
            findings.append(finding("integrity", "unexpected_file", "unmanifested file: " + ", ".join(extra)))
        if missing:
            findings.append(finding("integrity", "missing_file", "manifest path missing: " + ", ".join(missing)))
    expected_lines = []
    for relative in files:
        entry = listed.get(relative)
        if entry is None:
            continue
        path = package / relative
        digest = sha256_file(path)
        size = path.stat().st_size
        expected_lines.append(f"{digest}  {relative}")
        if entry.get("sha256") != digest:
            findings.append(finding("integrity", "digest_mismatch", relative))
        if entry.get("byte_length") != size:
            findings.append(finding("integrity", "length_mismatch", relative))
        if entry.get("media_type") != media_type(relative):
            findings.append(finding("integrity", "digest_mismatch", "media type " + relative))
    sums_lines = [line for line in sums_text.splitlines() if line]
    if sums_lines != expected_lines:
        findings.append(finding("integrity", "digest_mismatch", "SHA256SUMS does not match the files"))
    return findings, listed


def _manifest_payload(package: Path, files: list[str], docs: dict, findings: list[Finding]) -> dict:
    entries = []
    for relative in files:
        path = package / relative
        entries.append(
            {
                "byte_length": path.stat().st_size,
                "media_type": media_type(relative),
                "path": relative,
                "sha256": sha256_file(path),
            }
        )
    record = docs.get("build") if isinstance(docs.get("build"), dict) else {}
    complete = not any(item.severity == "malformed" for item in findings)
    return {
        "authority_boundary_id": "PEM-BUILD-WITNESS-001",
        "files": entries,
        "literature_reconciliation_status": "BLOCKED_BEFORE_PREFLIGHT",
        "schema_id": "pem_build_witness",
        "schema_version": "1",
        "states": stored_states(complete, _calibration_unverified(docs)),
        "witness_class": "BUILD_RESPONSE_WITNESS",
        "witness_id": record.get("witness_id"),
    }


def _publish_manifest(package: Path, payload: dict, body: str) -> None:
    lines = [f"{item['sha256']}  {item['path']}" for item in payload["files"]]
    _atomic_write(package / SUMS_NAME, "\n".join(lines) + "\n")
    _atomic_write(package / MANIFEST_NAME, body)


def _atomic_write(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(text.encode("utf-8"))
    os.replace(temporary, path)
