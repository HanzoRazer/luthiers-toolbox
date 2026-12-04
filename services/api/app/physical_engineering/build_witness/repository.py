"""Append-only id ledger.

Publication writes an exclusive file per identifier. An aborted package write
still leaves the id burned, so a later call cannot reuse it.

Every identifier is checked against the id grammar before it becomes a file
name, so a value read from a package can never name a path outside the
ledger. Failures are ``LedgerError``: ``LedgerConflict`` when the ledger
refuses an identifier it already holds, ``LedgerIOError`` when the ledger
could not be read or written. Neither escapes as a raw ``OSError``.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from app.physical_engineering.build_witness.ids import is_identifier

_DIGEST = re.compile(r"^[0-9a-f]{64}$")


class LedgerError(Exception):
    """The ledger refused or could not record the identifier."""


class LedgerConflict(LedgerError):
    """The identifier is already recorded."""


class LedgerIOError(LedgerError):
    """The ledger could not be read or written, or an entry is corrupt."""


class WitnessRepository:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def burn(self, identifier: str) -> None:
        self._exclusive(self._entry("burned", identifier))

    def publish(self, identifier: str, package: Path, supersedes: str | None) -> None:
        burned = self._entry("burned", identifier)
        if supersedes is not None:
            self._entry("published", supersedes)  # grammar check only
        if not burned.is_file():
            raise LedgerError(f"identifier was not burned before publication: {identifier}")
        body = f"package={package}\nsupersedes={supersedes or ''}\n"
        self._exclusive(self._entry("published", identifier), body)

    def seal(self, identifier: str, manifest_sha256: str) -> None:
        """Anchor the first sealed manifest of a witness.

        The first call records the digest. A later call with the same digest
        is a no-op; a different digest is refused. A correction is a new
        witness that supersedes this one, never a reseal.
        """
        if not _DIGEST.fullmatch(manifest_sha256 or ""):
            raise LedgerError("a seal must be a SHA-256 hex digest")
        path = self._entry("sealed", identifier)
        try:
            self._exclusive(path, manifest_sha256 + "\n")
            return
        except LedgerConflict:
            pass
        if self.sealed_digest(identifier) != manifest_sha256:
            raise LedgerConflict(
                f"witness {identifier} is already sealed with different bytes; "
                "a correction needs a new witness that supersedes it"
            )

    def sealed_digest(self, identifier: str) -> str | None:
        path = self._entry("sealed", identifier)
        if not path.is_file():
            return None
        try:
            text = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as exc:
            raise LedgerIOError(f"cannot read the ledger seal for {identifier}: {exc}") from exc
        if not _DIGEST.fullmatch(text):
            raise LedgerIOError(
                f"the ledger seal for {identifier} is corrupt ({path}); it does not hold a SHA-256 digest. "
                "Restore the ledger from its backup; do not delete the entry to reseal"
            )
        return text

    def published_path(self, identifier: str) -> Path | None:
        path = self._entry("published", identifier)
        if not path.is_file():
            return None
        return path

    def _entry(self, kind: str, identifier: object) -> Path:
        if not is_identifier(identifier):
            raise LedgerError(f"not a witness-ledger identifier: {identifier!r}")
        return self.root / kind / identifier

    def _exclusive(self, path: Path, body: str = "") -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as exc:
            if path.parent.is_dir():
                raise LedgerConflict(f"identifier already used: {path.name}") from exc
            raise LedgerIOError(f"cannot write the ledger at {self.root}: {exc}") from exc
        except OSError as exc:
            raise LedgerIOError(f"cannot write the ledger at {self.root}: {exc}") from exc
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(body)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            # A half-written entry must not stand: an empty seal would refuse
            # every later seal of this witness as "different bytes".
            try:
                path.unlink()
            except OSError:
                pass
            raise LedgerIOError(f"cannot write the ledger entry {path}: {exc}") from exc
