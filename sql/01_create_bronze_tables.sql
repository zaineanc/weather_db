-- =============================================================================
-- 01_create_bronze_tables.sql
-- Creates the bronze schema and three raw-staging tables.
-- Run this ONCE in SSMS before the first bronze pipeline run.
-- Bronze tables are append-only.
-- =============================================================================

-- -------------------------
-- Schema
-- -------------------------
IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = 'bronze')
    EXEC('CREATE SCHEMA bronze');
GO


-- -------------------------
-- bronze.weather_station
-- Source: data/cleaned/dim_weather_station.csv (all columns, incl. COVERAGE_TIER)
-- -------------------------
IF OBJECT_ID('bronze.weather_station', 'U') IS NULL
BEGIN
    CREATE TABLE bronze.weather_station (
        Id                  INT             NOT NULL IDENTITY(1,1),
        GUID                UNIQUEIDENTIFIER NOT NULL DEFAULT NEWSEQUENTIALID(),

        -- Business columns (all columns from dim_weather_station.csv)
        STATION_ID          VARCHAR(20)     NULL,
        NUMERIC_STATION_ID  INT             NULL,
        STATION_NAME        VARCHAR(100)    NULL,
        PROVINCE            VARCHAR(50)     NULL,
        LATITUDE            FLOAT           NULL,
        LONGITUDE           FLOAT           NULL,
        ELEVATION_M         FLOAT           NULL,
        HLY_FIRST_YEAR      INT             NULL,
        HLY_LAST_YEAR       INT             NULL,
        COVERAGE_TIER       VARCHAR(20)     NULL,   -- preserved here; dropped in analytics layer

        -- Audit columns
        IsDeleted           BIT             NOT NULL DEFAULT 0,
        CreatedBy           NVARCHAR(100)   NULL,   -- e.g. "PyScript20260604"
        CreatedOn           DATETIME        NOT NULL DEFAULT GETDATE(),
        UpdatedBy           NVARCHAR(100)   NULL,
        UpdatedOn           DATETIME        NULL,
        DeletedBy           NVARCHAR(100)   NULL,
        DeletedOn           DATETIME        NULL,

        CONSTRAINT PK_bronze_weather_station PRIMARY KEY (Id)
    );

    CREATE INDEX IX_bronze_weather_station_STATION_ID
        ON bronze.weather_station (STATION_ID);
END
GO


