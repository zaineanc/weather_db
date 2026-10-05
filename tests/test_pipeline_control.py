"""
pipeline_control.py / main.py - confirmation, single-instance lock,
running-pipeline detection and stop.

Every test points the controller at a temporary folder, a stub .bat and a
test-only mutex name, so no test can start, see or stop the real pipeline.
"""

import ctypes
import subprocess
import sys
import time
import uuid

import pytest

from control import pipeline_control as pc

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(pc, "PROJECT_DIR", project)
    monkeypatch.setattr(pc, "LOG_DIR", project / "logs")
    monkeypatch.setattr(pc, "RUNS", {"monthly": ("Monthly run", project / "run_monthly.bat"),
                                      "manual":  ("Manual run",  project / "run_now.bat")})
    monkeypatch.setattr(pc, "MUTEX_NAME", f"Local\\weather_db_test_{uuid.uuid4().hex}")
    return project


def _stub_bat(path, exit_code=0):
    path.write_text(f'@echo off\r\necho ran>"%~dp0ran.txt"\r\nexit /b {exit_code}\r\n')


def _answer(monkeypatch, value):
    monkeypatch.setattr(pc, "confirm", lambda question: value)


@pytest.fixture
def fake_pipeline(sandbox):
    """A sleeping process whose command line looks like a running pipeline in the sandbox."""
    procs = []

    def start(folder=sandbox):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)",
                              str(folder / "run_monthly.bat")])
        procs.append(p)
        return p

    yield start
    for p in procs:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        p.wait(timeout=10)


def _wait_until_visible(timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pc.find_pipeline_processes():
            return
        time.sleep(0.3)
    pytest.fail("fake pipeline never showed up in the process list")


# Confirmation

@pytest.mark.parametrize("typed, expected", [("yes", True), ("  YES ", True), ("y", False),
                                             ("", False), ("no", False), ("yess", False)])
def test_confirm_needs_the_word_yes(monkeypatch, typed, expected):
    monkeypatch.setattr("builtins.input", lambda prompt: typed)
    assert pc.confirm("Go?") is expected


@pytest.mark.parametrize("error", [EOFError, KeyboardInterrupt])
def test_confirm_treats_no_input_as_no(monkeypatch, error):
    def raise_(prompt):
        raise error
    monkeypatch.setattr("builtins.input", raise_)
    assert pc.confirm("Go?") is False


# Single instance

def test_second_instance_is_refused():
    first = pc.acquire_single_instance()
    try:
        assert first is not None
        assert pc.acquire_single_instance() is None
    finally:
        ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(first))


def test_command_line_matching():
    for name in ("run_monthly.bat", "run_now.bat", "04_download_observations.py", "06_load_to_ssms.py"):
        assert pc.PIPELINE_RE.search(rf"C:\x\scripts\{name}")
    for name in ("pipeline_control.py", "main.py", "notes_06.txt"):
        assert not pc.PIPELINE_RE.search(rf"C:\x\{name}")


# Running

def test_declined_run_does_not_start(sandbox, monkeypatch):
    _stub_bat(sandbox / "run_monthly.bat")
    _answer(monkeypatch, False)
    assert pc.run_pipeline("monthly") == 1
    assert not (sandbox / "ran.txt").exists()


@pytest.mark.parametrize("kind", ["monthly", "manual"])
def test_confirmed_run_passes_the_exit_code_through(sandbox, monkeypatch, kind):
    _stub_bat(pc.RUNS[kind][1], exit_code=3)
    _answer(monkeypatch, True)
    assert pc.run_pipeline(kind) == 3
    assert (sandbox / "ran.txt").exists()


def test_missing_bat_is_reported(monkeypatch):
    _answer(monkeypatch, True)
    assert pc.run_pipeline("monthly") == 1


def test_run_is_refused_while_a_pipeline_is_running(sandbox, monkeypatch, fake_pipeline):
    _stub_bat(sandbox / "run_monthly.bat")
    _answer(monkeypatch, True)
    fake_pipeline()
    _wait_until_visible()
    assert pc.run_pipeline("monthly") == 1
    assert not (sandbox / "ran.txt").exists()


