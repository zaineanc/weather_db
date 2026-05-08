"""
05_load_to_ssms.py — Load cleaned CSVs into SQL Server.

Load order matters: DIM_WEATHER_STATION first (parent), then
FACT_WEATHER_OBSERVATIONS (child with FK constraint).

Run the SQL in sql/create_tables.sql in SSMS before running this script.
"""

import pandas as pd
import urllib
from sqlalchemy import create_engine
from pathlib import Path

# Import credentials from config.py (never hardcode here)
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CONN_STRING

DIM_PATH  = Path("data/cleaned/dim_weather_station.csv")
FACT_PATH = Path("data/cleaned/fact_weather_observations.csv")

# ── Engine ────────────────────────────────────────────────────────────────────

params = urllib.parse.quote_plus(CONN_STRING)
engine = create_engine(
    f"mssql+pyodbc:///?odbc_connect={params}",
    fast_executemany=True,   # significant speed-up for bulk inserts
)

# ── Load DIM_WEATHER_STATION ──────────────────────────────────────────────────

stations = pd.read_csv(DIM_PATH)
stations.to_sql(
    name="DIM_WEATHER_STATION",
    con=engine,
    schema="weather",
    if_exists="append",
    index=False,
    chunksize=500,
)
print(f"Stations loaded : {len(stations):,}")

# ── Load FACT_WEATHER_OBSERVATIONS ────────────────────────────────────────────

obs = pd.read_csv(FACT_PATH, parse_dates=["OBSERVATION_TIMESTAMP"])
obs.to_sql(
    name="FACT_WEATHER_OBSERVATIONS",
    con=engine,
    schema="weather",
    if_exists="append",
    index=False,
    chunksize=2000,
)
print(f"Observations loaded : {len(obs):,}")
