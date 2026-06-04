-- =============================================================================
-- create_tables.sql
-- Creates the weather schema and three analytics tables.
-- Run AFTER sql/01_create_bronze_tables.sql and BEFORE sql/03_create_stored_procedures.sql.
--
-- Drop order (if tables already exist and need a clean rebuild):
--   DROP TABLE weather.FACT_WEATHER_OBSERVATIONS;
--   DROP TABLE weather.DIM_STATION_ASSET_MAP;
--   DROP TABLE weather.DIM_WEATHER_STATION;
-- =============================================================================

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = 'weather')
    EXEC('CREATE SCHEMA weather');
GO


-- =============================================================================
-- weather.DIM_WEATHER_STATION
-- Parent table - must exist before FACT and MAP are created.
-- STATION_ID is a business key (UNIQUE), Id is the surrogate PK.
-- =============================================================================
CREATE TABLE weather.DIM_WEATHER_STATION (
    Id                  INT             NOT NULL IDENTITY(1,1),
    GUID                UNIQUEIDENTIFIER NOT NULL DEFAULT NEWSEQUENTIALID(),

    -- Business columns
    STATION_ID          VARCHAR(20)     NOT NULL,
    NUMERIC_STATION_ID  INT             NULL,
    STATION_NAME        VARCHAR(100)    NULL,
    PROVINCE            VARCHAR(50)     NULL,
    LATITUDE            FLOAT           NULL,
    LONGITUDE           FLOAT           NULL,
    ELEVATION_M         FLOAT           NULL,
    HLY_FIRST_YEAR      INT             NULL,
    HLY_LAST_YEAR       INT             NULL,
    ACTIVE_FLAG         BIT             NOT NULL DEFAULT 1,

    -- Audit columns
    IsDeleted           BIT             NOT NULL DEFAULT 0,
    CreatedBy           NVARCHAR(100)   NULL,
    CreatedOn           DATETIME        NOT NULL DEFAULT GETDATE(),
    UpdatedBy           NVARCHAR(100)   NULL,
    UpdatedOn           DATETIME        NULL,
    DeletedBy           NVARCHAR(100)   NULL,
    DeletedOn           DATETIME        NULL,

    CONSTRAINT PK_DIM_WeatherStation        PRIMARY KEY (Id),
    CONSTRAINT UX_DIM_WeatherStation_StationId UNIQUE (STATION_ID)
);
GO


-- =============================================================================
-- weather.FACT_WEATHER_OBSERVATIONS
-- One row per station per hour. Dedup enforced by unique index.
-- =============================================================================
CREATE TABLE weather.FACT_WEATHER_OBSERVATIONS (
    Id                      INT             NOT NULL IDENTITY(1,1),
    GUID                    UNIQUEIDENTIFIER NOT NULL DEFAULT NEWSEQUENTIALID(),

    -- Business columns
    STATION_ID              VARCHAR(20)     NOT NULL,
    DATE_KEY                INT             NULL,       -- YYYYMMDD
    OBSERVATION_HOUR        INT             NULL,       -- 0-23
    OBSERVATION_TIMESTAMP   DATETIME        NULL,
    TEMPERATURE_C           FLOAT           NULL,
    RELATIVE_HUMIDITY_PCT   FLOAT           NULL,
    STATION_PRESSURE_KPA    FLOAT           NULL,
    WIND_SPEED_KMH          FLOAT           NULL,
    WIND_DIRECTION_DEG      FLOAT           NULL,
    DATA_QUALITY_FLAG       VARCHAR(15)     NULL,
    SOURCE                  VARCHAR(30)     NULL,
    SOURCE_QUALITY_FLAG     VARCHAR(10)     NULL,

    -- Audit columns
    IsDeleted               BIT             NOT NULL DEFAULT 0,
    CreatedBy               NVARCHAR(100)   NULL,
    CreatedOn               DATETIME        NOT NULL DEFAULT GETDATE(),
    UpdatedBy               NVARCHAR(100)   NULL,
    UpdatedOn               DATETIME        NULL,
    DeletedBy               NVARCHAR(100)   NULL,
    DeletedOn               DATETIME        NULL,

    CONSTRAINT PK_FACT_WeatherObservations PRIMARY KEY (Id),
    CONSTRAINT FK_WObs_Station
        FOREIGN KEY (STATION_ID)
        REFERENCES weather.DIM_WEATHER_STATION (STATION_ID)
);
GO

-- Dedup guard and common query filter
CREATE UNIQUE INDEX UX_FACT_WObs_station_ts
    ON weather.FACT_WEATHER_OBSERVATIONS (STATION_ID, OBSERVATION_TIMESTAMP);

CREATE INDEX IX_FACT_WObs_date_key
    ON weather.FACT_WEATHER_OBSERVATIONS (DATE_KEY);
GO


-- =============================================================================
-- weather.DIM_STATION_ASSET_MAP
-- Maps each cost-centre (well) to its nearest validated weather station.
-- Populated by usp_transform_asset_map from bronze.station_asset_map.
-- =============================================================================
CREATE TABLE weather.DIM_STATION_ASSET_MAP (
    Id              INT             NOT NULL IDENTITY(1,1),
    GUID            UNIQUEIDENTIFIER NOT NULL DEFAULT NEWSEQUENTIALID(),

    -- Business columns
    CC_NUM          NVARCHAR(50)    NOT NULL,
    STATION_ID      VARCHAR(20)     NOT NULL,
    DISTANCE_KM     FLOAT           NULL,

    -- Audit columns
    IsDeleted       BIT             NOT NULL DEFAULT 0,
    CreatedBy       NVARCHAR(100)   NULL,
    CreatedOn       DATETIME        NOT NULL DEFAULT GETDATE(),
    UpdatedBy       NVARCHAR(100)   NULL,
    UpdatedOn       DATETIME        NULL,
    DeletedBy       NVARCHAR(100)   NULL,
    DeletedOn       DATETIME        NULL,

    CONSTRAINT PK_DIM_StationAssetMap PRIMARY KEY (Id),
    CONSTRAINT FK_AssetMap_Station
        FOREIGN KEY (STATION_ID)
        REFERENCES weather.DIM_WEATHER_STATION (STATION_ID)
);
GO

CREATE UNIQUE INDEX UX_DIM_AssetMap_cc_station
    ON weather.DIM_STATION_ASSET_MAP (CC_NUM, STATION_ID);
GO
