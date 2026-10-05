@echo off
:: ============================================================================
:: run_monthly.bat - Monthly incremental pipeline for weather_db
::
:: Runs scripts 04 (download), 05 (clean), 06 (bronze load + analytics upsert).
:: Scripts 01-03 are one-time setup and are NOT included here.
::
:: Paths are resolved from this file's own location, so the project folder can
:: live anywhere. The working directory is switched to the project folder
:: before any script runs, because the scripts use relative data/ paths and
:: Task Scheduler otherwise starts in C:\Windows\System32.
::
:: Windows Task Scheduler setup: run main.py and choose option 5 (or run
:: control\schedule_setup.py). It creates the task for you - by default the first
:: Tuesday of every month at 10:00, during office hours, because the database
:: only accepts connections from the office network. The task's action is:
::   Program  : cmd.exe
::   Arguments: /c "<project folder>\run_monthly.bat"
::
:: Exit code 0 = all three scripts succeeded, 1 = a script failed (see log).
:: ============================================================================

setlocal

SET PROJECT_DIR=%~dp0
SET PROJECT_DIR=%PROJECT_DIR:~0,-1%
SET PYTHON=%PROJECT_DIR%\venv\Scripts\python.exe
SET SCRIPTS_DIR=%PROJECT_DIR%\scripts
SET LOG_DIR=%PROJECT_DIR%\logs

:: Scripts log non-ASCII characters (e.g. arrows); without UTF-8 mode those
:: fail to encode when stdout is redirected to the log file.
SET PYTHONUTF8=1

:: Build log filename: run_YYYYMMDD.log (wmic is deprecated on Windows 11)
FOR /F %%I IN ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd"') DO SET DT=%%I
SET LOG_FILE=%LOG_DIR%\run_%DT%.log

IF NOT EXIST "%LOG_DIR%" MKDIR "%LOG_DIR%"

ECHO. >> "%LOG_FILE%"
ECHO ============================================================ >> "%LOG_FILE%"
ECHO  Monthly weather pipeline started %DATE% %TIME% >> "%LOG_FILE%"
ECHO  CreatedBy tag will be: PyScript%DT% >> "%LOG_FILE%"
ECHO ============================================================ >> "%LOG_FILE%"

CD /D "%PROJECT_DIR%"
IF %ERRORLEVEL% NEQ 0 (
    ECHO FAILED: Could not change directory to %PROJECT_DIR% >> "%LOG_FILE%"
    EXIT /B 1
)

IF NOT EXIST "%PYTHON%" (
    ECHO FAILED: venv Python not found at %PYTHON% >> "%LOG_FILE%"
    EXIT /B 1
)

CALL :run_step 04_download_observations.py
IF %ERRORLEVEL% NEQ 0 EXIT /B 1

CALL :run_step 05_clean_observations.py
IF %ERRORLEVEL% NEQ 0 EXIT /B 1

CALL :run_step 06_load_to_ssms.py
IF %ERRORLEVEL% NEQ 0 EXIT /B 1

ECHO ============================================================ >> "%LOG_FILE%"
ECHO  Pipeline completed successfully %DATE% %TIME% >> "%LOG_FILE%"
ECHO ============================================================ >> "%LOG_FILE%"

EXIT /B 0


:: ----------------------------------------------------------------------------
:: run_step <script name> - run one script, log its output, stop on failure
:: ----------------------------------------------------------------------------
:run_step
ECHO [%TIME%] Running %~1 ...
ECHO [%TIME%] Running %~1 ... >> "%LOG_FILE%"
"%PYTHON%" "%SCRIPTS_DIR%\%~1" >> "%LOG_FILE%" 2>&1
IF %ERRORLEVEL% NEQ 0 (
    ECHO FAILED: %~1 exited with error %ERRORLEVEL% - see %LOG_FILE%
    ECHO FAILED: %~1 exited with error %ERRORLEVEL% >> "%LOG_FILE%"
    EXIT /B 1
)
ECHO [%TIME%] %~1 completed OK
ECHO [%TIME%] %~1 completed OK >> "%LOG_FILE%"
EXIT /B 0
