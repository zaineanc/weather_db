# CLAUDE.md

## PRODUCTION DATABASE - READ THIS FIRST

The `PowerbyChirality` Azure SQL database (`powerbychirality.database.windows.net`)
is **live production**. It backs the Allied Energy PowerPage Report and its
dashboards. This project's part of it holds years of weather history and feeds
a deployed Power BI dashboard through `weather.VW_FACT_WEATHER_DAILY`. Some of that history
exists nowhere else: ECCC has deleted the source files for stations that left
its inventory, so `bronze.*` is the only remaining copy.

### Hard rules - no exceptions

1. **Claude may only ever READ (extract data from) the database, and only with
   the user's explicit permission.** Ask every time, in the current conversation,
   for that specific read. Permission for one read does not carry over to the
   next, and permission from an earlier session or day never counts, even for
   the same command. This includes connection tests and row counts.
2. **Claude never alters the database - not even with permission.** No `INSERT`,
   `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE`, `DROP`, `ALTER`, `CREATE`,
   `SELECT ... INTO`, temp tables, `EXEC` of any stored procedure, index changes,
   or permission changes. Reads are plain `SELECT` statements only.
3. **What counts as what:**
   - **Read (allowed only with permission):**
     `scripts/01_extract_wells_from_db.py`, and plain `SELECT` queries,
     including the read-only files `sql/test_queries_*.sql` and
     `sql/verify_*.sql`, and `pytest --db` (`tests/test_db_readonly.py`).
   - **Write (Claude never runs these):** `scripts/06_load_to_ssms.py`,
     `run_monthly.bat`, `run_now.bat`, `main.py`, `control/pipeline_control.py`,
     `control/schedule_setup.py` (except `--show` / `--dry-run`), the scheduled task,
     and every other file under `sql/`.
   - Any code that imports `config` / `CONN_STRING`, or uses `pyodbc`,
     `sqlalchemy`, `sqlcmd`, `Invoke-Sqlcmd`, `az sql`, SQLTools or SSMS, is
     database access. Classify it as a read or a write before doing anything.
4. **If a write is needed, prepare it for the user and let them run it.**
   Explain exactly what it changes (see below), then hand over the command or
   SQL. Never run it yourself.
5. **If a command could reach the database even by accident, do not run it.**
   When unsure, ask first.
6. **If the user says the database is off-limits, stop all database access
   immediately** until they clearly lift that.

### Before asking to run a read, state

- The exact command or `SELECT` that will run.
- Every table or view it reads.
- Roughly how many rows it returns, and where the output will be saved.

Then wait for a clear yes. Silence, "sounds good" about a plan, or approval of a
code change is **not** permission to access the database.

### When handing the user a write to run themselves, state

- The exact command or SQL.
- Every table, view or stored procedure it changes.
- Whether it inserts, updates, soft-deletes or **hard-deletes**, and roughly how
  many rows.
- Whether it can be undone, and how (a soft-delete can be reversed with an
  `UPDATE`; a hard delete in `weather.*` can only be rebuilt from bronze; a
  bronze hard delete may be unrecoverable).
- What the Power BI dashboard will show differently afterwards.
- For SQL: a preview query to run first, and a transaction whose `COMMIT` the
  user runs themselves.

## Changes that affect the database indirectly

The monthly scheduled task runs 04 -> 05 -> 06 **unattended against
production**. Changing its inputs is effectively changing production, so the
same care applies:

- **Editing scripts 04, 05 or 06, `run_monthly.bat` or anything under `sql/`**:
  before making the edit, explain what the next scheduled run will do differently
  in the database and on the dashboard.
- **Running `scripts/03_proximity_match.py`, or editing
  `data/cleaned/station_asset_map.csv` or `stations_to_download.csv`, needs
  permission.** 03 doesn't connect to the DB itself, but its output decides
  which well maps to which station. When the maps change,
  `usp_transform_asset_map` and `usp_transform_observations` **hard-delete**
  mappings and observation history from `weather.*`, and that history then
  disappears from the dashboard.
- **Never run or trigger the Windows scheduled task.** It runs 06, which writes.
  Creating, changing or enabling it needs permission.
  - `control/schedule_setup.py` (option 5 in `main.py`) creates, changes, pauses and
    removes that task, so the same rule applies. The user runs it. Claude may
    run only `control/schedule_setup.py --show` and `--dry-run`, which change nothing.
  - Schedules must fall in office hours. The database only accepts the office
    network, so a run at night can never connect. The default is the first
    Tuesday of every month at 10:00, with catch-up at next login.

## What is safe without asking

- Reading and editing code, SQL files and docs (edits to pipeline code still
  need the impact explanation above).
- Scripts 02, 04 and 05: they only talk to ECCC (`dd.weather.gc.ca`) and
  local files. Test them in a scratchpad copy of the folder structure, since
  they use relative `data/` paths.
- Testing `run_monthly.bat` / `run_now.bat` / `main.py` / the `control/`
  menus in a scratchpad copy with **stub** scripts in place of the real ones,
  never with the real 06.
- The test suite **without `--db`**: `venv\Scripts\python.exe -m pytest`
  (offline) and `pytest --network` (adds read-only ECCC requests). Pass
  `--basetemp` pointing into the scratchpad. `--db` is a database read and needs
  permission like any other.

