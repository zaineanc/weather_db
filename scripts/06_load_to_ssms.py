"""
06_load_to_ssms.py — Load cleaned CSVs into SQL Server.

Load order matters: DIM_WEATHER_STATION first (parent), then
FACT_WEATHER_OBSERVATIONS (child with FK constraint), then
DIM_STATION_ASSET_MAP (references DIM_WEATHER_STATION).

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

DIM_PATH    = Path("data/cleaned/dim_weather_station.csv")
FACT_PATH   = Path("data/cleaned/fact_weather_observations.csv")
MAP_PATH    = Path("data/cleaned/station_asset_map.csv")

# Engine 

params = urllib.parse.quote_plus(CONN_STRING)
engine = create_engine(
    f"mssql+pyodbc:///?odbc_connect={params}",
    fast_executemany=True,   # significant speed-up for bulk inserts
)

# Load DIM_WEATHER_STATION 

stations = pd.read_csv(DIM_PATH).drop(columns=["COVERAGE_TIER"], errors="ignore")
stations.to_sql(
    name="DIM_WEATHER_STATION",
    con=engine,
    schema="weather",
    if_exists="append",
    index=False,
    chunksize=500,
)
print(f"Stations loaded : {len(stations):,}")

# Load FACT_WEATHER_OBSERVATIONS

OBS_COLS = [
    "STATION_ID", "DATE_KEY", "OBSERVATION_HOUR", "OBSERVATION_TIMESTAMP",
    "TEMPERATURE_C", "RELATIVE_HUMIDITY_PCT", "STATION_PRESSURE_KPA",
    "WIND_SPEED_KMH", "WIND_DIRECTION_DEG", "DATA_QUALITY_FLAG", "SOURCE",
]
obs = pd.read_csv(FACT_PATH, parse_dates=["OBSERVATION_TIMESTAMP"], low_memory=False)
obs = obs[[c for c in OBS_COLS if c in obs.columns]]
obs.to_sql(
    name="FACT_WEATHER_OBSERVATIONS",
    con=engine,
    schema="weather",
    if_exists="append",
    index=False,
    chunksize=2000,
)
print(f"Observations loaded : {len(obs):,}")

# Load DIM_STATION_ASSET_MAP

asset_map = pd.read_csv(MAP_PATH)[["WELL_LOCATION", "STATION_ID", "DISTANCE_KM"]]
asset_map = asset_map.rename(columns={"WELL_LOCATION": "CC_NUM"})
asset_map.to_sql(
    name="DIM_STATION_ASSET_MAP",
    con=engine,
    schema="weather",
    if_exists="append",
    index=False,
    chunksize=500,
)
print(f"Asset map loaded    : {len(asset_map):,}")
