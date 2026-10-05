"""
Production-safety guards. These parse files only - nothing is executed.

They fail if database access spreads beyond the scripts that are meant to
have it, if a "read-only" SQL file gains a write, or if config.py stops being
gitignored.
"""

import ast
import shutil
import subprocess

import pytest

from _support import CONTROL, ROOT, SCRIPT, SQL_DIR, TESTS, assert_read_only, strip_sql_comments

DB_MODULES = {"config", "pyodbc", "sqlalchemy"}

# The only Python files allowed to reach the database
DB_ACCESS_ALLOWED = {SCRIPT["01"], SCRIPT["06"], TESTS / "test_db_readonly.py"}


def _python_files():
    """Code files to scan. config.example.py only defines the template's CONN_STRING."""
    files = [*ROOT.glob("*.py"), *(ROOT / "scripts").glob("*.py"), *CONTROL.glob("*.py"),
             *TESTS.glob("*.py")]
    return [f for f in files if f.name not in ("config.py", "config.example.py")]


def _db_references(path):
    """Names of DB modules imported, or CONN_STRING used, anywhere in the file."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names} & DB_MODULES
        elif isinstance(node, ast.ImportFrom) and node.module:
            found |= {node.module.split(".")[0]} & DB_MODULES
        elif isinstance(node, ast.Name) and node.id == "CONN_STRING":
            found.add("CONN_STRING")
        elif isinstance(node, ast.Attribute) and node.attr == "CONN_STRING":
            found.add("CONN_STRING")
    return found


def test_only_known_files_can_reach_the_database():
    offenders = {
        str(p.relative_to(ROOT)): sorted(refs)
        for p in _python_files()
        if p not in DB_ACCESS_ALLOWED and (refs := _db_references(p))
    }
    assert not offenders, f"unexpected database access: {offenders}"


def test_pipeline_control_and_main_never_touch_the_database():
    for path in (ROOT / "main.py", CONTROL / "pipeline_control.py", CONTROL / "schedule_setup.py"):
        assert not _db_references(path), path.name


@pytest.mark.parametrize(
    "sql_file",
    sorted([*SQL_DIR.glob("test_queries_*.sql"), *SQL_DIR.glob("verify_*.sql")]),
    ids=lambda p: p.name,
)
def test_read_only_sql_files_contain_only_selects(sql_file):
    """CLAUDE.md treats these files as safe reads - keep them that way."""
    batches = strip_sql_comments(sql_file.read_text(encoding="utf-8", errors="replace"))
    statements = [s for s in batches.replace("\nGO", ";").split(";") if s.strip()]
    assert statements, f"{sql_file.name} has no statements"
    for statement in statements:
        assert_read_only(statement)


@pytest.mark.parametrize("sql", [
    "SELECT 1",
    "  select a from b -- trailing comment",
    "WITH x AS (SELECT 1 AS a) SELECT a FROM x",
])
def test_read_only_guard_allows_selects(sql):
    assert_read_only(sql)


@pytest.mark.parametrize("sql", [
    "DELETE FROM weather.FACT_WEATHER_OBSERVATIONS",
    "SELECT * INTO #tmp FROM bronze.weather_station",
    "SELECT 1; DROP TABLE bronze.weather_station",
    "EXEC weather.usp_transform_observations",
    "UPDATE bronze.station_asset_map SET IsDeleted = 1",
    "WITH x AS (SELECT 1 AS a) DELETE FROM x",
    "TRUNCATE TABLE weather.DIM_STATION_ASSET_MAP",
])
def test_read_only_guard_rejects_writes(sql):
    with pytest.raises(ValueError):
        assert_read_only(sql)


def test_config_template_has_no_credentials():
    """config.example.py is committed, so its login fields must stay blank."""
    tree = ast.parse((ROOT / "config.example.py").read_text(encoding="utf-8"))
    values = {node.targets[0].id: node.value for node in tree.body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
    for name in ("USERNAME", "PASSWORD"):
        assert isinstance(values[name], ast.Constant) and values[name].value == "", \
            f"config.example.py has a value in {name} - remove it before committing"
    assert "CONN_STRING" in values


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_config_py_is_gitignored_and_untracked():
    ignored = subprocess.run(["git", "check-ignore", "-q", "config.py"], cwd=ROOT)
    tracked = subprocess.run(["git", "ls-files", "config.py"], cwd=ROOT,
                             capture_output=True, text=True)
    assert ignored.returncode == 0, "config.py (database password) is not gitignored"
    assert tracked.stdout.strip() == "", "config.py is tracked by git"
