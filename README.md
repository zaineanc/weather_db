# weather_db

ETL pipeline that links Chirality's wells to nearby Environment and Climate Change Canada (ECCC) weather stations, downloads hourly weather observations, and loads everything into SQL Server for Power BI reporting.

## Pipeline overview

```
dbo._PbC_WellHierarchy (well_id, uwi)
        |
        v
01_extract_wells_from_db.py  ->  well_locations.csv
                                        |
ECCC station inventory (live download)  |
        |                               |
        v                               v
02_clean_stations.py  ->  dim_weather_station.csv
        |                               |
        +---------------+---------------+
                        |
                        v
        03_proximity_match.py  ->  station_asset_map.csv, stations_to_download.csv
                        |
                        v
        04_download_observations.py  ->  raw ECCC hourly CSVs (data/raw/observations/)
                        |
                        v
        05_clean_observations.py  ->  fact_weather_observations.csv
                        |
                        v
        06_load_to_ssms.py  ->  bronze schema  ->  stored procedures  ->  weather schema
                        |
                        v
              weather.VW_FACT_WEATHER_DAILY  ->  Power BI
```

Data has two sources:
- **Well locations** come from `dbo._PbC_WellHierarchy` in the Azure SQL database (`PowerbyChirality`), filtered to actual wellbores (`type` of `Well` or `Injection Well`). Each well has a UWI (Unique Well Identifier) in Dominion Land Survey (DLS) format, either dashed (`100/04-26-068-09W5/00`) or compact with no separators (`100042606809W500`). The table also contains non-well facility rows (batteries, treaters, measure points) that are excluded since they have no DLS location of their own.
- **Weather data** comes from ECCC's MSC Datamart (`dd.weather.gc.ca`), a public source of the official station inventory and hourly climate observations for Canada.

## Scripts

### 01_extract_wells_from_db.py

Reads `dbo._PbC_WellHierarchy` (well_id, uwi), keeping only active wellbores (`active = 'Y'`, `type IN ('Well', 'Injection Well')`), and converts each UWI into a WGS84 latitude/longitude using the standard DLS grid math (meridian, township, range, section, legal subdivision). Both the dashed and compact UWI formats are supported. UWIs that don't match either format are skipped and logged.

The pipeline is keyed at the well level, not the cost-centre level - multiple wells can share a cost centre, and each gets its own row and its own nearest-station match.

- Reads: `dbo._PbC_WellHierarchy`
- Writes: `data/cleaned/well_locations.csv` (WELL_LOCATION=well_id, LATITUDE, LONGITUDE)

### 02_clean_stations.py

Downloads the current ECCC station inventory CSV and filters it down to Alberta and Saskatchewan stations. Each station is tagged with a coverage tier:

- **FULL** hourly data from 2021 through 2026 (preferred)
- **PARTIAL** hourly data from 2021 through 2024, used as a fallback when no FULL station is close enough

Provincial (non-ECCC) stations that aren't available on the Datamart are excluded.

- Reads: ECCC station inventory (live download, cached to `data/raw/station_inventory.csv`)
- Writes: `data/cleaned/dim_weather_station.csv`

### 03_proximity_match.py

Matches every well to its nearest usable weather station using the haversine distance formula. Matching is a two-pass process:

1. Find the nearest FULL-tier station and confirm it actually has data on the Datamart (a single validation request per station, cached so each station is only checked once).
2. If that nearest FULL station is more than 50 km away, also check PARTIAL-tier stations and use whichever is closer.

Wells whose final match is still more than 100 km away are flagged with a warning but still included.

- Reads: `data/cleaned/well_locations.csv`, `data/cleaned/dim_weather_station.csv`
- Writes: `data/cleaned/station_asset_map.csv` (well-to-station mapping and distance), `data/cleaned/stations_to_download.csv` (deduplicated list of stations actually needed)

### 04_download_observations.py

Bulk-downloads hourly observation CSVs from the ECCC Datamart, one file per station per year (2021 through 2026), for only the stations that came out of the proximity match. Downloads are resumable: files for past years that already exist on disk are skipped, but the current year is always re-downloaded to pick up new hours. Failed downloads are retried up to three times and logged to `download_failures.log`. Station folders that are no longer needed (e.g. after a re-run of the proximity match) are removed.

- Reads: `data/cleaned/stations_to_download.csv`
- Writes: `data/raw/observations/{station_id}/climate_hourly_{PROV}_{station_id}_{year}_P1H.csv`

### 05_clean_observations.py

Reads every raw hourly CSV under `data/raw/observations/`, renames ECCC's columns to schema-friendly names (e.g. `Temp (°C)` becomes `TEMPERATURE_C`), and derives a few helper columns (`OBSERVATION_HOUR`, `DATE_KEY`, `DATA_QUALITY_FLAG`). No columns are dropped here; picking which columns matter for reporting is left to the stored procedures in SQL Server. Rows where every weather measurement is null are removed, and everything is combined into one file sorted by station and timestamp.

- Reads: `data/raw/observations/**/*.csv`
- Writes: `data/cleaned/fact_weather_observations.csv`

### 06_load_to_ssms.py

Loads the cleaned CSVs into SQL Server in two stages:

1. **Bronze load** - appends `dim_weather_station.csv`, `fact_weather_observations.csv`, and `station_asset_map.csv` into the `bronze` schema. Before inserting, each load checks which rows already exist in bronze (by station ID, or by station ID and timestamp for observations) and skips them, so re-running the pipeline never creates duplicates.
2. **Analytics upsert** - calls three stored procedures (`usp_transform_stations`, `usp_transform_asset_map`, `usp_transform_observations`) that read from bronze and upsert into the `weather` schema, which is what Power BI consumes.

