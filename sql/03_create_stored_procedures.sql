-- =============================================================================
-- 03_create_stored_procedures.sql
-- Three stored procedures that read from bronze tables and upsert into the
-- analytics (weather) schema.
--
-- SP execution order (enforced by script 06):
--   1. usp_transform_stations   - insert new stations, update metadata
--   2. usp_transform_asset_map  - fix well-to-station mappings FIRST so that
--                                  observations can scope against the current map
--   3. usp_transform_observations - delete obs for unmapped stations, insert new rows
--
-- Run this in SSMS after 01 and 02 have been executed.
-- Safe to re-run: each SP is dropped and recreated.
-- =============================================================================


-- =============================================================================
-- weather.usp_transform_stations
-- Reads:  bronze.weather_station
-- Writes: weather.DIM_WEATHER_STATION
--
-- Step 1: Update metadata for stations already in the analytics table
--         (name, coordinates, coverage years can change between inventory downloads).
-- Step 2: Insert brand-new stations.
--
-- Note: ACTIVE_FLAG is not used here. All ECCC stations in the inventory are
--       valid. Which stations are "in use" is determined by DIM_STATION_ASSET_MAP.
-- =============================================================================
IF OBJECT_ID('weather.usp_transform_stations', 'P') IS NOT NULL
    DROP PROCEDURE weather.usp_transform_stations;
GO

CREATE PROCEDURE weather.usp_transform_stations
    @CreatedBy NVARCHAR(100) = NULL
AS
BEGIN
    SET NOCOUNT ON;

    -- Step 1: Update metadata for existing stations
    UPDATE dst
    SET
        STATION_NAME   = b.STATION_NAME,
        PROVINCE       = b.PROVINCE,
        LATITUDE       = b.LATITUDE,
        LONGITUDE      = b.LONGITUDE,
        ELEVATION_M    = b.ELEVATION_M,
        HLY_FIRST_YEAR = b.HLY_FIRST_YEAR,
        HLY_LAST_YEAR  = b.HLY_LAST_YEAR,
        UpdatedBy      = @CreatedBy,
        UpdatedOn      = GETDATE()
    FROM weather.DIM_WEATHER_STATION dst
    INNER JOIN (
        SELECT *,
               ROW_NUMBER() OVER (PARTITION BY STATION_ID ORDER BY Id DESC) AS rn
        FROM bronze.weather_station
        WHERE IsDeleted = 0
    ) b ON dst.STATION_ID = b.STATION_ID AND b.rn = 1;

    -- Step 2: Insert new stations
    INSERT INTO weather.DIM_WEATHER_STATION (
        STATION_ID,
        STATION_NAME,
        PROVINCE,
        LATITUDE,
        LONGITUDE,
        ELEVATION_M,
        HLY_FIRST_YEAR,
        HLY_LAST_YEAR,
        ACTIVE_FLAG,
        CreatedBy,
        CreatedOn
    )
    SELECT
        b.STATION_ID,
        b.STATION_NAME,
        b.PROVINCE,
        b.LATITUDE,
        b.LONGITUDE,
        b.ELEVATION_M,
        b.HLY_FIRST_YEAR,
        b.HLY_LAST_YEAR,
        1           AS ACTIVE_FLAG,
        @CreatedBy  AS CreatedBy,
        GETDATE()   AS CreatedOn
    FROM (
        SELECT *,
               ROW_NUMBER() OVER (PARTITION BY STATION_ID ORDER BY Id DESC) AS rn
        FROM bronze.weather_station
        WHERE IsDeleted = 0
    ) b
    WHERE b.rn = 1
      AND NOT EXISTS (
          SELECT 1
          FROM weather.DIM_WEATHER_STATION dst
          WHERE dst.STATION_ID = b.STATION_ID
      );
END
GO


-- =============================================================================
-- weather.usp_transform_asset_map
-- Reads:  bronze.station_asset_map
-- Writes: weather.DIM_STATION_ASSET_MAP
-- Dedup key: CC_NUM (one well -> one station at all times)
--
-- Must run BEFORE usp_transform_observations so the observation scope
-- reflects the current proximity match.
--
-- Step 1: Delete existing mapping for any well whose station assignment has
--         changed in bronze (station renames / proximity match reruns).
-- Step 2: Insert mappings not yet present.
-- =============================================================================
IF OBJECT_ID('weather.usp_transform_asset_map', 'P') IS NOT NULL
    DROP PROCEDURE weather.usp_transform_asset_map;
GO

CREATE PROCEDURE weather.usp_transform_asset_map
    @CreatedBy NVARCHAR(100) = NULL
