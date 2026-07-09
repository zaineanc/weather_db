-- =============================================================================
-- test_queries_20260709.sql
-- Ad-hoc verification queries for the 2026-07-09 pipeline run
-- (bronze dedup fix + CreatedOn check)
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. CreatedOn check: confirm rows loaded today actually got today's timestamp,
--    not NULL / not a stale default.
-- -----------------------------------------------------------------------------
SELECT
    CreatedBy,
    MIN(CreatedOn) AS earliest_CreatedOn,
    MAX(CreatedOn) AS latest_CreatedOn,
    COUNT(*)       AS row_count
FROM bronze.weather_observations
WHERE CreatedBy = 'PyScript20260709'
GROUP BY CreatedBy;

-- Same check on the analytics table (CreatedOn/CreatedBy set by the stored proc)
SELECT
    CreatedBy,
    MIN(CreatedOn) AS earliest_CreatedOn,
    MAX(CreatedOn) AS latest_CreatedOn,
    COUNT(*)       AS row_count
FROM weather.FACT_WEATHER_OBSERVATIONS
WHERE CreatedBy = 'PyScript20260709'
GROUP BY CreatedBy;

-- Spot-check a handful of individual rows
SELECT TOP 20
    STATION_ID, OBSERVATION_TIMESTAMP, CreatedBy, CreatedOn
FROM bronze.weather_observations
WHERE CreatedBy = 'PyScript20260709'
ORDER BY OBSERVATION_TIMESTAMP DESC;


-- -----------------------------------------------------------------------------
-- 2. Duplicate check: bronze tables, post-fix.
--    Should return 0 rows for weather_observations / station_asset_map.
--    weather_station can legitimately have >1 row per STATION_ID over time
--    (metadata history) - that's expected, see query 2c.
-- -----------------------------------------------------------------------------

-- 2a. bronze.weather_observations - exact duplicate (STATION_ID, OBSERVATION_TIMESTAMP)
SELECT STATION_ID, OBSERVATION_TIMESTAMP, COUNT(*) AS n
FROM bronze.weather_observations
WHERE IsDeleted = 0
GROUP BY STATION_ID, OBSERVATION_TIMESTAMP
HAVING COUNT(*) > 1
ORDER BY n DESC;

-- 2b. bronze.station_asset_map - exact duplicate (WELL_LOCATION, STATION_ID)
SELECT WELL_LOCATION, STATION_ID, COUNT(*) AS n
FROM bronze.station_asset_map
WHERE IsDeleted = 0
GROUP BY WELL_LOCATION, STATION_ID
HAVING COUNT(*) > 1
ORDER BY n DESC;

-- 2c. bronze.weather_station - rows per STATION_ID (informational, not an error
--     if > 1: that's the metadata-history pattern the SP relies on)
SELECT STATION_ID, COUNT(*) AS n
FROM bronze.weather_station
WHERE IsDeleted = 0
GROUP BY STATION_ID
HAVING COUNT(*) > 1
ORDER BY n DESC;

-- 2c-strict. Same check but for byte-for-byte identical rows (the actual bug
-- this fix targets) - compares every business column, should be 0 rows now.
SELECT
    STATION_ID, NUMERIC_STATION_ID, STATION_NAME, PROVINCE, LATITUDE, LONGITUDE,
    ELEVATION_M, HLY_FIRST_YEAR, HLY_LAST_YEAR, COVERAGE_TIER,
    COUNT(*) AS n
FROM bronze.weather_station
WHERE IsDeleted = 0
GROUP BY
    STATION_ID, NUMERIC_STATION_ID, STATION_NAME, PROVINCE, LATITUDE, LONGITUDE,
    ELEVATION_M, HLY_FIRST_YEAR, HLY_LAST_YEAR, COVERAGE_TIER
HAVING COUNT(*) > 1
ORDER BY n DESC;


-- -----------------------------------------------------------------------------
-- 3. Duplicate check: analytics layer (should always be 0 - this was already
--    protected by the SPs, just confirming it still holds).
-- -----------------------------------------------------------------------------
SELECT STATION_ID, OBSERVATION_TIMESTAMP, COUNT(*) AS n
FROM weather.FACT_WEATHER_OBSERVATIONS
GROUP BY STATION_ID, OBSERVATION_TIMESTAMP
HAVING COUNT(*) > 1;

SELECT CC_NUM, COUNT(*) AS n
FROM weather.DIM_STATION_ASSET_MAP
GROUP BY CC_NUM
HAVING COUNT(*) > 1;

SELECT STATION_ID, COUNT(*) AS n
FROM weather.DIM_WEATHER_STATION
GROUP BY STATION_ID
HAVING COUNT(*) > 1;


-- -----------------------------------------------------------------------------
-- 4. Row-count sanity: bronze vs analytics, and the new rows from today's run.
-- -----------------------------------------------------------------------------
SELECT
    (SELECT COUNT(*) FROM bronze.weather_observations WHERE IsDeleted = 0)      AS bronze_obs_total,
    (SELECT COUNT(*) FROM weather.FACT_WEATHER_OBSERVATIONS)                     AS fact_obs_total,
    (SELECT COUNT(*) FROM bronze.weather_observations
        WHERE IsDeleted = 0 AND CreatedBy = 'PyScript20260709')                 AS bronze_new_today,
    (SELECT COUNT(*) FROM weather.FACT_WEATHER_OBSERVATIONS
        WHERE CreatedBy = 'PyScript20260709')                                   AS fact_new_today;

-- Latest observation timestamp per station, to confirm data is current
-- (should be close to "now" for actively-reporting stations)
SELECT
    STATION_ID,
    MAX(OBSERVATION_TIMESTAMP) AS latest_observation
FROM weather.FACT_WEATHER_OBSERVATIONS
GROUP BY STATION_ID
ORDER BY latest_observation DESC;
