"""
02_clean_stations.py — Filter and clean the ECCC station inventory.

Reads:  data/raw/station_inventory.csv
Writes: data/cleaned/dim_weather_station.csv

Produces two tiers of stations for AB and SK:
  FULL    — hourly coverage 2021–2026 (preferred)
  PARTIAL — hourly coverage 2021–2024, used as fallback by proximity_match.py
             when no FULL station is within FALLBACK_THRESHOLD_KM
"""

import pandas as pd
from pathlib import Path

RAW_PATH     = Path("data/raw/station_inventory.csv")
CLEANED_PATH = Path("data/cleaned/dim_weather_station.csv")

PROVINCES       = ["ALBERTA", "SASKATCHEWAN"]
HLY_START       = 2021
HLY_END_FULL    = 2026   # preferred tier
HLY_END_PARTIAL = 2024   # fallback tier

CLEANED_PATH.parent.mkdir(parents=True, exist_ok=True)

df = pd.read_csv(RAW_PATH, skiprows=3, encoding="utf-8-sig")

for col in ["HLY First Year", "HLY Last Year", "Last Year"]:
    df[col] = pd.to_numeric(df[col], errors="coerce")

df = df[df["Province"].isin(PROVINCES)]

# Exclude provincial/non-ECCC stations that are not on MSC Datamart
df = df[~df["Name"].str.contains("AGCM|AGDM|AGHM", na=False, regex=True)]

started_ok = df["HLY First Year"] <= HLY_START

# FULL: data runs to 2026 (or open-ended)
full_mask = (
    started_ok &
    (df["HLY Last Year"].isna() | (df["HLY Last Year"] >= HLY_END_FULL)) &
    (df["Last Year"].isna()     | (df["Last Year"]     >= HLY_END_FULL))
)

# PARTIAL: started by 2021, data ends 2024–2025 (not already FULL)
partial_mask = (
    started_ok &
    (df["HLY Last Year"] >= HLY_END_PARTIAL) &
    (df["HLY Last Year"] <  HLY_END_FULL) &
    ~full_mask
)

full    = df[full_mask].copy();    full["COVERAGE_TIER"]    = "FULL"
partial = df[partial_mask].copy(); partial["COVERAGE_TIER"] = "PARTIAL"
df = pd.concat([full, partial], ignore_index=True)

df = df.rename(columns={
    "Name":                       "STATION_NAME",
    "Climate ID":                 "STATION_ID",
    "Station ID":                 "NUMERIC_STATION_ID",
    "Province":                   "PROVINCE",
    "Latitude (Decimal Degrees)": "LATITUDE",
    "Longitude (Decimal Degrees)":"LONGITUDE",
    "Elevation (m)":              "ELEVATION_M",
    "HLY First Year":             "HLY_FIRST_YEAR",
    "HLY Last Year":              "HLY_LAST_YEAR",
})

KEEP = [
    "STATION_ID", "NUMERIC_STATION_ID", "STATION_NAME", "PROVINCE",
    "LATITUDE", "LONGITUDE", "ELEVATION_M", "HLY_FIRST_YEAR", "HLY_LAST_YEAR",
    "COVERAGE_TIER",
]
df = df[KEEP]

df = df.dropna(subset=["STATION_ID", "NUMERIC_STATION_ID", "LATITUDE", "LONGITUDE"])
df["NUMERIC_STATION_ID"] = df["NUMERIC_STATION_ID"].astype(int)

df.to_csv(CLEANED_PATH, index=False)
n_full    = (df["COVERAGE_TIER"] == "FULL").sum()
n_partial = (df["COVERAGE_TIER"] == "PARTIAL").sum()
print(f"Stations kept : {len(df)}  (FULL: {n_full}  PARTIAL: {n_partial})")
print(f"{df['PROVINCE'].value_counts().to_string()}")
print(f"Output        : {CLEANED_PATH.resolve()}")
