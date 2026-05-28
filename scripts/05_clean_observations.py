"""
04_clean_observations.py — Clean and standardise raw hourly observation CSVs.

Reads from:  ~/Downloads/weather_db/observations/**/*.csv
             (files named climate_hourly_{PROV}_{CLIMATE_ID}_{YEAR}_P1H.csv)
Writes to:   data/cleaned/fact_weather_observations.csv

Encoding: latin-1 (ECCC MSC Datamart format).
"""

import glob
import logging
import pandas as pd
from pathlib import Path

OBS_DIR     = Path.home() / "Downloads" / "weather_db" / "observations"
OUTPUT_PATH = Path("data/cleaned/fact_weather_observations.csv")

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# Columns to drop — derived metrics, low-coverage, or redundant with timestamp
DROP_COLS = [
    "Dew Point Temp (\xb0C)",   # \xb0 = ° in latin-1
    "Dew Point Temp Flag",
    "Visibility (km)",
    "Visibility Flag",
    "Hmdx",
    "Hmdx Flag",
    "Wind Chill",
    "Wind Chill Flag",
    "Weather",
    "Precip. Amount (mm)",
    "Precip. Amount Flag",
    "Flag",         # generic row-level flag — superseded by individual flags
    "Year",
    "Month",
    "Day",
]

RENAME = {
    "Station Name":    "STATION_NAME",
    "Climate ID":      "STATION_ID",
    "Longitude (x)":   "LONGITUDE",
    "Latitude (y)":    "LATITUDE",
    "Date/Time (LST)": "OBSERVATION_TIMESTAMP",
    "Time (LST)":      "OBSERVATION_TIME",
    "Temp (\xb0C)":             "TEMPERATURE_C",
    "Rel Hum (%)":              "RELATIVE_HUMIDITY_PCT",
    "Stn Press (kPa)":          "STATION_PRESSURE_KPA",
    "Wind Spd (km/h)":          "WIND_SPEED_KMH",
    "Wind Dir (10s deg)":       "WIND_DIRECTION_DEG",
    "Temp Flag":                "TEMP_FLAG",
    "Rel Hum Flag":             "RH_FLAG",
    "Stn Press Flag":           "PRESSURE_FLAG",
    "Wind Spd Flag":            "WIND_SPD_FLAG",
    "Wind Dir Flag":            "WIND_DIR_FLAG",
}

MEASURE_COLS = [
    "TEMPERATURE_C",
    "RELATIVE_HUMIDITY_PCT",
    "STATION_PRESSURE_KPA",
    "WIND_SPEED_KMH",
]

all_files = sorted(OBS_DIR.glob("**/*.csv"))
if not all_files:
    raise FileNotFoundError(f"No CSV files found under {OBS_DIR}")

log.info("Found %d raw files in %s", len(all_files), OBS_DIR)

frames  = []
skipped = 0

for f in all_files:
    try:
        df = pd.read_csv(f, encoding="latin-1", low_memory=False)
    except Exception as exc:
        log.warning("Could not read %s — %s", f.name, exc)
        skipped += 1
        continue

    # Drop unwanted columns (silently ignore absent ones)
    df = df.drop(columns=[c for c in DROP_COLS if c in df.columns])

    # Rename to schema names
    df = df.rename(columns={k: v for k, v in RENAME.items() if k in df.columns})

    if "OBSERVATION_TIMESTAMP" not in df.columns:
        log.warning("No timestamp column in %s — skipping", f.name)
        skipped += 1
        continue

    df["OBSERVATION_TIMESTAMP"] = pd.to_datetime(
        df["OBSERVATION_TIMESTAMP"], errors="coerce"
    )
    df["OBSERVATION_HOUR"] = df["OBSERVATION_TIMESTAMP"].dt.hour
    df["DATE_KEY"] = (
        df["OBSERVATION_TIMESTAMP"].dt.strftime("%Y%m%d").astype("Int64")
    )

    # Drop rows where every weather measure is null
    present = [c for c in MEASURE_COLS if c in df.columns]
    df = df.dropna(subset=present, how="all")

    # Data quality flag based on temperature presence
    df["DATA_QUALITY_FLAG"] = "OBSERVED"
    if "TEMPERATURE_C" in df.columns:
        df.loc[df["TEMPERATURE_C"].isna(), "DATA_QUALITY_FLAG"] = "NULL"

    df["SOURCE"] = "GOV_CANADA"

    frames.append(df)

if not frames:
    raise RuntimeError("No valid data frames produced — check raw files.")

result = pd.concat(frames, ignore_index=True)
result = result.sort_values(["STATION_ID", "OBSERVATION_TIMESTAMP"])

result.to_csv(OUTPUT_PATH, index=False)

log.info("Total rows   : %d", len(result))
log.info("Files skipped: %d", skipped)
log.info("Output       : %s", OUTPUT_PATH.resolve())

log.info("Null %% per measure column:")
for col in MEASURE_COLS:
    if col in result.columns:
        pct = result[col].isna().mean() * 100
        log.info("  %-30s %.1f%%", col, pct)
