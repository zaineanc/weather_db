"""
Local data integrity - reads data/ and logs/ only, never writes.

Run after a pipeline run (or any time) to check that the CSVs 06 is about to
load are consistent with each other and with the bronze tables. Each test
skips if the file it needs hasn't been produced yet. Findings that deserve a
look but aren't necessarily wrong are reported as DataWarnings in the summary.
"""

import datetime
import re
import warnings

import pandas as pd
import pytest

from _support import (CLEANED, LOG_DIR, RAW_OBS, ROOT, SCRIPT, DataWarning, bronze_schema,
                      haversine_km, load_definitions)

pytestmark = pytest.mark.data

RENAME       = load_definitions(SCRIPT["05"], "RENAME")["RENAME"]
START_YEAR   = load_definitions(SCRIPT["04"], "START_YEAR")["START_YEAR"]
PROVINCE_MAP = load_definitions(SCRIPT["04"], "PROVINCE_MAP")["PROVINCE_MAP"]
MAX_DISTANCE = load_definitions(SCRIPT["03"], "MAX_DISTANCE_KM")["MAX_DISTANCE_KM"]

TODAY        = datetime.date.today()
MAX_AGE_DAYS = 45          # newest observation per station must be at least this recent

# Plausible physical ranges for hourly prairie observations
RANGES = {
    "TEMPERATURE_C":         (-60, 50),
    "DEW_POINT_C":           (-70, 40),
    "RELATIVE_HUMIDITY_PCT": (0, 100),
    "STATION_PRESSURE_KPA":  (80, 110),
    "WIND_SPEED_KMH":        (0, 250),
    "WIND_DIRECTION_DEG":    (0, 36),     # tens of degrees
}

RAW_NAME = re.compile(r"climate_hourly_([A-Z]{2})_(\w+)_(\d{4})_P1H\.csv")


def _need(path):
    if not path.exists():
        pytest.skip(f"{path.relative_to(ROOT)} not found - run the pipeline first")
    return path


@pytest.fixture(scope="module")
def wells():
    return pd.read_csv(_need(CLEANED / "well_locations.csv"), dtype={"WELL_LOCATION": str})


@pytest.fixture(scope="module")
def stations():
    return pd.read_csv(_need(CLEANED / "dim_weather_station.csv"), dtype={"STATION_ID": str})


@pytest.fixture(scope="module")
def asset_map():
    return pd.read_csv(_need(CLEANED / "station_asset_map.csv"),
                       dtype={"WELL_LOCATION": str, "STATION_ID": str})


@pytest.fixture(scope="module")
def to_download():
    return pd.read_csv(_need(CLEANED / "stations_to_download.csv"), dtype={"STATION_ID": str})


@pytest.fixture(scope="module")
def obs():
    # keep_default_na=False: pandas would otherwise read the "NULL" quality flag as missing
    return pd.read_csv(_need(CLEANED / "fact_weather_observations.csv"), dtype={"STATION_ID": str},
                       parse_dates=["OBSERVATION_TIMESTAMP"], low_memory=False,
                       keep_default_na=False, na_values=[""])


def _sample(series, n=5):
    return ", ".join(map(str, list(series)[:n]))


# Wells and the well-to-station map

def test_wells_are_unique_and_located(wells):
    assert wells["WELL_LOCATION"].notna().all() and wells["WELL_LOCATION"].is_unique
    bad = wells[~wells["LATITUDE"].between(48.9, 60.1) | ~wells["LONGITUDE"].between(-120.1, -97.4)]
    assert bad.empty, f"wells outside AB/SK: {_sample(bad['WELL_LOCATION'])}"


def test_every_well_is_mapped_exactly_once(wells, asset_map):
    assert asset_map["WELL_LOCATION"].is_unique, "a well maps to more than one station"
    unknown = set(asset_map["WELL_LOCATION"]) - set(wells["WELL_LOCATION"])
    assert not unknown, f"map has wells not in well_locations.csv: {_sample(sorted(unknown))}"
    unmapped = set(wells["WELL_LOCATION"]) - set(asset_map["WELL_LOCATION"])
    if unmapped:
        warnings.warn(f"{len(unmapped)} wells have no station (03 found none): "
                      f"{_sample(sorted(unmapped))}", DataWarning)


def test_map_coordinates_match_their_sources(wells, stations, asset_map):
    m = asset_map.merge(wells, on="WELL_LOCATION").merge(
        stations[["STATION_ID", "LATITUDE", "LONGITUDE", "COVERAGE_TIER"]],
        on="STATION_ID", suffixes=("", "_STN"))
    assert len(m) == len(asset_map), "map refers to wells or stations that no longer exist"
    assert (m["WELL_LAT"] - m["LATITUDE"]).abs().max() < 1e-6
    assert (m["WELL_LON"] - m["LONGITUDE"]).abs().max() < 1e-6
    assert (m["STATION_LAT"] - m["LATITUDE_STN"]).abs().max() < 1e-6
    assert (m["STATION_LON"] - m["LONGITUDE_STN"]).abs().max() < 1e-6
    assert (m["COVERAGE_TIER"] == m["COVERAGE_TIER_STN"]).all()


