"""Create a blank witness package with exclusive ownership of the destination.

Sequence:

1. Refuse at once if the destination exists (fast path; not relied on).
2. Reserve the destination: ``os.mkdir`` of ``.<name>.reservation`` beside
   it. ``mkdir`` is atomic and exclusive, so exactly one creator holds it.
3. Holding the reservation, re-check that the destination does not exist,
   then burn the identifiers.
4. Write the blank package into a uniquely named staging directory.
5. Publish with one ``os.rename`` of the staging directory to the
   destination, still holding the reservation.
6. Record the publication in the ledger, still holding the reservation. If
   the ledger refuses, the destination is renamed back out of the way and
   removed: a failed create leaves no package, only burned ids.
7. Always remove the staging directory and the reservation.

A correction names the witness it supersedes. That witness must already be
published in the same ledger; this is checked before any id is burned.

An existing destination is never written into or replaced, even if empty.
A reservation left by a crashed creator is not taken over: the next creator
fails with the reservation's path and the instruction to remove it once no
creator is running. An interrupted creator leaves no destination, so there
is nothing to publish.
"""

from __future__ import annotations

import os
import shutil
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from app.physical_engineering.build_witness import templates
from app.physical_engineering.build_witness.findings import PackageError
from app.physical_engineering.build_witness.ids import is_identifier, new_id
from app.physical_engineering.build_witness.repository import (
    LedgerError,
    LedgerIOError,
    WitnessRepository,
)

_INSTRUMENT = __import__("re").compile(r"^[a-z][a-z0-9_]{0,63}$")


def reservation_path(dest: Path) -> Path:
    return dest.with_name(f".{dest.name}.reservation")


def _after_destination_check() -> None:
    """Test hook: the point where two creators could both have seen no destination."""


def _after_reservation() -> None:
    """Test hook: the reservation is held and nothing has been written yet."""


def _before_publish(staging: Path) -> None:
    """Test hook: the staging package is complete and not yet published."""


def create_package(
    dest: Path,
    instrument_type: str,
    repository: WitnessRepository,
    *,
    clock: Callable[[], datetime] | None = None,
    factory: Callable[[], str] | None = None,
    supersedes: str | None = None,
) -> str:
    if not isinstance(instrument_type, str) or _INSTRUMENT.fullmatch(instrument_type) is None:
        raise PackageError("instrument type must be a lowercase token")
    dest = Path(dest)
    if dest.exists() or dest.is_symlink():
        raise PackageError("destination collision: the destination already exists")
    if _is_inside(repository.root, dest) or _is_inside(dest, repository.root):
        raise PackageError("the ledger and the package must be different directories")
    _check_predecessor(repository, supersedes)
    _after_destination_check()
    reservation = _reserve(dest)
    staging = dest.with_name(f".{dest.name}.staging-{uuid.uuid4().hex}")
    try:
        _after_reservation()
        if dest.exists() or dest.is_symlink():
            raise PackageError("destination collision: the destination already exists")
        witness_id = _stage(staging, instrument_type, repository, clock, factory, supersedes)
        _before_publish(staging)
        if dest.exists() or dest.is_symlink():
            raise PackageError("destination collision: the destination already exists")
        try:
            os.rename(staging, dest)
        except OSError as exc:
            raise PackageError("destination collision: the destination appeared during publication") from exc
        _record_publication(repository, witness_id, dest, staging, supersedes)
    except OSError as exc:
        raise PackageError(f"could not write the package: {exc}", 3) from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(reservation, ignore_errors=True)
    return witness_id


def _check_predecessor(repository: WitnessRepository, supersedes: str | None) -> None:
    if supersedes is None:
        return
    if not is_identifier(supersedes) or not supersedes.startswith("pem_witness_"):
        raise PackageError("supersedes must be a witness identifier")
    try:
        published = repository.published_path(supersedes)
    except LedgerError as exc:
        raise _ledger_failure(exc) from exc
    if published is None:
        raise PackageError(
            f"cannot supersede {supersedes}: it is not a witness published in the ledger at {repository.root}"
        )


def _record_publication(
    repository: WitnessRepository, witness_id: str, dest: Path, staging: Path, supersedes: str | None
) -> None:
    """Record the published package; on refusal, withdraw the destination."""
    try:
        repository.publish(witness_id, dest, supersedes)
    except LedgerError as exc:
        try:
            # Still holding the reservation: move the package back out of the
            # destination name in one step; the caller then removes it.
            os.rename(dest, staging)
        except OSError as undo:
            raise PackageError(
                f"{exc}. The package at {dest} was written but is NOT published in the ledger and could not "
                f"be withdrawn ({undo}); do not use it. Remove it, then create a new package",
                3,
            ) from exc
        raise _ledger_failure(exc) from exc


def _ledger_failure(exc: LedgerError) -> PackageError:
    return PackageError(str(exc), 3 if isinstance(exc, LedgerIOError) else 1)


def _reserve(dest: Path) -> Path:
    reservation = reservation_path(dest)
    try:
        os.mkdir(reservation)
    except FileExistsError as exc:
        raise PackageError(
            f"destination collision: {reservation} is held by another creator. "
            "If no creator is running, a previous run was interrupted: confirm the destination "
            "does not exist, remove that reservation directory, and retry"
        ) from exc
    except OSError as exc:
        raise PackageError(f"cannot reserve the destination: {exc}", 3) from exc
    try:
        (reservation / "owner").write_text(f"pid={os.getpid()}\n", encoding="utf-8")
    except OSError as exc:
        shutil.rmtree(reservation, ignore_errors=True)
        raise PackageError(f"cannot reserve the destination: {exc}", 3) from exc
    return reservation


def _stage(
    staging: Path,
    instrument_type: str,
    repository: WitnessRepository,
    clock: Callable[[], datetime] | None,
    factory: Callable[[], str] | None,
    supersedes: str | None,
) -> str:
    """Burn the identifiers and write the blank package into ``staging``."""
    witness_id = new_id("witness", clock, factory)
    build_id = new_id("build", clock, factory)
    session_id = new_id("session", clock, factory)
    for identifier in (witness_id, build_id, session_id):
        try:
            repository.burn(identifier)
        except LedgerError as exc:
            raise _ledger_failure(exc) from exc
    record = templates.build_record(witness_id, build_id, session_id, instrument_type)
    record["supersedes_witness_id"] = supersedes
    staging.mkdir()
    templates.write_blank_tree(staging, record, templates.test_protocol(session_id), templates.equipment())
    return witness_id


def _is_inside(parent: Path, child: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True
