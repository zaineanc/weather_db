"""
pipeline_control.py - Start or stop the weather pipeline by hand.

  1. Monthly run - run_monthly.bat, exactly what the scheduled task runs
  2. Manual run  - run_now.bat, the same run plus a pass/fail summary and a
                   "press any key" pause at the end
  3. Stop        - stop a pipeline that is already running, whoever started it
  4. Status      - show whether a pipeline is running, and the automation
                   (scheduled task): its timing and whether it's active,
                   paused or running now
  5. Schedule    - set up, change, pause or remove the monthly scheduled task
                   (see control/schedule_setup.py)

Both runs execute 04 -> 05 -> 06, and 06 WRITES to the production
PowerbyChirality database. Every run and every stop asks you to type "yes".
While a run started here is in progress, press Ctrl+C to be asked whether to
stop it.

Safeguards:
  - Only one copy of this script can be open at a time (Windows named mutex,
    released automatically when the script exits or crashes).
  - A run is refused while a pipeline from this project folder is already
    running, including one started by the scheduled task or a double-clicked
    .bat file. A scheduled run under a different Windows account may not be
    visible to this check.

Usage (from the project folder) - normally through main.py:
    venv\\Scripts\\python.exe main.py                        menu
    venv\\Scripts\\python.exe main.py --status               (or --monthly, --manual, --stop, --schedule)
    venv\\Scripts\\python.exe control\\pipeline_control.py    also works

Standard library only. Windows only.
"""

import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]   # this file lives in control/

# Lets "python control\pipeline_control.py" import control.schedule_setup
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))
LOG_DIR     = PROJECT_DIR / "logs"

RUNS = {
    "monthly": ("Monthly run", PROJECT_DIR / "run_monthly.bat"),
    "manual":  ("Manual run",  PROJECT_DIR / "run_now.bat"),
}

# One name per machine, so a second copy of the project folder can't run a
# parallel pipeline against the same database either.
MUTEX_NAME           = "Global\\weather_db_pipeline_control"
ERROR_ALREADY_EXISTS = 183
ERROR_ACCESS_DENIED  = 5

# Command lines that mean "a pipeline is running": the two .bat files and the
# numbered scripts they launch. Only counted when they sit in this project folder.
PIPELINE_RE = re.compile(r"run_monthly\.bat|run_now\.bat|\b0\d_\w+\.py", re.IGNORECASE)

_PS_LIST_PROCESSES = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
    "ConvertTo-Json -Compress -InputObject @(Get-CimInstance Win32_Process | "
    "Select-Object ProcessId, ParentProcessId, CommandLine)"
)

DB_STOP_WARNING = """
WARNING: 06 is writing to the production database right now. Stopping it makes
SQL Server roll back the step in progress; steps 06 already finished stay
committed, so bronze may hold new rows that the weather tables (and the
dashboard) don't show yet. The next run finishes the job: it skips rows
already in bronze and re-runs the stored procedures.
"""


# Windows helpers

def _kernel32():
    return ctypes.WinDLL("kernel32", use_last_error=True)


def acquire_single_instance():
    """Return a mutex handle if this is the only copy running, else None."""
    kernel32 = _kernel32()
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype  = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    error  = ctypes.get_last_error()
    if handle and error != ERROR_ALREADY_EXISTS:
        return handle
    # Access denied = the mutex exists but belongs to another account / elevated window
    if not handle and error != ERROR_ACCESS_DENIED:
        raise ctypes.WinError(error)
    return None


def _short_path(path: Path) -> str:
    """8.3 form of a path (e.g. C:\\Users\\ZAINEA~1\\...), which can appear in command lines."""
    buf = ctypes.create_unicode_buffer(1024)
    n = _kernel32().GetShortPathNameW(str(path), buf, len(buf))
    return buf.value if 0 < n < len(buf) else str(path)


def find_pipeline_processes() -> list:
    """Every running process that belongs to a pipeline run from this project folder."""
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_LIST_PROCESSES],
        capture_output=True, timeout=120, check=True,
    ).stdout.decode("utf-8-sig", errors="replace")

    folders = {str(PROJECT_DIR).lower() + "\\", _short_path(PROJECT_DIR).lower() + "\\"}
    me = os.getpid()
    found = []
    for proc in json.loads(out or "[]"):
        cmdline = proc.get("CommandLine") or ""
        if proc["ProcessId"] == me:
            continue
        if any(f in cmdline.lower() for f in folders) and PIPELINE_RE.search(cmdline):
            found.append(proc)
    return found


def _kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


# Display / prompts

def _name(proc: dict) -> str:
    return PIPELINE_RE.search(proc["CommandLine"]).group(0)


