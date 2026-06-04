@echo off
:: ============================================================================
:: run_monthly.bat - Monthly incremental pipeline for weather_db
::
:: Runs scripts 04 (download), 05 (clean), 06 (bronze load + analytics upsert).
:: Scripts 01-03 are one-time setup and are NOT included here.
::
:: Windows Task Scheduler setup:
::   Trigger : Monthly, Day 1, 02:00 AM
::   Action  : Start a program
::               Program : cmd.exe
::               Arguments: /c "C:\Users\AimenZahid\OneDrive - Chirality Research Inc\Desktop\weather_db\run_monthly.bat"
::   Run whether user is logged on or not: checked
:: ============================================================================

SET PROJECT_DIR=C:\Users\AimenZahid\OneDrive - Chirality Research Inc\Desktop\weather_db
SET VENV_ACTIVATE=%PROJECT_DIR%\venv\Scripts\activate.bat
SET SCRIPTS_DIR=%PROJECT_DIR%\scripts
SET LOG_DIR=%PROJECT_DIR%\logs

:: Build log filename: run_YYYYMMDD.log using wmic for reliable date formatting
FOR /F "tokens=2 delims==" %%I IN ('wmic os get localdatetime /value') DO SET DT=%%I
SET LOG_FILE=%LOG_DIR%\run_%DT:~0,8%.log

IF NOT EXIST "%LOG_DIR%" MKDIR "%LOG_DIR%"

ECHO. >> "%LOG_FILE%"
ECHO ============================================================ >> "%LOG_FILE%"
ECHO  Monthly weather pipeline started %DATE% %TIME% >> "%LOG_FILE%"
ECHO  CreatedBy tag will be: PyScript%DT:~0,8% >> "%LOG_FILE%"
ECHO ============================================================ >> "%LOG_FILE%"

:: Activate virtual environment
CALL "%VENV_ACTIVATE%" >> "%LOG_FILE%" 2>&1
IF %ERRORLEVEL% NEQ 0 (
    ECHO FAILED: Could not activate venv at %VENV_ACTIVATE% >> "%LOG_FILE%" 2>&1
    EXIT /B 1
)

:: Script 04 - Download new ECCC observations
ECHO [%TIME%] Running 04_download_observations.py ... >> "%LOG_FILE%"
python "%SCRIPTS_DIR%\04_download_observations.py" >> "%LOG_FILE%" 2>&1
IF %ERRORLEVEL% NEQ 0 (
    ECHO FAILED: 04_download_observations.py exited with error %ERRORLEVEL% >> "%LOG_FILE%"
    EXIT /B 1
)
ECHO [%TIME%] 04_download_observations.py completed OK >> "%LOG_FILE%"

:: Script 05 - Clean and rebuild bronze-ready fact CSV
ECHO [%TIME%] Running 05_clean_observations.py ... >> "%LOG_FILE%"
python "%SCRIPTS_DIR%\05_clean_observations.py" >> "%LOG_FILE%" 2>&1
IF %ERRORLEVEL% NEQ 0 (
    ECHO FAILED: 05_clean_observations.py exited with error %ERRORLEVEL% >> "%LOG_FILE%"
    EXIT /B 1
)
ECHO [%TIME%] 05_clean_observations.py completed OK >> "%LOG_FILE%"

:: Script 06 - Load to bronze, upsert to analytics via stored procedures
ECHO [%TIME%] Running 06_load_to_ssms.py ... >> "%LOG_FILE%"
python "%SCRIPTS_DIR%\06_load_to_ssms.py" >> "%LOG_FILE%" 2>&1
IF %ERRORLEVEL% NEQ 0 (
    ECHO FAILED: 06_load_to_ssms.py exited with error %ERRORLEVEL% >> "%LOG_FILE%"
    EXIT /B 1
)
ECHO [%TIME%] 06_load_to_ssms.py completed OK >> "%LOG_FILE%"

ECHO ============================================================ >> "%LOG_FILE%"
ECHO  Pipeline completed successfully %DATE% %TIME% >> "%LOG_FILE%"
ECHO ============================================================ >> "%LOG_FILE%"

EXIT /B 0
