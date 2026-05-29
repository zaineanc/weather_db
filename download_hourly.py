"""
Downloads hourly weather data from Environment Canada for stations in
Alberta, British Columbia, and Saskatchewan, for years 2016-2026.

Output: data/raw/hourly/<province>/<station_id>/<year>_<month>.csv
Skips files that already exist, so safe to re-run after interruption.
"""

import csv
import time
import urllib.request
import urllib.error
from pathlib import Path

INVENTORY_PATH = Path(r"C:\Users\AimenZahid\OneDrive - Chirality Research Inc\Desktop\weather_db\weather_db\data\raw\station_inventory.csv")
OUTPUT_DIR = Path(r"C:\Users\AimenZahid\Downloads\weather_db\data\raw\hourly")
BASE_URL = "https://climate.weather.gc.ca/climate_data/bulk_data_e.html"

PROVINCES = {"ALBERTA", "BRITISH COLUMBIA", "SASKATCHEWAN"}
YEAR_START = 2016
YEAR_END = 2026

SLEEP_BETWEEN_REQUESTS = 0.5  # seconds — be polite to the server
MAX_RETRIES = 3


def load_stations(inventory_path: Path) -> list[dict]:
    stations = []
    with open(inventory_path, newline="", encoding="utf-8") as f:
        # First 3 lines are disclaimer/metadata, line 4 is the header
        for _ in range(3):
            next(f)
        reader = csv.DictReader(f)
        for row in reader:
            province = row["Province"].strip().upper()
            hly_first = row["HLY First Year"].strip()
            if province in PROVINCES and hly_first:
                stations.append({
                    "station_id": row["Station ID"].strip(),
                    "name": row["Name"].strip(),
                    "province": province,
                    "hly_first": int(hly_first),
                    "hly_last": int(row["HLY Last Year"].strip()) if row["HLY Last Year"].strip() else 2026,
                })
    return stations


def download_month(station_id: str, year: int, month: int, out_path: Path) -> bool:
    url = (
        f"{BASE_URL}?format=csv&stationID={station_id}"
        f"&Year={year}&Month={month}&timeframe=1&submit=Download+Data"
    )
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                content = resp.read()
            # Skip if response is too small to be real data (just headers)
            if len(content) < 500:
                return False
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(content)
            return True
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False
            if attempt < MAX_RETRIES:
                time.sleep(2 ** attempt)
        except Exception as e:
            if attempt < MAX_RETRIES:
                time.sleep(2 ** attempt)
            else:
                print(f"    ERROR: {e}")
    return False


def main():
    stations = load_stations(INVENTORY_PATH)
    print(f"Found {len(stations)} stations with hourly data in target provinces.\n")

    total_downloaded = 0
    total_skipped = 0

    for i, station in enumerate(stations, 1):
        sid = station["station_id"]
        province_slug = station["province"].replace(" ", "_")
        year_start = max(YEAR_START, station["hly_first"])
        year_end = min(YEAR_END, station["hly_last"])

        if year_start > year_end:
            continue

        print(f"[{i}/{len(stations)}] {station['name']} (ID {sid}, {station['province']}) "
              f"{year_start}–{year_end}")

        for year in range(year_start, year_end + 1):
            for month in range(1, 13):
                out_path = OUTPUT_DIR / province_slug / sid / f"{year}_{month:02d}.csv"
                if out_path.exists():
                    total_skipped += 1
                    continue

                success = download_month(sid, year, month, out_path)
                if success:
                    total_downloaded += 1
                    print(f"  Downloaded {year}-{month:02d}")
                time.sleep(SLEEP_BETWEEN_REQUESTS)

    print(f"\nDone. Downloaded: {total_downloaded}, Skipped (already exist): {total_skipped}")


if __name__ == "__main__":
    main()
