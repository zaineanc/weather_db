"""
Production database checks - READ-ONLY, opt-in (run with --db, office network).

Every query is a plain SELECT, passes through _support.assert_read_only before
it is sent, and runs inside a transaction that is rolled back at the end.
Results are small (counts, or one row per station / mapped well).

Reads: dbo._PbC_WellHierarchy, bronze.weather_observations,
       weather.FACT_WEATHER_OBSERVATIONS, weather.DIM_STATION_ASSET_MAP,
       weather.VW_FACT_WEATHER_DAILY
"""

import datetime
import importlib
import sys
import urllib.parse
import warnings

import pandas as pd
import pytest

from _support import CLEANED, DataWarning, assert_read_only

pytestmark = pytest.mark.db

MAX_AGE_DAYS = 45


@pytest.fixture(scope="module")
def query():
    import hashlib  # noqa: F401  must be imported before pyodbc (see scripts/06)
    from sqlalchemy import create_engine, text

    conn_string = importlib.import_module("config").CONN_STRING
    sys.modules.pop("config", None)          # keep the password module out of later tests

    engine = create_engine(f"mssql+pyodbc:///?odbc_connect={urllib.parse.quote_plus(conn_string)}")
    conn = engine.connect()

    def run(sql):
        assert_read_only(sql)
        return pd.read_sql(text(sql), conn)

    yield run
    conn.rollback()
    conn.close()
    engine.dispose()


def _count(query, sql):
    return int(query(sql).iloc[0, 0])


def test_well_ids_are_unique_in_wellhierarchy(query):
    """Duplicates would fan out the view's join and inflate HOURS_OBSERVED."""
    n = _count(query, """
        SELECT COUNT(*) FROM (
            SELECT well_id FROM dbo._PbC_WellHierarchy
            WHERE IsDeleted IS NULL OR IsDeleted = 0
            GROUP BY well_id HAVING COUNT(*) > 1
        ) d""")
    assert n == 0, f"{n} well_ids appear more than once in dbo._PbC_WellHierarchy"


def test_fact_has_one_row_per_station_hour(query):
    n = _count(query, """
        SELECT COUNT(*) FROM (
            SELECT STATION_ID, OBSERVATION_TIMESTAMP FROM weather.FACT_WEATHER_OBSERVATIONS
            GROUP BY STATION_ID, OBSERVATION_TIMESTAMP HAVING COUNT(*) > 1
        ) d""")
    assert n == 0


def test_bronze_has_no_duplicate_observations(query):
    n = _count(query, """
        SELECT COUNT(*) FROM (
            SELECT STATION_ID, OBSERVATION_TIMESTAMP FROM bronze.weather_observations
            WHERE IsDeleted = 0
            GROUP BY STATION_ID, OBSERVATION_TIMESTAMP HAVING COUNT(*) > 1
        ) d""")
    assert n == 0


def test_fact_holds_every_bronze_hour_for_mapped_stations(query):
    """A mismatch means usp_transform_observations didn't finish (e.g. a stopped run)."""
    row = query("""
        SELECT
            (SELECT COUNT(*) FROM weather.FACT_WEATHER_OBSERVATIONS) AS fact_rows,
            (SELECT COUNT(*) FROM (
                SELECT DISTINCT b.STATION_ID, b.OBSERVATION_TIMESTAMP
                FROM bronze.weather_observations b
                WHERE b.IsDeleted = 0 AND b.OBSERVATION_TIMESTAMP IS NOT NULL
                  AND EXISTS (SELECT 1 FROM weather.DIM_STATION_ASSET_MAP m
                              WHERE m.STATION_ID = b.STATION_ID)
            ) d) AS bronze_rows""").iloc[0]
    assert row["fact_rows"] == row["bronze_rows"], \
        f"FACT has {row['fact_rows']} rows, bronze has {row['bronze_rows']} - re-run the pipeline"


def test_db_asset_map_matches_local_csv(query):
    path = CLEANED / "station_asset_map.csv"
    if not path.exists():
        pytest.skip("local station_asset_map.csv not found")
    local = pd.read_csv(path, dtype={"WELL_LOCATION": str, "STATION_ID": str})
    db = query("SELECT CC_NUM, STATION_ID FROM weather.DIM_STATION_ASSET_MAP WHERE IsDeleted = 0")
    local_map = dict(zip(local["WELL_LOCATION"], local["STATION_ID"]))
    db_map = dict(zip(db["CC_NUM"].astype(str), db["STATION_ID"].astype(str)))
    assert set(local_map) - set(db_map) == set(), "wells in the CSV but not in the database"
    differs = {w: (db_map[w], s) for w, s in local_map.items() if w in db_map and db_map[w] != s}
    assert not differs, f"database station differs from CSV for {len(differs)} wells: {list(differs.items())[:5]}"
    extra = set(db_map) - set(local_map)
    if extra:
        warnings.warn(f"{len(extra)} wells in the database are no longer in the CSV "
                      f"(retired wells stay mapped): {sorted(extra)[:5]}", DataWarning)


def test_mapped_wells_still_exist(query):
    n = _count(query, """
        SELECT COUNT(*) FROM weather.DIM_STATION_ASSET_MAP m
        WHERE m.IsDeleted = 0
          AND NOT EXISTS (SELECT 1 FROM dbo._PbC_WellHierarchy wh
                          WHERE wh.well_id = m.CC_NUM
                            AND (wh.IsDeleted IS NULL OR wh.IsDeleted = 0))""")
    if n:
        warnings.warn(f"{n} mapped wells are deleted or missing in dbo._PbC_WellHierarchy", DataWarning)


def test_dashboard_data_is_current(query):
    latest = query("""
        SELECT STATION_ID, MAX(OBSERVATION_TIMESTAMP) AS latest
        FROM weather.FACT_WEATHER_OBSERVATIONS GROUP BY STATION_ID""")
    cutoff = pd.Timestamp(datetime.date.today() - datetime.timedelta(days=MAX_AGE_DAYS))
    stale = latest[pd.to_datetime(latest["latest"]) < cutoff]
    assert stale.empty, f"no new data in {MAX_AGE_DAYS} days: {stale.to_dict('records')}"


def test_view_has_one_row_per_well_day(query):
    """Slowest check - the view aggregates the whole fact table."""
    n = _count(query, """
        SELECT COUNT(*) FROM (
            SELECT CC_NUM, DATE_KEY FROM weather.VW_FACT_WEATHER_DAILY
            GROUP BY CC_NUM, DATE_KEY HAVING COUNT(*) > 1
        ) d""")
    assert n == 0, f"{n} well-days appear more than once in the Power BI view"
