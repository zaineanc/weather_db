"""
run_monthly.bat / run_now.bat - run the REAL batch files in a throwaway copy
of the project whose scripts/ folder holds stubs only. The real 06 is never
copied, and there is no config.py, so nothing can reach the database.

Each stub records its step in order.txt (in the working directory, which also
proves the .bat switched into the project folder) and prints a non-ASCII
character (which proves PYTHONUTF8 is set for the redirected log).
"""

import os
import shutil
import subprocess
import sys

import pytest

from _support import ROOT

pytestmark = [pytest.mark.slow,
              pytest.mark.skipif(sys.platform != "win32", reason="Windows only")]

STEPS = ["04_download_observations", "05_clean_observations", "06_load_to_ssms"]
STUB = '''import os, sys
from pathlib import Path
step = Path(__file__).name[:2]
with open("order.txt", "a") as fh:
    fh.write(step + "\\n")
print(f"STUB {step} \\u2192 ok")
sys.exit(1 if os.environ.get("STUB_FAIL") == step else 0)
'''


@pytest.fixture(scope="module")
def stub_project(tmp_path_factory):
    project = tmp_path_factory.mktemp("stub project")    # space in the path on purpose
    for bat in ("run_monthly.bat", "run_now.bat"):
        shutil.copy(ROOT / bat, project / bat)
    (project / "scripts").mkdir()
    for step in STEPS:
        (project / "scripts" / f"{step}.py").write_text(STUB)
    subprocess.run([sys._base_executable, "-m", "venv", "--without-pip", str(project / "venv")],
                   check=True, timeout=300)
    return project


@pytest.fixture
def project(stub_project):
    assert not (stub_project / "config.py").exists()
    for step in STEPS:
        assert "STUB" in (stub_project / "scripts" / f"{step}.py").read_text()
    (stub_project / "order.txt").unlink(missing_ok=True)
    shutil.rmtree(stub_project / "logs", ignore_errors=True)
    return stub_project


def _run(project, bat, fail_step=None):
    env = {**os.environ, "STUB_FAIL": fail_step or ""}
    # Start somewhere else, the way Task Scheduler starts in System32
    return subprocess.run(["cmd.exe", "/c", str(project / bat)], cwd=project.parent, env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)


def _order(project):
    path = project / "order.txt"
    return path.read_text().split() if path.exists() else []


def _log(project):
    logs = list((project / "logs").glob("run_*.log"))
    assert len(logs) == 1, f"expected one log file, found {logs}"
    return logs[0].read_text(encoding="utf-8", errors="replace")


def test_monthly_runs_all_steps_in_order(project):
    result = _run(project, "run_monthly.bat")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _order(project) == ["04", "05", "06"]
    log = _log(project)
    assert "Pipeline completed successfully" in log
    assert "STUB 06 → ok" in log, "stub output (UTF-8) missing from the log"


@pytest.mark.parametrize("fail_step, expected_order", [("04", ["04"]), ("05", ["04", "05"]),
                                                       ("06", ["04", "05", "06"])])
def test_monthly_stops_at_the_failed_step(project, fail_step, expected_order):
    result = _run(project, "run_monthly.bat", fail_step=fail_step)
    assert result.returncode == 1
    assert _order(project) == expected_order
    log = _log(project)
    assert f"FAILED: {fail_step}_" in log
    assert "Pipeline completed successfully" not in log


def test_run_now_reports_success(project):
    result = _run(project, "run_now.bat")
    assert result.returncode == 0
    assert "Pipeline finished OK." in result.stdout


def test_run_now_reports_failure(project):
    result = _run(project, "run_now.bat", fail_step="05")
    assert result.returncode == 1
    assert "Pipeline FAILED" in result.stdout


def test_missing_venv_fails_before_any_step(tmp_path):
    shutil.copy(ROOT / "run_monthly.bat", tmp_path / "run_monthly.bat")
    result = subprocess.run(["cmd.exe", "/c", str(tmp_path / "run_monthly.bat")],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert result.returncode == 1
    assert "venv Python not found" in next((tmp_path / "logs").glob("run_*.log")).read_text()
