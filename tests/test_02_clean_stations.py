"""
02 - station inventory filtering and FULL/PARTIAL tiers.

Runs the real script in a temporary folder against a synthetic inventory.
The ECCC download is forced to fail, so 02 falls back to the cached file.
"""

import runpy

import pandas as pd
import pytest
import requests

from _support import SCRIPT, load_definitions

KEEP = load_definitions(SCRIPT["02"], "KEEP")["KEEP"]
NA = None

#        name               province            climate id  hly first  hly last  last year  lat
STATIONS = [
    ("OPEN ENDED",         "ALBERTA",           "3010001",  2000,      NA,       NA,        53.0),
    ("RUNS TO 2026",       "SASKATCHEWAN",      "4010002",  2010,      2026,     2026,      50.0),
    ("ENDED 2024",         "SASKATCHEWAN",      "4010003",  2015,      2024,     2024,      50.5),
    ("STARTED 2022",       "ALBERTA",           "3010004",  2022,      NA,       NA,        52.0),
    ("ENDED 2023",         "ALBERTA",           "3010005",  2000,      2023,     2023,      52.5),
    ("FARM AGCM",          "ALBERTA",           "3010006",  2000,      NA,       NA,        51.0),
    ("WRONG PROVINCE",     "BRITISH COLUMBIA",  "1010007",  2000,      NA,       NA,        49.5),
    ("NO COORDINATES",     "ALBERTA",           "3010008",  2000,      NA,       NA,        NA),
]
EXPECTED = {"3010001": "FULL", "4010002": "FULL", "4010003": "PARTIAL"}


def _write_inventory(folder, rows=STATIONS, drop_column=None):
    df = pd.DataFrame([{
        "Station Name": name, "Province": prov, "Latitude": lat, "Longitude": -105.0,
        "Elevation": 600.0, "Climate ID": cid, "WMO Identifier": "", "TC Identifier": "",
        "First Year": 1990, "Last Year": last, "HLY First Year": first, "HLY Last Year": hly_last,
        "DLY First Year": 1990, "DLY Last Year": last, "MLY First Year": 1990, "MLY Last Year": last,
    } for name, prov, cid, first, hly_last, last, lat in rows])
    if drop_column:
        df = df.drop(columns=drop_column)
    path = folder / "data" / "raw" / "station_inventory.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)


@pytest.fixture
def offline_02(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError("download disabled in tests")
    monkeypatch.setattr(requests, "get", fail)
    monkeypatch.chdir(tmp_path)
    return lambda: runpy.run_path(str(SCRIPT["02"]), run_name="__main__")


def test_tiers_and_exclusions(tmp_path, offline_02):
    _write_inventory(tmp_path)
    offline_02()
    out = pd.read_csv(tmp_path / "data" / "cleaned" / "dim_weather_station.csv", dtype={"STATION_ID": str})
    assert list(out.columns) == KEEP
    assert dict(zip(out["STATION_ID"], out["COVERAGE_TIER"])) == EXPECTED
    assert out["STATION_ID"].is_unique


def test_fails_without_download_or_cache(tmp_path, offline_02):
    with pytest.raises(RuntimeError, match="no cached file"):
        offline_02()


def test_fails_loudly_when_ecc_renames_a_column(tmp_path, offline_02):
    _write_inventory(tmp_path, drop_column="HLY Last Year")
    with pytest.raises(ValueError, match="unexpected column names"):
        offline_02()
