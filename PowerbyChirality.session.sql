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