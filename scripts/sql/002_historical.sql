-- Additive migration for databases created before historical ingestion support.
-- Legacy api_keys tables are deliberately not dropped automatically.
ALTER TABLE stations ADD COLUMN IF NOT EXISTS source_network varchar(100);
ALTER TABLE variables ADD COLUMN IF NOT EXISTS mesonet_code varchar(100);
ALTER TABLE variables ADD COLUMN IF NOT EXISTS category varchar(50);
ALTER TABLE variables ADD COLUMN IF NOT EXISTS network varchar(100);
ALTER TABLE observations ADD COLUMN IF NOT EXISTS completeness_pct double precision;
ALTER TABLE observations ADD COLUMN IF NOT EXISTS ingestion_source varchar(100);
ALTER TABLE observations ALTER COLUMN value DROP NOT NULL;
CREATE INDEX IF NOT EXISTS observations_local_day_idx
    ON observations (station_id, variable_id, local_date, interval_seconds);
