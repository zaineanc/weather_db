@echo off
:: ============================================================================
:: run_now.bat - Run the monthly pipeline by hand (double-click it).
::
:: Runs exactly what the scheduled task runs (run_monthly.bat: scripts 04-06)
:: and keeps the window open so you can read the result. Use it if the
:: scheduled run was missed or failed.
::
:: Safe to re-run: already-downloaded years are skipped and rows already in
:: SQL Server are never loaded twice. Do not run it while the scheduled task
:: is running.
::
:: Must be on the office network - 06 cannot reach SQL Server from elsewhere.
:: ============================================================================

CALL "%~dp0run_monthly.bat"
SET RESULT=%ERRORLEVEL%

ECHO.
IF %RESULT% EQU 0 (
    ECHO Pipeline finished OK.
) ELSE (
    ECHO Pipeline FAILED - open the latest log for details.
)
ECHO Logs: %~dp0logs
ECHO.
PAUSE
EXIT /B %RESULT%
