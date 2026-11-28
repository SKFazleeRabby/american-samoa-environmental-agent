-- Read-model functions are replaced by 003 on every startup. Remove any legacy
-- partial values from the complete-daily projection once; keep raw observations.
DO $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('partial-observations-v1'));
    IF NOT EXISTS (SELECT 1 FROM dashboard_read_migrations WHERE version='partial-observations-v1') THEN
        LOCK TABLE observations IN SHARE ROW EXCLUSIVE MODE;
        DELETE FROM dashboard_daily_observations d USING observations o
        WHERE o.station_id=d.station_id AND o.variable_id=d.variable_id
            AND o.observed_at=d.observed_at AND o.interval_seconds=86400 AND o.quality_flag='partial';
        INSERT INTO dashboard_read_migrations VALUES ('partial-observations-v1');
    END IF;
END;
$$;
