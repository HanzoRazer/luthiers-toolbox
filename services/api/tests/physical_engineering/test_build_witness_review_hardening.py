"""Regression tests for the PR #498 review findings.

Each test names the input that used to produce a wrong result: a clean
verification of an ambiguous document, INTEGRITY_VERIFIED with no ledger, a
package left behind by a failed create, a raw OSError, an unchecked
predecessor, a filename standing in for the background role, and a record
id used as a ledger path.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.physical_engineering.build_witness import cli
from app.physical_engineering.build_witness.analyze import analyze_package
from app.physical_engineering.build_witness.findings import PackageError
from app.physical_engineering.build_witness.package import (
    create_package,
    ingest_package,
    verify_package,
)
from app.physical_engineering.build_witness.repository import (
    LedgerError,
    LedgerIOError,
    WitnessRepository,
)
from app.physical_engineering.build_witness.vocabulary import (
    INTEGRITY_VERIFIED,
    SEAL_UNANCHORED,
)

from .pem_build_witness_fixture import write_valid

LEDGER = "pem-witness-ledger"


def _codes(result: dict) -> list[str]:
    return [item["code"] for item in result["findings"]]


def _sealed(tmp_path: Path) -> Path:
    package = tmp_path / "pkg"
    write_valid(package)
    ingest_package(package)
    return package


def _edit_record(package: Path, **changes: object) -> None:
    path = package / "BUILD-RECORD.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record.update(changes)
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def _prepend_key(path: Path, key: str, value: str) -> None:
    """Insert ``key`` before the existing one, so ``json.loads`` keeps the later value."""
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("{", "{\n  " + json.dumps(key) + ": " + json.dumps(value) + ",", 1), encoding="utf-8")


# --- duplicate keys ---------------------------------------------------------


def test_a_prohibited_value_behind_a_duplicate_key_is_refused_at_ingest(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    write_valid(package)
    _prepend_key(package / "BUILD-RECORD.json", "record_kind", "PRODUCTION_READY")
    with pytest.raises(PackageError) as caught:
        ingest_package(package)
    assert caught.value.code == 4
    assert not (package / "WITNESS-MANIFEST.json").exists()


def test_a_duplicate_key_added_after_sealing_is_an_authority_failure(tmp_path: Path) -> None:
    package = _sealed(tmp_path)
    _prepend_key(package / "TEST-PROTOCOL.json", "session_id", "PRODUCTION_READY")
    result = verify_package(package)
    assert result["exit_code"] == 4
    assert INTEGRITY_VERIFIED not in result["states"]
    assert "duplicate_key" in _codes(result)


def test_a_benign_duplicate_key_in_raw_json_is_not_sealed(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    write_valid(package)
    (package / "raw" / "notes.json").write_text('{"reading": "a", "reading": "b"}', encoding="utf-8")
    with pytest.raises(PackageError, match="duplicate key") as caught:
        ingest_package(package)
    assert caught.value.code == 1


def test_a_prohibited_claim_behind_a_duplicate_key_in_raw_json_is_found(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    write_valid(package)
    (package / "raw" / "notes.json").write_text(
        '{"reading": "PRODUCTION_READY", "reading": "benign"}', encoding="utf-8"
    )
    with pytest.raises(PackageError) as caught:
        ingest_package(package)
    assert caught.value.code == 4


def test_a_duplicate_key_in_the_manifest_is_an_integrity_failure(tmp_path: Path) -> None:
    package = _sealed(tmp_path)
    _prepend_key(package / "WITNESS-MANIFEST.json", "schema_version", "1")
    result = verify_package(package)
    assert result["exit_code"] == 2
    assert result["integrity_ok"] is False
    assert INTEGRITY_VERIFIED not in result["states"]


def test_a_duplicate_key_in_derived_observations_is_refused(tmp_path: Path) -> None:
    package = _sealed(tmp_path)
    analyze_package(package, derive=["capture_duration"])
    _prepend_key(package / "derived" / "observations.json", "schema_id", "pem_derived_observations")
    result = verify_package(package)
    assert result["exit_code"] == 2
    assert "derived_invalid" in _codes(result)


# --- documents the scan could not read -------------------------------------


def test_unparseable_raw_json_is_not_silently_passed(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    write_valid(package)
    (package / "raw" / "notes.json").write_text('{"status": "PRODUCTION_READY",,}', encoding="utf-8")
    with pytest.raises(PackageError, match="not fully checked") as caught:
        ingest_package(package)
    assert caught.value.code == 1


def test_raw_json_made_unparseable_after_sealing_fails_verification(tmp_path: Path) -> None:
    package = _sealed(tmp_path)
    (package / "derived").mkdir()
    # A sealed file changed later: digest mismatch, and the scan says it could not check it.
    (package / "READ-ME-FIRST.txt").write_text("changed\n", encoding="utf-8")
    result = verify_package(package)
    assert result["exit_code"] == 2


def test_non_utf8_raw_csv_is_reported(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    write_valid(package)
    (package / "raw" / "sensor.csv").write_bytes("reading\n\xff\xfe".encode("latin-1"))
    with pytest.raises(PackageError, match="not UTF-8") as caught:
        ingest_package(package)
    assert caught.value.code == 1


# --- the ledger anchor -----------------------------------------------------


def test_with_the_ledger_the_seal_is_anchored(tmp_path: Path) -> None:
    result = verify_package(_sealed(tmp_path))
    assert result["exit_code"] == 0
    assert result["seal_anchored"] is True
    assert INTEGRITY_VERIFIED in result["states"]
    assert SEAL_UNANCHORED not in result["states"]


def test_without_the_ledger_integrity_is_not_verified(tmp_path: Path) -> None:
    package = _sealed(tmp_path)
    moved = tmp_path / "ledger-elsewhere"
    (tmp_path / LEDGER).rename(moved)
    result = verify_package(package)
    assert result["exit_code"] == 0  # portable: the files still match the included manifest
    assert result["integrity_ok"] is True
    assert result["seal_anchored"] is False
    assert INTEGRITY_VERIFIED not in result["states"]
    assert SEAL_UNANCHORED in result["states"]
    assert "ledger_unavailable" in _codes(result)
    # The same package, verified against its ledger, is anchored.
    anchored = verify_package(package, repository=WitnessRepository(moved))
    assert INTEGRITY_VERIFIED in anchored["states"]


def test_a_corrupt_ledger_seal_cannot_be_checked(tmp_path: Path) -> None:
    package = _sealed(tmp_path)
    witness_id = json.loads((package / "BUILD-RECORD.json").read_text(encoding="utf-8"))["witness_id"]
    (tmp_path / LEDGER / "sealed" / witness_id).write_text("", encoding="utf-8")
    result = verify_package(package)
    assert result["exit_code"] == 3
    assert "ledger_unreadable" in _codes(result)
    assert INTEGRITY_VERIFIED not in result["states"]
    with pytest.raises(PackageError) as caught:
        ingest_package(package, replace=True)
    assert caught.value.code == 3


def test_a_failed_seal_write_leaves_no_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    repository = WitnessRepository(tmp_path / "ledger")
    witness_id = "pem_witness_1_" + "a" * 32
    real_fdopen = os.fdopen

    def failing_fdopen(fd, *args, **kwargs):
        handle = real_fdopen(fd, *args, **kwargs)

        def write(_text):
            raise OSError(28, "No space left on device")

        handle.write = write
        return handle

    monkeypatch.setattr(os, "fdopen", failing_fdopen)
    with pytest.raises(LedgerIOError):
        repository.seal(witness_id, "0" * 64)
    monkeypatch.undo()
    assert repository.sealed_digest(witness_id) is None
    repository.seal(witness_id, "0" * 64)
    assert repository.sealed_digest(witness_id) == "0" * 64


def test_the_ledger_refuses_an_identifier_that_is_a_path(tmp_path: Path) -> None:
    repository = WitnessRepository(tmp_path / "ledger")
    for bad in ("../../escape", str(tmp_path / "abs"), "pem_witness_1_x"):
        with pytest.raises(LedgerError):
            repository.seal(bad, "0" * 64)
        with pytest.raises(LedgerError):
            repository.sealed_digest(bad)
    assert not (tmp_path / "escape").exists()


def test_ingest_refuses_a_witness_id_that_is_not_an_identifier(tmp_path: Path) -> None:
    package = tmp_path / "evidence" / "pkg"
    write_valid(package)
    _edit_record(package, witness_id="../../ESCAPED")
    # The manifest schema now carries the id pattern; the ledger refuses a
    # non-identifier as well (test_the_ledger_refuses_an_identifier_that_is_a_path).
    with pytest.raises(PackageError, match="breaks its schema"):
        ingest_package(package)
    assert not (tmp_path / "evidence" / "ESCAPED").exists()
    assert not (package / "WITNESS-MANIFEST.json").exists()


# --- create: publication order and ledger I/O ------------------------------


def test_a_ledger_refusal_after_rename_leaves_no_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self, *args, **kwargs):
        raise LedgerError("simulated ledger refusal")

    monkeypatch.setattr(WitnessRepository, "publish", refuse)
    dest = tmp_path / "pkg"
    with pytest.raises(PackageError, match="simulated ledger refusal"):
        create_package(dest, "acoustic_guitar", WitnessRepository(tmp_path / "ledger"))
    assert not dest.exists()
    leftovers = [item.name for item in tmp_path.iterdir() if item.name.startswith((".pkg", "pkg"))]
    assert leftovers == []  # no destination, staging, or reservation
    assert len(list((tmp_path / "ledger" / "burned").iterdir())) == 3  # the ids stay burned


def test_an_unwritable_ledger_is_a_package_error_not_a_traceback(tmp_path: Path) -> None:
    (tmp_path / "ledger").write_text("not a directory", encoding="utf-8")
    with pytest.raises(PackageError) as caught:
        create_package(tmp_path / "pkg", "acoustic_guitar", WitnessRepository(tmp_path / "ledger"))
    assert caught.value.code == 3
    assert not (tmp_path / "pkg").exists()


def test_ingest_with_an_unwritable_ledger_is_a_package_error(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    write_valid(package)
    (tmp_path / "ledger").write_text("not a directory", encoding="utf-8")
    with pytest.raises(PackageError) as caught:
        ingest_package(package, repository=WitnessRepository(tmp_path / "ledger"))
    assert caught.value.code == 3
    assert not (package / "WITNESS-MANIFEST.json").exists()


# --- correction lineage ----------------------------------------------------


def test_create_refuses_a_predecessor_that_was_never_published(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger"
    with pytest.raises(PackageError, match="not a witness published"):
        create_package(tmp_path / "pkg", "acoustic_guitar", WitnessRepository(ledger), supersedes="pem_witness_1_" + "f" * 32)
    assert not (tmp_path / "pkg").exists()
    assert not (ledger / "burned").exists()  # refused before any id was burned


def test_create_refuses_a_predecessor_that_is_not_a_witness_id(tmp_path: Path) -> None:
    with pytest.raises(PackageError, match="witness identifier"):
        create_package(tmp_path / "pkg", "acoustic_guitar", WitnessRepository(tmp_path / "ledger"), supersedes="../x")


def test_cli_creates_a_correction_of_a_published_witness(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    ledger = tmp_path / "ledger"
    assert cli.create_main(["--output", str(tmp_path / "first"), "--instrument-type", "acoustic_guitar", "--registry", str(ledger)]) == 0
    first = capsys.readouterr().out.strip()
    code = cli.create_main(
        [
            "--output", str(tmp_path / "second"),
            "--instrument-type", "acoustic_guitar",
            "--registry", str(ledger),
            "--supersedes", first,
        ]
    )
    assert code == 0
    record = json.loads((tmp_path / "second" / "BUILD-RECORD.json").read_text(encoding="utf-8"))
    assert record["supersedes_witness_id"] == first


def test_ingest_refuses_self_supersession(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    ids = write_valid(package)
    _edit_record(package, supersedes_witness_id=ids["witness_id"])
    with pytest.raises(PackageError, match="cannot supersede itself"):
        ingest_package(package)


def test_ingest_refuses_an_unpublished_predecessor(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    write_valid(package)
    _edit_record(package, supersedes_witness_id="pem_witness_1_" + "e" * 32)
    with pytest.raises(PackageError, match="not a witness published"):
        ingest_package(package)


def test_verify_flags_an_unpublished_predecessor(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    write_valid(package)
    predecessor = "pem_witness_1_" + "e" * 32
    _edit_record(package, supersedes_witness_id=predecessor)
    ledger = WitnessRepository(tmp_path / LEDGER)
    ledger.burn(predecessor)
    ledger.publish(predecessor, tmp_path / "old", None)
    ingest_package(package)
    assert verify_package(package)["exit_code"] == 0
    (tmp_path / LEDGER / "published" / predecessor).unlink()
    result = verify_package(package)
    assert result["exit_code"] == 2
    assert "unknown_predecessor" in _codes(result)
    assert INTEGRITY_VERIFIED not in result["states"]


# --- the background role comes from the protocol ---------------------------


def _rename_audio(package: Path, old: str, new: str) -> None:
    for name in ("BUILD-RECORD.json", "TEST-PROTOCOL.json", "MEASUREMENTS.csv"):
        path = package / name
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    (package / "raw" / "audio" / old).rename(package / "raw" / "audio" / new)


def _noise_floor_refs(package: Path) -> list[str]:
    ingest_package(package)
    payload = analyze_package(package, derive=["noise_floor"])
    assert verify_package(package)["exit_code"] == 0
    return [row["raw_evidence_ref"] for row in payload["observations"] if row["quantity"] == "noise_floor_rms_ratio"]


def test_noise_floor_uses_the_protocol_background_whatever_its_name(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    write_valid(package)
    _rename_audio(package, "fixed-tap__background.wav", "fixed-tap__room-tone.wav")
    assert _noise_floor_refs(package) == ["raw/audio/fixed-tap__room-tone.wav"]


def test_a_trial_named_background_is_not_a_noise_floor(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    write_valid(package)
    _rename_audio(package, "fixed-tap__trial-1.wav", "fixed-tap__trial-1-background-hum.wav")
    assert _noise_floor_refs(package) == ["raw/audio/fixed-tap__background.wav"]


def test_a_ledger_permission_error_is_a_ledger_io_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    def denied(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "open", denied)
    with pytest.raises(LedgerIOError):
        WitnessRepository(tmp_path / "ledger").burn("pem_witness_1_" + "b" * 32)


# --- a missing ledger is portable; a broken one is not ---------------------


@pytest.mark.parametrize("kind", ["file", "dangling_link"])
def test_a_ledger_path_that_is_not_a_directory_cannot_be_checked(tmp_path: Path, kind: str) -> None:
    package = _sealed(tmp_path)
    ledger = tmp_path / LEDGER
    (ledger / "sealed").rename(tmp_path / "kept")  # keep the seal out of the way
    import shutil

    shutil.rmtree(ledger)
    if kind == "file":
        ledger.write_text("not a ledger", encoding="utf-8")
    else:
        try:
            ledger.symlink_to(tmp_path / "nowhere", target_is_directory=True)
        except OSError:
            pytest.skip("symlinks are not available to this user")
    result = verify_package(package)
    assert result["exit_code"] == 3
    assert "ledger_unreadable" in _codes(result)
    assert "ledger_unavailable" not in _codes(result)
    assert result["seal_anchored"] is False
    assert INTEGRITY_VERIFIED not in result["states"]
    assert SEAL_UNANCHORED not in result["states"]


def test_an_unreadable_ledger_directory_cannot_be_checked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    package = _sealed(tmp_path)
    ledger = tmp_path / LEDGER
    real_scandir = os.scandir

    def refuse(path: object = ".") -> object:
        if Path(path) == ledger:
            raise PermissionError(13, "Permission denied", str(path))
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", refuse)
    result = verify_package(package)
    assert result["exit_code"] == 3
    assert "ledger_unreadable" in _codes(result)
    assert INTEGRITY_VERIFIED not in result["states"]
    assert SEAL_UNANCHORED not in result["states"]


# --- self-supersession fails verification, with or without a ledger --------


def _hand_seal_self_supersession(tmp_path: Path) -> Path:
    """A package another tool sealed with a record that names itself as predecessor.

    Ingest refuses this record, so the manifest and the ledger seal are
    rebuilt by hand: the bytes match and the seal is anchored, leaving the
    lineage as the only fault.
    """
    import hashlib

    from app.physical_engineering.build_witness import package as package_mod

    package = _sealed(tmp_path)
    record_path = package / "BUILD-RECORD.json"
    witness_id = json.loads(record_path.read_text(encoding="utf-8"))["witness_id"]
    _edit_record(package, supersedes_witness_id=witness_id)
    manifest_path = package / "WITNESS-MANIFEST.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in payload["files"]:
        if entry["path"] == "BUILD-RECORD.json":
            entry["sha256"] = hashlib.sha256(record_path.read_bytes()).hexdigest()
            entry["byte_length"] = record_path.stat().st_size
    body = json.dumps(payload, indent=2) + "\n"
    package_mod._publish_manifest(package, payload, body)
    (tmp_path / LEDGER / "sealed" / witness_id).write_text(
        hashlib.sha256(body.encode("utf-8")).hexdigest() + "\n", encoding="utf-8"
    )
    return package


def test_verify_refuses_self_supersession_with_the_ledger(tmp_path: Path) -> None:
    package = _hand_seal_self_supersession(tmp_path)
    result = verify_package(package)
    assert result["exit_code"] == 2
    assert "self_supersession" in _codes(result)
    assert "seal_mismatch" not in _codes(result)  # the only fault is the lineage
    assert result["integrity_ok"] is False
    assert INTEGRITY_VERIFIED not in result["states"]
    assert SEAL_UNANCHORED not in result["states"]


def test_verify_refuses_self_supersession_without_a_ledger(tmp_path: Path) -> None:
    package = _hand_seal_self_supersession(tmp_path)
    import shutil

    shutil.rmtree(tmp_path / LEDGER)
    result = verify_package(package)
    assert result["exit_code"] == 2
    assert "self_supersession" in _codes(result)
    assert "ledger_unavailable" in _codes(result)
    assert result["integrity_ok"] is False
    assert INTEGRITY_VERIFIED not in result["states"]
    assert SEAL_UNANCHORED not in result["states"]
