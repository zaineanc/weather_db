"""
02_clean_stations.py — Filter and clean the ECCC station inventory.

Reads:  data/raw/station_inventory.csv
Writes: data/cleaned/dim_weather_station.csv

Filters to AB and SK stations with continuous hourly coverage 2016–2026.
Keeps both the alphanumeric Climate ID (primary key for DIM_WEATHER_STATION)
and the numeric Station ID (required by the bulk download API).
"""

import pandas as pd
from pathlib import Path

RAW_PATH     = Path("data/raw/station_inventory.csv")
CLEANED_PATH = Path("data/cleaned/dim_weather_station.csv")

PROVINCES = ["ALBERTA", "SASKATCHEWAN"]
HLY_START = 2016
HLY_END   = 2026

CLEANED_PATH.parent.mkdir(parents=True, exist_ok=True)

df = pd.read_csv(RAW_PATH, skiprows=3, encoding="utf-8-sig")

# Numeric coercions 
for col in ["HLY First Year", "HLY Last Year", "Last Year"]:
    df[col] = pd.to_numeric(df[col], errors="coerce")

# Province filter 
df = df[df["Province"].isin(PROVINCES)]

# Hourly coverage filter 
df = df[
    (df["HLY First Year"] <= HLY_START) &
    (df["HLY Last Year"].isna() | (df["HLY Last Year"] >= HLY_END)) &
    (df["Last Year"].isna()    | (df["Last Year"]     >= HLY_END))
]

# Rename to schema columns 
df = df.rename(columns={
    "Name":                      "STATION_NAME",
    "Climate ID":                "STATION_ID",          # primary key in DIM table
    "Station ID":                "NUMERIC_STATION_ID",  # needed for API downloads
    "Province":                  "PROVINCE",
    "Latitude (Decimal Degrees)":"LATITUDE",
    "Longitude (Decimal Degrees)":"LONGITUDE",
    "Elevation (m)":             "ELEVATION_M",
    "HLY First Year":            "HLY_FIRST_YEAR",
    "HLY Last Year":             "HLY_LAST_YEAR",
})

KEEP = [
    "STATION_ID", "NUMERIC_STATION_ID", "STATION_NAME", "PROVINCE",
    "LATITUDE", "LONGITUDE", "ELEVATION_M", "HLY_FIRST_YEAR", "HLY_LAST_YEAR",
]
df = df[KEEP]

# Drop rows missing essential fields 
df = df.dropna(subset=["STATION_ID", "NUMERIC_STATION_ID", "LATITUDE", "LONGITUDE"])
df["NUMERIC_STATION_ID"] = df["NUMERIC_STATION_ID"].astype(int)

df.to_csv(CLEANED_PATH, index=False)
print(f"Stations kept : {len(df)}")
print(f"{df['PROVINCE'].value_counts().to_string()}")
print(f"Output        : {CLEANED_PATH.resolve()}")