-- -------------------------
-- bronze.weather_observations
-- Source: data/cleaned/fact_weather_observations.csv (ALL columns, none dropped)
-- -------------------------
IF OBJECT_ID('bronze.weather_observations', 'U') IS NULL
BEGIN
    CREATE TABLE bronze.weather_observations (
        Id                      INT             NOT NULL IDENTITY(1,1),
        GUID                    UNIQUEIDENTIFIER NOT NULL DEFAULT NEWSEQUENTIALID(),

        -- Business columns (all renamed ECCC columns)
        STATION_ID              VARCHAR(20)     NULL,
        STATION_NAME            VARCHAR(100)    NULL,
        LONGITUDE               FLOAT           NULL,
        LATITUDE                FLOAT           NULL,
        OBSERVATION_TIMESTAMP   DATETIME        NULL,
        OBSERVATION_TIME        VARCHAR(10)     NULL,
        YEAR_NUM                INT             NULL,
        MONTH_NUM               INT             NULL,
        DAY_NUM                 INT             NULL,

        -- Core measurements
        TEMPERATURE_C           FLOAT           NULL,
        TEMP_FLAG               VARCHAR(10)     NULL,
        DEW_POINT_C             FLOAT           NULL,
        DEW_POINT_FLAG          VARCHAR(10)     NULL,
        RELATIVE_HUMIDITY_PCT   FLOAT           NULL,
        RH_FLAG                 VARCHAR(10)     NULL,
        WIND_DIRECTION_DEG      FLOAT           NULL,
        WIND_DIR_FLAG           VARCHAR(10)     NULL,
        WIND_SPEED_KMH          FLOAT           NULL,
        WIND_SPD_FLAG           VARCHAR(10)     NULL,
        VISIBILITY_KM           FLOAT           NULL,
        VISIBILITY_FLAG         VARCHAR(10)     NULL,
        STATION_PRESSURE_KPA    FLOAT           NULL,
        PRESSURE_FLAG           VARCHAR(10)     NULL,
        HUMIDEX                 FLOAT           NULL,
        HUMIDEX_FLAG            VARCHAR(10)     NULL,
        WIND_CHILL              FLOAT           NULL,
        WIND_CHILL_FLAG         VARCHAR(10)     NULL,
        WEATHER_CONDITION       VARCHAR(100)    NULL,
        PRECIP_MM               FLOAT           NULL,
        PRECIP_FLAG             VARCHAR(10)     NULL,
        ROW_FLAG                VARCHAR(10)     NULL,

        -- Derived / pipeline columns
        OBSERVATION_HOUR        INT             NULL,
        DATE_KEY                INT             NULL,
        DATA_QUALITY_FLAG       VARCHAR(15)     NULL,
        SOURCE                  VARCHAR(30)     NULL,

        -- Audit columns
        IsDeleted               BIT             NOT NULL DEFAULT 0,
        CreatedBy               NVARCHAR(100)   NULL,
        CreatedOn               DATETIME        NOT NULL DEFAULT GETDATE(),
        UpdatedBy               NVARCHAR(100)   NULL,
        UpdatedOn               DATETIME        NULL,
        DeletedBy               NVARCHAR(100)   NULL,
        DeletedOn               DATETIME        NULL,

        CONSTRAINT PK_bronze_weather_observations PRIMARY KEY (Id)
    );

    -- Drives the WHERE NOT EXISTS dedup check in usp_transform_observations
    CREATE INDEX IX_bronze_weather_obs_station_ts
        ON bronze.weather_observations (STATION_ID, OBSERVATION_TIMESTAMP);

    -- Supports monthly range scans
    CREATE INDEX IX_bronze_weather_obs_date_key
        ON bronze.weather_observations (DATE_KEY);
END
GO


-- -------------------------
-- bronze.station_asset_map
-- Source: data/cleaned/station_asset_map.csv (all columns; analytics only stored 3 previously)
-- -------------------------
IF OBJECT_ID('bronze.station_asset_map', 'U') IS NULL
BEGIN
    CREATE TABLE bronze.station_asset_map (
        Id              INT             NOT NULL IDENTITY(1,1),
        GUID            UNIQUEIDENTIFIER NOT NULL DEFAULT NEWSEQUENTIALID(),

        -- Business columns (all columns from station_asset_map.csv)
        WELL_LOCATION   NVARCHAR(50)    NULL,
        STATION_ID      VARCHAR(20)     NULL,
        STATION_NAME    VARCHAR(100)    NULL,
        PROVINCE        VARCHAR(50)     NULL,
        WELL_LAT        FLOAT           NULL,
        WELL_LON        FLOAT           NULL,
        STATION_LAT     FLOAT           NULL,
        STATION_LON     FLOAT           NULL,
        DISTANCE_KM     FLOAT           NULL,
        COVERAGE_TIER   VARCHAR(20)     NULL,

        -- Audit columns
        IsDeleted       BIT             NOT NULL DEFAULT 0,
        CreatedBy       NVARCHAR(100)   NULL,
        CreatedOn       DATETIME        NOT NULL DEFAULT GETDATE(),
        UpdatedBy       NVARCHAR(100)   NULL,
        UpdatedOn       DATETIME        NULL,
        DeletedBy       NVARCHAR(100)   NULL,
        DeletedOn       DATETIME        NULL,

        CONSTRAINT PK_bronze_station_asset_map PRIMARY KEY (Id)
    );

    CREATE INDEX IX_bronze_station_asset_map_well
        ON bronze.station_asset_map (WELL_LOCATION, STATION_ID);
END
GO