## First-time setup on a new computer

You are probably helping with a first build if `venv\` or `config.py` is
missing, or `data\cleaned\` is empty. The production database already exists:
setup never creates tables, runs SQL or touches the database. Work through
these steps in order, check each one before moving on, and tell the user what
you found. README.md "Setting up a new computer" is the user-facing version.

1. **Python 3.13.** Run `py -3.13 --version`. If that fails, ask the user to
   install Python 3.13 (64-bit) from python.org with "Add python.exe to PATH"
   ticked, then reopen the terminal. Don't install system software yourself.
2. **ODBC Driver 18.** In PowerShell:
   `Get-OdbcDriver -Name "ODBC Driver 18 for SQL Server"`. If nothing comes
   back, the user installs "ODBC Driver 18 for SQL Server" from Microsoft
   (needs admin). Only 01 and 06 need it, so setup can carry on without it.
3. **venv.** From the project root:
   ```
   py -3.13 -m venv venv
   venv\Scripts\python.exe -m pip install -r requirements.txt
   venv\Scripts\python.exe -m pip check
   ```
   Install into the venv only, never globally. If a `venv\` already exists but
   is broken (e.g. copied from another computer), ask before deleting it.
4. **config.py.** If it's missing, run `copy config.example.py config.py`.
   Then ask the user to open `config.py` and type `USERNAME` and `PASSWORD`
   in themselves.
   - If they don't have credentials for the `PowerbyChirality` database (e.g.
     an intern new to the project), tell them to ask Laura, Jaco, Zaine or
     Parnian. Don't suggest any other way to get access.
   - Never ask for the password in chat, and never write it into any file.
   - Never read `config.py` back or print it.
   - Never put real values in `config.example.py`. It's committed, and a test
     checks that it stays blank.
   - Don't "test the connection". That is a database read, which needs
     permission under rule 1.
5. **Data files.** `data\` is gitignored, so a fresh clone has none. Check
   `data\cleaned\` for `well_locations.csv`, `dim_weather_station.csv`,
   `station_asset_map.csv` and `stations_to_download.csv`. 05 rebuilds
   `fact_weather_observations.csv`.
   - If they're missing, ask the user to copy `data\cleaned\` from the computer
     that runs the pipeline now, plus `data\raw\observations\` if they can.
   - **Never run 01-03 to regenerate them.** A fresh match can reassign wells,
     and the next 06 run then hard-deletes history (see above).
   - Without `data\raw\observations\`, the first run re-downloads everything
     from ECCC, which is fine.
6. **Check.** Run `venv\Scripts\python.exe -m pytest --basetemp <scratchpad>\pytest`.
   Add `--network` if the user wants the ECCC checks too.
   - Expect everything to pass except 3 xfail, which are known bugs (see
     tests/README.md).
   - Data tests skip until step 5 is done.
   - Never add `--db` without permission.
7. **First run and scheduling are the user's to do.**
   - First run: tell the user to run `venv\Scripts\python.exe main.py` on the
     office network and choose Manual run. It writes to production, so never
     run it yourself.
   - Scheduling: tell the user to run `venv\Scripts\python.exe main.py`,
     choose 5 and then 1, and accept the defaults (README.md step 7). Don't
     create or change the scheduled task yourself. You may run
     `venv\Scripts\python.exe control\schedule_setup.py --show` afterwards to
     confirm it exists.
   - Remind them that only one computer should have the task enabled.

Don't commit anything during setup unless the user asks.

## Secrets

- `config.py` holds the database password. It is gitignored. Never commit it,
  print its values, or paste them into chat, logs or artifacts.
  `config.example.py` is its committed template and must keep blank
  credentials.
- `.vscode/settings.json` also contains that password and is tracked in git.
  Don't copy it anywhere else.

## Project notes

- Pipeline: 01 wells from DB -> 02 ECCC stations -> 03 well-to-station match ->
  04 download hourly obs -> 05 clean -> 06 load bronze + run stored procedures.
  The monthly run is 04-06 only; 01-03 are already done.
- Never run 01-03, or plan to run them, unless the user asks for it in that
  conversation. There is no pending plan to re-run them.
- The database only accepts connections from the office network (Azure firewall).
- Run scripts from the project root with `venv\Scripts\python.exe` (Python
  3.13, pandas 3.x; packages pinned in `requirements.txt`).
- Bronze (`bronze.*`) is append-only; `weather.*` is the analytics layer that
  Power BI reads.
- `main.py` opens the run/stop/schedule menu in `control/pipeline_control.py`, which
  wraps `run_monthly.bat` / `run_now.bat`. Option 5 is `control/schedule_setup.py`,
  which registers the task ("weather_db monthly") from generated Task
  Scheduler XML. The task runs as the logged-in user and calls
  `run_monthly.bat` directly.
- `tests/` is a pytest suite (see tests/README.md). Known bugs are kept as
  `xfail(strict=True)` tests: the mirrored LSD columns in 01, 03 caching
  network errors as "not found", and 06 reading the `NULL` quality flag as
  missing. Fixing any of these changes 01/03/06, so the rules above apply.