AS
BEGIN
    SET NOCOUNT ON;

    -- Step 1: Remove stale mappings where the station assignment has changed
    DELETE m
    FROM weather.DIM_STATION_ASSET_MAP m
    INNER JOIN (
        SELECT WELL_LOCATION,
               STATION_ID,
               ROW_NUMBER() OVER (PARTITION BY WELL_LOCATION ORDER BY Id DESC) AS rn
        FROM bronze.station_asset_map
        WHERE IsDeleted = 0
    ) b ON m.CC_NUM = b.WELL_LOCATION AND b.rn = 1
    WHERE m.STATION_ID <> b.STATION_ID;

    -- Step 2: Insert new or updated mappings
    INSERT INTO weather.DIM_STATION_ASSET_MAP (
        CC_NUM,
        STATION_ID,
        DISTANCE_KM,
        CreatedBy,
        CreatedOn
    )
    SELECT
        b.WELL_LOCATION AS CC_NUM,
        b.STATION_ID,
        b.DISTANCE_KM,
        @CreatedBy      AS CreatedBy,
        GETDATE()       AS CreatedOn
    FROM (
        SELECT *,
               ROW_NUMBER() OVER (PARTITION BY WELL_LOCATION ORDER BY Id DESC) AS rn
        FROM bronze.station_asset_map
        WHERE IsDeleted = 0
    ) b
    WHERE b.rn = 1
      AND NOT EXISTS (
          SELECT 1
          FROM weather.DIM_STATION_ASSET_MAP m
          WHERE m.CC_NUM = b.WELL_LOCATION
      );
END
GO


-- =============================================================================
-- weather.usp_transform_observations
-- Reads:  bronze.weather_observations
-- Writes: weather.FACT_WEATHER_OBSERVATIONS
-- Dedup key: (STATION_ID, OBSERVATION_TIMESTAMP)
--
-- Must run AFTER usp_transform_asset_map.
-- Scope is driven by DIM_STATION_ASSET_MAP: only observations for stations
-- currently mapped to at least one well are kept and inserted.
--
-- Step 1: Delete observations for stations no longer in the asset map
--         (covers station retirements and proximity match reruns).
-- Step 2: Insert new observation rows for mapped stations only.
-- =============================================================================
IF OBJECT_ID('weather.usp_transform_observations', 'P') IS NOT NULL
    DROP PROCEDURE weather.usp_transform_observations;
GO

CREATE PROCEDURE weather.usp_transform_observations
    @CreatedBy NVARCHAR(100) = NULL
AS
BEGIN
    SET NOCOUNT ON;

    -- Step 1: Remove observations for stations no longer mapped to any well
    DELETE FROM weather.FACT_WEATHER_OBSERVATIONS
    WHERE STATION_ID NOT IN (
        SELECT DISTINCT STATION_ID FROM weather.DIM_STATION_ASSET_MAP
    );

    -- Step 2: Insert new observations for currently mapped stations only
    INSERT INTO weather.FACT_WEATHER_OBSERVATIONS (
        STATION_ID,
        DATE_KEY,
        OBSERVATION_HOUR,
        OBSERVATION_TIMESTAMP,
        TEMPERATURE_C,
        RELATIVE_HUMIDITY_PCT,
        STATION_PRESSURE_KPA,
        WIND_SPEED_KMH,
        WIND_DIRECTION_DEG,
        DATA_QUALITY_FLAG,
        SOURCE,
        CreatedBy,
        CreatedOn
    )
    SELECT
        b.STATION_ID,
        b.DATE_KEY,
        b.OBSERVATION_HOUR,
        b.OBSERVATION_TIMESTAMP,
        b.TEMPERATURE_C,
        b.RELATIVE_HUMIDITY_PCT,
        b.STATION_PRESSURE_KPA,
        b.WIND_SPEED_KMH,
        b.WIND_DIRECTION_DEG,
        b.DATA_QUALITY_FLAG,
        b.SOURCE,
        @CreatedBy  AS CreatedBy,
        GETDATE()   AS CreatedOn
    FROM (
        SELECT *,
               ROW_NUMBER() OVER (
                   PARTITION BY STATION_ID, OBSERVATION_TIMESTAMP
                   ORDER BY Id DESC
               ) AS rn
        FROM bronze.weather_observations
        WHERE IsDeleted              = 0
          AND OBSERVATION_TIMESTAMP IS NOT NULL
    ) b
    WHERE b.rn = 1
      AND EXISTS (
          SELECT 1 FROM weather.DIM_STATION_ASSET_MAP m
          WHERE m.STATION_ID = b.STATION_ID
      )
      AND NOT EXISTS (
          SELECT 1
          FROM weather.FACT_WEATHER_OBSERVATIONS f
          WHERE f.STATION_ID            = b.STATION_ID
            AND f.OBSERVATION_TIMESTAMP = b.OBSERVATION_TIMESTAMP
      );
END
GO
