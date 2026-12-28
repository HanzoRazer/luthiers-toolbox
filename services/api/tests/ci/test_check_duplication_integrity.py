"""F051: the duplication detector measures what it says it measures.

Until this fix the CI step scanned 0 files and printed ``OK: 0 clone groups``:
an earlier step created ``services/api/services/api`` and the detector took
that empty tree as its root. These tests are the audit's acceptance criteria
(WO-F051 section 6, criteria 1 to 9). Criterion 10, making the step blocking,
is a separate owner decision and is not asserted here.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app.ci import check_duplication as dup

API_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = API_ROOT.parents[1]
SUMMARY = re.compile(
    r"^root=(\S+) files=(\d+) parsed=(\d+) excluded=(\d+) unparseable=(\d+) groups=(\d+) threshold=(\d+)$", re.M
)

FUNC = '''def {name}(a, b):
    total = 0
    for i in range(a):
        if i % 2:
            total += i * b
        else:
            total -= i
    return total
'''


def _tree(tmp_path: Path) -> Path:
    """A minimal scan root with two files that share no block."""
    root = tmp_path / "root"
    (root / "app").mkdir(parents=True)
    (root / "app" / "__init__.py").write_text("")
    (root / "app" / "one.py").write_text(FUNC.format(name="one"))
    (root / "app" / "two.py").write_text("def two(x):\n" + "".join(f"    x += {i}\n" for i in range(8)) + "    return x\n")
    return root


def _run_main(capsys, *argv: str) -> tuple[int, str]:
    code = dup.main(list(argv))
    return code, capsys.readouterr().out


def _run_json(capsys, *argv: str) -> tuple[int, dict]:
    code, out = _run_main(capsys, "--json", *argv)
    return code, json.loads(out)


def _subprocess(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "RMOS_RUNS_DIR"}
    env["PYTHONPATH"] = str(API_ROOT)
    return subprocess.run([sys.executable, *args], cwd=str(cwd), env=env, capture_output=True, text=True, timeout=600)


def _json_after(marker: str, stdout: str) -> dict:
    return json.loads(stdout[stdout.index(marker) + len(marker):])


# 1 and 8: the root and the result do not depend on the working directory.
def test_real_tree_gives_the_same_result_from_any_working_directory(tmp_path):
    results = []
    for cwd in (REPO_ROOT, API_ROOT, tmp_path):
        proc = _subprocess(["-m", "app.ci.check_duplication", "--json", "--threshold", "100"], cwd)
        assert proc.returncode in (0, 1), proc.stdout + proc.stderr
        results.append(json.loads(proc.stdout))
    first = results[0]
    assert Path(first["root"]) == API_ROOT
    assert first["files"] > 1000, f"only {first['files']} files scanned"
    for other in results[1:]:
        assert (other["root"], other["files"], other["group_hashes"]) == (first["root"], first["files"], first["group_hashes"])


# 2: a nested services/api cannot redirect the scan (the F051 mechanism).
def test_nested_services_api_does_not_redirect_the_default_root(tmp_path):
    api = tmp_path / "services" / "api"
    (api / "app" / "ci").mkdir(parents=True)
    shutil.copy(API_ROOT / "app" / "ci" / "check_duplication.py", api / "app" / "ci" / "check_duplication.py")
    (api / "pyproject.toml").write_text("")
    (api / "app" / "one.py").write_text(FUNC.format(name="one"))
    (api / "app" / "copy.py").write_text(FUNC.format(name="one"))
    script = str(api / "app" / "ci" / "check_duplication.py")

    before = json.loads(_subprocess([script, "--json"], api).stdout)
    (api / "services" / "api" / "data" / "runs" / "rmos").mkdir(parents=True)
    after = json.loads(_subprocess([script, "--json"], api).stdout)

    assert Path(after["root"]) == api
    assert after["files"] == before["files"] == 3
    assert after["groups"] == before["groups"] == 1


# 3: a scan that saw nothing fails.
def test_zero_files_is_exit_2_not_ok(tmp_path, capsys):
    empty = tmp_path / "empty"
    (empty / "app").mkdir(parents=True)
    code, out = _run_main(capsys, "--root", str(empty))
    assert code == 2
    assert "FAIL: scanned 0 files" in out and "OK:" not in out

    code, data = _run_json(capsys, "--root", str(empty))
    assert code == 2 and "scanned 0 files" in data["error"] and data["passed"] is False


# A scan that found files but could read none of them measured nothing either.
@pytest.mark.parametrize("cap", [(), ("--max-unparseable", "2"), ("--max-unparseable", "99")])
def test_all_files_unparseable_is_exit_2_not_ok(tmp_path, capsys, cap):
    root = tmp_path / "bad"
    (root / "app").mkdir(parents=True)
    (root / "app" / "a.py").write_text("def a(:\n")
    (root / "app" / "b.py").write_text("class B(\n")

    code, out = _run_main(capsys, "--root", str(root), *cap)
    assert code == 2, out
    assert "FAIL: parsed 0 of 2 files" in out and "OK:" not in out
    assert "files=2 parsed=0 excluded=0 unparseable=2 groups=0" in out
    assert "scanned 0 files" not in out, "found-but-unparsed must not read as nothing-found"

    code, data = _run_json(capsys, "--root", str(root), *cap)
    assert code == 2 and data["passed"] is False
    assert "parsed 0 of 2 files" in data["error"]
    assert (data["files"], data["parsed"], data["unparseable"]) == (2, 0, ["app/a.py", "app/b.py"])


def test_all_unparseable_cli_exits_2(tmp_path):
    root = tmp_path / "bad"
    (root / "app").mkdir(parents=True)
    (root / "app" / "a.py").write_text("def a(:\n")
    for extra in ([], ["--json"]):
        proc = _subprocess(["-m", "app.ci.check_duplication", "--root", str(root), *extra], tmp_path)
        assert proc.returncode == 2, proc.stdout + proc.stderr
        assert "parsed 0 of 1 files" in proc.stdout and "OK:" not in proc.stdout


# Control: an empty or comment-only file is valid Python and counts as parsed.
def test_empty_and_comment_only_files_are_parsed_and_pass(tmp_path, capsys):
    root = tmp_path / "quiet"
    (root / "app").mkdir(parents=True)
    (root / "app" / "__init__.py").write_text("")
    (root / "app" / "notes.py").write_text("# nothing here yet\n")

    code, data = _run_json(capsys, "--root", str(root))
    assert code == 0 and data["passed"] is True
    assert (data["files"], data["parsed"], data["unparseable"], data["groups"]) == (2, 2, [], 0)


def test_root_without_app_package_is_exit_2(tmp_path, capsys):
    (tmp_path / "lonely.py").write_text(FUNC.format(name="lonely"))
    code, out = _run_main(capsys, "--root", str(tmp_path))
    assert code == 2
    assert "no app/ package" in out and "OK:" not in out


# 4: the effective root and counts are reported.
def test_root_and_counts_are_reported(tmp_path, capsys):
    root = _tree(tmp_path)
    code, out = _run_main(capsys, "--root", str(root), "--threshold", "7")
    match = SUMMARY.search(out)
    assert code == 0 and match, out
    assert Path(match.group(1)) == root.resolve()
    assert [int(g) for g in match.groups()[1:]] == [3, 3, 0, 0, 0, 7]

    code, data = _run_json(capsys, "--root", str(root))
    assert {"root", "files", "parsed", "excluded", "unparseable", "groups", "stats", "threshold", "passed"} <= set(data)
    assert (data["files"], data["parsed"], data["excluded"], data["unparseable"], data["groups"]) == (3, 3, 0, [], 0)


# 5 and 6: a planted duplicate is found; the same tree without it is clean.
def test_planted_duplicate_is_found_and_clean_control_passes(tmp_path, capsys):
    root = _tree(tmp_path)
    code, clean = _run_json(capsys, "--root", str(root), "--threshold", "0")
    assert code == 0 and clean["groups"] == 0

    (root / "app" / "planted_a.py").write_text(FUNC.format(name="planted"))
    (root / "app" / "planted_b.py").write_text(FUNC.format(name="planted"))
    code, planted = _run_json(capsys, "--root", str(root), "--threshold", "0")
    assert planted["groups"] == clean["groups"] + 1
    assert code == 1, "over the threshold must exit 1"
    files = {loc["file"] for loc in planted["duplicates"][0]["locations"]}
    assert files == {"app/planted_a.py", "app/planted_b.py"}


# Exclusion is by directory name, not by substring of the path.
def test_exclusion_matches_whole_directory_names(tmp_path, capsys):
    root = _tree(tmp_path)
    kept = ["app/pocket_program_builder.py", "app/build_tools/helper.py", "app/distance.py", "tests/test_build_sequence.py"]
    dropped = ["build/generated.py", "app/dist/bundle.py", ".venv/lib/thing.py", "venv/lib/site-packages/pkg.py", "app/__pycache__/x.py"]
    for rel in kept + dropped:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(FUNC.format(name="one"))

    code, data = _run_json(capsys, "--root", str(root), "--top", "50")
    assert data["files"] == 3 + len(kept)
    assert data["excluded"] == len(dropped)
    found = {loc["file"] for group in data["duplicates"] for loc in group["locations"]}
    assert found == set(kept) | {"app/one.py"}


def test_unparseable_files_are_listed_and_can_be_capped(tmp_path, capsys):
    root = _tree(tmp_path)
    (root / "app" / "broken.py").write_text("def broken(:\n")
    code, out = _run_main(capsys, "--root", str(root))
    assert code == 0 and "files=4 parsed=3 " in out and "unparseable=1" in out and "app/broken.py" in out

    code, out = _run_main(capsys, "--root", str(root), "--max-unparseable", "1")
    assert code == 0
    code, out = _run_main(capsys, "--root", str(root), "--max-unparseable", "0")
    assert code == 2 and "app/broken.py" in out and "OK:" not in out


# 7: importing the app first does not change what is scanned.
def test_importing_the_app_first_changes_nothing(tmp_path):
    marker = "@@DUP@@"
    runner = (
        "import sys\n"
        "{pre}"
        "from app.ci.check_duplication import main\n"
        f"sys.stdout.write('{marker}')\n"
        "raise SystemExit(main(['--json', '--threshold', '100']))\n"
    )
    cold_dir, warm_dir = tmp_path / "cold", tmp_path / "warm"
    cold_dir.mkdir(), warm_dir.mkdir()
    cold = _subprocess(["-c", runner.format(pre="")], cold_dir)
    warm = _subprocess(["-c", runner.format(pre="import app.main\n")], warm_dir)
    assert marker in cold.stdout and marker in warm.stdout, cold.stderr[-2000:] + warm.stderr[-2000:]
    a, b = _json_after(marker, cold.stdout), _json_after(marker, warm.stdout)
    assert (a["root"], a["files"], a["group_hashes"]) == (b["root"], b["files"], b["group_hashes"])
    assert a["files"] > 1000


# 9: the threshold is not changed by this fix.
def test_threshold_values_are_unchanged():
    workflow = (REPO_ROOT / ".github" / "workflows" / "technical_debt.yml").read_text(encoding="utf-8")
    assert "python -m app.ci.check_duplication --threshold 100" in workflow
    from app.ci import generate_debt_report

    assert generate_debt_report.DUPLICATION_THRESHOLD == "100"
    parser_default = dup.main.__code__.co_consts
    assert 50 in parser_default, "argparse --threshold default moved from 50"


def test_real_tree_is_within_the_ci_threshold():
    """The corrected count, so a rise past 100 is seen here and not only in an advisory step."""
    result = dup.scan(dup.default_root())
    assert result.root == API_ROOT
    assert result.files > 1000
    assert 0 < len(result.duplicates) <= 100, len(result.duplicates)
