-- create_fact_view.sql
-- Run in SSMS or via SQLTools after all tables are loaded.
-- This is the view Power BI connects to.
--
-- m.CC_NUM holds a well_id from dbo._PbC_WellHierarchy (one row per well),
-- not a dbo.CostCenters.Code. CC_NAME/CC_AREA/PRODUCING_ZONE are reached by
-- going well_id -> costcenter -> dbo.CostCenters.Code, so a well missing a
-- costcenter link still appears in the view with weather data, just with
-- those three columns NULL.
--
-- The join to DIM_STATION_ASSET_MAP filters IsDeleted = 0 so that a
-- soft-deleted stale mapping row (e.g. an old dbo.CostCenters.Code-style row
-- left over from before the well_id switch) doesn't fan out this join and
-- double-count a shared station's observations under two different CC_NUM
-- values.

CREATE OR ALTER VIEW weather.VW_FACT_WEATHER_DAILY AS
SELECT
    m.CC_NUM,
    c.Name                                   AS CC_NAME,
    c.Area                                   AS CC_AREA,
    c.Producing_Zone                         AS PRODUCING_ZONE,
    m.STATION_ID,
    o.DATE_KEY,
    CONVERT(date, CAST(o.DATE_KEY AS varchar(8)), 112)
                                             AS OBS_DATE,
    o.DATE_KEY / 100 % 100                   AS OBS_MONTH,
    o.DATE_KEY / 10000                       AS OBS_YEAR,
    s.STATION_NAME,
    s.PROVINCE,

    -- Daily weather aggregates
    MAX(o.TEMPERATURE_C)                     AS TEMP_MAX_C,
    MIN(o.TEMPERATURE_C)                     AS TEMP_MIN_C,
    AVG(o.TEMPERATURE_C)                     AS TEMP_AVG_C,
    AVG(o.RELATIVE_HUMIDITY_PCT)             AS HUMIDITY_AVG_PCT,
    AVG(o.WIND_SPEED_KMH)                    AS WIND_AVG_KMH,
    AVG(o.STATION_PRESSURE_KPA)              AS PRESSURE_AVG_KPA,

    -- Heating / Cooling Degree Days (base 18 °C)
    CASE
        WHEN AVG(o.TEMPERATURE_C) < 18
        THEN 18 - AVG(o.TEMPERATURE_C)
        ELSE 0
    END                                      AS HDD,
    CASE
        WHEN AVG(o.TEMPERATURE_C) > 18
        THEN AVG(o.TEMPERATURE_C) - 18
        ELSE 0
    END                                      AS CDD,

    -- Data completeness
    COUNT(*)                                 AS HOURS_OBSERVED,
    SUM(CASE WHEN o.DATA_QUALITY_FLAG = 'NULL' THEN 1 ELSE 0 END)
                                             AS HOURS_NULL

FROM       weather.FACT_WEATHER_OBSERVATIONS  o
JOIN       weather.DIM_WEATHER_STATION        s  ON o.STATION_ID = s.STATION_ID
JOIN       weather.DIM_STATION_ASSET_MAP      m  ON s.STATION_ID = m.STATION_ID
                                                 AND m.IsDeleted  = 0
LEFT JOIN  dbo._PbC_WellHierarchy             wh ON m.CC_NUM      = wh.well_id
                                                 AND (wh.IsDeleted IS NULL OR wh.IsDeleted = 0)
LEFT JOIN  dbo.CostCenters                    c  ON wh.costcenter = c.Code

GROUP BY
    m.CC_NUM,
    c.Name,
    c.Area,
    c.Producing_Zone,
    m.STATION_ID,
    o.DATE_KEY,
    s.STATION_NAME,
    s.PROVINCE;
GO
