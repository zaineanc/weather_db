"""
06_load_to_ssms.py - Bronze-first ETL load into SQL Server.

Flow:
  1. Bulk-load cleaned CSVs into the bronze schema (all columns preserved),
     skipping any rows already present in bronze (see _bronze_load key_cols).
  2. Call stored procedures to upsert from bronze into the analytics (weather) schema.
     Deduplication there is a second, independent safety net via WHERE NOT EXISTS.

Run sql/01_create_bronze_tables.sql, sql/02_create_analytics_tables.sql, and
sql/03_create_stored_procedures.sql in SSMS before the first run of this script.

Monthly incremental runs are safe: source CSVs are re-derived from the full
raw history each run (scripts 04/05), but _bronze_load filters out rows that
already exist in bronze before inserting, so re-running never duplicates data.
"""

import hashlib  # must be imported before pyodbc to avoid SSL init crash on first run (Windows/ODBC Driver 18)
import logging
import urllib
from datetime import datetime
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

log.info("ETL complete - CreatedBy tag: %s", CREATED_BY)
