"""
schedule_setup.py - Set up, change, pause or remove the Windows scheduled task
that runs the monthly pipeline (run_monthly.bat). No clicking through Task
Scheduler needed.

From the project folder:

    venv\\Scripts\\python.exe main.py                                then option 5
    venv\\Scripts\\python.exe main.py --schedule                     straight to this menu
    venv\\Scripts\\python.exe control\\schedule_setup.py --show      just show the current schedule
    venv\\Scripts\\python.exe control\\schedule_setup.py --dry-run   print the task definition, change nothing

Default: first Tuesday of every month at 10:00 - during office hours (the
database only accepts the office network), and clear of the long weekends
that fall on first Mondays (Heritage/Saskatchewan Day, Labour Day).

The task runs as you, only while you're logged in, so no password is stored
and main.py can see and stop it. If the computer is off or you're not logged
in at the scheduled time, it runs as soon as you next log in. If that happens
away from the office, 06 can't connect and nothing is written - run it again
from main.py once you're back.

Every change asks you to type "yes". Only one computer should have this task.
"""

import argparse
import csv
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]   # this file lives in control/

# Lets "python control\schedule_setup.py" import control.pipeline_control
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))
BAT         = PROJECT_DIR / "run_monthly.bat"
TASK_NAME   = "weather_db monthly"
TASK_NS     = "http://schemas.microsoft.com/windows/2004/02/mit/task"

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
MONTHS   = ["January", "February", "March", "April", "May", "June", "July",
            "August", "September", "October", "November", "December"]
OFFICE_HOURS = (7, 18)  # runs outside these hours can't reach the database

# Task Scheduler "last result" codes worth translating
RESULTS = {0: "OK", 1: "FAILED - see logs\\", 267009: "running now", 267011: "has not run yet"}


@dataclass(frozen=True)
class Schedule:
    kind: str = "weekday"     # "weekday": first <weekday> of the month, "day": day <day> of the month
    weekday: str = "Tuesday"
    day: int = 1
    hour: int = 10
    minute: int = 0
    catch_up: bool = True     # run at next login if the scheduled time was missed

    def describe(self) -> str:
        when = (f"First {self.weekday} of every month" if self.kind == "weekday"
                else f"Day {self.day} of every month")
        return f"{when} at {self.hour:02d}:{self.minute:02d}"


DEFAULT = Schedule()


# Pure logic (tested in tests/test_schedule_setup.py)

def parse_time(text: str) -> tuple:
    """'10', '9:30', '14.05', '10am', '2:30 pm' -> (hour, minute). Raises ValueError otherwise."""
    m = re.fullmatch(r"\s*(\d{1,2})(?:[:.](\d{2}))?\s*(?:([ap])\.?\s*m\.?)?\s*", text.lower())
    if not m:
        raise ValueError(f"{text.strip()[:20]!r} isn't a time - try 10:00, 14:30 or 2:30pm")
    hour, minute, half = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if half:
        if not 1 <= hour <= 12:
            raise ValueError(f"{text.strip()!r}: with am/pm the hour must be 1-12")
        hour = hour % 12 + (12 if half == "p" else 0)
    if hour > 23 or minute > 59:
        raise ValueError(f"{text.strip()!r} isn't a real time")
    return hour, minute


def parse_weekday(text: str) -> str:
    """'tue', 'Tuesday' -> 'Tuesday'. Raises ValueError for weekends or nonsense."""
    word = text.strip().lower()
    if len(word) >= 2:
        for day in WEEKDAYS:
            if day.lower().startswith(word):
                return day
        if "saturday".startswith(word) or "sunday".startswith(word):
            raise ValueError("weekends don't work - the office (and its network) is closed")
    raise ValueError(f"{text.strip()[:20]!r} isn't a weekday - type Monday to Friday (or mon, tue...)")


def parse_day(text: str) -> int:
    """'3', '03', '3rd' -> 3. Only 1-28, so every month has that day."""
    m = re.fullmatch(r"\s*(\d{1,2})\s*(st|nd|rd|th)?\s*", text.lower())
    if not m or not 1 <= int(m.group(1)) <= 28:
        raise ValueError("pick a day from 1 to 28, so every month has it")
    return int(m.group(1))


def parse_yes_no(text: str) -> bool:
    word = text.strip().lower()
    if word in ("y", "yes"):
        return True
    if word in ("n", "no"):
        return False
    raise ValueError("type y or n")


