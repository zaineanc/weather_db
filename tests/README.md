# Tests

Non-destructive checks for the pipeline scripts, the `.bat` files,
`main.py` / `pipeline_control.py`, the local data, and the data sources.
Nothing here writes to the database. Nothing writes to `data/` or `logs/`
either; tests that need files build them in a temporary folder.

## Running

One-time setup:

```
venv\Scripts\python.exe -m pip install pytest
```

Then, from the project folder:

| Command | What it checks | Time |
|---|---|---|
| `venv\Scripts\python.exe -m pytest` | code, logic, `.bat` files and local data. Offline. | ~20 s |
| `venv\Scripts\python.exe -m pytest -m "not data and not slow"` | code and logic only | ~5 s |
| `venv\Scripts\python.exe -m pytest tests\test_local_data.py` | just the local data, e.g. after a run | ~5 s |
| `venv\Scripts\python.exe -m pytest --network` | everything above, plus ECCC data-source checks | +5 s |
| `venv\Scripts\python.exe -m pytest --db` | everything above, plus **read-only** production checks (office network) | varies |

Results:
- `x` (xfail) marks a **known bug**. The reason says which one. When the bug is fixed, that test starts failing as "XPASS"; remove its `xfail` marker then.
- `DataWarning`s in the summary are worth a look but aren't necessarily wrong. Examples: wells over 100 km from their station, raw folders that the next 04 run will delete, a station that stopped reporting.

## Files

| File | Checks |
|---|---|
| `test_safety.py` | Only 01, 06 and `test_db_readonly.py` can reach the database. `sql/test_queries_*` and `sql/verify_*` are SELECT-only. `config.py` is gitignored. |
| `test_script_integrity.py` | Every file compiles. The `.bat` files run 04 → 05 → 06 and stop on failure. Columns from 02/03/05 exist in the bronze tables. 03/04/02 agree on provinces, URLs and start year. 06's stored procedures exist in `sql/03`. |
| `test_01_wells_dls.py` | UWI parsing and the DLS → lat/lon grid. Only the functions are loaded; the DB query never runs. |
| `test_02_clean_stations.py` | FULL/PARTIAL tiers, exclusions and cached-file fallback, run in a temp folder with ECCC faked. |
| `test_03_proximity.py` | Distance and nearest-valid-station logic. Only the functions are loaded; the script is never run. |
| `test_04_download.py` | Skip, finalise, retry and 404 rules, with ECCC faked. |
| `test_05_clean_observations.py` | Renaming, null-row removal, quality flag and date keys, on synthetic ECCC files. |
| `test_pipeline_control.py` | Confirmation, single-instance lock, detecting a running pipeline, stop. Uses a sandbox folder and stub `.bat` files. |
| `test_batch_files.py` | Runs the real `run_monthly.bat` / `run_now.bat` in a throwaway copy with stub scripts and a fresh venv. |
| `test_local_data.py` | The CSVs in `data/cleaned`: uniqueness, cross-file consistency, distances, column widths vs bronze, physical ranges, freshness, year coverage, raw file layout, last run log. |
| `test_eccc_source.py` (`--network`) | Mapped stations are still in the ECCC inventory. Hourly files keep the columns and latin-1 encoding 05 expects. The oldest files are still published. |
| `test_db_readonly.py` (`--db`) | Duplicates in `_PbC_WellHierarchy`, FACT and bronze. FACT matches bronze. DB map matches the local CSV. Freshness. One row per well-day in the view. |

## Safety

- Pipeline scripts are never imported. `_support.load_definitions()` runs only the functions and constants a test asks for, and refuses code that mentions `config`, `CONN_STRING`, `pyodbc`, `sqlalchemy` or `create_engine`.
- Offline tests can't open network connections, and every non-db test fails if `config.py` gets imported (see `conftest.py`).
- `--db` tests run plain `SELECT`s only. Each query goes through `assert_read_only()`, which rejects any write keyword or a second statement, and the transaction is rolled back at the end. They read `dbo._PbC_WellHierarchy`, `bronze.weather_observations`, `weather.FACT_WEATHER_OBSERVATIONS`, `weather.DIM_STATION_ASSET_MAP` and `weather.VW_FACT_WEATHER_DAILY`. Results are small: counts, or one row per station or mapped well.
- The pipeline-control and batch tests point at temporary folders with stub scripts and a test-only lock name. They can't see, start or stop a real run.
