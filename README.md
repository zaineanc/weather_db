# weather_db

Matches each of Chirality's wells to its nearest usable Environment Canada weather station, downloads that station's hourly weather history, and loads it into the `PowerbyChirality` SQL Server database, where a Power BI dashboard reads it.

`PowerbyChirality` is the database behind the **Allied Energy PowerPage Report and its dashboards**, so other reports depend on it too.

**Start here:**

- New to the project (e.g. an intern taking it over)? Read [New to this project?](#new-to-this-project) first.
- Setting up on a new computer? Go to [Setting up a new computer](#setting-up-a-new-computer).
- Want to run, stop or check the pipeline? Go to [Day-to-day use](#day-to-day-use).
- Something went wrong? Go to [Troubleshooting](#troubleshooting).

> **The database is live production.** The Allied Energy PowerPage Report and its dashboards read from it, and some of its weather history exists nowhere else. Never re-run the setup SQL scripts or scripts 01–03 unless you mean to. The sections below explain why.

---

## New to this project?

If you're picking this project up, for example as an intern:

1. **Get database access first.** Ask **Laura, Jaco, Zaine or Parnian** for credentials to the `PowerbyChirality` SQL Server database. You need them for `config.py` (setup step 3), and they're the same login you use in SSMS.
   - Keep the credentials private. Put them only in `config.py`, never in chat, email, screenshots or committed files.
   - Ask the same people if you're unsure whether something is safe to run against the database.
2. **Know what the database supports.** `PowerbyChirality` backs the Allied Energy PowerPage Report and its dashboards. A mistake there is visible to everyone who uses those reports, not just this project.
3. **Set up your computer:** follow [Setting up a new computer](#setting-up-a-new-computer).
4. **Learn the day-to-day:** read [Day-to-day use](#day-to-day-use). Most months, the only job is checking that the scheduled run succeeded.
5. **Before changing anything that writes to the database** (script 06, the `.bat` files, anything in `sql/`, or re-running 01–03), talk to one of the people above.

---

## Setting up a new computer

This takes about 15 minutes. You **don't** create any tables: the database already exists, and this only sets up your computer to run the pipeline.

### What you need first

| You need | Why | How to check |
|---|---|---|
| Windows 10 or 11 | The pipeline uses `.bat` files and Task Scheduler | — |
| Python 3.13 | Runs the scripts | `py -3.13 --version` |
| ODBC Driver 18 for SQL Server | Lets Python talk to the database | PowerShell: `Get-OdbcDriver -Name "ODBC Driver 18 for SQL Server"` |
| Credentials for the `PowerbyChirality` database | Go in `config.py` | Ask Laura, Jaco, Zaine or Parnian |
| The office network | The database only accepts connections from the office | — |
| A copy of `data\cleaned\` | Holds the well-to-station matches (not in git) | Copy it from the computer that runs the pipeline now |

If something is missing:
- **Python:** install Python 3.13 (64-bit) from python.org and tick "Add python.exe to PATH".
- **ODBC Driver 18:** install "ODBC Driver 18 for SQL Server" from Microsoft. This needs admin rights.

### Steps

Run these in a terminal (Command Prompt or PowerShell).

**1. Get the code**

```
git clone https://github.com/zaineanc/weather_db.git
cd weather_db
```

**2. Create the Python environment**

```
py -3.13 -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
```

**3. Add your database login**

```
copy config.example.py config.py
```

Open `config.py` and fill in `USERNAME` and `PASSWORD` with the `PowerbyChirality` credentials. If you don't have them yet, ask Laura, Jaco, Zaine or Parnian. Git ignores this file, so it never gets committed. Don't put the password anywhere else.

**4. Copy the data folder**

From the computer that runs the pipeline now, copy these into the same places in your project folder:

- `data\cleaned\` (**required**)
- `data\raw\observations\` (recommended; without it the first run downloads every year again from Environment Canada)

The easiest way is to zip just the `data` folder on the old computer, then unzip it into the new project folder so the two `data` folders merge. See [Files git doesn't track](#files-git-doesnt-track) for what to copy and what to leave behind.

Don't recreate these files by running scripts 01–03. They decide which well uses which station. A fresh match can come out differently, and the next load then permanently removes the old matches' history from the dashboard. See [When wells change](#when-wells-change-re-running-01-03).

**5. Check the setup**

```
venv\Scripts\python.exe -m pytest
```

You should see something like `261 passed, 13 skipped, 3 xfailed`. The 3 `xfailed` are known bugs and are expected (see [tests/README.md](tests/README.md)).

**6. Do a first run (on the office network)**

```
venv\Scripts\python.exe main.py
```

Choose **2** (Manual run) and type `yes`. It usually takes about a minute and ends with "Pipeline finished OK". The details are in `logs\run_YYYYMMDD.log`.

**7. Schedule the monthly run**

Only **one** computer should run the schedule. If another computer already has it, pause or remove it there first (same menu, options 2 and 4).

```
venv\Scripts\python.exe main.py
```

Choose **5** (Monthly schedule), then **1** (Set up or change the schedule). Press Enter at each question to accept the recommended answer:

| Question | Recommended | Why |
|---|---|---|
| How often? | First weekday of each month | Always lands on a work day |
| Which weekday? | Tuesday | First Mondays include long weekends (Heritage/Saskatchewan Day in August, Labour Day in September) |
| What time? | 10:00 | Must be during office hours. The database only accepts the office network |
| Run at your next login if missed? | Yes | Catches up if your computer was off or you were away |

It shows a summary, including the date of the first run, and saves only after you type `yes`. The first run is never the same day you set it up. To check the schedule later, choose **5** again.

- **Runs as you, only while you're logged in.** No password is stored, and `main.py` can see and stop the scheduled run.
- **If a run is missed** (computer off, or you weren't logged in), it starts as soon as you next log in.
- **If it starts away from the office**, 06 can't connect and nothing is written. Do a Manual run once you're back.

<details>
<summary>Prefer to set it up by hand in Task Scheduler?</summary>

1. Open **Task Scheduler**, then **Create Task** (not "Create Basic Task"). Name it `weather_db monthly`.
2. **Triggers**, then **New**: Monthly. Tick "On", choose "First" and "Tuesday", select all months, start `10:00 AM`.
3. **Actions**, then **New**: "Start a program".
   - Program: `cmd.exe`
   - Arguments: `/c "C:\full\path\to\weather_db\run_monthly.bat"`
4. **Conditions**: on a laptop, untick "Start the task only if the computer is on AC power".
5. **Settings**: tick "Run task as soon as possible after a scheduled start is missed".
6. **General**: keep "Run only when user is logged on".

</details>

---

## Day-to-day use

### Run or stop the pipeline by hand

```
venv\Scripts\python.exe main.py
```

| Option | What it does |
|---|---|
| 1 Monthly run | Runs `run_monthly.bat`, exactly what the schedule runs |
| 2 Manual run | Same run, plus a pass/fail summary and "press any key" at the end |
| 3 Stop | Stops a running pipeline, including one started by the schedule or by double-clicking a `.bat` |
| 4 Status | Shows whether a pipeline is running, the automation (when it runs, and whether it is **active**, **paused** or **running now**), its last result, and the latest log |
| 5 Monthly schedule | Shows the schedule (next run, last result). Lets you set it up, change it, pause it or remove it |

- **It always asks first.** Every run, stop and schedule change asks you to type `yes`, because the run writes to the production database.
- **Ctrl+C asks before stopping.** During a run, Ctrl+C asks whether to stop it. Stopping is safe: the next run finishes the job.
- **One window at a time.** Only one copy of `main.py` can be open, and it won't start a run while another is going.
- **Shortcuts:** `--monthly`, `--manual`, `--stop`, `--status` or `--schedule` skip the menu. They still ask you to confirm.

Double-clicking `run_now.bat` also works. It does the same as option 2, without the safety checks.

### Check that everything is healthy

| When | Run |
|---|---|
| After editing code | `venv\Scripts\python.exe -m pytest -m "not data and not slow"` |
| After a monthly run | `venv\Scripts\python.exe -m pytest tests\test_local_data.py` |
| Now and then (checks Environment Canada for changes) | `venv\Scripts\python.exe -m pytest --network` |
| The dashboard looks wrong (office network, read-only) | `venv\Scripts\python.exe -m pytest --db` |

More detail is in [tests/README.md](tests/README.md).

### Where to look

- `logs\run_YYYYMMDD.log`: one file per day. Every run that day is added to it.
- `data\raw\observations\download_failures.log`: weather files that didn't download on the last run.

---

## When wells change (re-running 01-03)

The monthly run only refreshes weather data. New wells don't get weather until scripts 01–03 are re-run. Re-running them is risky:

- **Moved wells lose history.** 03 re-matches **every** well, not just new ones. A well that moves to a different station loses its old station's history from the dashboard.
- **Dropped stations lose everything.** A station that no longer serves any well has all of its history removed from the reporting tables.
- **Bronze still has the data.** The raw history stays in the `bronze` tables, but the dashboard no longer shows it.

If you need to do it:

1. Back up `data\cleaned\` (copy the folder somewhere safe).
2. Run 01, 02 and 03 by hand, on the office network, in that order. Use `venv\Scripts\python.exe scripts\01_extract_wells_from_db.py`, and the same for 02 and 03.
3. Compare the new `data\cleaned\station_asset_map.csv` with your backup. Look for wells whose `STATION_ID` changed.
4. If the changes look right, do a run with `main.py`. If not, put the backup back.

---

## How it works

1. We pull the list of wells from the company database.
2. We pull the list of Canadian weather stations from Environment Canada.
3. We match each well to the nearest weather station that actually has good data.
4. We download the hourly weather history for just the stations we need.
5. We clean that data up and load it into SQL Server.
6. Power BI reads one view in SQL Server that has everything combined and summarized by day.

```
Company database (wells)              Environment Canada (weather stations)
        |                                          |
        v                                          v
  well_locations.csv                     dim_weather_station.csv
        |                                          |
        +--------------------+--------------------+
                             |
                             v
                  Match each well to its        (01-03: one-time,
                  nearest usable station          only when wells change)
                             |
                             v
                  station_asset_map.csv
                  stations_to_download.csv
                             |
                             v
                  Download hourly weather       (04-06: every month,
                  data for those stations         run_monthly.bat)
                             |
                             v
                  Clean and combine it into one file
                             |
                             v
                  Load into SQL Server (bronze tables,
                  then the reporting tables)
                             |
                             v
                  weather.VW_FACT_WEATHER_DAILY -> Power BI
```

**Wells** come from the `dbo._PbC_WellHierarchy` table in the same database the pipeline writes to. We keep only wells and injection wells, since things like batteries and treaters don't have their own drilling location. Each well's UWI (a standard Canadian well identifier) gives its location, which we convert to latitude and longitude.

**Weather data** comes from Environment and Climate Change Canada's public MSC Datamart. It provides the station list and each station's hourly readings, which we keep from 2021 onward.

---

## Reference

### Pipeline scripts (`scripts/`)

| Script | What it does | Reads | Writes | Database |
|---|---|---|---|---|
| `01_extract_wells_from_db.py` | Gets the well list and converts each UWI to lat/lon | `dbo._PbC_WellHierarchy` | `data/cleaned/well_locations.csv` | reads |
| `02_clean_stations.py` | Downloads the station list. Keeps AB/SK stations with enough hourly data, tiered FULL (2021–2026) or PARTIAL (2021–2024) | Environment Canada | `data/cleaned/dim_weather_station.csv` | — |
| `03_proximity_match.py` | Matches each well to its nearest station that really has data | the two CSVs above | `station_asset_map.csv`, `stations_to_download.csv` | — |
| `04_download_observations.py` | Downloads one file per station per year. Skips finished past years | `stations_to_download.csv` | `data/raw/observations/` | — |
| `05_clean_observations.py` | Combines the raw files into one clean file | `data/raw/observations/` | `data/cleaned/fact_weather_observations.csv` | — |
| `06_load_to_ssms.py` | Loads the CSVs into `bronze` (never twice), then runs the three stored procedures that update the reporting tables | the cleaned CSVs | bronze and `weather` tables | **writes** |

### Other files

| File | What it is |
|---|---|
| `main.py` | Opens the run/stop/schedule menu. Start here |
| `control/pipeline_control.py` | The menu itself: runs, stops and status (option 1-4) |
| `control/schedule_setup.py` | Sets up, changes, pauses or removes the monthly scheduled task (option 5 in `main.py`). `--show` views it without changing anything |
| `run_monthly.bat` | Runs 04 → 05 → 06 and logs to `logs\`. This is what the schedule runs |
| `run_now.bat` | Runs `run_monthly.bat` and keeps the window open. For double-clicking |
| `config.example.py` | Template for `config.py` (database login, never committed) |
| `requirements.txt` | Python packages for the venv |
| `tests/` | Non-destructive checks. See [tests/README.md](tests/README.md) |

### SQL scripts (`sql/`)

These have **already been run** on the production database. Don't run them again there: `02` would fail, `03` would replace the live stored procedures, and the dated scripts change data.

| Script | What it set up |
|---|---|
| `01_create_bronze_tables.sql` | The `bronze` tables, where raw data lands. Rows are only ever added |
| `02_create_analytics_tables.sql` | The `weather` reporting tables |
| `03_create_stored_procedures.sql` | The three procedures 06 runs to move data from bronze into the reporting tables |
| `04_create_fact_view.sql` | `weather.VW_FACT_WEATHER_DAILY`, the view Power BI reads (one row per well per day) |
| `test_queries_*.sql`, `verify_*.sql` | Read-only checks |
| other dated scripts | One-off cleanups and migrations, kept as a record |

### Folder layout

```
weather_db/
├── main.py                        run/stop/schedule menu (start here)
├── control/                       the menu code: pipeline_control.py, schedule_setup.py
├── run_monthly.bat, run_now.bat   the monthly run
├── config.py                      your database login (you create it; never committed)
├── requirements.txt
├── scripts/                       pipeline steps 01-06
├── sql/                           database setup and one-off scripts
├── tests/                         checks (pytest)
├── data/                          not in git
│   ├── cleaned/                   well/station matches and the cleaned observations
│   └── raw/observations/          downloaded ECCC files, one folder per station
├── logs/                          run logs (not in git)
└── venv/                          Python environment (not in git)
```

### Files git doesn't track

These are in `.gitignore`, so a fresh clone doesn't have them. When moving to another computer:

| Path | Needed to run? | Copy it? | Notes |
|---|---|---|---|
| `data\cleaned\stations_to_download.csv` | Yes (04) | **Copy** | Which ECCC stations to download |
| `data\cleaned\dim_weather_station.csv` | Yes (06) | **Copy** | Station details |
| `data\cleaned\station_asset_map.csv` | Yes (06) | **Copy** | Well-to-station matches. Never regenerate it with 01–03 |
| `data\cleaned\well_locations.csv` | Tests only | **Copy** | Wells from the database (output of 01) |
| `data\cleaned\fact_weather_observations.csv` | Yes (06) | Optional | 05 rebuilds it on every run |
| `data\raw\observations\` | Yes (05) | Recommended | 04 re-downloads it if missing, which is slower |
| `config.py` | Yes (06) | **Never** | Holds the password. Create it from `config.example.py` and type the login in yourself |
| `venv\` | Yes | No | Doesn't work when copied. Rebuild it (setup step 2) |
| `logs\` | No | Optional | Run history. `main.py` status shows the latest log |
| `__pycache__\`, `.pytest_cache\` | No | No | Python makes these again by itself |

---

## Troubleshooting

| You see | Likely cause | Fix |
|---|---|---|
| `FAILED: venv Python not found` in the log | The venv is missing or was moved | Do [step 2](#steps) |
| `ModuleNotFoundError: No module named 'config'` | No `config.py` | Do [step 3](#steps) |
| `Data source name not found` / `IM002` | ODBC Driver 18 isn't installed | Install it (see [What you need first](#what-you-need-first)) |
| `Login timeout expired` or `Cannot open server` | You're not on the office network | Connect at the office and run again |
| `Login failed for user` | Wrong username or password in `config.py` | Fix `config.py`. If you still can't log in, ask Laura, Jaco, Zaine or Parnian to confirm your credentials |
| `stations_to_download.csv not found - run 03_proximity_match.py first` | `data\cleaned\` wasn't copied | Do [step 4](#steps). Don't run 03 |
| `Pipeline control ... is already open in another window` | `main.py` is open somewhere else | Use or close that window |
| `A pipeline is already running` | A run (maybe the scheduled one) is in progress | Wait, or use Stop |
| Run log shows download failures | Environment Canada was briefly unavailable | Run again later. Check `download_failures.log` |
| The monthly run didn't happen | The computer was off or away from the office, or the schedule is paused or missing | Do a Manual run. Check `main.py` option 5: it shows the next run and the last result |
| Option 5 shows more than one task | An older, hand-made task also runs the pipeline | Choose 1 to set up the schedule again. It replaces them with one |
| `Could not create the scheduled task` | Task Scheduler refused the change (e.g. a task created by an administrator) | Remove the old task in Task Scheduler, then set up again |

---

## Building a brand-new database (rare)

Only for an **empty** database, never `PowerbyChirality`.

1. Point `config.py` at the new database.
2. In SSMS, run `sql/01`, `sql/02`, then `sql/03`.
3. Run scripts `01` through `06` in order.
4. In SSMS, run `sql/04_create_fact_view.sql`.
5. Schedule the monthly run ([step 7](#steps)).

---

## Contributors

**Current contributor**

- Zaine Ancheta

**Past contributors**

- Aimen Zahid

