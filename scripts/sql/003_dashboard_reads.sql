-- Read models avoid planning across every weekly Timescale chunk for metadata
-- and baseline reads. Observations remain the authoritative source of truth.
CREATE TABLE IF NOT EXISTS dashboard_daily_observations (
    station_id bigint NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    variable_id bigint NOT NULL REFERENCES variables(id) ON DELETE CASCADE,
    observed_at timestamptz NOT NULL,
    local_date date NOT NULL,
    value double precision NOT NULL,
    PRIMARY KEY (station_id, variable_id, observed_at)
);
CREATE INDEX IF NOT EXISTS dashboard_daily_series_date_idx
    ON dashboard_daily_observations(station_id, variable_id, local_date);
CREATE TABLE IF NOT EXISTS dashboard_latest_observations (
    station_id bigint NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    variable_id bigint NOT NULL REFERENCES variables(id) ON DELETE CASCADE,
    observed_at timestamptz NOT NULL,
    local_date date,
    PRIMARY KEY (station_id, variable_id)
);
CREATE TABLE IF NOT EXISTS dashboard_read_migrations (version text PRIMARY KEY);

CREATE OR REPLACE FUNCTION maintain_dashboard_reads() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    new_usable boolean := false;
    new_latest_usable boolean := false;
BEGIN
    IF TG_OP <> 'DELETE' THEN
        new_usable := NEW.value IS NOT NULL
            AND NEW.value > '-Infinity'::double precision
            AND NEW.value < 'Infinity'::double precision
            AND NEW.quality_flag NOT IN ('invalid', 'missing', 'partial');
        new_latest_usable := NEW.value IS NOT NULL
            AND NEW.quality_flag NOT IN ('invalid', 'missing')
            AND NEW.value BETWEEN -1e308 AND 1e308;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        IF OLD.interval_seconds = 86400 THEN
            DELETE FROM dashboard_daily_observations
            WHERE station_id=OLD.station_id AND variable_id=OLD.variable_id
                AND observed_at=OLD.observed_at;
        END IF;
        -- Recompute only if the previous latest reading is removed/invalidated
        -- or moved to another series/time. Ordinary inserts use a cheap upsert.
        IF TG_OP = 'DELETE' OR NOT new_latest_usable
            OR (OLD.station_id, OLD.variable_id, OLD.observed_at)
               IS DISTINCT FROM (NEW.station_id, NEW.variable_id, NEW.observed_at) THEN
            DELETE FROM dashboard_latest_observations
            WHERE station_id=OLD.station_id AND variable_id=OLD.variable_id
                AND observed_at=OLD.observed_at;
            IF FOUND THEN
                INSERT INTO dashboard_latest_observations
                    (station_id, variable_id, observed_at, local_date)
                SELECT station_id, variable_id, observed_at, local_date
                FROM observations
                WHERE station_id=OLD.station_id AND variable_id=OLD.variable_id
                    AND value > '-Infinity'::double precision
                    AND value < 'Infinity'::double precision
                    AND quality_flag NOT IN ('invalid', 'missing')
                    AND value BETWEEN -1e308 AND 1e308
                    AND EXISTS (SELECT 1 FROM stations WHERE id=OLD.station_id)
                    AND EXISTS (SELECT 1 FROM variables WHERE id=OLD.variable_id)
                ORDER BY observed_at DESC, interval_seconds DESC LIMIT 1
                ON CONFLICT (station_id, variable_id) DO UPDATE
                    SET observed_at=EXCLUDED.observed_at, local_date=EXCLUDED.local_date
                    WHERE EXCLUDED.observed_at >= dashboard_latest_observations.observed_at;
            END IF;
        END IF;
    END IF;
    IF new_usable THEN
        IF NEW.interval_seconds = 86400 AND NEW.local_date IS NOT NULL THEN
            INSERT INTO dashboard_daily_observations
                (station_id, variable_id, observed_at, local_date, value)
            VALUES (NEW.station_id, NEW.variable_id, NEW.observed_at, NEW.local_date, NEW.value)
            ON CONFLICT (station_id, variable_id, observed_at) DO UPDATE
                SET local_date=EXCLUDED.local_date, value=EXCLUDED.value;
        END IF;
    END IF;
    IF new_latest_usable THEN
        INSERT INTO dashboard_latest_observations
            (station_id, variable_id, observed_at, local_date)
        VALUES (NEW.station_id, NEW.variable_id, NEW.observed_at, NEW.local_date)
        ON CONFLICT (station_id, variable_id) DO UPDATE
            SET observed_at=EXCLUDED.observed_at, local_date=EXCLUDED.local_date
            WHERE EXCLUDED.observed_at >= dashboard_latest_observations.observed_at;
    END IF;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION clear_dashboard_reads() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    TRUNCATE dashboard_daily_observations, dashboard_latest_observations;
    RETURN NULL;
END;
$$;

DO $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('dashboard-read-model-v1'));
    IF NOT EXISTS (SELECT 1 FROM dashboard_read_migrations WHERE version='v1') THEN
        -- Block writers for the one-time snapshot so no observation is missed
        -- between backfill and trigger installation. Readers remain available.
        LOCK TABLE observations IN SHARE ROW EXCLUSIVE MODE;
        INSERT INTO dashboard_daily_observations
        SELECT station_id, variable_id, observed_at, local_date, value
        FROM observations WHERE interval_seconds=86400 AND local_date IS NOT NULL
            AND value > '-Infinity'::double precision AND value < 'Infinity'::double precision
            AND quality_flag NOT IN ('invalid', 'missing', 'partial');
        INSERT INTO dashboard_latest_observations
        SELECT DISTINCT ON (station_id, variable_id)
            station_id, variable_id, observed_at, local_date
        FROM observations
        WHERE value > '-Infinity'::double precision AND value < 'Infinity'::double precision
            AND value BETWEEN -1e308 AND 1e308
            AND quality_flag NOT IN ('invalid', 'missing')
        ORDER BY station_id, variable_id, observed_at DESC, interval_seconds DESC;
        CREATE TRIGGER observations_dashboard_reads
            AFTER INSERT OR UPDATE OR DELETE ON observations
            FOR EACH ROW EXECUTE FUNCTION maintain_dashboard_reads();
        CREATE TRIGGER observations_dashboard_reads_truncate
            AFTER TRUNCATE ON observations
            FOR EACH STATEMENT EXECUTE FUNCTION clear_dashboard_reads();
        INSERT INTO dashboard_read_migrations VALUES ('v1');
        ANALYZE dashboard_daily_observations;
        ANALYZE dashboard_latest_observations;
    END IF;
END;
$$;
