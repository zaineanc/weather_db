"""
proximity_match.py
Matches each well location to its nearest weather station using Haversine distance.

Two-pass matching with Datamart validation:
  Pass 1 - nearest FULL station (2021-2026) that is confirmed on MSC Datamart
  Pass 2 - if nearest valid FULL station is beyond FALLBACK_THRESHOLD_KM, also
            consider PARTIAL stations (2021-2024) and use whichever is closer

Each candidate station is validated with a single GET request before being
selected. Results are cached so each station is only tested once.

Reads:   data/cleaned/well_locations.csv     (WELL_LOCATION, LATITUDE, LONGITUDE)
         data/cleaned/dim_weather_station.csv (STATION_ID, STATION_NAME, LATITUDE,
                                              LONGITUDE, COVERAGE_TIER)
Writes:  data/cleaned/station_asset_map.csv  (WELL_LOCATION, STATION_ID, STATION_NAME,
                                             WELL_LAT, WELL_LON, STATION_LAT, STATION_LON,
                                             DISTANCE_KM, COVERAGE_TIER)
         data/cleaned/stations_to_download.csv  (unique validated stations for download)
"""

import datetime  # must be imported before numpy/pandas to avoid PyCapsule_Import crash on first run (Windows)
import math
import requests
import pandas as pd
from pathlib import Path

WELLS_PATH    = Path("data/cleaned/well_locations.csv")
STATIONS_PATH = Path("data/cleaned/dim_weather_station.csv")
MAP_PATH      = Path("data/cleaned/station_asset_map.csv")
DOWNLOAD_PATH = Path("data/cleaned/stations_to_download.csv")

MAX_DISTANCE_KM       = 100  # warn if chosen station is further than this
FALLBACK_THRESHOLD_KM =  50  # consider PARTIAL stations only if nearest FULL is beyond this

DATAMART_URL = (
    "https://dd.weather.gc.ca/today/climate/observations/hourly/csv"
    "/{prov}/climate_hourly_{prov}_{climate_id}_2023_P1H.csv"
)
PROVINCE_MAP = {"ALBERTA": "AB", "SASKATCHEWAN": "SK"}

# Haversine Formula Calculation

def haversine(lat1, lon1, lat2, lon2) -> float:
    R = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


# Datamart validation 

_validation_cache: dict = {}

def is_on_datamart(station_id: str, province: str) -> bool:
    if station_id in _validation_cache:
        return _validation_cache[station_id]
    prov = PROVINCE_MAP.get(province.upper(), province[:2].upper())
    url  = DATAMART_URL.format(prov=prov, climate_id=station_id)
    try:
        r  = requests.get(url, timeout=15)
        ok = r.status_code == 200 and len(r.content) > 200
    except Exception:
        ok = False
    _validation_cache[station_id] = ok
    status = "OK       " if ok else "NOT FOUND"
    print(f"    [{status}] {station_id}  {province}")
    return ok


def nearest_valid(well_lat, well_lon, candidates: pd.DataFrame):
    """Return (distance_km, station_row) for the closest Datamart-confirmed station."""
    ranked = sorted(
        ((haversine(well_lat, well_lon, stn["LATITUDE"], stn["LONGITUDE"]), stn)
         for _, stn in candidates.iterrows()),
        key=lambda x: x[0],
    )
    for dist, stn in ranked:
        if is_on_datamart(stn["STATION_ID"], stn["PROVINCE"]):
            return dist, stn
    return float("inf"), None

# Load data 

wells    = pd.read_csv(WELLS_PATH, dtype={"WELL_LOCATION": str})
stations = pd.read_csv(STATIONS_PATH)

_missing_wells = {"WELL_LOCATION", "LATITUDE", "LONGITUDE"} - set(wells.columns)
if _missing_wells:
    raise ValueError(f"well_locations.csv is missing expected columns: {_missing_wells}")

_missing_stns = {"STATION_ID", "STATION_NAME", "PROVINCE", "LATITUDE", "LONGITUDE", "COVERAGE_TIER"} - set(stations.columns)
if _missing_stns:
    raise ValueError(f"dim_weather_station.csv is missing expected columns: {_missing_stns}")