def in_office_hours(hour: int, minute: int) -> bool:
    start, end = OFFICE_HOURS
    return start <= hour and (hour, minute) <= (end, 0)


def next_run(schedule: Schedule, today: datetime.date = None) -> datetime.datetime:
    """First scheduled run after today. A new task never starts on the day it's
    created, so setting it up can't kick off a production run straight away."""
    today = today or datetime.date.today()
    year, month = today.year, today.month
    for _ in range(14):
        if schedule.kind == "weekday":
            first = datetime.date(year, month, 1)
            run_day = first + datetime.timedelta(
                days=(WEEKDAYS.index(schedule.weekday) - first.weekday()) % 7)
        else:
            run_day = datetime.date(year, month, schedule.day)
        if run_day > today:
            return datetime.datetime.combine(run_day, datetime.time(schedule.hour, schedule.minute))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    raise AssertionError("unreachable")


def build_task_xml(schedule: Schedule, user_id: str, today: datetime.date = None,
                   project_dir: Path = PROJECT_DIR) -> str:
    """Task Scheduler XML for the monthly run."""
    today = today or datetime.date.today()
    ET.register_namespace("", TASK_NS)

    def sub(parent, tag, text=None, **attrs):
        el = ET.SubElement(parent, f"{{{TASK_NS}}}{tag}", attrs)
        if text is not None:
            el.text = text
        return el

    def flag(value: bool) -> str:
        return "true" if value else "false"

    task = ET.Element(f"{{{TASK_NS}}}Task", version="1.2")

    info = sub(task, "RegistrationInfo")
    sub(info, "Description", f"{schedule.describe()}. Runs run_monthly.bat (scripts 04-06), "
                             f"which writes to the production PowerbyChirality database. "
                             f"Set up with control/schedule_setup.py (main.py option 5).")

    trigger = sub(sub(task, "Triggers"), "CalendarTrigger")
    start = datetime.datetime.combine(today + datetime.timedelta(days=1),
                                      datetime.time(schedule.hour, schedule.minute))
    sub(trigger, "StartBoundary", start.isoformat(timespec="seconds"))
    sub(trigger, "Enabled", "true")
    if schedule.kind == "weekday":
        by = sub(trigger, "ScheduleByMonthDayOfWeek")
        sub(sub(by, "Weeks"), "Week", "1")
        sub(sub(by, "DaysOfWeek"), schedule.weekday)
    else:
        by = sub(trigger, "ScheduleByMonth")
        sub(sub(by, "DaysOfMonth"), "Day", str(schedule.day))
    months = sub(by, "Months")
    for month in MONTHS:
        sub(months, month)

    principal = sub(sub(task, "Principals"), "Principal", id="Author")
    sub(principal, "UserId", user_id)
    sub(principal, "LogonType", "InteractiveToken")   # only while logged in; no stored password
    sub(principal, "RunLevel", "LeastPrivilege")

    settings = sub(task, "Settings")
    sub(settings, "MultipleInstancesPolicy", "IgnoreNew")
    sub(settings, "DisallowStartIfOnBatteries", "false")
    sub(settings, "StopIfGoingOnBatteries", "false")
    sub(settings, "AllowHardTerminate", "true")
    sub(settings, "StartWhenAvailable", flag(schedule.catch_up))
    sub(settings, "RunOnlyIfNetworkAvailable", "true")
    idle = sub(settings, "IdleSettings")
    sub(idle, "StopOnIdleEnd", "false")
    sub(idle, "RestartOnIdle", "false")
    sub(settings, "AllowStartOnDemand", "true")
    sub(settings, "Enabled", "true")
    sub(settings, "Hidden", "false")
    sub(settings, "RunOnlyIfIdle", "false")
    sub(settings, "WakeToRun", "false")
    sub(settings, "ExecutionTimeLimit", "PT2H")
    sub(settings, "Priority", "7")

    action = sub(sub(task, "Actions", Context="Author"), "Exec")
    sub(action, "Command", "cmd.exe")
    sub(action, "Arguments", f'/c "{project_dir / "run_monthly.bat"}"')
    sub(action, "WorkingDirectory", str(project_dir))

    return '<?xml version="1.0" encoding="UTF-16"?>\n' + ET.tostring(task, encoding="unicode")


# Windows: reading and changing scheduled tasks

