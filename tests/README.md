# Tests

Checks for the pipeline scripts, the `.bat` files, `main.py`, the local data and the data sources.

**Nothing here changes anything:**
- The database is only ever *read*, and only when you ask for it with `--db`.
- `data\` and `logs\` are only read. Tests that need files build them in a temporary folder.

## Quick start

pytest comes with `requirements.txt`. If you skipped that, run `venv\Scripts\python.exe -m pip install pytest`.

From the project folder:

```
venv\Scripts\python.exe -m pytest
```

A healthy result looks like `265 passed, 13 skipped, 3 xfailed`. The skipped tests are the opt-in ones below.

## What to run when

| Situation | Command | Time |
|---|---|---|
| You edited code | `venv\Scripts\python.exe -m pytest -m "not data and not slow"` | ~15 s |
| Full offline check (code, `.bat` files, local data) | `venv\Scripts\python.exe -m pytest` | ~20 s |
| A monthly run just finished | `venv\Scripts\python.exe -m pytest tests\test_local_data.py` | ~5 s |
| Check Environment Canada hasn't changed anything | `venv\Scripts\python.exe -m pytest --network` | +5 s |
| The dashboard looks wrong (office network) | `venv\Scripts\python.exe -m pytest --db` | varies |

You can combine flags, e.g. `--network --db`. Add `-v` to see every test name.

## Reading the results

| You see | Meaning |
|---|---|
| `passed` | Fine |
| `skipped` | Not run. Either it needs `--network`/`--db`, or the data file it checks doesn't exist yet |
| `xfailed` (`x`) | A **known bug**, listed below. Expected for now |
| `XPASS` (reported as a failure) | A known bug got fixed. Remove that test's `xfail` marker |
| `DataWarning` in the summary | Worth a look, but not necessarily wrong. Examples: a well over 100 km from its station, raw folders the next run will delete, a station that stopped reporting |
| `failed` | Something is broken. The message says what and usually where to look |

### Known bugs (xfail)

| Test | Bug |
|---|---|
| `test_01_wells_dls.py::test_lsd_layout` | 01 mirrors legal subdivisions east-west, so well locations are off by up to ~1.2 km |
| `test_03_proximity.py::test_network_error_is_not_treated_as_missing` | 03 treats a network error as "station has no data", which can silently re-match wells |
| `test_script_integrity.py::test_06_keeps_the_quality_flag_05_writes` | 06 reads the `NULL` quality flag as missing, so the dashboard's `HOURS_NULL` is always 0 |

## What each file checks

| File | Checks | Needs |
|---|---|---|
| `test_safety.py` | Only 01, 06 and `test_db_readonly.py` can reach the database. The read-only SQL files stay SELECT-only. `config.py` stays out of git. `config.example.py` has no login in it | — |
| `test_script_integrity.py` | Every file compiles. The `.bat` files run 04 → 05 → 06 and stop on failure. Script output columns exist in the bronze tables. Scripts agree on provinces, URLs and start year. 06's post-load summary only uses SELECTs, counts real tables, and runs before the load and after the procedures | — |
| `test_01_wells_dls.py` | UWI parsing and the conversion to lat/lon (the database query never runs) | — |
| `test_02_clean_stations.py` | FULL/PARTIAL station tiers and exclusions, on made-up data | — |
| `test_03_proximity.py` | Distances and nearest-station choice (the script itself never runs) | — |
| `test_04_download.py` | Skip, retry and 404 rules, with Environment Canada faked | — |
| `test_05_clean_observations.py` | Column renaming, empty-row removal, quality flag and date keys, on made-up files | — |
| `test_pipeline_control.py` | `main.py` / `control/pipeline_control.py`: confirmation, one-window lock, running-pipeline detection and stop | Windows |
| `test_schedule_setup.py` | `control/schedule_setup.py`: time and weekday parsing, office-hours warning, next-run dates, and the generated Task Scheduler definition. Declining or cancelling changes nothing. Never creates a real task | — |
| `test_batch_files.py` | Runs the real `.bat` files in a throwaway copy with stub scripts | Windows (slow) |
| `test_local_data.py` | Your `data\cleaned` CSVs agree with each other and fit the database columns. Readings are plausible and recent. Raw files look right. The last run succeeded | local data |
| `test_eccc_source.py` | Mapped stations are still listed by Environment Canada. Their files keep the columns and encoding 05 expects | `--network` |
| `test_db_readonly.py` | No duplicates in the database. Reporting tables match bronze. The database map matches your CSV. Data is recent. The view has one row per well per day | `--db`, office network |

## How the tests stay safe

- **Pipeline scripts are never imported.** `_support.load_definitions()` runs only the functions and constants a test needs. It refuses code that mentions `config`, `CONN_STRING`, `pyodbc`, `sqlalchemy` or `create_engine`.
- **Offline really means offline.** Tests without `--network`/`--db` can't open network connections. They also fail if anything imports `config.py` (see `conftest.py`).
- **`--db` only reads.** Every query goes through `assert_read_only()`, which rejects writes and multiple statements, and the transaction is rolled back at the end.
  - Tables read: `dbo._PbC_WellHierarchy`, `bronze.weather_observations`, `weather.FACT_WEATHER_OBSERVATIONS`, `weather.DIM_STATION_ASSET_MAP`, `weather.VW_FACT_WEATHER_DAILY`.
  - Results are small: counts, or one row per station or mapped well.
- **Run and stop tests are sandboxed.** They use a temporary folder, stub scripts and a test-only lock name, so they can't see, start or stop a real run.
- **Schedule tests never touch Task Scheduler.** `schtasks` and the task lookup are replaced with fakes.

## Adding a test

- Put it in the file for the script it checks, or start a new `test_*.py`.
- Need a script's function? Use `load_definitions(SCRIPT["0X"], "name", ...)` from `_support.py`. Never `import` a pipeline script.
- Mark tests that read `data\` with `pytest.mark.data`, call ECCC with `pytest.mark.network`, or query the database with `pytest.mark.db`. Database queries must go through `assert_read_only()`.
- Found a bug you aren't fixing yet? Add a test that shows it, with `@pytest.mark.xfail(strict=True, reason="known bug: ...")`, and add a row to the table above.