Every row loaded in a run is tagged with `CreatedBy = "PyScript{YYYYMMDD}"`.

- Reads: `data/cleaned/dim_weather_station.csv`, `data/cleaned/fact_weather_observations.csv`, `data/cleaned/station_asset_map.csv`
- Writes: `bronze.weather_station`, `bronze.weather_observations`, `bronze.station_asset_map`, then `weather.DIM_WEATHER_STATION`, `weather.DIM_STATION_ASSET_MAP`, `weather.FACT_WEATHER_OBSERVATIONS`

## Run order

**One-time setup** (only needed once, or again if new wells/cost centres are added):

```
01 -> 02 -> 03 -> 04 -> 05 -> 06`
```

**Monthly incremental run** (automated by `run_monthly.bat` via Windows Task Scheduler, day 1 of each month at 2:00 AM):

```
04 -> 05 -> 06
```

Scripts 01 through 03 only need to be re-run when wells are added, retired, or reassigned in `dbo._PbC_WellHierarchy`.

## SQL scripts

The `sql/` folder contains the schema and logic that backs the pipeline. Run these once, in order, before the first pipeline run.

### 01_create_bronze_tables.sql

Creates the `bronze` schema and three raw staging tables: `bronze.weather_station`, `bronze.weather_observations`, and `bronze.station_asset_map`. These mirror the cleaned CSVs column for column, nothing is dropped. Bronze is append-only; every table has the standard audit columns (Id, GUID, IsDeleted, CreatedBy/On, UpdatedBy/On, DeletedBy/On). Indexes support the dedup lookups used later by script 06 and by the stored procedures.

### 02_create_analytics_tables.sql

Creates the `weather` schema and the three tables that Power BI's reporting layer is built on:

- `weather.DIM_WEATHER_STATION` - one row per station, STATION_ID as a unique business key
- `weather.FACT_WEATHER_OBSERVATIONS` - one row per station per hour, unique on (STATION_ID, OBSERVATION_TIMESTAMP), foreign key back to DIM_WEATHER_STATION
- `weather.DIM_STATION_ASSET_MAP` - one row per well, unique on CC_NUM (a `well_id` from `dbo._PbC_WellHierarchy`), foreign key to DIM_WEATHER_STATION

Only the columns actually needed for reporting are kept here; this is a slimmer, dimensional version of what's in bronze. Run after 01 and before 03.

### 03_create_stored_procedures.sql

Creates three stored procedures that move data from bronze into the analytics schema. Each is safe to re-run (dropped and recreated) and must be run in this order by script 06:

1. `usp_transform_stations` - updates metadata for stations already in DIM_WEATHER_STATION (name, coordinates, coverage years can change between inventory downloads), then inserts any brand-new stations. Deduplicates bronze rows per STATION_ID using ROW_NUMBER, keeping only the latest.
2. `usp_transform_asset_map` - removes mappings where a well's assigned station has changed, then inserts new or updated well-to-station mappings. Must run before `usp_transform_observations` so observations are scoped against the current mapping.
3. `usp_transform_observations` - removes observations for stations no longer mapped to any well, then inserts new hourly rows for stations that are currently mapped. Deduplicates on (STATION_ID, OBSERVATION_TIMESTAMP), which also protects against the duplicate rows bronze can pick up from overlapping ECCC year-boundary files.

### 04_create_fact_view.sql

Creates `weather.VW_FACT_WEATHER_DAILY`, the view Power BI connects to. It joins the fact table to the station dimension and the asset map, then reaches out to `dbo._PbC_WellHierarchy` (by `well_id`) and, through it, `dbo.CostCenters` (by `costcenter`) to pull in a friendly name, area, and producing zone for each well. Both of those lookups are LEFT JOINs, so a well that's missing from `dbo._PbC_WellHierarchy` or has no linked cost centre still shows up with its weather data, just without those labels. The view aggregates hourly observations up to one row per well per day: min/max/average temperature, average humidity, wind speed and pressure, heating and cooling degree days (base 18 degrees C), and a count of observed versus null hours for data quality tracking. Run this last, after all tables have been created and loaded at least once.

### migrate_asset_map_to_wellhierarchy_20260715.sql

One-time cleanup, run once when switching the well source from `dbo.CostCenters` to `dbo._PbC_WellHierarchy`. Every prior run had stored `dbo.CostCenters.Code`-style values in `weather.DIM_STATION_ASSET_MAP.CC_NUM` and `bronze.station_asset_map.WELL_LOCATION`; left in place, those old rows would sit alongside the new `well_id`-style rows and double-count a shared station's observations in `VW_FACT_WEATHER_DAILY`. This soft-deletes any row whose key doesn't match a `well_id` in `dbo._PbC_WellHierarchy`. Wrapped in an explicit transaction so the row counts can be reviewed before committing, not part of the regular 01-04 setup sequence.

## Setup

1. Create `config.py` in the project root (not committed to version control) with `DB_SERVER`, `DB_NAME`, `DB_USERNAME`, `DB_PASSWORD`, and `CONN_STRING` - see the top of any script for the expected format.
2. Set up the Python virtual environment at `venv/`.
3. Run the SQL scripts in order: 01, 02, 03, then the Python scripts 01 through 06, then SQL script 04.
4. For ongoing monthly updates, schedule `run_monthly.bat` in Windows Task Scheduler (day 1 of each month, 2:00 AM).