_PS_FIND_TASKS = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$targets = @($env:WDB_BAT_LONG.ToLower(), $env:WDB_BAT_SHORT.ToLower())
$found = @(Get-ScheduledTask | Where-Object {
    $cmd = (($_.Actions | ForEach-Object { "$($_.Execute) $($_.Arguments)" }) -join ' ').ToLower()
    @($targets | Where-Object { $cmd.Contains($_) }).Count -gt 0
} | ForEach-Object {
    $i = Get-ScheduledTaskInfo -InputObject $_
    [pscustomobject]@{
        FullName    = "$($_.TaskPath)$($_.TaskName)"
        State       = "$($_.State)"
        Description = $_.Description
        NextRun     = if ($i.NextRunTime) { $i.NextRunTime.ToString('ddd yyyy-MM-dd HH:mm') } else { $null }
        LastRun     = if ($i.LastRunTime -and $i.LastRunTime.Year -gt 2000) { $i.LastRunTime.ToString('ddd yyyy-MM-dd HH:mm') } else { $null }
        LastResult  = $i.LastTaskResult
    }
})
ConvertTo-Json -Compress -InputObject $found
"""


def _short_path(path: Path) -> str:
    import ctypes
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.WinDLL("kernel32").GetShortPathNameW(str(path), buf, len(buf))
    return buf.value if 0 < n < len(buf) else str(path)


def find_tasks() -> list:
    """Every scheduled task (any name, any folder) that runs this project's run_monthly.bat."""
    env = {**os.environ, "WDB_BAT_LONG": str(BAT), "WDB_BAT_SHORT": _short_path(BAT)}
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_FIND_TASKS],
        capture_output=True, timeout=120, check=True, env=env,
    ).stdout.decode("utf-8-sig", errors="replace")
    return json.loads(out or "[]")


def current_user() -> tuple:
    """(DOMAIN\\name, SID) of the logged-in user."""
    out = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"],
                         capture_output=True, text=True, check=True).stdout
    name, sid = next(csv.reader([out.strip()]))
    return name, sid


