-- =============================================================================
-- 03_create_stored_procedures.sql
-- Three stored procedures that read from bronze tables and upsert into the
-- analytics (weather) schema. Deduplication is handled via WHERE NOT EXISTS.
-- Run this ONCE in SSMS after 01 and 02 have been executed.
-- =============================================================================


-- =============================================================================
-- weather.usp_transform_stations
-- Reads: bronze.weather_station
-- Writes: weather.DIM_WEATHER_STATION (INSERT only if STATION_ID not present)
-- =============================================================================
IF OBJECT_ID('weather.usp_transform_stations', 'P') IS NOT NULL
    DROP PROCEDURE weather.usp_transform_stations;
GO

CREATE PROCEDURE weather.usp_transform_stations
    @CreatedBy NVARCHAR(100) = NULL   -- e.g. "PyScript20260604"
AS
BEGIN
    SET NOCOUNT ON;

    INSERT INTO weather.DIM_WEATHER_STATION (
        STATION_ID,
        NUMERIC_STATION_ID,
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
        b.NUMERIC_STATION_ID,
        b.STATION_NAME,
        b.PROVINCE,
        b.LATITUDE,
        b.LONGITUDE,
        b.ELEVATION_M,
        b.HLY_FIRST_YEAR,
        b.HLY_LAST_YEAR,
        1                   AS ACTIVE_FLAG,
        @CreatedBy          AS CreatedBy,
        GETDATE()           AS CreatedOn
    FROM (
        -- Take the latest bronze record per station (last load wins for station metadata)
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
-- weather.usp_transform_observations
-- Reads: bronze.weather_observations
-- Writes: weather.FACT_WEATHER_OBSERVATIONS (INSERT only new rows, no duplicates)
-- Dedup key: (STATION_ID, OBSERVATION_TIMESTAMP)
-- =============================================================================
IF OBJECT_ID('weather.usp_transform_observations', 'P') IS NOT NULL
    DROP PROCEDURE weather.usp_transform_observations;
GO

CREATE PROCEDURE weather.usp_transform_observations
    @CreatedBy NVARCHAR(100) = NULL
AS
BEGIN
    SET NOCOUNT ON;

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
        -- Deduplicate within bronze first: multiple loads or overlapping ECCC year files
        -- can produce duplicate (STATION_ID, OBSERVATION_TIMESTAMP) pairs in bronze.
        -- Take the latest bronze record (highest Id) per unique hour.
        SELECT *,
               ROW_NUMBER() OVER (
                   PARTITION BY STATION_ID, OBSERVATION_TIMESTAMP
                   ORDER BY Id DESC
               ) AS rn
        FROM bronze.weather_observations
        WHERE IsDeleted = 0
          AND OBSERVATION_TIMESTAMP IS NOT NULL
    ) b
    WHERE b.rn = 1
      AND NOT EXISTS (
          SELECT 1
          FROM weather.FACT_WEATHER_OBSERVATIONS f
          WHERE f.STATION_ID            = b.STATION_ID
            AND f.OBSERVATION_TIMESTAMP = b.OBSERVATION_TIMESTAMP
      );
END
GO


-- =============================================================================
-- weather.usp_transform_asset_map
-- Reads: bronze.station_asset_map
-- Writes: weather.DIM_STATION_ASSET_MAP (INSERT only if (CC_NUM, STATION_ID) not present)
-- =============================================================================
IF OBJECT_ID('weather.usp_transform_asset_map', 'P') IS NOT NULL
    DROP PROCEDURE weather.usp_transform_asset_map;
GO

CREATE PROCEDURE weather.usp_transform_asset_map
    @CreatedBy NVARCHAR(100) = NULL
AS
BEGIN
    SET NOCOUNT ON;

    INSERT INTO weather.DIM_STATION_ASSET_MAP (
        CC_NUM,
        STATION_ID,
        DISTANCE_KM,
        CreatedBy,
        CreatedOn
    )
    SELECT
        b.WELL_LOCATION  AS CC_NUM,
        b.STATION_ID,
        b.DISTANCE_KM,
        @CreatedBy       AS CreatedBy,
        GETDATE()        AS CreatedOn
    FROM (
        -- Latest bronze record per (well, station) pair
        SELECT *,
               ROW_NUMBER() OVER (PARTITION BY WELL_LOCATION, STATION_ID ORDER BY Id DESC) AS rn
        FROM bronze.station_asset_map
        WHERE IsDeleted = 0
    ) b
    WHERE b.rn = 1
      AND NOT EXISTS (
          SELECT 1
          FROM weather.DIM_STATION_ASSET_MAP m
          WHERE m.CC_NUM     = b.WELL_LOCATION
            AND m.STATION_ID = b.STATION_ID
      );
END
GO
