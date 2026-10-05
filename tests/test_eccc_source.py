"""
ECCC data-source checks (run with --network). Read-only HTTP requests to
dd.weather.gc.ca - about two per mapped station plus the inventory.

These catch changes on ECCC's side before an unattended monthly run does:
a station leaving the inventory (ECCC then deletes its files, and bronze
becomes the only copy), renamed columns, or a switch away from latin-1.
"""

import datetime
import io
import warnings

import pandas as pd
import pytest
import requests

from _support import CLEANED, ROOT, SCRIPT, DataWarning, load_definitions

pytestmark = pytest.mark.network

INVENTORY_URL = load_definitions(SCRIPT["02"], "INVENTORY_URL")["INVENTORY_URL"]
REQUIRED      = load_definitions(SCRIPT["02"], "_required")["_required"]
BASE_URL      = load_definitions(SCRIPT["04"], "BASE_URL")["BASE_URL"]
START_YEAR    = load_definitions(SCRIPT["04"], "START_YEAR")["START_YEAR"]
PROVINCE_MAP  = load_definitions(SCRIPT["04"], "PROVINCE_MAP")["PROVINCE_MAP"]
RENAME        = load_definitions(SCRIPT["05"], "RENAME")["RENAME"]
TIMEOUT       = 60


@pytest.fixture(scope="module")
def mapped_stations():
    path = CLEANED / "stations_to_download.csv"
    if not path.exists():
        pytest.skip(f"{path.relative_to(ROOT)} not found")
    return pd.read_csv(path, dtype={"STATION_ID": str})


@pytest.fixture(scope="module")
def inventory():
    r = requests.get(INVENTORY_URL, timeout=TIMEOUT)
    r.raise_for_status()
    return pd.read_csv(io.BytesIO(r.content), dtype={"Climate ID": str})


def _url(station, year):
    return BASE_URL.format(prov=PROVINCE_MAP[station["PROVINCE"].upper()],
                           climate_id=station["STATION_ID"], year=year)


def test_inventory_has_the_columns_02_needs(inventory):
    missing = REQUIRED - set(inventory.columns)
    assert not missing, f"ECCC renamed inventory columns - 02 will fail: {missing}"


def test_mapped_stations_are_still_in_the_inventory(inventory, mapped_stations):
    gone = set(mapped_stations["STATION_ID"]) - set(inventory["Climate ID"])
    assert not gone, (f"stations {sorted(gone)} left the ECCC inventory. ECCC deletes their "
                      f"files - back up data/raw/observations/ now; bronze is the only other copy")


def test_full_stations_still_report_hourly(inventory, mapped_stations):
    inv = inventory.set_index("Climate ID")
    for _, stn in mapped_stations[mapped_stations["COVERAGE_TIER"] == "FULL"].iterrows():
        if stn["STATION_ID"] not in inv.index:
            continue    # covered by the test above
        last = pd.to_numeric(inv.loc[stn["STATION_ID"], "HLY Last Year"], errors="coerce")
        if pd.notna(last) and last < datetime.date.today().year - 1:
            warnings.warn(f"{stn['STATION_ID']} ({stn['STATION_NAME']}) last reported hourly "
                          f"data in {int(last)}", DataWarning)


def test_hourly_files_have_the_layout_05_expects(mapped_stations):
    today, problems = datetime.date.today(), []
    for _, stn in mapped_stations.iterrows():
        url = _url(stn, today.year)
        with requests.get(url, stream=True, timeout=TIMEOUT) as r:
            if r.status_code == 404 and today.month == 1:
                continue    # this year's file may not exist yet in early January
            if r.status_code != 200:
                problems.append(f"{stn['STATION_ID']}: HTTP {r.status_code} for {url}")
                continue
            head = next(r.iter_content(8192), b"")
        if head.startswith(b"\xef\xbb\xbf") or b"\xc2\xb0C" in head:
            problems.append(f"{stn['STATION_ID']}: file is now UTF-8 - 05 reads latin-1")
            continue
        header = pd.read_csv(io.BytesIO(head), encoding="latin-1", nrows=1, dtype=str)
        missing = set(RENAME) - set(header.columns)
        if missing:
            problems.append(f"{stn['STATION_ID']}: columns missing/renamed {sorted(missing)}")
        elif header["Climate ID"].iloc[0] != stn["STATION_ID"]:
            problems.append(f"{stn['STATION_ID']}: file reports Climate ID {header['Climate ID'].iloc[0]}")
    assert not problems, "\n".join(problems)


def test_oldest_files_are_still_published(mapped_stations):
    """If these disappear, ECCC has started deleting history - bronze and data/raw are the only copies."""
    gone = []
    for _, stn in mapped_stations.iterrows():
        r = requests.head(_url(stn, START_YEAR), timeout=TIMEOUT, allow_redirects=True)
        if r.status_code != 200:
            gone.append(f"{stn['STATION_ID']} {START_YEAR}: HTTP {r.status_code}")
    if gone:
        warnings.warn("ECCC no longer serves: " + "; ".join(gone), DataWarning)
