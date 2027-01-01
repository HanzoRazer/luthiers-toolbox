"""Static scan of relative imports under services/api/app (WO-NECK-IMPORT-1).

Imported bare by tests/test_wo_neck_import_1.py (pytest.ini puts tests/ on the path).

Each ``from .x import y`` is checked three ways, by reading files only:
  * "above_top"  -- the dots reach above the top package (``app``);
  * "no_module"  -- the target module or package does not exist on disk;
  * "no_name"    -- an imported name is neither defined at the target's top level
                    nor a submodule of it.
A target that uses ``import *`` or defines a module ``__getattr__`` cannot be
checked for names; such imports are reported as "inconclusive", never passed.
A target that does not parse is also "inconclusive". Absolute ``app.`` imports
are not checked.

Each hit also records where the import sits: "try" (inside a try body),
"function" (inside a def, not in a try) or "top" (module level, unguarded).
"""

from __future__ import annotations

import ast
from pathlib import Path

API = Path(__file__).resolve().parents[1]
REPO = API.parents[1]
APP = API / "app"


def _parse(path: Path, overrides: dict):
    source = overrides.get(path)
    try:
        return ast.parse(source if source is not None else path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError, ValueError):
        return None


def _module_file(parts: list[str]) -> Path | None:
    """The file that defines module ``parts`` (a .py, or a package's __init__.py)."""
    base = API.joinpath(*parts)
    if base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    if (base / "__init__.py").is_file():
        return base / "__init__.py"
    return None


def _exists(parts: list[str]) -> bool:
    base = API.joinpath(*parts)
    return base.with_suffix(".py").is_file() or base.is_dir()


def _top_level(tree: ast.Module) -> tuple[set[str], bool]:
    """Names bound at module level (into if/try/with, not into def/class), and star/getattr."""
    names: set[str] = set()
    opaque = False
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
            opaque |= node.name == "__getattr__"
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name == "*":
                    opaque = True
                else:
                    names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
            for field in ("body", "orelse", "finalbody"):
                stack.extend(getattr(node, field, []))
            for handler in getattr(node, "handlers", []):
                stack.extend(handler.body)
        else:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                    names.add(sub.id)
    return names, opaque


def _where(chain: list[ast.AST]) -> str:
    for parent, child in zip(reversed(chain[:-1]), reversed(chain[1:])):
        if isinstance(parent, ast.Try) and child in parent.body:
            return "try"
    if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in chain):
        return "function"
    return "top"


def _walk(tree: ast.Module):
    """Yield (ImportFrom, ancestor chain) for every relative import."""
    stack = [(tree, [tree])]
    while stack:
        node, chain = stack.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ImportFrom) and child.level:
                yield child, chain + [child]
            stack.append((child, chain + [child]))


def _check(package: list[str], node: ast.ImportFrom, overrides: dict):
    """(kind, detail) per problem; kind in above_top / no_module / no_name / inconclusive."""
    if node.level - 1 >= len(package):
        return [("above_top", "")]
    base = package[: len(package) - (node.level - 1)]
    target = base + (node.module.split(".") if node.module else [])
    if not _exists(target):
        return [("no_module", ".".join(target))]
    file = _module_file(target)
    tree = _parse(file, overrides) if file else None
    names, opaque = _top_level(tree) if tree else (set(), file is not None)
    out = []
    for alias in node.names:
        if alias.name == "*" or alias.name in names or _exists(target + [alias.name]):
            continue
        out.append(("inconclusive" if opaque else "no_name", alias.name))
    return out


def scan(files, overrides: dict | None = None) -> list[tuple[str, str, str, str, str]]:
    """Hits as (path, import text, kind, detail, where), sorted."""
    overrides = overrides or {}
    hits = []
    for path in files:
        tree = _parse(path, overrides)
        if tree is None:
            continue  # test_wo_gcode_comment_1 lists unparseable files
        rel = path.relative_to(API).with_suffix("").parts
        package = list(rel[:-1]) if rel[-1] != "__init__" else list(rel[:-1])
        for node, chain in _walk(tree):
            for kind, detail in _check(package, node, overrides):
                hits.append((path.relative_to(REPO).as_posix(), ast.unparse(node), kind, detail, _where(chain)))
    return sorted(hits)


def app_files():
    return sorted(APP.rglob("*.py"))
