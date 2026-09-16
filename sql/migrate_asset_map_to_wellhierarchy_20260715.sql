-- =============================================================================
-- migrate_asset_map_to_wellhierarchy_20260715.sql
-- One-time cleanup for the switch from dbo.CostCenters to dbo._PbC_WellHierarchy
-- as the well source (see scripts/01_extract_wells_from_db.py).
--
-- Every prior monthly run stored dbo.CostCenters.Code-style values (e.g.
-- "SKBTB4L0170") in weather.DIM_STATION_ASSET_MAP.CC_NUM and
-- bronze.station_asset_map.WELL_LOCATION. Going forward those columns hold
-- dbo._PbC_WellHierarchy.well_id-style values (e.g. "310"). If the old
-- Code-style rows are left in place, a station mapped under both an old and
-- a new row would have its observations double-counted in
-- weather.VW_FACT_WEATHER_DAILY (each asset-map row independently joins to
-- the full set of that station's observations).
--
-- This soft-deletes any row whose key no longer matches a well_id in
-- dbo._PbC_WellHierarchy - i.e. every leftover Code-style row. Wrapped in an
-- explicit transaction so counts can be reviewed before committing, same
-- pattern as cleanup_bronze_duplicates_20260709.sql.
-- =============================================================================

BEGIN TRANSACTION;

-- -----------------------------------------------------------------------------
-- Preview: rows about to be soft-deleted
-- -----------------------------------------------------------------------------
SELECT 'weather.DIM_STATION_ASSET_MAP' AS table_name, COUNT(*) AS rows_to_delete
FROM weather.DIM_STATION_ASSET_MAP m
WHERE m.IsDeleted = 0
  AND NOT EXISTS (
      SELECT 1 FROM dbo._PbC_WellHierarchy wh WHERE wh.well_id = m.CC_NUM
  )

UNION ALL

SELECT 'bronze.station_asset_map', COUNT(*)
FROM bronze.station_asset_map b
WHERE b.IsDeleted = 0
  AND NOT EXISTS (
      SELECT 1 FROM dbo._PbC_WellHierarchy wh WHERE wh.well_id = b.WELL_LOCATION
  );

-- -----------------------------------------------------------------------------
-- Soft-delete
-- -----------------------------------------------------------------------------
UPDATE weather.DIM_STATION_ASSET_MAP
SET IsDeleted = 1,
    DeletedBy = 'MigrateToWellHierarchy20260715',
    DeletedOn = GETDATE()
WHERE IsDeleted = 0
  AND NOT EXISTS (
      SELECT 1 FROM dbo._PbC_WellHierarchy wh WHERE wh.well_id = CC_NUM
  );

UPDATE bronze.station_asset_map
SET IsDeleted = 1,
    DeletedBy = 'MigrateToWellHierarchy20260715',
    DeletedOn = GETDATE()
WHERE IsDeleted = 0
  AND NOT EXISTS (
      SELECT 1 FROM dbo._PbC_WellHierarchy wh WHERE wh.well_id = WELL_LOCATION
  );

-- -----------------------------------------------------------------------------
-- Review the counts above and below, then either:
--   COMMIT TRANSACTION;
-- or, if anything looks wrong:
--   ROLLBACK TRANSACTION;
-- -----------------------------------------------------------------------------
SELECT 'weather.DIM_STATION_ASSET_MAP' AS table_name,
       SUM(CASE WHEN IsDeleted = 0 THEN 1 ELSE 0 END) AS active_rows,
       SUM(CASE WHEN IsDeleted = 1 THEN 1 ELSE 0 END) AS soft_deleted_rows
FROM weather.DIM_STATION_ASSET_MAP

UNION ALL

SELECT 'bronze.station_asset_map',
       SUM(CASE WHEN IsDeleted = 0 THEN 1 ELSE 0 END),
       SUM(CASE WHEN IsDeleted = 1 THEN 1 ELSE 0 END)
FROM bronze.station_asset_map;

-- COMMIT TRANSACTION;
-- ROLLBACK TRANSACTION;
