"""
06_load_to_ssms.py - Bronze-first ETL load into SQL Server.

Flow:
  1. Bulk-load cleaned CSVs into the bronze schema (all columns preserved),
     skipping any rows already present in bronze (see _bronze_load key_cols).
  2. Call stored procedures to upsert from bronze into the analytics (weather) schema.
     Deduplication there is a second, independent safety net via WHERE NOT EXISTS.
  3. Log a post-load summary: rows added/deleted per table this run, plus
     read-only consistency checks. It only warns; it never fails the run.

Run sql/01_create_bronze_tables.sql, sql/02_create_analytics_tables.sql, and
sql/03_create_stored_procedures.sql in SSMS before the first run of this script.

Monthly incremental runs are safe: source CSVs are re-derived from the full
raw history each run (scripts 04/05), but _bronze_load filters out rows that
already exist in bronze before inserting, so re-running never duplicates data.
"""

import hashlib  # must be imported before pyodbc to avoid SSL init crash on first run (Windows/ODBC Driver 18)
import logging
import urllib
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CONN_STRING

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

DIM_PATH  = Path("data/cleaned/dim_weather_station.csv")
FACT_PATH = Path("data/cleaned/fact_weather_observations.csv")
MAP_PATH  = Path("data/cleaned/station_asset_map.csv")

# CreatedBy tag written into every row loaded this run
CREATED_BY = f"PyScript{datetime.now().strftime('%Y%m%d')}"

# Post-load summary. Every query here is a plain SELECT
# (tests/test_script_integrity.py checks that).
SUMMARY_TABLES = [
    "bronze.weather_station",
    "bronze.weather_observations",
    "bronze.station_asset_map",
    "weather.DIM_WEATHER_STATION",
    "weather.DIM_STATION_ASSET_MAP",
    "weather.FACT_WEATHER_OBSERVATIONS",
]
COUNT_SQL = (
    "SELECT COUNT(*) AS total, "
    "COALESCE(SUM(CASE WHEN CreatedBy = :tag THEN 1 ELSE 0 END), 0) AS tagged "
    "FROM {table}"
)
STALE_DAYS = 45
CHECK_SQL = {
    # Same comparison as tests/test_db_readonly.py: FACT should hold every bronze
    # hour for mapped stations once usp_transform_observations has finished.
    "fact_vs_bronze": """
        SELECT
            (SELECT COUNT(*) FROM weather.FACT_WEATHER_OBSERVATIONS) AS fact_rows,
            (SELECT COUNT(*) FROM (
                SELECT DISTINCT b.STATION_ID, b.OBSERVATION_TIMESTAMP
                FROM bronze.weather_observations b
                WHERE b.IsDeleted = 0 AND b.OBSERVATION_TIMESTAMP IS NOT NULL
                  AND EXISTS (SELECT 1 FROM weather.DIM_STATION_ASSET_MAP m
                              WHERE m.STATION_ID = b.STATION_ID)
            ) d) AS bronze_rows""",
    # Mapped stations with no reading newer than :cutoff (or none at all)
    "stale_stations": """
        SELECT m.STATION_ID, MAX(f.OBSERVATION_TIMESTAMP) AS latest
        FROM (SELECT DISTINCT STATION_ID FROM weather.DIM_STATION_ASSET_MAP
              WHERE IsDeleted = 0) m
        LEFT JOIN weather.FACT_WEATHER_OBSERVATIONS f ON f.STATION_ID = m.STATION_ID
        GROUP BY m.STATION_ID
        HAVING MAX(f.OBSERVATION_TIMESTAMP) IS NULL
            OR MAX(f.OBSERVATION_TIMESTAMP) < :cutoff
        ORDER BY m.STATION_ID""",
    "bronze_duplicates": """
        SELECT COUNT(*) FROM (
            SELECT STATION_ID, OBSERVATION_TIMESTAMP FROM bronze.weather_observations
            WHERE IsDeleted = 0
            GROUP BY STATION_ID, OBSERVATION_TIMESTAMP HAVING COUNT(*) > 1
        ) d""",
}

params = urllib.parse.quote_plus(CONN_STRING)
engine = create_engine(
    f"mssql+pyodbc:///?odbc_connect={params}",
    fast_executemany=True,
)


def _existing_rows(table: str, key_cols: list) -> pd.DataFrame:
    cols = ", ".join(key_cols)
    query = f"SELECT DISTINCT {cols} FROM bronze.{table} WHERE IsDeleted = 0"
    return pd.read_sql(text(query), engine)


def _bronze_load(df: pd.DataFrame, table: str, chunksize: int, key_cols: list) -> None:
    df = df.copy()

    existing = _existing_rows(table, key_cols)
    before = len(df)
    if not existing.empty:
        df = df.merge(existing, on=key_cols, how="left", indicator=True)
        df = df[df["_merge"] == "left_only"].drop(columns="_merge")
    skipped = before - len(df)
    if skipped:
        log.info("Bronze %-35s  skipped %d rows already in bronze", f"bronze.{table}", skipped)

    if df.empty:
        log.info("Bronze %-35s  no new rows to load", f"bronze.{table}")
        return

    df["CreatedBy"] = CREATED_BY
    df.to_sql(
        name=table,
        con=engine,
        schema="bronze",
        if_exists="append",
        index=False,
        chunksize=chunksize,
    )
    log.info("Bronze %-35s  %d rows loaded", f"bronze.{table}", len(df))


def _call_sp(sp_name: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(f"EXEC weather.{sp_name} @CreatedBy = :created_by"),
            {"created_by": CREATED_BY},
        )
    log.info("Stored procedure  weather.%s  completed", sp_name)