def _print_processes(procs: list) -> None:
    # The venv python.exe is a launcher, so each script shows up as two processes
    by_name = {}
    for proc in procs:
        by_name.setdefault(_name(proc), []).append(str(proc["ProcessId"]))
    for name, pids in by_name.items():
        print(f"  {name:<30}  PID {', '.join(pids)}")


def _db_step_running(procs: list) -> bool:
    return any(_name(p).lower().startswith("06_") for p in procs)


def _latest_log():
    logs = sorted(LOG_DIR.glob("run_*.log"), key=lambda p: p.stat().st_mtime)
    return logs[-1] if logs else None


def _note_in_log(message: str) -> None:
    """Record a stop in the run log, since a killed .bat can't write its own FAILED line."""
    log = _latest_log()
    if log:
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{message} {datetime.now():%Y-%m-%d %H:%M:%S}\n")


def confirm(question: str) -> bool:
    """True only if the user types 'yes'. No input (EOF) or Ctrl+C counts as no,
    so nothing ever runs or stops unattended."""
    try:
        answer = input(f"{question} Type 'yes' to continue: ")
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return answer.strip().lower() == "yes"


def guarded(action) -> int:
    """Run a menu action. Ctrl+C or an unexpected error (e.g. a Windows lookup
    failing) returns to the menu with a message instead of crashing."""
    try:
        return action()
    except KeyboardInterrupt:
        print("\nCancelled.")
        return 1
    except Exception as exc:
        print(f"\nSomething went wrong: {type(exc).__name__}: {exc}")
        print("Try again, or check Status (option 4).")
        return 1


def normalize_choice(text: str, aliases: dict) -> str:
    """'  1. ' -> '1', 'Status' -> '4' (via aliases)."""
    choice = text.strip().lower().rstrip(".)")
    return aliases.get(choice, choice)


def _already_running() -> bool:
    """True (with an explanation) if a pipeline is running or we can't tell."""
    try:
        running = find_pipeline_processes()
    except Exception as exc:
        print(f"Could not check whether a pipeline is already running ({exc}).")
        print("Not starting, to be safe.")
        return True
    if running:
        print("A pipeline is already running - not starting another one:")
        _print_processes(running)
        print("Wait for it to finish, or use Stop.")
    return bool(running)


# Actions

