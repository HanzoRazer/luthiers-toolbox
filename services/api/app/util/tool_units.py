"""Tool-library units record and inch-to-millimetre import conversion.

A non-quarantined tool record must carry ``units_source``:

    "<source name> sha256:<16 lowercase hex>"

The 16 hex digits are the first 16 characters of the SHA-256 of the import
file bytes. This records unit provenance, not cutter geometry or preset approval.
The IDC table remains offline regardless of the stamp.

Importers accept declared units ``mm`` or ``inch`` (aliases: millimeter,
millimetre, in, inches) from a ``units`` column or an explicit units
argument. Inch values for diameter, length, offset length, feed and plunge
are multiplied by 25.4. Millimetre values are stored unchanged. Conversion
never multiplies by 0.0254.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional

UNITS_SOURCE_RE = re.compile(r"^.+ sha256:[0-9a-f]{16}$")
INCH_TO_MM = 25.4
LENGTH_FIELDS = (
    "dia_mm",
    "len_mm",
    "offset_len_mm",
    "feed_mm_min",
    "plunge_mm_min",
)
_MM_ALIASES = {"mm", "millimeter", "millimetre", "millimeters", "millimetres"}
_INCH_ALIASES = {"inch", "in", "inches"}


class ToolUnitsError(ValueError):
    """Import or declaration error for tool-library units."""


class ToolSourceQuarantinedError(ToolUnitsError):
    """The tool source is offline and cannot be imported or posted."""


def require_tool_source_online(mid: Optional[str]) -> None:
    """Row 148 holds the IDC namespace independently of record or file contents."""
    if isinstance(mid, str) and mid.strip().casefold() == "idc_woodcraft":
        raise ToolSourceQuarantinedError(
            "IDC_WOODCRAFT is offline (row 148); a units stamp does not approve geometry or presets"
        )


class ToolUnitsUnverifiedError(ToolUnitsError):
    """A stored tool record has no verified units_source."""

    def __init__(self, mid: str, tnum: int) -> None:
        self.mid = mid
        self.tnum = int(tnum)
        super().__init__(
            f"tool {mid} T{self.tnum} has no verified units_source; "
            "refusing unverified tool record"
        )


def units_source_for(name: str, data: bytes) -> str:
    """Build the units_source stamp for an import file."""
    digest = hashlib.sha256(data).hexdigest()[:16]
    label = (name or "import").strip() or "import"
    return f"{label} sha256:{digest}"


def record_units_verified(tool: Mapping[str, Any]) -> bool:
    """True when the record carries a well-formed units_source stamp."""
    src = tool.get("units_source")
    return isinstance(src, str) and bool(UNITS_SOURCE_RE.match(src.strip()))


def require_verified_units(tool: Mapping[str, Any], mid: str, tnum: int) -> None:
    """Refuse a tool record that has no verified units_source."""
    if not record_units_verified(tool):
        raise ToolUnitsUnverifiedError(mid, tnum)


def normalize_units(value: str) -> str:
    """Return ``mm`` or ``inch`` for a declared units token."""
    token = (value or "").strip().lower()
    if token in _MM_ALIASES:
        return "mm"
    if token in _INCH_ALIASES:
        return "inch"
    raise ToolUnitsError(f"unsupported units {value!r}; declare mm or inch")


def _finite_number(value: Any, field: str) -> float:
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ToolUnitsError(f"{field} must be a finite number") from exc
    if not math.isfinite(number):
        raise ToolUnitsError(f"{field} must be a finite number")
    return number


def require_finite_tool_values(tool: Mapping[str, Any]) -> None:
    """A legacy units stamp cannot authorize a non-finite stored tool value."""
    for field in (*LENGTH_FIELDS, "spindle_rpm"):
        if tool.get(field) is not None:
            _finite_number(tool[field], field)


def convert_length(value: Any, units: str, field: str = "length or feed") -> float:
    """Convert a declared length or feed into millimetres.

    Inch multiplies by 25.4. Millimetres are unchanged. The reciprocal
    factor 0.0254 is never applied.
    """
    declared = normalize_units(units)
    number = _finite_number(value, field)
    return _finite_number(number if declared == "mm" else number * INCH_TO_MM, field)


def resolve_declared_units(
    row_units: Optional[str], explicit_units: Optional[str]
) -> str:
    """Require a units column value, an explicit argument, or both agreeing."""
    row = (row_units or "").strip()
    explicit = (explicit_units or "").strip()
    if not row and not explicit:
        raise ToolUnitsError(
            "units not declared; provide a units column or an explicit units argument"
        )
    if row and explicit:
        row_n = normalize_units(row)
        explicit_n = normalize_units(explicit)
        if row_n != explicit_n:
            raise ToolUnitsError(
                f"units column {row!r} disagrees with declared units {explicit!r}"
            )
        return row_n
    return normalize_units(row or explicit)


def _optional_float(row: Mapping[str, Any], key: str) -> Optional[float]:
    raw = row.get(key)
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    return _finite_number(text, key)


def parse_tool_row(
    row: Mapping[str, Any],
    *,
    explicit_units: Optional[str],
    units_source: str,
) -> Dict[str, Any]:
    """Parse one CSV row into a millimetre tool record with units_source."""
    units = resolve_declared_units(row.get("units"), explicit_units)
    tool: Dict[str, Any] = {
        "t": int(row["t"]),
        "name": row["name"],
        "type": row.get("type") or "EM",
        "dia_mm": convert_length(row["dia_mm"], units, "dia_mm"),
        "len_mm": convert_length(row["len_mm"], units, "len_mm"),
        "units_source": units_source,
    }
    holder = row.get("holder")
    if holder and str(holder).strip():
        tool["holder"] = str(holder).strip()
    for key in ("offset_len_mm", "feed_mm_min", "plunge_mm_min"):
        value = _optional_float(row, key)
        if value is not None:
            tool[key] = convert_length(value, units, key)
    rpm = _optional_float(row, "spindle_rpm")
    if rpm is not None:
        tool["spindle_rpm"] = rpm
    return tool


def import_tool_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    explicit_units: Optional[str],
    source_name: str,
    source_bytes: bytes,
) -> List[Dict[str, Any]]:
    """Parse every CSV row. A file with no declared units is refused."""
    source = units_source_for(source_name, source_bytes)
    tools: List[Dict[str, Any]] = []
    for row in rows:
        tools.append(
            parse_tool_row(
                row, explicit_units=explicit_units, units_source=source
            )
        )
    if not tools:
        raise ToolUnitsError("tool CSV contains no rows")
    return tools
