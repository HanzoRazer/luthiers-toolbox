"""
Import tool library directly into machines.json

Bypasses the API and directly merges tools into the machine profile.
Requires declared units: a units column, or --units mm|inch.
IDC_WOODCRAFT is offline; this importer is for non-IDC machines only.

Usage:
  python scripts/import_tools_direct.py --machine-id example --csv tools.csv --units mm
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[1] / "services" / "api"
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.util.atomic_json import write_json_atomic  # noqa: E402
from app.util.tool_units import (  # noqa: E402
    ToolSourceQuarantinedError,
    ToolUnitsError,
    import_tool_rows,
    require_tool_source_online,
)

MACHINES_FILE = "services/api/app/data/machines.json"
TOOLS_CSV = "IDC-Woodcraft-Vectric-Tools-MACHINE.csv"
MACHINE_ID = "IDC_WOODCRAFT"


def import_tools(
    machines_file: str = MACHINES_FILE,
    tools_csv: str = TOOLS_CSV,
    machine_id: str = MACHINE_ID,
    units: str | None = None,
) -> int:
    """Import tools from CSV directly into machines.json. Returns exit code."""

    try:
        require_tool_source_online(machine_id)
    except ToolSourceQuarantinedError as exc:
        print(f"Refusing tool CSV: {exc}")
        return 1

    if not os.path.exists(machines_file):
        print(f"Machines file not found: {machines_file}")
        print("   Run: python scripts/setup_machine_with_tools.py first")
        return 1

    with open(machines_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    machine = None
    for m in data.get("machines", []):
        if m.get("id") == machine_id:
            machine = m
            break

    if not machine:
        print(f"Machine not found: {machine_id}")
        print(f"   Available machines: {[m.get('id') for m in data.get('machines', [])]}")
        return 1

    if not os.path.exists(tools_csv):
        print(f"Tools CSV not found: {tools_csv}")
        print("   Run: python scripts/convert_vtdb_to_machine_tools.py first")
        return 1

    raw = Path(tools_csv).read_bytes()
    try:
        reader = csv.DictReader(raw.decode("utf-8-sig").splitlines())
        tools = import_tool_rows(
            reader,
            explicit_units=units,
            source_name=Path(tools_csv).name,
            source_bytes=raw,
        )
    except (ToolUnitsError, KeyError, ValueError, TypeError) as exc:
        print(f"Refusing tool CSV: {exc}")
        return 1

    print(f"Loaded {len(tools)} tools from CSV")

    existing = {int(t.get("t")): t for t in machine.get("tools", [])}
    for tool in tools:
        existing[int(tool["t"])] = tool

    machine["tools"] = [existing[k] for k in sorted(existing.keys())]

    write_json_atomic(machines_file, data, indent=2, ensure_ascii=False)

    print(f"Imported {len(tools)} tools into machine '{machine_id}'")
    print(f"Total tools in machine: {len(machine['tools'])}")
    print()
    print("Sample tools:")
    for i, tool in enumerate(machine["tools"][:5], start=1):
        rpm = tool.get("spindle_rpm", 0)
        print(
            f"  {i}: T{tool['t']} - {tool['name']} ({tool['type']}) - "
            f"dia {tool['dia_mm']}mm, {rpm}RPM"
        )

    print()
    print("Import complete. Tools are now available via API:")
    print(f"   GET http://localhost:8000/api/machines/tools/{machine_id}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import machine tools from CSV")
    parser.add_argument("--csv", default=TOOLS_CSV, help="Tool CSV path")
    parser.add_argument("--machines", default=MACHINES_FILE, help="machines.json path")
    parser.add_argument("--machine-id", default=MACHINE_ID, help="Machine id")
    parser.add_argument(
        "--units",
        default=None,
        help="Declared units for the file (mm or inch). Required unless the CSV has a units column.",
    )
    args = parser.parse_args(argv)
    return import_tools(
        machines_file=args.machines,
        tools_csv=args.csv,
        machine_id=args.machine_id,
        units=args.units,
    )


if __name__ == "__main__":
    raise SystemExit(main())
