"""
Static integrity checks: every file compiles, the .bat files call the right
scripts, and the columns the scripts produce match the bronze tables they are
loaded into. Mismatches here are what make an unattended monthly run fail at
06 (to_sql rejects unknown columns). Scripts are parsed, never run.
"""

import ast
import re

import pandas as pd
import pytest

from _support import (CONTROL, ROOT, SCRIPT, SCRIPTS, SQL_DIR, TESTS, appended_dict_keys,
                      assert_read_only, bronze_schema, calls_to, load_definitions)

PY_FILES = sorted([*ROOT.glob("*.py"), *SCRIPTS.glob("*.py"), *CONTROL.glob("*.py"),
                   *TESTS.glob("*.py")])
PY_FILES = [p for p in PY_FILES if p.name != "config.py"]

DERIVED_05_COLUMNS = {"OBSERVATION_HOUR", "DATE_KEY", "DATA_QUALITY_FLAG", "SOURCE"}


@pytest.mark.parametrize("path", PY_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_python_file_compiles(path):
    compile(path.read_text(encoding="utf-8"), str(path), "exec")


# Batch files

def _run_steps(bat_text):
    return re.findall(r"^CALL :run_step (\S+)", bat_text, re.M | re.I)


def test_run_monthly_runs_04_05_06_in_order():
    steps = _run_steps((ROOT / "run_monthly.bat").read_text())
    assert steps == ["04_download_observations.py", "05_clean_observations.py", "06_load_to_ssms.py"]
    for step in steps:
        assert (SCRIPTS / step).exists(), f"run_monthly.bat calls missing script {step}"


def test_run_monthly_stops_after_each_failed_step():
    lines = [l.strip() for l in (ROOT / "run_monthly.bat").read_text().splitlines()]
    for i, line in enumerate(lines):
        if line.upper().startswith("CALL :RUN_STEP"):
            assert lines[i + 1].upper() == "IF %ERRORLEVEL% NEQ 0 EXIT /B 1", \
                f"no stop-on-failure after: {line}"


def test_run_now_wraps_run_monthly():
    text = (ROOT / "run_now.bat").read_text()
    assert re.search(r'CALL\s+"%~dp0run_monthly\.bat"', text, re.I)


def test_pipeline_control_runs_point_at_existing_bat_files():
    from control import pipeline_control
    for label, bat in pipeline_control.RUNS.values():
        assert bat.exists(), f"{label}: {bat} missing"


def test_control_modules_resolve_the_project_root():
    """control/ is one level down - every path must still point at the project folder."""
    from control import pipeline_control, schedule_setup
    assert pipeline_control.PROJECT_DIR == ROOT
    assert schedule_setup.PROJECT_DIR == ROOT
    assert pipeline_control.LOG_DIR == ROOT / "logs"
    assert schedule_setup.BAT == ROOT / "run_monthly.bat" and schedule_setup.BAT.exists()
    assert {bat for _, bat in pipeline_control.RUNS.values()} == {ROOT / "run_monthly.bat",
                                                                  ROOT / "run_now.bat"}


@pytest.mark.parametrize("command", [
    ["main.py", "--help"],
    [r"control\pipeline_control.py", "--help"],
    [r"control\schedule_setup.py", "--help"],
    [r"control\schedule_setup.py", "--dry-run"],      # prints the task XML, changes nothing
], ids=lambda c: " ".join(c))
def test_entry_points_start_from_the_project_folder(command):
    import subprocess
    import sys
    result = subprocess.run([sys.executable, *command], cwd=ROOT, capture_output=True, text=True,
                            stdin=subprocess.DEVNULL, timeout=60)
    assert result.returncode == 0, result.stderr
    if "--dry-run" in command:
        assert f'/c "{ROOT / "run_monthly.bat"}"' in result.stdout


def test_main_delegates_to_pipeline_control():
    import main
    from control import pipeline_control
    assert main.main is pipeline_control.main


# Columns produced by the scripts vs the bronze tables

def test_05_output_columns_exist_in_bronze_observations():
    rename = load_definitions(SCRIPT["05"], "RENAME")["RENAME"]
    produced = set(rename.values()) | DERIVED_05_COLUMNS
    missing = produced - bronze_schema()["weather_observations"].keys()
    assert not missing, f"05 produces columns bronze.weather_observations lacks: {missing}"


def test_05_rename_targets_are_unique():
    rename = load_definitions(SCRIPT["05"], "RENAME")["RENAME"]
    assert len(set(rename.values())) == len(rename)


def test_02_output_columns_exist_in_bronze_weather_station():
    keep = load_definitions(SCRIPT["02"], "KEEP")["KEEP"]
    missing = set(keep) - bronze_schema()["weather_station"].keys()
    assert not missing, f"02 produces columns bronze.weather_station lacks: {missing}"


def test_03_map_columns_exist_in_bronze_station_asset_map():
    keys = appended_dict_keys(SCRIPT["03"], "rows")
    missing = set(keys) - bronze_schema()["station_asset_map"].keys()
    assert not missing, f"03 produces columns bronze.station_asset_map lacks: {missing}"


def test_06_dedup_keys_exist_in_bronze():
    schema = bronze_schema()
    checked = 0
    for call in calls_to(SCRIPT["06"], "_bronze_load"):
        table = call.args[1].value
        assert table in schema, f"06 loads unknown table bronze.{table}"
        for kw in call.keywords:
            if kw.arg == "key_cols" and isinstance(kw.value, ast.List):
                cols = {e.value for e in kw.value.elts}
                assert cols <= schema[table].keys(), f"bronze.{table} lacks key columns {cols}"
                checked += 1
    assert checked, "found no literal key_cols in 06 - has _bronze_load changed?"


def _06_read_csv_kwargs(path_name):
    """The keyword arguments 06 passes to pd.read_csv(<path_name>, ...), evaluated from its source."""
    for call in calls_to(SCRIPT["06"], "read_csv"):
        if call.args and getattr(call.args[0], "id", None) == path_name:
            return {kw.arg: eval(compile(ast.Expression(kw.value), "06", "eval"), {"str": str})
                    for kw in call.keywords}
    raise LookupError(f"06 no longer reads {path_name}")


@pytest.mark.xfail(strict=True, reason="known bug: 06 reads 05's DATA_QUALITY_FLAG 'NULL' as missing, "
                                       "so bronze/FACT store SQL NULL and the view's HOURS_NULL is "
                                       "always 0. Remove this marker once fixed.")
def test_06_keeps_the_quality_flag_05_writes(tmp_path):
    csv = tmp_path / "fact.csv"
    pd.DataFrame({
        "STATION_ID":            ["4012403", "4012403"],
        "OBSERVATION_TIMESTAMP": ["2024-01-01 00:00", "2024-01-01 01:00"],
        "TEMPERATURE_C":         [-1.0, None],
        "DATA_QUALITY_FLAG":     ["OBSERVED", "NULL"],
    }).to_csv(csv, index=False)
    loaded = pd.read_csv(csv, **_06_read_csv_kwargs("FACT_PATH"))
    assert list(loaded["DATA_QUALITY_FLAG"]) == ["OBSERVED", "NULL"]


def test_06_stored_procedures_are_defined_in_sql():
    sp_sql = (SQL_DIR / "03_create_stored_procedures.sql").read_text(encoding="utf-8")
    called = [c.args[0].value for c in calls_to(SCRIPT["06"], "_call_sp")]
    assert called == ["usp_transform_stations", "usp_transform_asset_map",
                      "usp_transform_observations"], "SP order changed - asset map must precede observations"
    for sp in called:
        assert re.search(rf"CREATE PROCEDURE weather\.{sp}\b", sp_sql), f"{sp} not in sql/03"


# 06 post-load summary

def _06_summary():
    return load_definitions(SCRIPT["06"], "SUMMARY_TABLES", "COUNT_SQL", "CHECK_SQL", "table_changes")


def test_06_summary_queries_are_read_only():
    defs = _06_summary()
    for table in defs["SUMMARY_TABLES"]:
        assert_read_only(defs["COUNT_SQL"].format(table=table))
    for sql in defs["CHECK_SQL"].values():
        assert_read_only(sql)


def test_06_summary_counts_tables_that_have_createdby():
    ddl = "\n".join((SQL_DIR / f).read_text(encoding="utf-8")
                    for f in ("01_create_bronze_tables.sql", "02_create_analytics_tables.sql"))
    for table in _06_summary()["SUMMARY_TABLES"]:
        body = re.search(rf"CREATE TABLE {re.escape(table)}\s*\((.*?)\n\);", ddl, re.S | re.I)
        assert body, f"06 summarises {table}, which sql/01-02 don't create"
        assert re.search(r"^\s*CreatedBy\b", body.group(1), re.M), f"{table} has no CreatedBy column"


def test_06_summary_counts_added_and_deleted_rows():
    table_changes = _06_summary()["table_changes"]
    before = {"bronze.x": (100, 0), "weather.FACT": (500, 20)}   # 20 tagged by an earlier run today
    after  = {"bronze.x": (130, 30), "weather.FACT": (510, 50)}  # +30 new, so 20 were deleted
    assert table_changes(before, after) == {"bronze.x": (30, 0, 130), "weather.FACT": (30, 20, 510)}


def test_06_counts_before_loading_and_summarises_after_the_procedures():
    """Only top-level statements count - calls inside function bodies run whenever they're called."""
    tree = ast.parse(SCRIPT["06"].read_text(encoding="utf-8"))
    order = [
        node.func.id
        for stmt in tree.body if not isinstance(stmt, (ast.FunctionDef, ast.Import, ast.ImportFrom))
        for node in ast.walk(stmt)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id in {"_snapshot", "_bronze_load", "_call_sp", "_post_load_summary"}
    ]
    assert order.index("_snapshot") < order.index("_bronze_load"), "06 must count rows before the bronze load"
    last_sp = len(order) - 1 - order[::-1].index("_call_sp")
    assert order.index("_post_load_summary") > last_sp, "06 must summarise after the last stored procedure"


# Constants that have to agree across scripts

def test_every_province_02_keeps_can_be_downloaded_by_04():
    provinces = load_definitions(SCRIPT["02"], "PROVINCES")["PROVINCES"]
    prov_map  = load_definitions(SCRIPT["04"], "PROVINCE_MAP")["PROVINCE_MAP"]
    assert set(provinces) <= prov_map.keys(), "04 would silently skip stations in these provinces"


def test_03_and_04_agree_on_province_codes():
    p03 = load_definitions(SCRIPT["03"], "PROVINCE_MAP")["PROVINCE_MAP"]
    p04 = load_definitions(SCRIPT["04"], "PROVINCE_MAP")["PROVINCE_MAP"]
    for name, code in p03.items():
        assert p04.get(name) == code


def test_03_validates_the_same_url_04_downloads():
    url03 = load_definitions(SCRIPT["03"], "DATAMART_URL")["DATAMART_URL"]
    url04 = load_definitions(SCRIPT["04"], "BASE_URL")["BASE_URL"]
    assert url03.format(prov="SK", climate_id="4012403") == \
        url04.format(prov="SK", climate_id="4012403", year=2023)


def test_02_and_04_start_in_the_same_year():
    hly_start  = load_definitions(SCRIPT["02"], "HLY_START")["HLY_START"]
    start_year = load_definitions(SCRIPT["04"], "START_YEAR")["START_YEAR"]
    assert hly_start == start_year