# Detecting and stopping

def test_pipeline_in_another_folder_is_ignored(sandbox, fake_pipeline):
    sibling = sandbox.parent / (sandbox.name + "_copy")    # shares the folder-name prefix
    sibling.mkdir()
    fake_pipeline(sibling)
    time.sleep(2)
    assert pc.find_pipeline_processes() == []


def test_stop_with_nothing_running():
    assert pc.stop_pipeline() == 0


def test_stop_needs_confirmation(monkeypatch, fake_pipeline):
    proc = fake_pipeline()
    _wait_until_visible()
    _answer(monkeypatch, False)
    assert pc.stop_pipeline() == 1
    assert proc.poll() is None, "declined stop must leave the pipeline running"


def test_stop_kills_the_whole_tree(sandbox, monkeypatch, fake_pipeline):
    (sandbox / "logs").mkdir()
    (sandbox / "logs" / "run_20990101.log").write_text("started\n")
    proc = fake_pipeline()
    _wait_until_visible()
    _answer(monkeypatch, True)
    assert pc.stop_pipeline() == 0
    proc.wait(timeout=10)
    assert pc.find_pipeline_processes() == []
    assert "STOPPED by pipeline_control.py" in (sandbox / "logs" / "run_20990101.log").read_text()


# Edge cases and bad input

@pytest.mark.parametrize("typed, expected", [("1", "1"), ("  2. ", "2"), ("3)", "3"), ("Status", "4"),
                                             ("SCHEDULE", "5"), ("Quit", "q"), ("exit", "q"), ("", "")])
def test_normalize_choice(typed, expected):
    assert pc.normalize_choice(typed, pc.MENU_ALIASES) == expected


def test_guarded_turns_errors_and_ctrl_c_into_messages(capsys):
    def boom():
        raise RuntimeError("simulated")
    def interrupted():
        raise KeyboardInterrupt
    assert pc.guarded(boom) == 1
    assert pc.guarded(interrupted) == 1
    out = capsys.readouterr().out
    assert "Something went wrong: RuntimeError: simulated" in out and "Cancelled." in out
    assert pc.guarded(lambda: 7) == 7