def _schtasks(*args) -> bool:
    result = subprocess.run(["schtasks", *args], capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  Task Scheduler said: {(result.stderr or result.stdout).strip()}")
    return result.returncode == 0


def register(xml: str) -> bool:
    # schtasks wants the XML as a UTF-16 file
    with tempfile.NamedTemporaryFile("w", suffix=".xml", encoding="utf-16", delete=False) as fh:
        fh.write(xml)
        path = fh.name
    try:
        return _schtasks("/Create", "/TN", TASK_NAME, "/XML", path, "/F")
    finally:
        os.unlink(path)


# Prompts

def _confirm(question: str) -> bool:
    from control.pipeline_control import confirm
    return confirm(question)


def _ask(question: str, default: str) -> str:
    """Prompt with a default. Returns None if input ends (EOF / Ctrl+C)."""
    try:
        answer = input(f"{question} [{default}]: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    return answer or default


_CANCEL = object()


def _ask_until_valid(question: str, default: str, parse):
    """Re-ask until parse(answer) succeeds. Returns _CANCEL if input ends (EOF / Ctrl+C)."""
    while True:
        text = _ask(question, default)
        if text is None:
            return _CANCEL
        try:
            return parse(text)
        except ValueError as exc:
            print(f"  {exc}")


def _parse_kind(text: str) -> str:
    choice = text.strip().lower().rstrip(".)")
    if choice in ("1", "2"):
        return choice
    raise ValueError("type 1 or 2")


def ask_schedule():
    """Walk the user through choosing a schedule. Returns None if they bail out."""
    print("\nHow often?")
    print(f"  1  First weekday of each month, e.g. first {DEFAULT.weekday}   (recommended)")
    print("  2  A set day of each month (1-28)")
    kind = _ask_until_valid("Choose", "1", _parse_kind)
    if kind is _CANCEL:
        return None

    weekday, day = DEFAULT.weekday, DEFAULT.day
    if kind == "1":
        weekday = _ask_until_valid("Which weekday? (Monday-Friday)", DEFAULT.weekday, parse_weekday)
        if weekday is _CANCEL:
            return None
    else:
        day = _ask_until_valid("Which day of the month? (1-28)", "3", parse_day)
        if day is _CANCEL:
            return None

    while True:
        time_ = _ask_until_valid("What time? (e.g. 10:00, 14:30 or 2:30pm)",
                                 f"{DEFAULT.hour:02d}:{DEFAULT.minute:02d}", parse_time)
        if time_ is _CANCEL:
            return None
        hour, minute = time_
        if in_office_hours(hour, minute):
            break
        print(f"  {hour:02d}:{minute:02d} is outside office hours ({OFFICE_HOURS[0]:02d}:00-"
              f"{OFFICE_HOURS[1]:02d}:00). The database only accepts the office network, "
              f"so a run then will fail.")
        if _confirm("Keep this time anyway? (anything else lets you pick another)"):
            break

    catch_up = _ask_until_valid("If the computer is off or you're not logged in at that time, "
                                "run at your next login? (y/n)", "y", parse_yes_no)
    if catch_up is _CANCEL:
        return None
    return Schedule("weekday" if kind == "1" else "day", weekday, day, hour, minute, catch_up)


# Actions

def task_schedule_text(task: dict) -> str:
    """'First Tuesday of every month at 10:00', or a fallback for hand-made tasks."""
    description = (task.get("Description") or "").split(". Runs ")[0].strip()
    name = task["FullName"].lstrip("\\")
    if description:
        return description if name == TASK_NAME else f"{description}  (task \"{name}\")"
    return f"task \"{name}\" (made outside this tool - open Task Scheduler for its timing)"


def task_status_text(task: dict) -> str:
    """Whether the automation is paused, running right now, or waiting for its next run."""
    state = task.get("State")
    if state == "Disabled":
        return "PAUSED - won't run until you resume it"
    if state == "Running":
        return "RUNNING NOW - started by the schedule"
    return f"Active - next run {task.get('NextRun') or 'not scheduled'}"


def task_last_run_text(task: dict) -> str:
    if not task.get("LastRun"):
        return "Last run: never"
    code = task.get("LastResult")
    result = RESULTS.get(code, f"code 0x{code:X}" if isinstance(code, int) else "unknown")
    return f"Last run: {task['LastRun']} - {result}"


def _print_tasks(tasks: list) -> None:
    for t in tasks:
        print(f"  {task_schedule_text(t)}")
        print(f"    Status: {task_status_text(t)}")
        print(f"    {task_last_run_text(t)}")


def _find_tasks_or_explain():
    """find_tasks(), or None (with a message) if Windows couldn't be asked."""
    try:
        return find_tasks()
    except Exception as exc:
        print(f"Could not read Task Scheduler ({type(exc).__name__}: {exc}).")
        return None


def show() -> int:
    tasks = _find_tasks_or_explain()
    if tasks is None:
        return 1
    if not tasks:
        print("No scheduled task runs this project's pipeline yet.")
        return 0
    print("Current automation:")
    _print_tasks(tasks)
    if len(tasks) > 1:
        print("  WARNING: more than one task - the pipeline will run more than once. "
              "Set up the schedule again to replace them with one.")
    return 0


def setup(schedule: Schedule = None, dry_run: bool = False) -> int:
    schedule = schedule or ask_schedule()
    if schedule is None:
        print("Cancelled - nothing was changed.")
        return 1

    try:
        user_name, user_sid = current_user()
    except Exception as exc:
        print(f"Could not look up your Windows account ({exc}) - nothing was changed.")
        return 1
    xml = build_task_xml(schedule, user_sid)
    if dry_run:
        print(xml)
        return 0

    existing = _find_tasks_or_explain()   # needed to avoid leaving a second, duplicate task
    if existing is None:
        print("Nothing was changed.")
        return 1
    replaced = [t for t in existing if t["FullName"].lower() != f"\\{TASK_NAME}".lower()]
    first = next_run(schedule)

    print(f"\nNew schedule : {schedule.describe()}")
    print(f"  First run  : {first:%a %Y-%m-%d %H:%M}")
    print(f"  If missed  : {'runs at your next login' if schedule.catch_up else 'skipped until next month'}")
    print(f"  Runs as    : {user_name}, only while logged in (no password stored)")
    print(f"  Runs       : {BAT}")
    if existing and not replaced:
        print(f"  Replaces   : the current \"{TASK_NAME}\" schedule")
    for t in replaced:
        print(f"  Removes    : \"{t['FullName'].lstrip(chr(92))}\" (also runs run_monthly.bat)")
    print("\nEvery scheduled run writes to the production PowerbyChirality database.")
    print("Only one computer should have this schedule - turn it off on any other computer first.")
    if not _confirm("Save this schedule?"):
        print("Cancelled - nothing was changed.")
        return 1

    if not register(xml):
        print("Could not create the scheduled task - nothing else was changed.")
        return 1
    for t in replaced:
        _schtasks("/Delete", "/TN", t["FullName"], "/F")
    print(f"Saved. Next run: {first:%a %Y-%m-%d %H:%M}.")
    return 0


def _names(tasks: list) -> str:
    return ", ".join(t["FullName"].lstrip("\\") for t in tasks)


def _warn_if_running(tasks: list, doing: str) -> None:
    if any(t.get("State") == "Running" for t in tasks):
        print(f"Note: a scheduled run is in progress. {doing} doesn't stop it - "
              f"use Stop (option 3 in main.py) for that.")


def set_enabled(enabled: bool) -> int:
    tasks = _find_tasks_or_explain()
    if tasks is None:
        return 1
    if not tasks:
        print("No schedule to change - choose 1 to set one up.")
        return 0
    verb = "Resume" if enabled else "Pause"
    to_change = [t for t in tasks if (t.get("State") == "Disabled") == enabled]
    if not to_change:
        print(f"The schedule is already {'active' if enabled else 'paused'}.")
        return 0
    print(f"{verb}: {_names(to_change)}")
    if not enabled:
        print("While paused, nothing updates the weather data until you resume it or run main.py.")
        _warn_if_running(to_change, "Pausing")
    if not _confirm(f"{verb} the schedule?"):
        print("Cancelled - nothing was changed.")
        return 1
    ok = all(_schtasks("/Change", "/TN", t["FullName"], "/ENABLE" if enabled else "/DISABLE")
             for t in to_change)
    print(f"Schedule {'resumed' if enabled else 'paused'}." if ok else "Some tasks could not be changed.")
    return 0 if ok else 1


def remove() -> int:
    tasks = _find_tasks_or_explain()
    if tasks is None:
        return 1
    if not tasks:
        print("No schedule to remove.")
        return 0
    print(f"Remove: {_names(tasks)}")
    print("Afterwards nothing updates the weather data automatically on this computer.")
    _warn_if_running(tasks, "Removing")
    if not _confirm("Remove the schedule?"):
        print("Cancelled - nothing was changed.")
        return 1
    ok = all(_schtasks("/Delete", "/TN", t["FullName"], "/F") for t in tasks)
    print("Schedule removed." if ok else "Some tasks could not be removed.")
    return 0 if ok else 1


MENU = """
Monthly schedule
  1  Set up or change the schedule
  2  Pause the schedule
  3  Resume the schedule
  4  Remove the schedule
  B  Back"""


MENU_ALIASES = {"setup": "1", "set up": "1", "change": "1", "pause": "2", "resume": "3",
                "remove": "4", "delete": "4", "back": "b", "q": "b", "quit": "b", "exit": "b"}


def menu() -> int:
    from control.pipeline_control import guarded, normalize_choice
    actions = {"1": setup, "2": lambda: set_enabled(False),
               "3": lambda: set_enabled(True), "4": remove}
    while True:
        print()
        guarded(show)
        print(MENU)
        try:
            choice = normalize_choice(input("Choose: "), MENU_ALIASES)
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if choice == "b":
            return 0
        if choice in actions:
            guarded(actions[choice])
        elif choice:
            print(f"Unknown choice {choice[:20]!r} - type a number from 1 to 4, or B to go back.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Set up the monthly pipeline schedule "
                                                 "(asks to confirm every change).")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--show", action="store_true", help="show the current schedule")
    group.add_argument("--dry-run", action="store_true",
                       help="print the default task definition without changing anything")
    args = parser.parse_args()

    if sys.platform != "win32":
        print("schedule_setup.py only runs on Windows.")
        return 1
    from control.pipeline_control import guarded
    if args.dry_run:
        return guarded(lambda: setup(DEFAULT, dry_run=True))
    if args.show:
        return guarded(show)

    from control.pipeline_control import acquire_single_instance
    mutex = acquire_single_instance()  # same lock as main.py, held until exit
    if mutex is None:
        print("Pipeline control (main.py) is already open in another window - "
              "use option 5 there.")
        return 1
    return menu()


if __name__ == "__main__":
    sys.exit(main())
