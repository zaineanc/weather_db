-- =============================================================================
-- verify_cleanup_20260709.sql
-- Quick pass/fail check that the 2026-07-09 bronze duplicate cleanup held.
-- Every "remaining_duplicate_groups" value below should be 0.
-- =============================================================================

-- weather_observations - key (STATION_ID, OBSERVATION_TIMESTAMP)
SELECT 'weather_observations' AS table_name, COUNT(*) AS remaining_duplicate_groups
FROM (
    SELECT STATION_ID, OBSERVATION_TIMESTAMP
    FROM bronze.weather_observations
    WHERE IsDeleted = 0
    GROUP BY STATION_ID, OBSERVATION_TIMESTAMP
    HAVING COUNT(*) > 1
) d

UNION ALL

-- station_asset_map - key (WELL_LOCATION, STATION_ID)
SELECT 'station_asset_map', COUNT(*)
FROM (
    SELECT WELL_LOCATION, STATION_ID
    FROM bronze.station_asset_map
    WHERE IsDeleted = 0
    GROUP BY WELL_LOCATION, STATION_ID
    HAVING COUNT(*) > 1
) d

UNION ALL

-- weather_station - exact full-row match on business columns
SELECT 'weather_station', COUNT(*)
FROM (
    SELECT
        STATION_ID, NUMERIC_STATION_ID, STATION_NAME, PROVINCE, LATITUDE, LONGITUDE,
        ELEVATION_M, HLY_FIRST_YEAR, HLY_LAST_YEAR, COVERAGE_TIER
    FROM bronze.weather_station
    WHERE IsDeleted = 0
    GROUP BY
        STATION_ID, NUMERIC_STATION_ID, STATION_NAME, PROVINCE, LATITUDE, LONGITUDE,
        ELEVATION_M, HLY_FIRST_YEAR, HLY_LAST_YEAR, COVERAGE_TIER
    HAVING COUNT(*) > 1
) d;

-- -----------------------------------------------------------------------------
-- Sanity check on volumes: active (IsDeleted = 0) vs soft-deleted counts,
-- should roughly match what the cleanup script printed.
-- -----------------------------------------------------------------------------
SELECT
    'weather_observations' AS table_name,
    SUM(CASE WHEN IsDeleted = 0 THEN 1 ELSE 0 END) AS active_rows,
    SUM(CASE WHEN IsDeleted = 1 THEN 1 ELSE 0 END) AS soft_deleted_rows
FROM bronze.weather_observations

UNION ALL

SELECT
    'station_asset_map',
    SUM(CASE WHEN IsDeleted = 0 THEN 1 ELSE 0 END),
    SUM(CASE WHEN IsDeleted = 1 THEN 1 ELSE 0 END)
FROM bronze.station_asset_map

UNION ALL

SELECT
    'weather_station',
    SUM(CASE WHEN IsDeleted = 0 THEN 1 ELSE 0 END),
    SUM(CASE WHEN IsDeleted = 1 THEN 1 ELSE 0 END)
FROM bronze.weather_station;