def test_map_distances_are_correct(asset_map):
    recomputed = asset_map.apply(lambda r: haversine_km(r["WELL_LAT"], r["WELL_LON"],
                                                        r["STATION_LAT"], r["STATION_LON"]), axis=1)
    off = asset_map[(recomputed - asset_map["DISTANCE_KM"]).abs() > 0.01]
    assert off.empty, f"DISTANCE_KM doesn't match coordinates for {_sample(off['WELL_LOCATION'])}"
    far = asset_map[asset_map["DISTANCE_KM"] > MAX_DISTANCE]
    if not far.empty:
        warnings.warn(f"{len(far)} wells are over {MAX_DISTANCE} km from their station", DataWarning)


# Stations

def test_stations_are_unique_with_valid_tiers(stations):
    assert stations["STATION_ID"].is_unique
    assert set(stations["COVERAGE_TIER"]) <= {"FULL", "PARTIAL"}


def test_download_list_matches_the_map(stations, asset_map, to_download):
    assert to_download["STATION_ID"].is_unique
    assert set(to_download["STATION_ID"]) <= set(stations["STATION_ID"])
    assert set(to_download["STATION_ID"]) == set(asset_map["STATION_ID"]), \
        "stations_to_download.csv and station_asset_map.csv disagree"
    unknown = set(to_download["PROVINCE"].str.upper()) - PROVINCE_MAP.keys()
    assert not unknown, f"04 would skip stations in {unknown}"


@pytest.mark.parametrize("csv_name, table", [
    ("dim_weather_station.csv", "weather_station"),
    ("station_asset_map.csv", "station_asset_map"),
    ("fact_weather_observations.csv", "weather_observations"),
])
def test_values_fit_their_bronze_columns(csv_name, table):
    """What 06's to_sql would reject or truncate."""
    df = pd.read_csv(_need(CLEANED / csv_name), dtype=str, low_memory=False)
    schema = bronze_schema()[table]
    problems = []
    for col in df.columns:
        if col not in schema:
            problems.append(f"{col}: no such column in bronze.{table}")
            continue
        kind, length = schema[col]
        values = df[col].dropna()
        if kind in ("VARCHAR", "NVARCHAR") and length:
            long_ = values[values.str.len() > length]
            if len(long_):
                problems.append(f"{col}: {len(long_)} values over {kind}({length}), e.g. {long_.iloc[0]!r}")
        elif kind in ("INT", "FLOAT"):
            nums = pd.to_numeric(values, errors="coerce")
            if nums.isna().any():
                problems.append(f"{col}: non-numeric values, e.g. {values[nums.isna()].iloc[0]!r}")
            if kind == "INT" and (nums.dropna() % 1 != 0).any():
                problems.append(f"{col}: non-integer values in an INT column")
        elif kind == "DATETIME":
            if pd.to_datetime(values, errors="coerce").isna().any():
                problems.append(f"{col}: unparseable timestamps")
    assert not problems, "\n".join(problems)


# Observations

def test_one_row_per_station_hour(obs):
    assert obs["OBSERVATION_TIMESTAMP"].notna().all(), "rows without a timestamp"
    dupes = obs[obs.duplicated(["STATION_ID", "OBSERVATION_TIMESTAMP"], keep=False)]
    assert dupes.empty, f"{len(dupes)} duplicated station-hours, e.g. {dupes.iloc[0].to_dict()}"


def test_derived_columns_match_the_timestamp(obs):
    ts = obs["OBSERVATION_TIMESTAMP"]
    assert (obs["DATE_KEY"] == ts.dt.year * 10000 + ts.dt.month * 100 + ts.dt.day).all()
    assert (obs["OBSERVATION_HOUR"] == ts.dt.hour).all()
    assert (obs["DATA_QUALITY_FLAG"] == obs["TEMPERATURE_C"].isna().map(
        {True: "NULL", False: "OBSERVED"})).all()


def test_observations_cover_exactly_the_mapped_stations(obs, to_download):
    got, want = set(obs["STATION_ID"]), set(to_download["STATION_ID"])
    assert not want - got, f"mapped stations with no observations: {want - got}"
    assert not got - want, f"observations for unmapped stations: {got - want}"


