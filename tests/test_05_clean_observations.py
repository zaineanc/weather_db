"""
05 - raw ECCC hourly CSVs -> fact_weather_observations.csv.

Runs the real script in a temporary folder against synthetic latin-1 files
laid out like ECCC's.
"""

import runpy

import pandas as pd
import pytest

from _support import SCRIPT, load_definitions

RENAME = load_definitions(SCRIPT["05"], "RENAME")["RENAME"]
TEMP   = "Temp (\xb0C)"


def _row(station, when, **values):
    row = {col: "" for col in RENAME}
    row.update({"Climate ID": station, "Station Name": f"STATION {station}",
                "Longitude (x)": -103.0, "Latitude (y)": 49.2, "Date/Time (LST)": when})
    row.update(values)
    return row


def _write_raw(root, station, year, rows, columns=None):
    folder = root / "data" / "raw" / "observations" / station
    folder.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows, columns=columns or list(RENAME))
    df.to_csv(folder / f"climate_hourly_SK_{station}_{year}_P1H.csv", index=False, encoding="latin-1")


@pytest.fixture
def run_05(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    def run():
        runpy.run_path(str(SCRIPT["05"]), run_name="__main__")
        # keep_default_na=False: pandas would otherwise read the "NULL" quality flag as missing
        return pd.read_csv(tmp_path / "data" / "cleaned" / "fact_weather_observations.csv",
                           dtype={"STATION_ID": str}, parse_dates=["OBSERVATION_TIMESTAMP"],
                           keep_default_na=False, na_values=[""])
    return run


def test_cleans_renames_and_derives(tmp_path, run_05):
    _write_raw(tmp_path, "4012403", 2024, [
        _row("4012403", "2024-01-01 00:00", **{TEMP: -10.5, "Rel Hum (%)": 80,
                                               "Stn Press (kPa)": 93.1, "Wind Spd (km/h)": 12}),
        _row("4012403", "2024-01-01 01:00", **{"Wind Spd (km/h)": 5}),   # no temperature
        _row("4012403", "2024-01-01 02:00"),                              # no measures at all
    ])
    _write_raw(tmp_path, "401HP5R", 2023, [
        _row("401HP5R", "2023-12-31 23:00", **{TEMP: -20.0}),
    ])
    out = run_05()

    assert set(out.columns) == set(RENAME.values()) | {"OBSERVATION_HOUR", "DATE_KEY",
                                                       "DATA_QUALITY_FLAG", "SOURCE"}
    assert len(out) == 3, "the all-null row should be dropped"
    assert list(out["STATION_ID"]) == ["4012403", "4012403", "401HP5R"], "sorted by station, time"

    first, no_temp, other = out.to_dict("records")
    assert first["TEMPERATURE_C"] == -10.5 and first["DATA_QUALITY_FLAG"] == "OBSERVED"
    assert no_temp["DATA_QUALITY_FLAG"] == "NULL"
    assert (other["DATE_KEY"], other["OBSERVATION_HOUR"]) == (20231231, 23)
    assert set(out["SOURCE"]) == {"GOV_CANADA"}


def test_file_without_timestamp_is_skipped(tmp_path, run_05):
    _write_raw(tmp_path, "4012403", 2024, [_row("4012403", "2024-06-01 12:00", **{TEMP: 20})])
    _write_raw(tmp_path, "4012410", 2024, [{"Climate ID": "4012410", "Something": 1}],
               columns=["Climate ID", "Something"])
    out = run_05()
    assert set(out["STATION_ID"]) == {"4012403"}


def test_no_raw_files_is_an_error(tmp_path, run_05):
    (tmp_path / "data" / "raw" / "observations").mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        run_05()