full_stns    = stations[stations["COVERAGE_TIER"] == "FULL"]
partial_stns = stations[stations["COVERAGE_TIER"] == "PARTIAL"]

print(f"Wells             : {len(wells)}")
print(f"Stations (FULL)   : {len(full_stns)}")
print(f"Stations (PARTIAL): {len(partial_stns)}")
print()
print("Validating station availability on MSC Datamart (cached per station)...")

# Two-pass match with validation 

rows = []
for _, well in wells.iterrows():
    wlat, wlon = well["LATITUDE"], well["LONGITUDE"]

    full_dist, full_stn = nearest_valid(wlat, wlon, full_stns)

    if full_stn is None:
        print(f"  ERROR: no valid FULL station found for {well['WELL_LOCATION']}")
        continue

    if full_dist <= FALLBACK_THRESHOLD_KM or partial_stns.empty:
        chosen_dist, chosen_stn = full_dist, full_stn
    else:
        partial_dist, partial_stn = nearest_valid(wlat, wlon, partial_stns)
        if partial_stn is not None and partial_dist < full_dist:
            chosen_dist, chosen_stn = partial_dist, partial_stn
            print(f"  FALLBACK: {well['WELL_LOCATION']} -> {chosen_stn['STATION_NAME']} "
                  f"({chosen_dist:.1f} km, PARTIAL)  [FULL was {full_stn['STATION_NAME']} "
                  f"at {full_dist:.1f} km]")
        else:
            chosen_dist, chosen_stn = full_dist, full_stn

    if chosen_dist > MAX_DISTANCE_KM:
        print(f"  WARNING: {well['WELL_LOCATION']} nearest valid station is "
              f"{chosen_stn['STATION_NAME']} at {chosen_dist:.1f} km")

    rows.append({
        "WELL_LOCATION":  well["WELL_LOCATION"],
        "STATION_ID":     chosen_stn["STATION_ID"],
        "STATION_NAME":   chosen_stn["STATION_NAME"],
        "PROVINCE":       chosen_stn["PROVINCE"],
        "WELL_LAT":       wlat,
        "WELL_LON":       wlon,
        "STATION_LAT":    chosen_stn["LATITUDE"],
        "STATION_LON":    chosen_stn["LONGITUDE"],
        "DISTANCE_KM":    round(chosen_dist, 2),
        "COVERAGE_TIER":  chosen_stn["COVERAGE_TIER"],
    })

if not rows:
    print("ERROR: no valid stations found for any well - check network or Datamart availability.")
    raise SystemExit(1)

map_df = pd.DataFrame(rows).sort_values("DISTANCE_KM")

MAP_PATH.parent.mkdir(parents=True, exist_ok=True)
map_df.to_csv(MAP_PATH, index=False)

# Unique stations needed for download

unique = (stations[stations["STATION_ID"].isin(map_df["STATION_ID"])]
          [["STATION_ID", "STATION_NAME", "PROVINCE",
            "LATITUDE", "LONGITUDE", "COVERAGE_TIER"]]
          .drop_duplicates()
          .sort_values("STATION_NAME"))

unique.to_csv(DOWNLOAD_PATH, index=False)

# Report

print()
print(map_df[["WELL_LOCATION", "STATION_NAME", "DISTANCE_KM", "COVERAGE_TIER"]].to_string(index=False))
print()
n_full    = (map_df["COVERAGE_TIER"] == "FULL").sum()
n_partial = (map_df["COVERAGE_TIER"] == "PARTIAL").sum()
print(f"Wells using FULL stations    : {n_full}")
print(f"Wells using PARTIAL stations : {n_partial}")
print(f"Unique stations needed       : {len(unique)}  (down from {len(stations)} candidates)")
print()
print("Stations to download:")
print(unique[["STATION_ID", "STATION_NAME", "PROVINCE", "COVERAGE_TIER"]].to_string(index=False))
print()
print(f"station_asset_map.csv    saved to {MAP_PATH.resolve()}")
print(f"stations_to_download.csv saved to {DOWNLOAD_PATH.resolve()}")
