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

import pipeline_control as pc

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


def test_db_step_detection():
    assert pc._db_step_running([{"ProcessId": 1, "CommandLine": r"C:\p\scripts\06_load_to_ssms.py"}])
    assert not pc._db_step_running([{"ProcessId": 1, "CommandLine": r"C:\p\scripts\05_clean_observations.py"}])
