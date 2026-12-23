"""Replace a JSON file without truncating the destination on failure.

Writes validated data to a uniquely named temporary file in the destination
directory, flushes and fsyncs it, then replaces the destination with
``os.replace``. Existing permissions are preserved where the platform
supports ``chmod``. This does not serialize concurrent read-modify-write
operations.
"""
from __future__ import annotations

import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Any


def write_json_atomic(
    path: str | os.PathLike[str],
    data: Any,
    *,
    indent: int = 2,
    ensure_ascii: bool = False,
    encoding: str = "utf-8",
) -> None:
    """Write ``data`` as JSON and replace ``path`` only after a complete write."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=indent, ensure_ascii=ensure_ascii)
    existing_mode = stat.S_IMODE(dest.stat().st_mode) if dest.exists() else None

    fd: int | None = None
    tmp_path: Path | None = None
    replaced = False
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=f"{dest.name}.",
            suffix=".tmp",
            dir=str(dest.parent),
        )
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding=encoding) as handle:
            fd = None
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if existing_mode is not None:
            try:
                os.chmod(tmp_path, existing_mode)
            except OSError:
                pass
        os.replace(tmp_path, dest)
        replaced = True
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if not replaced and tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
