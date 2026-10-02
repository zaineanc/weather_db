"""
04_download_observations.py - Bulk download ECCC hourly observations.

Source:  MSC Datamart (dd.weather.gc.ca), one CSV per station per year
Reads:   data/cleaned/stations_to_download.csv  (proximity-matched stations only)
Saves:   data/raw/observations/{climate_id}/
         climate_hourly_{PROV}_{climate_id}_{year}_P1H.csv

Resumable: skips files for past years that were downloaded after that year
was complete (see _is_complete). The current year, and the previous year until
its final file has been captured, are re-downloaded to pick up new hourly data.
Failed downloads logged to download_failures.log for retry.
"""

import datetime
import time
import logging
import requests
import pandas as pd
from pathlib import Path

CURRENT_YEAR = datetime.date.today().year

# Configuration 

STATIONS_CSV = Path("data/cleaned/stations_to_download.csv")
OUTPUT_DIR   = Path("data/raw/observations")
FAILURE_LOG  = OUTPUT_DIR / "download_failures.log"

START_YEAR = 2021
END_YEAR   = CURRENT_YEAR   # inclusive

DELAY_SECONDS   = 0.3
REQUEST_TIMEOUT = 60
MAX_RETRIES     = 3

BASE_URL = "https://dd.weather.gc.ca/today/climate/observations/hourly/csv/{prov}/climate_hourly_{prov}_{climate_id}_{year}_P1H.csv"

PROVINCE_MAP = {
    "ALBERTA":        "AB",
    "SASKATCHEWAN":   "SK",
    "BRITISH COLUMBIA": "BC",
    "ONTARIO":        "ON",
    "MANITOBA":       "MB",
    "QUEBEC":         "QC",
}

# Logging 

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# Helpers 

def _output_path(climate_id: str, prov: str, year: int) -> Path:
    d = OUTPUT_DIR / climate_id
    d.mkdir(parents=True, exist_ok=True)
    return d / f"climate_hourly_{prov}_{climate_id}_{year}_P1H.csv"


def _is_empty(content: bytes) -> bool:
    return len(content) < 200


def _is_complete(out: Path, year: int) -> bool:
    """A past year's file is final only if it was saved after that year ended.
    Feb 1 cut-off leaves a month for ECCC to publish late December readings,
    so the Jan 1 run re-downloads the previous year and the Feb 1 run finalises it."""
    if not out.exists() or year >= CURRENT_YEAR:
        return False
    saved_on = datetime.date.fromtimestamp(out.stat().st_mtime)
    return saved_on >= datetime.date(year + 1, 2, 1)


def download_year(climate_id: str, prov: str, year: int) -> bool:
    """Returns True on success/skip, False on failure. Only sleeps if a request was made."""
    out = _output_path(climate_id, prov, year)
    if _is_complete(out, year):
        log.debug("Skip (exists): %s", out.name)
        return True
    time.sleep(DELAY_SECONDS)

    url = BASE_URL.format(prov=prov, climate_id=climate_id, year=year)

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.get(url, timeout=REQUEST_TIMEOUT)

            if resp.status_code == 404:
                log.warning("No data (404)  station=%s  %d", climate_id, year)
                return False

            resp.raise_for_status()

            if _is_empty(resp.content):
                log.warning("Empty file    station=%s  %d", climate_id, year)
                return False

            out.write_bytes(resp.content)
            size_kb = len(resp.content) / 1024
            log.info("Saved  station=%s  %d  (%.0f KB)  → %s",
                     climate_id, year, size_kb, out.name)
            return True

        except requests.HTTPError as exc:
            log.warning("HTTP %s  station=%s  %d  attempt %d/%d",
                        exc.response.status_code, climate_id, year, attempt, MAX_RETRIES)
        except requests.RequestException as exc:
            log.warning("Error  station=%s  %d  attempt %d/%d  - %s",
                        climate_id, year, attempt, MAX_RETRIES, exc)

        if attempt < MAX_RETRIES:
            time.sleep(DELAY_SECONDS * 3)

    return False


# Main 

def main() -> None:
    if not STATIONS_CSV.exists():
        raise FileNotFoundError(
            f"{STATIONS_CSV} not found - run 03_proximity_match.py first."
        )

    stations = pd.read_csv(STATIONS_CSV)

    _missing = {"STATION_ID", "PROVINCE"} - set(stations.columns)
    if _missing:
        raise ValueError(f"stations_to_download.csv is missing expected columns: {_missing}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if FAILURE_LOG.exists():
        FAILURE_LOG.unlink()

    # Remove folders for stations no longer in the proximity match
    active_ids = set(stations["STATION_ID"].astype(str))
    for folder in OUTPUT_DIR.iterdir():
        if folder.is_dir() and folder.name not in active_ids:
            log.info("Removing orphaned station folder: %s", folder.name)
            for f in folder.iterdir():
                f.unlink()
            folder.rmdir()

    total    = len(stations) * (END_YEAR - START_YEAR + 1)
    done     = 0
    failures = 0

    log.info("Starting - %d stations × %d years = %d requests  →  %s",
             len(stations), END_YEAR - START_YEAR + 1, total, OUTPUT_DIR)

    for _, row in stations.iterrows():
        climate_id = str(row["STATION_ID"])
        province   = str(row["PROVINCE"]).upper()
        prov_code  = PROVINCE_MAP.get(province)

        if not prov_code:
            log.warning("Unknown province '%s' for station %s - skipping", province, climate_id)
            continue

        for year in range(START_YEAR, END_YEAR + 1):
            done += 1
            if not download_year(climate_id, prov_code, year):
                failures += 1
                with FAILURE_LOG.open("a") as fh:
                    fh.write(f"{climate_id},{prov_code},{year}\n")

            if done % 50 == 0:
                log.info("Progress: %d/%d  failures: %d", done, total, failures)

    log.info("Done. %d/%d succeeded. %d failures → %s",
             total - failures, total, failures, FAILURE_LOG)


if __name__ == "__main__":
    main()