@pytest.mark.parametrize("column", RANGES)
def test_measurements_are_physically_plausible(obs, column):
    low, high = RANGES[column]
    values = obs[column].dropna()
    bad = obs.loc[values.index[~values.between(low, high)]]
    assert bad.empty, (f"{len(bad)} {column} values outside [{low}, {high}], e.g. "
                       f"{bad.iloc[0][['STATION_ID', 'OBSERVATION_TIMESTAMP', column]].to_dict()}")


def test_no_future_timestamps(obs):
    assert obs["OBSERVATION_TIMESTAMP"].max() <= pd.Timestamp.now() + pd.Timedelta(days=1)


def test_every_station_is_current(obs):
    latest = obs.groupby("STATION_ID")["OBSERVATION_TIMESTAMP"].max()
    stale = latest[latest < pd.Timestamp(TODAY - datetime.timedelta(days=MAX_AGE_DAYS))]
    assert stale.empty, f"no data in {MAX_AGE_DAYS} days (run the pipeline, or a station stopped " \
                        f"reporting): {stale.dt.date.to_dict()}"


def test_full_stations_have_every_year(obs, to_download):
    last_year = TODAY.year if TODAY.month > 1 else TODAY.year - 1
    years = obs.groupby("STATION_ID")["YEAR_NUM"].unique().apply(set)
    for _, stn in to_download.iterrows():
        missing = set(range(START_YEAR, last_year + 1)) - years.get(stn["STATION_ID"], set())
        if not missing:
            continue
        message = f"{stn['STATION_ID']} ({stn['STATION_NAME']}) has no data for {sorted(missing)}"
        if stn["COVERAGE_TIER"] == "FULL":
            pytest.fail(message)
        warnings.warn(message + " (PARTIAL station)", DataWarning)


# Raw files from 04

def test_raw_files_are_named_and_filed_correctly(to_download):
    _need(RAW_OBS)
    problems = []
    for f in RAW_OBS.glob("*/*.csv"):
        m = RAW_NAME.fullmatch(f.name)
        if not m:
            problems.append(f"unexpected file {f.relative_to(RAW_OBS)}")
        elif m.group(2) != f.parent.name:
            problems.append(f"{f.relative_to(RAW_OBS)} is in the wrong station folder")
        elif m.group(1) not in PROVINCE_MAP.values():
            problems.append(f"{f.name}: unknown province code {m.group(1)}")
    assert not problems, "\n".join(problems)

    orphans = {d.name for d in RAW_OBS.iterdir() if d.is_dir()} - set(to_download["STATION_ID"])
    if orphans:
        warnings.warn(f"raw folders for unmapped stations {sorted(orphans)} - the next 04 run "
                      f"DELETES them; back them up if ECCC no longer has the files", DataWarning)


def test_raw_files_have_the_expected_ecc_layout():
    """Header and encoding drift here would make 05 pass columns through un-renamed."""
    files = sorted(_need(RAW_OBS).glob("*/*.csv"))
    if not files:
        pytest.skip("no raw files")
    problems = []
    for f in files:
        content = f.read_bytes()
        if len(content) < 200:
            problems.append(f"{f.name}: under 200 bytes (truncated?)")
            continue
        if content.startswith(b"\xef\xbb\xbf"):
            problems.append(f"{f.name}: starts with a UTF-8 BOM - 05 reads latin-1")
        header = pd.read_csv(f, encoding="latin-1", nrows=1, dtype=str)
        missing = set(RENAME) - set(header.columns)
        if missing:
            problems.append(f"{f.name}: missing ECCC columns {sorted(missing)}")
        elif str(header["Climate ID"].iloc[0]) != f.parent.name:
            problems.append(f"{f.name}: Climate ID {header['Climate ID'].iloc[0]} != folder")
    assert not problems, "\n".join(problems)


def test_last_download_had_no_failures():
    log = RAW_OBS / "download_failures.log"
    if log.exists() and log.read_text().strip():
        lines = log.read_text().split()
        warnings.warn(f"04 logged {len(lines)} failed downloads: {_sample(lines)}", DataWarning)


# Run logs

def test_latest_run_succeeded():
    logs = sorted(LOG_DIR.glob("run_*.log")) if LOG_DIR.exists() else []
    if not logs:
        pytest.skip("no run logs yet")
    text = logs[-1].read_text(encoding="utf-8", errors="replace")
    last_run = text.rsplit("Monthly weather pipeline started", 1)[-1]
    assert "Pipeline completed successfully" in last_run, \
        f"the last run in {logs[-1].name} did not complete - see the log"
    age = TODAY - datetime.datetime.strptime(logs[-1].stem[4:], "%Y%m%d").date()
    if age.days > 35:
        warnings.warn(f"last pipeline run was {age.days} days ago ({logs[-1].name})", DataWarning)