def test_menu_survives_bad_input_and_failing_actions(monkeypatch, capsys):
    calls = []
    answers = iter(["", "   ", "9", "abc" * 20, "1.", "status", "4)", "Q"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(pc, "run_pipeline", lambda kind: calls.append(kind) or 0)
    def broken_status():
        calls.append("status")
        raise OSError("PowerShell unavailable")
    monkeypatch.setattr(pc, "show_status", broken_status)
    assert pc.menu() == 0
    assert next(answers, None) is None, "menu exited early"
    assert calls == ["monthly", "status", "status"]
    out = capsys.readouterr().out
    assert "Unknown choice '9'" in out
    assert "Unknown choice 'abcabcabcabcabcabcab'" in out, "long input should be cut short"
    assert out.count("Something went wrong") == 2


def test_ctrl_c_inside_an_action_returns_to_the_menu(monkeypatch, capsys):
    answers = iter(["3", "q"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    def interrupted():
        raise KeyboardInterrupt
    monkeypatch.setattr(pc, "stop_pipeline", interrupted)
    assert pc.menu() == 0
    assert "Cancelled." in capsys.readouterr().out


@pytest.mark.parametrize("error", [EOFError, KeyboardInterrupt])
def test_menu_exits_cleanly_when_input_ends(monkeypatch, error):
    def raise_(prompt):
        raise error
    monkeypatch.setattr("builtins.input", raise_)
    assert pc.menu() == 0


def test_run_is_refused_when_the_running_check_fails(sandbox, monkeypatch, capsys):
    _stub_bat(sandbox / "run_monthly.bat")
    def broken():
        raise OSError("PowerShell unavailable")
    monkeypatch.setattr(pc, "find_pipeline_processes", broken)
    monkeypatch.setattr(pc, "confirm", lambda q: pytest.fail("should not ask"))
    assert pc.run_pipeline("monthly") == 1
    assert "Not starting, to be safe" in capsys.readouterr().out
    assert not (sandbox / "ran.txt").exists()


def test_run_rechecks_after_the_confirmation(sandbox, monkeypatch):
    """The scheduled task may start while the user is reading the prompt."""
    _stub_bat(sandbox / "run_monthly.bat")
    scans = iter([[], [{"ProcessId": 1, "ParentProcessId": 0,
                        "CommandLine": rf"{sandbox}\run_monthly.bat"}]])
    monkeypatch.setattr(pc, "find_pipeline_processes", lambda: next(scans))
    _answer(monkeypatch, True)
    assert pc.run_pipeline("monthly") == 1
    assert not (sandbox / "ran.txt").exists()


# Status: pipeline + automation

def _task(state, next_run="Tue 2026-11-03 10:00", last_run=None, last_result=267011,
          name="\\weather_db monthly", description="First Tuesday of every month at 10:00. Runs ..."):
    return {"FullName": name, "State": state, "Description": description,
            "NextRun": next_run, "LastRun": last_run, "LastResult": last_result}


def _status(monkeypatch, capsys, tasks=None, running=(), task_error=None):
    from control import schedule_setup
    def find_tasks():
        if task_error:
            raise task_error
        return tasks or []
    monkeypatch.setattr(schedule_setup, "find_tasks", find_tasks)
    monkeypatch.setattr(pc, "find_pipeline_processes", lambda: list(running))
    assert pc.show_status() == 0
    return capsys.readouterr().out


def test_status_shows_a_paused_automation(monkeypatch, capsys):
    out = _status(monkeypatch, capsys, [_task("Disabled")])
    assert "Automation : First Tuesday of every month at 10:00" in out
    assert "PAUSED" in out and "2026-11-03" not in out
    assert "Choose 5, then 3, to resume" in out


def test_status_shows_an_active_automation(monkeypatch, capsys):
    out = _status(monkeypatch, capsys, [_task("Ready", last_run="Tue 2026-10-06 10:00", last_result=0)])
    assert "Active - next run Tue 2026-11-03 10:00" in out
    assert "Last run: Tue 2026-10-06 10:00 - OK" in out


def test_status_shows_a_scheduled_run_in_progress(monkeypatch, capsys):
    proc = {"ProcessId": 5, "ParentProcessId": 1, "CommandLine": r"C:\p\scripts\05_clean_observations.py"}
    out = _status(monkeypatch, capsys, [_task("Running")], running=[proc])
    assert "Pipeline   : RUNNING" in out and "05_clean_observations.py" in out
    assert "RUNNING NOW - started by the schedule" in out


def test_status_shows_a_failed_last_run(monkeypatch, capsys):
    out = _status(monkeypatch, capsys, [_task("Ready", last_run="Tue 2026-10-06 10:00", last_result=1)])
    assert "FAILED" in out


def test_status_when_no_automation_is_set_up(monkeypatch, capsys):
    out = _status(monkeypatch, capsys, [])
    assert "Pipeline   : not running" in out
    assert "NOT SET UP" in out and "Choose 5, then 1" in out


def test_status_warns_about_duplicate_schedules(monkeypatch, capsys):
    out = _status(monkeypatch, capsys, [_task("Ready"), _task("Ready", name="\\Old\\weather run",
                                                              description="")])
    assert "more than one schedule" in out
    assert 'task "Old\\weather run" (made outside this tool' in out


def test_status_survives_lookup_failures(monkeypatch, capsys):
    from control import schedule_setup
    monkeypatch.setattr(schedule_setup, "find_tasks", lambda: (_ for _ in ()).throw(OSError("no ps")))
    def broken():
        raise OSError("no ps")
    monkeypatch.setattr(pc, "find_pipeline_processes", broken)
    assert pc.show_status() == 0
    out = capsys.readouterr().out
    assert "Pipeline   : could not check" in out
    assert "Automation : could not read Task Scheduler" in out


def test_db_step_detection():
    assert pc._db_step_running([{"ProcessId": 1, "CommandLine": r"C:\p\scripts\06_load_to_ssms.py"}])
    assert not pc._db_step_running([{"ProcessId": 1, "CommandLine": r"C:\p\scripts\05_clean_observations.py"}])
