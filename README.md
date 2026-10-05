# weather_db

This project connects Chirality's wells to nearby weather stations, downloads the hourly weather history for those stations, and loads everything into SQL Server so it can be used in Power BI.

In short: every well gets matched to its closest usable weather station, and every hour of weather data for that station (temperature, wind, humidity, pressure, and more) becomes available for reporting alongside that well.

## How it works, in plain terms

1. We pull the list of wells from the company database.
2. We pull the list of Canadian weather stations from Environment Canada.
3. We match each well to the nearest weather station that actually has good data.
4. We download the hourly weather history for just the stations we need.
5. We clean that data up and load it into SQL Server.
6. Power BI reads from a single view in SQL Server that has everything already combined and summarized by day.

Here is the same flow as a diagram:

```
Company database (wells)              Environment Canada (weather stations)
        |                                          |
        v                                          v
  well_locations.csv                     dim_weather_station.csv
        |                                          |
        +--------------------+--------------------+
                             |
                             v
                  Match each well to its
                  nearest usable station
                             |
                             v
                  station_asset_map.csv
                  stations_to_download.csv
                             |
                             v
                  Download hourly weather
                  data for those stations
                             |
                             v
                  Clean and combine it into
                  one file
                             |
                             v
                  Load everything into SQL Server
                  (bronze tables, then cleaned-up
                  tables for reporting)
                             |
                             v
                  One summary view, ready for
                  Power BI
```

## Where the data comes from

**Wells** come from the `dbo._PbC_WellHierarchy` table in the company's Azure SQL database (the same database this pipeline writes into, called `PowerbyChirality`). We only keep real wells and injection wells, not things like batteries or treaters, since those don't have their own drilling location. Each well has a UWI (a standard Canadian well identifier) that tells us exactly where it was drilled, and we convert that into a latitude and longitude.

**Weather data** comes from Environment and Climate Change Canada's public data source (called the MSC Datamart). This gives us both the list of weather stations across Canada and the hourly weather readings for each one, going back to 2021.

## The Python scripts

These live in the `scripts/` folder and are numbered in the order they run.

### 01_extract_wells_from_db.py

Pulls the well list from the database and works out the latitude and longitude of every well from its UWI.

- Reads from: `dbo._PbC_WellHierarchy`
- Writes to: `data/cleaned/well_locations.csv`

### 02_clean_stations.py

Downloads the current list of Environment Canada weather stations and narrows it down to stations in Alberta and Saskatchewan that have enough years of hourly data to be useful. Stations are marked as either having full coverage (2021 through 2026) or partial coverage (2021 through 2024), so we have a fallback if the best station isn't close enough.

- Reads from: Environment Canada (downloaded live)
- Writes to: `data/cleaned/dim_weather_station.csv`

### 03_proximity_match.py

For every well, finds the closest weather station that we've confirmed actually has usable data. If the closest full-coverage station is too far away, it will also check partial-coverage stations and use whichever one is actually closer.

- Reads from: `well_locations.csv`, `dim_weather_station.csv`
- Writes to: `station_asset_map.csv` (which well goes with which station) and `stations_to_download.csv` (the short list of stations we actually need)

### 04_download_observations.py

Downloads the hourly weather history, one file per station per year, for only the stations we actually need. It skips files it already has for past years, but always re-downloads the current year so it stays up to date.

- Reads from: `stations_to_download.csv`
- Writes to: `data/raw/observations/`

### 05_clean_observations.py

Takes all those raw weather files and combines them into one clean file, with easier to understand column names and a few helpful extra columns (like the date and hour of each reading).

- Reads from: `data/raw/observations/`
- Writes to: `data/cleaned/fact_weather_observations.csv`

### 06_load_to_ssms.py

Loads everything into SQL Server. First it loads the raw, cleaned CSV files into a set of "bronze" tables (nothing is thrown away here, and the script is careful never to load the same row twice). Then it runs three stored procedures in SQL Server that take that raw data and turn it into the tidy tables Power BI actually uses.

- Reads from: the cleaned CSV files
- Writes to: SQL Server (bronze tables, then the reporting tables)

## Running the pipeline

**Setting it up for the first time**, run everything in this order:

```
01 -> 02 -> 03 -> 04 -> 05 -> 06
```

**Every month**, only a smaller part needs to run again, since the list of wells rarely changes but the weather data does. This is automated by `run_monthly.bat`, which runs:

```
04 -> 05 -> 06
```

This is scheduled through Windows Task Scheduler to run automatically on the 1st of every month at 2:00 AM.

You only need to re-run scripts 01 through 03 if wells are added, retired, or reassigned to a different cost centre.

**Running or stopping it by hand**: `main.py` opens a small menu (the code lives in `pipeline_control.py`, which you can also run directly):

```
venv\Scripts\python.exe main.py
```

- **Monthly run** runs `run_monthly.bat`, exactly what the scheduled task runs.
- **Manual run** runs `run_now.bat`: the same run, plus a pass/fail summary at the end.
- **Stop** stops a pipeline that is already running, even one started by the scheduled task or by double-clicking a `.bat` file.
- **Status** shows whether a pipeline is running.

Every run and every stop asks you to type `yes` first, because the run writes to the production database. While a run is going, press Ctrl+C to be asked whether to stop it. Only one copy of the script can be open at a time, and it refuses to start a run while another pipeline is already running. You can skip the menu with `--monthly`, `--manual`, `--stop` or `--status`; it still asks you to confirm.

## The SQL scripts

These live in the `sql/` folder. The four numbered scripts (01 through 04) set up everything the pipeline needs and only need to be run once, in order, before the pipeline's first run.

### 01_create_bronze_tables.sql

Sets up the "bronze" area of the database. This is where raw data lands first, exactly as it came in, with nothing removed. Data is never deleted here, only added to.

### 02_create_analytics_tables.sql

Sets up the tidy, reporting-friendly tables that Power BI actually reads from. These only keep the columns that matter for reporting.

### 03_create_stored_procedures.sql

Sets up three stored procedures that take the raw bronze data and turn it into clean rows in the reporting tables, making sure nothing gets duplicated along the way.

### 04_create_fact_view.sql

Creates the one view that Power BI connects to. It combines the weather data, the station information, and the well information into a single table with one row per well per day, including daily high and low temperatures, average wind speed, and a couple of other useful summaries. This should always be run last, after the tables above have been created and loaded with data at least once.

There are also a few one-off scripts in this folder (with a date in their name) that were used for specific cleanup or migration jobs. They are not part of the regular setup and are kept only as a record of what was done and why.

## Tests

The `tests/` folder holds non-destructive checks for the scripts, the batch files, the local data and the data sources. Run `venv\Scripts\python.exe -m pytest` for the offline checks, and add `--network` (ECCC) or `--db` (read-only production checks). See [tests/README.md](tests/README.md).

## Setting up from scratch

1. Create a `config.py` file in the project folder with your database connection details. This file is never committed to version control since it holds a password. Ask Jaco for SSMS login credentials
2. Set up the Python virtual environment in the `venv/` folder and install the required packages.
3. Run the SQL setup scripts in order: `sql/01`, then `sql/02`, then `sql/03`.
4. Run the Python scripts in order: `01` through `06`.
5. Run `sql/04_create_fact_view.sql`.
6. Schedule `run_monthly.bat` in Windows Task Scheduler so the pipeline keeps itself up to date automatically.
