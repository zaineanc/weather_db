-- create_tables.sql
-- Run in SSMS or via SQLTools before running 05_load_to_ssms.py.
-- Creates the weather schema and both tables.

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = 'weather')
    EXEC('CREATE SCHEMA weather');
GO

-- ── DIM_WEATHER_STATION ───────────────────────────────────────────────────────

CREATE TABLE weather.DIM_WEATHER_STATION (
    STATION_ID          VARCHAR(20)  NOT NULL PRIMARY KEY,   -- alphanumeric Climate ID
    NUMERIC_STATION_ID  INT,                                 -- numeric ID used by download API
    STATION_NAME        VARCHAR(100),
    PROVINCE            VARCHAR(50),                         -- ALBERTA, BRITISH COLUMBIA, SASKATCHEWAN
    LATITUDE            FLOAT,
    LONGITUDE           FLOAT,
    ELEVATION_M         FLOAT,
    HLY_FIRST_YEAR      INT,
    HLY_LAST_YEAR       INT,
    ACTIVE_FLAG         BIT          NOT NULL DEFAULT 1,
    CREATED_AT          DATETIME     NOT NULL DEFAULT GETDATE()
);
GO

-- ── FACT_WEATHER_OBSERVATIONS ─────────────────────────────────────────────────

CREATE TABLE weather.FACT_WEATHER_OBSERVATIONS (
    OBS_ID                  INT          NOT NULL IDENTITY(1,1) PRIMARY KEY,
    STATION_ID              VARCHAR(20)  NOT NULL,
    DATE_KEY                INT,                   -- YYYYMMDD integer, joins to DIM_DATE
    OBSERVATION_HOUR        INT,                   -- 0–23
    OBSERVATION_TIMESTAMP   DATETIME,
    TEMPERATURE_C           FLOAT,
    RELATIVE_HUMIDITY_PCT   FLOAT,
    STATION_PRESSURE_KPA    FLOAT,
    WIND_SPEED_KMH          FLOAT,
    WIND_DIRECTION_DEG      FLOAT,
    DATA_QUALITY_FLAG       VARCHAR(15),
    SOURCE                  VARCHAR(30),
    SOURCE_QUALITY_FLAG     VARCHAR(10),
    CREATED_AT              DATETIME     NOT NULL DEFAULT GETDATE(),
    CONSTRAINT FK_WObs_Station
        FOREIGN KEY (STATION_ID)
        REFERENCES weather.DIM_WEATHER_STATION (STATION_ID)
);
GO

-- ── DIM_STATION_ASSET_MAP ─────────────────────────────────────────────────────
-- Populated separately by the proximity-matching script.
-- Maps each cost-centre (CC_NUM) to its nearest weather station.

CREATE TABLE weather.DIM_STATION_ASSET_MAP (
    MAP_ID              INT         NOT NULL IDENTITY(1,1) PRIMARY KEY,
    CC_NUM              VARCHAR(20) NOT NULL,
    STATION_ID          VARCHAR(20) NOT NULL,
    DISTANCE_KM         FLOAT,
    CREATED_AT          DATETIME    NOT NULL DEFAULT GETDATE(),
    CONSTRAINT FK_AssetMap_Station
        FOREIGN KEY (STATION_ID)
        REFERENCES weather.DIM_WEATHER_STATION (STATION_ID)
);
GO
