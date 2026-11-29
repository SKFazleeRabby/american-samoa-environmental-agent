-- A separate recorded-daily projection includes partial observations for
-- available-data reports. The complete-day projection used by gap planning stays intact.
CREATE TABLE IF NOT EXISTS dashboard_recorded_daily_observations (
    station_id bigint NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    variable_id bigint NOT NULL REFERENCES variables(id) ON DELETE CASCADE,
    observed_at timestamptz NOT NULL,
    local_date date NOT NULL,
    value double precision NOT NULL,
    completeness_pct double precision,
    quality_flag text NOT NULL,
    PRIMARY KEY (station_id, variable_id, observed_at)
);
CREATE INDEX IF NOT EXISTS dashboard_recorded_daily_series_date_idx
    ON dashboard_recorded_daily_observations(station_id, variable_id, local_date);

CREATE OR REPLACE FUNCTION maintain_available_daily() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' AND OLD.interval_seconds=86400 THEN
        DELETE FROM dashboard_recorded_daily_observations
        WHERE station_id=OLD.station_id AND variable_id=OLD.variable_id AND observed_at=OLD.observed_at;
    END IF;
    IF TG_OP <> 'DELETE' AND NEW.interval_seconds=86400 AND NEW.local_date IS NOT NULL
        AND NEW.value > '-Infinity'::double precision AND NEW.value < 'Infinity'::double precision
        AND NEW.quality_flag NOT IN ('invalid','missing') THEN
        INSERT INTO dashboard_recorded_daily_observations
            (station_id,variable_id,observed_at,local_date,value,completeness_pct,quality_flag)
        VALUES (NEW.station_id,NEW.variable_id,NEW.observed_at,NEW.local_date,NEW.value,NEW.completeness_pct,NEW.quality_flag)
        ON CONFLICT (station_id,variable_id,observed_at) DO UPDATE SET
            local_date=EXCLUDED.local_date,value=EXCLUDED.value,
            completeness_pct=EXCLUDED.completeness_pct,quality_flag=EXCLUDED.quality_flag;
    END IF;
    RETURN NULL;
END;
$$;
CREATE OR REPLACE FUNCTION clear_available_daily() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    TRUNCATE dashboard_recorded_daily_observations;
    RETURN NULL;
END;
$$;
DO $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('available-daily-v1'));
    IF NOT EXISTS (SELECT 1 FROM dashboard_read_migrations WHERE version='available-daily-v1') THEN
        LOCK TABLE observations IN SHARE ROW EXCLUSIVE MODE;
        INSERT INTO dashboard_recorded_daily_observations
        SELECT station_id,variable_id,observed_at,local_date,value,completeness_pct,quality_flag
        FROM observations WHERE interval_seconds=86400 AND local_date IS NOT NULL
            AND value > '-Infinity'::double precision AND value < 'Infinity'::double precision
            AND quality_flag NOT IN ('invalid','missing');
        CREATE TRIGGER observations_available_daily
            AFTER INSERT OR UPDATE OR DELETE ON observations
            FOR EACH ROW EXECUTE FUNCTION maintain_available_daily();
        CREATE TRIGGER observations_available_daily_truncate
            AFTER TRUNCATE ON observations FOR EACH STATEMENT EXECUTE FUNCTION clear_available_daily();
        INSERT INTO dashboard_read_migrations VALUES ('available-daily-v1');
        ANALYZE dashboard_recorded_daily_observations;
    END IF;
END;
$$;