def run_pipeline(kind: str) -> int:
    label, bat = RUNS[kind]
    if not bat.exists():
        print(f"Not found: {bat}")
        return 1

    if _already_running():
        return 1

    print(f"\n{label}: {bat.name}")
    print("  04  download hourly observations from ECCC")
    print("  05  clean them into data/cleaned/fact_weather_observations.csv")
    print("  06  load bronze and run the stored procedures - WRITES TO THE PRODUCTION")
    print("      PowerbyChirality DATABASE (needs the office network)")
    print(f"  Log: {LOG_DIR}\\run_YYYYMMDD.log")
    if not confirm("Start the pipeline?"):
        print("Cancelled - nothing was run.")
        return 1
    if _already_running():   # the scheduled task may have started while you read the prompt
        return 1

    # New process group: Ctrl+C reaches only this script, which then asks
    # before stopping, instead of killing the pipeline mid-step.
    proc = subprocess.Popen(
        ["cmd.exe", "/c", str(bat)],
        cwd=PROJECT_DIR,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    print(f"Started (PID {proc.pid}). Press Ctrl+C to stop it.\n", flush=True)

    while True:
        try:
            rc = proc.wait(timeout=0.5)  # short timeout keeps Ctrl+C responsive
            break
        except subprocess.TimeoutExpired:
            pass
        except KeyboardInterrupt:
            print()
            try:
                db_step = _db_step_running(find_pipeline_processes())
            except (Exception, KeyboardInterrupt):   # can't tell (or Ctrl+C again) - assume 06
                db_step = True
            if db_step:
                print(DB_STOP_WARNING)
            if confirm("Stop the running pipeline?"):
                _kill_tree(proc.pid)
                try:
                    proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    print("The pipeline did not stop - use Stop (option 3) or check Status.")
                    return 1
                _note_in_log("STOPPED by pipeline_control.py")
                print("Pipeline stopped.")
                return 1
            print("Continuing - press Ctrl+C again to stop.")

    print(f"\n{label} {'finished OK' if rc == 0 else f'FAILED (exit code {rc})'}.")
    log = _latest_log()
    if log:
        print(f"Log: {log}")
    return rc


def stop_pipeline() -> int:
    running = find_pipeline_processes()
    if not running:
        print("No pipeline is running.")
        return 0

    print("Running pipeline processes:")
    _print_processes(running)
    if _db_step_running(running):
        print(DB_STOP_WARNING)
    if not confirm("Stop the pipeline?"):
        print("Cancelled - the pipeline keeps running.")
        return 1

    # Kill each tree from its top process (the cmd.exe running the .bat)
    pids = {p["ProcessId"] for p in running}
    for proc in running:
        if proc["ParentProcessId"] not in pids:
            _kill_tree(proc["ProcessId"])

    time.sleep(1)
    left = find_pipeline_processes()
    if left:
        print("Could not stop these (a scheduled run under another account may need")
        print("an administrator window, or End task in Task Scheduler):")
        _print_processes(left)
        return 1
    _note_in_log("STOPPED by pipeline_control.py")
    print("Pipeline stopped.")
    return 0


def _print_automation() -> None:
    """The scheduled task: what it runs on, and whether it's paused, running or waiting."""
    from control import schedule_setup
    pad = " " * 13
    try:
        tasks = schedule_setup.find_tasks()
    except Exception as exc:
        print(f"Automation : could not read Task Scheduler ({type(exc).__name__}: {exc})")
        return
    if not tasks:
        print("Automation : NOT SET UP - nothing runs automatically")
        print(f"{pad}Choose 5, then 1, to set it up.")
        return
    for i, task in enumerate(tasks):
        print(f"{'Automation :' if i == 0 else pad[:-1]} {schedule_setup.task_schedule_text(task)}")
        print(f"{pad}{schedule_setup.task_status_text(task)}")
        print(f"{pad}{schedule_setup.task_last_run_text(task)}")
    if len(tasks) > 1:
        print(f"{pad}WARNING: more than one schedule - the pipeline will run more than once.")
    hint = "5, then 3, to resume" if any(t.get("State") == "Disabled" for t in tasks) \
        else "5 to change, pause or remove it"
    print(f"{pad}Choose {hint}.")


def show_status() -> int:
    try:
        running = find_pipeline_processes()
    except Exception as exc:
        print(f"Pipeline   : could not check ({type(exc).__name__}: {exc})")
    else:
        if running:
            print("Pipeline   : RUNNING")
            _print_processes(running)
        else:
            print("Pipeline   : not running")
    _print_automation()
    log = _latest_log()
    if log:
        print(f"Latest log : {log}")
    return 0


MENU = """
Weather pipeline control  ({project})
  1  Monthly run   (run_monthly.bat - what the scheduled task runs)
  2  Manual run    (run_now.bat - same run, waits for a key at the end)
  3  Stop a running pipeline
  4  Status        (is a run going on? is the automation active or paused?)
  5  Monthly schedule (set up, change, pause or remove)
  Q  Quit"""


def schedule_menu() -> int:
    from control import schedule_setup
    return schedule_setup.menu()


MENU_ALIASES = {"monthly": "1", "manual": "2", "stop": "3", "status": "4", "schedule": "5",
                "quit": "q", "exit": "q"}


def menu() -> int:
    actions = {
        "1": lambda: run_pipeline("monthly"),
        "2": lambda: run_pipeline("manual"),
        "3": stop_pipeline,
        "4": show_status,
        "5": schedule_menu,
    }
    while True:
        print(MENU.format(project=PROJECT_DIR))
        try:
            choice = normalize_choice(input("Choose: "), MENU_ALIASES)
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if choice == "q":
            return 0
        if choice in actions:
            guarded(actions[choice])
        elif choice:
            print(f"Unknown choice {choice[:20]!r} - type a number from 1 to 5, or Q to quit.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Start or stop the weather pipeline (asks to confirm every action).")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--monthly", action="store_true", help="run run_monthly.bat")
    group.add_argument("--manual",  action="store_true", help="run run_now.bat")
    group.add_argument("--stop",    action="store_true", help="stop a running pipeline")
    group.add_argument("--status",  action="store_true", help="show whether a pipeline is running")
    group.add_argument("--schedule", action="store_true", help="set up or change the monthly schedule")
    args = parser.parse_args()

    if sys.platform != "win32":
        print("pipeline_control.py only runs on Windows.")
        return 1

    mutex = acquire_single_instance()  # held until this process exits
    if mutex is None:
        print("Pipeline control (main.py / pipeline_control.py) is already open "
              "in another window - use that one.")
        return 1

    if args.monthly:
        return guarded(lambda: run_pipeline("monthly"))
    if args.manual:
        return guarded(lambda: run_pipeline("manual"))
    if args.stop:
        return guarded(stop_pipeline)
    if args.status:
        return guarded(show_status)
    if args.schedule:
        return guarded(schedule_menu)
    return menu()


if __name__ == "__main__":
    sys.exit(main())
