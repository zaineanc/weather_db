-- =============================================================================
-- cleanup_bronze_duplicates_20260709.sql
-- One-time cleanup: soft-delete legacy duplicate rows in bronze tables that
-- accumulated from monthly runs BEFORE the bronze dedup fix (06_load_to_ssms.py,
-- 2026-07-07). Keeps the highest-Id row per duplicate key (same "latest wins"
-- logic the stored procedures already use) and marks the rest IsDeleted = 1.
--
-- Analytics tables (weather.*) are already clean - confirmed via
-- test_queries_20260709.sql section 3 - so this only touches bronze.
--
-- Runs and commits atomically in ONE execution - counts are PRINTed to the
-- Messages tab for your records, but the script no longer waits on a manual
-- COMMIT (a prior run was lost to an auto-rollback when the connection/tab
-- closed before COMMIT was executed). If you want a manual review step
-- instead, change the final COMMIT TRANSACTION below back to a comment.
-- =============================================================================

SET NOCOUNT ON;
DECLARE @CleanupTag NVARCHAR(100) = 'CleanupScript20260709';

-- Guard: refuse to run if this connection already has an open transaction.
-- Nested BEGIN TRANSACTION calls just increment @@TRANCOUNT - the COMMIT
-- below would only decrement it, silently failing to persist anything.
-- Fix: close this query window/tab entirely (forces a rollback of whatever
-- was open) and run this script again in a fresh window.
IF @@TRANCOUNT > 0
BEGIN
    RAISERROR('This connection already has an open transaction (@@TRANCOUNT > 0). Close this query window/tab and re-run in a fresh one.', 16, 1);
    RETURN;
END

BEGIN TRANSACTION;

-- -----------------------------------------------------------------------------
-- 1. bronze.weather_observations
-- Key: (STATION_ID, OBSERVATION_TIMESTAMP)
-- -----------------------------------------------------------------------------
;WITH ranked AS (
    SELECT Id,
           ROW_NUMBER() OVER (
               PARTITION BY STATION_ID, OBSERVATION_TIMESTAMP
               ORDER BY Id DESC
           ) AS rn
    FROM bronze.weather_observations
    WHERE IsDeleted = 0
)
UPDATE bo
SET IsDeleted = 1,
    DeletedBy = @CleanupTag,
    DeletedOn = GETDATE()
FROM bronze.weather_observations bo
INNER JOIN ranked r ON bo.Id = r.Id
WHERE r.rn > 1;

PRINT CONCAT('weather_observations soft-deleted: ', @@ROWCOUNT);

-- -----------------------------------------------------------------------------
-- 2. bronze.station_asset_map
-- Key: (WELL_LOCATION, STATION_ID)
-- -----------------------------------------------------------------------------
;WITH ranked AS (
    SELECT Id,
           ROW_NUMBER() OVER (
               PARTITION BY WELL_LOCATION, STATION_ID
               ORDER BY Id DESC
           ) AS rn
    FROM bronze.station_asset_map
    WHERE IsDeleted = 0
)
UPDATE sam
SET IsDeleted = 1,
    DeletedBy = @CleanupTag,
    DeletedOn = GETDATE()
FROM bronze.station_asset_map sam
INNER JOIN ranked r ON sam.Id = r.Id
WHERE r.rn > 1;

PRINT CONCAT('station_asset_map soft-deleted: ', @@ROWCOUNT);

-- -----------------------------------------------------------------------------
-- 3. bronze.weather_station
-- Key: EXACT full-row match on business columns only (NOT just STATION_ID -
-- legitimate metadata history must be preserved; see 2c vs 2c-strict in
-- test_queries_20260709.sql - only exact duplicates are touched here).
-- -----------------------------------------------------------------------------
;WITH ranked AS (
    SELECT Id,
           ROW_NUMBER() OVER (
               PARTITION BY
                   STATION_ID, NUMERIC_STATION_ID, STATION_NAME, PROVINCE,
                   LATITUDE, LONGITUDE, ELEVATION_M, HLY_FIRST_YEAR,
                   HLY_LAST_YEAR, COVERAGE_TIER
               ORDER BY Id DESC
           ) AS rn
    FROM bronze.weather_station
    WHERE IsDeleted = 0
)
UPDATE ws
SET IsDeleted = 1,
    DeletedBy = @CleanupTag,
    DeletedOn = GETDATE()
FROM bronze.weather_station ws
INNER JOIN ranked r ON ws.Id = r.Id
WHERE r.rn > 1;

PRINT CONCAT('weather_station soft-deleted: ', @@ROWCOUNT);

-- -----------------------------------------------------------------------------
-- Commits automatically - check the Messages tab for the three counts above.
-- -----------------------------------------------------------------------------
COMMIT TRANSACTION;
PRINT 'Cleanup committed.';