def table_changes(before: dict, after: dict) -> dict:
    """{table: (added, deleted, total)} from two {table: (total, tagged)} snapshots.

    Rows tagged CREATED_BY after the run minus before = added by this run (so a
    second run on the same day isn't double-counted). Anything missing from
    before + added was deleted - the stored procedures hard-delete in weather.*.
    """
    changes = {}
    for table, (total_after, tagged_after) in after.items():
        total_before, tagged_before = before[table]
        added = tagged_after - tagged_before
        changes[table] = (added, total_before + added - total_after, total_after)
    return changes


def _snapshot() -> dict:
    """{table: (total rows, rows tagged CREATED_BY)} - read-only."""
    counts = {}
    with engine.connect() as conn:
        for table in SUMMARY_TABLES:
            row = conn.execute(text(COUNT_SQL.format(table=table)), {"tag": CREATED_BY}).one()
            counts[table] = (int(row.total), int(row.tagged))
    return counts


def _post_load_summary(before: dict) -> None:
    """Log what this run changed and flag anything that looks wrong. Read-only."""
    log.info("Post-load summary (rows tagged %s):", CREATED_BY)
    log.info("  %-36s %10s %10s %12s", "Table", "Added", "Deleted", "Total")
    for table, (added, deleted, total) in table_changes(before, _snapshot()).items():
        log.info("  %-36s %10d %10d %12d", table, added, deleted, total)
        if deleted and table.startswith("bronze."):
            log.warning("  %s lost %d rows during this run - bronze is append-only, find out why",
                        table, deleted)
        elif deleted:
            log.warning("  %s: %d rows hard-deleted by the stored procedures "
                        "(a well's station mapping changed) - they are gone from the dashboard",
                        table, deleted)

    cutoff = datetime.now() - timedelta(days=STALE_DAYS)
    with engine.connect() as conn:
        fact_rows, bronze_rows = conn.execute(text(CHECK_SQL["fact_vs_bronze"])).one()
        if fact_rows == bronze_rows:
            log.info("Check  FACT matches bronze for mapped stations (%d station-hours)", fact_rows)
        else:
            log.warning("Check  FACT has %d station-hours but bronze has %d for mapped stations - "
                        "usp_transform_observations may not have finished; re-run the pipeline",
                        fact_rows, bronze_rows)

        stale = conn.execute(text(CHECK_SQL["stale_stations"]), {"cutoff": cutoff}).all()
        if stale:
            log.warning("Check  %d mapped stations have no reading in the last %d days "
                        "(their wells show no recent weather on the dashboard):",
                        len(stale), STALE_DAYS)
            for station_id, latest in stale:
                log.warning("         %-12s latest reading: %s", station_id, latest or "none")
        else:
            log.info("Check  every mapped station has a reading in the last %d days", STALE_DAYS)

        dupes = conn.execute(text(CHECK_SQL["bronze_duplicates"])).scalar_one()
        if dupes:
            log.warning("Check  %d station-hours appear more than once in bronze.weather_observations "
                        "(two runs overlapping?)", dupes)
        else:
            log.info("Check  no duplicate station-hours in bronze.weather_observations")


# 0. Row counts before loading, for the post-load summary
try:
    counts_before = _snapshot()
except Exception as exc:
    log.warning("Post-load summary disabled - could not count rows before loading (%s)", exc)
    counts_before = None

# 1. Bronze load: weather stations
# Key = every business column, so unchanged station rows never re-load, but a
# genuine metadata change (e.g. ECCC extends HLY_LAST_YEAR) still lands as a new row.
if DIM_PATH.exists():
    stations = pd.read_csv(DIM_PATH, dtype={"STATION_ID": str})
    _bronze_load(stations, "weather_station", chunksize=500, key_cols=list(stations.columns))
else:
    log.warning("Station CSV not found - skipping bronze.weather_station load (%s)", DIM_PATH)

# 2. Bronze load: hourly observations
# Key = (STATION_ID, OBSERVATION_TIMESTAMP) - an hourly reading for a station is
# immutable once published, so this is the natural key for "already loaded".
if FACT_PATH.exists():
    obs = pd.read_csv(
        FACT_PATH,
        dtype={"STATION_ID": str},  # all-digit IDs would otherwise parse as int and break the bronze key merge
        parse_dates=["OBSERVATION_TIMESTAMP"],
        low_memory=False,
    )
    _bronze_load(obs, "weather_observations", chunksize=2000,
                 key_cols=["STATION_ID", "OBSERVATION_TIMESTAMP"])
else:
    log.warning("Observations CSV not found - skipping bronze.weather_observations load (%s)", FACT_PATH)

# 3. Bronze load: station-asset map
# Key = every business column, same reasoning as weather_station above.
if MAP_PATH.exists():
    asset_map = pd.read_csv(MAP_PATH, dtype={"WELL_LOCATION": str, "STATION_ID": str})
    _bronze_load(asset_map, "station_asset_map", chunksize=500, key_cols=list(asset_map.columns))
else:
    log.warning("Asset map CSV not found - skipping bronze.station_asset_map load (%s)", MAP_PATH)

# 4. Transform bronze → analytics via stored procedures
# Order matters: asset map must be current before observations are scoped against it
_call_sp("usp_transform_stations")
_call_sp("usp_transform_asset_map")
_call_sp("usp_transform_observations")

# 5. Post-load summary - only warns; the load is already committed by now
if counts_before is not None:
    try:
        _post_load_summary(counts_before)
    except Exception as exc:
        log.warning("Post-load summary failed (the load itself completed): %s", exc)

log.info("ETL complete - CreatedBy tag: %s", CREATED_BY)
