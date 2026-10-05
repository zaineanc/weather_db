"""
Shared paths and helpers for the tests. Nothing in here touches the database.

Scripts 01 and 06 connect to production as soon as they are imported, and
02/03/05 do their work at module level, so tests never import a pipeline
script directly. load_definitions() executes only the functions and constants
a test asks for, and refuses anything that could reach the database.
"""

import ast
import math
import re
import sys
from pathlib import Path

ROOT    = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
CONTROL = ROOT / "control"
SQL_DIR = ROOT / "sql"
TESTS   = ROOT / "tests"
CLEANED = ROOT / "data" / "cleaned"
RAW_OBS = ROOT / "data" / "raw" / "observations"
LOG_DIR = ROOT / "logs"

SCRIPT = {
    "01": SCRIPTS / "01_extract_wells_from_db.py",
    "02": SCRIPTS / "02_clean_stations.py",
    "03": SCRIPTS / "03_proximity_match.py",
    "04": SCRIPTS / "04_download_observations.py",
    "05": SCRIPTS / "05_clean_observations.py",
    "06": SCRIPTS / "06_load_to_ssms.py",
}

# Lets tests import main and the control package from the project root
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class DataWarning(UserWarning):
    """Something worth a look that isn't necessarily broken (shown in the pytest summary)."""


# Loading pieces of scripts without running them

_SAFE_IMPORTS = {"math", "re", "datetime", "pathlib", "requests", "pandas"}
_DB_WORDS     = re.compile(r"\b(config|CONN_STRING|create_engine|pyodbc|sqlalchemy)\b")


def load_definitions(path: Path, *names: str) -> dict:
    """Execute only the named top-level functions/constants of a script (plus its
    harmless imports) and return the resulting namespace."""
    tree   = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    wanted = set(names)
    body   = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            if all(a.name.split(".")[0] in _SAFE_IMPORTS for a in node.names):
                body.append(node)
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] in _SAFE_IMPORTS:
                body.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in wanted:
            body.append(node)
        elif isinstance(node, ast.Assign):
            if {t.id for t in node.targets if isinstance(t, ast.Name)} & wanted:
                body.append(node)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id in wanted:
                body.append(node)

    module = ast.Module(body=body, type_ignores=[])
    if _DB_WORDS.search(ast.unparse(module)):
        raise RuntimeError(f"refusing to load {path.name}: the requested code references the database")

    namespace = {"__name__": f"_defs_{path.stem}", "__file__": str(path)}
    exec(compile(module, str(path), "exec"), namespace)
    missing = wanted - namespace.keys()
    if missing:
        raise LookupError(f"{path.name} no longer defines {sorted(missing)}")
    return namespace


def calls_to(path: Path, func_name: str) -> list:
    """Every call to func_name(...) in a script, found by parsing - nothing is run."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", getattr(node.func, "attr", None)) == func_name
    ]


def appended_dict_keys(path: Path, list_name: str) -> list:
    """Keys of the dict literal passed to <list_name>.append({...}) in a script."""
    for node in calls_to(path, "append"):
        target = node.func.value if isinstance(node.func, ast.Attribute) else None
        if isinstance(target, ast.Name) and target.id == list_name and node.args \
                and isinstance(node.args[0], ast.Dict):
            return [k.value for k in node.args[0].keys]
    raise LookupError(f"no {list_name}.append({{...}}) in {path.name}")


# SQL helpers

def bronze_schema() -> dict:
    """{table: {column: (type, length)}} parsed from sql/01_create_bronze_tables.sql."""
    text = (SQL_DIR / "01_create_bronze_tables.sql").read_text(encoding="utf-8", errors="replace")
    tables = {}
    for name, body in re.findall(r"CREATE TABLE bronze\.(\w+)\s*\((.*?)\n\s*\);", text, re.S):
        columns = {}
        for m in re.finditer(
            r"^\s*(\w+)\s+(N?VARCHAR|FLOAT|INT|DATETIME|BIT|UNIQUEIDENTIFIER)(?:\((\d+)\))?",
            body, re.M,
        ):
            columns[m.group(1)] = (m.group(2), int(m.group(3)) if m.group(3) else None)
        tables[name] = columns
    return tables


def strip_sql_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    return re.sub(r"--[^\n]*", " ", sql)


_WRITE_WORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|TRUNCATE|DROP|ALTER|CREATE|EXEC|EXECUTE|INTO|GRANT|"
    r"REVOKE|DENY|BACKUP|RESTORE|DBCC|SET|BEGIN|COMMIT|DECLARE|OPENROWSET|OPENQUERY)\b",
    re.I,
)


def assert_read_only(sql: str) -> None:
    """Raise unless sql is a single plain SELECT (optionally starting with WITH)."""
    body = strip_sql_comments(sql).strip().rstrip(";")
    if not re.match(r"(SELECT|WITH)\b", body, re.I):
        raise ValueError(f"not a SELECT: {sql.strip()[:60]!r}")
    word = _WRITE_WORDS.search(body)
    if word:
        raise ValueError(f"write keyword {word.group(0)!r} in read-only query")
    if ";" in body:
        raise ValueError("more than one statement in read-only query")


# Geography

def haversine_km(lat1, lon1, lat2, lon2) -> float:
    """Independent copy of 03's distance formula, so 03's own version can be checked against it."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin(math.radians(lat2 - lat1) / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
