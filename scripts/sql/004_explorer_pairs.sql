-- Every stored observation establishes support, including missing/invalid rows.
-- This is deliberately distinct from the usable-reading dashboard projections.
CREATE TABLE IF NOT EXISTS explorer_observed_pairs (
    station_id bigint NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    variable_id bigint NOT NULL REFERENCES variables(id) ON DELETE CASCADE,
    observation_count bigint NOT NULL CHECK (observation_count >= 0),
    PRIMARY KEY (station_id, variable_id)
);

CREATE OR REPLACE FUNCTION maintain_explorer_pairs() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='UPDATE' AND (OLD.station_id,OLD.variable_id) IS NOT DISTINCT FROM (NEW.station_id,NEW.variable_id) THEN
        RETURN NULL;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        UPDATE explorer_observed_pairs SET observation_count=observation_count-1
            WHERE station_id=OLD.station_id AND variable_id=OLD.variable_id;
        DELETE FROM explorer_observed_pairs
            WHERE station_id=OLD.station_id AND variable_id=OLD.variable_id AND observation_count=0;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        INSERT INTO explorer_observed_pairs VALUES (NEW.station_id,NEW.variable_id,1)
        ON CONFLICT (station_id,variable_id) DO UPDATE
            SET observation_count=explorer_observed_pairs.observation_count+1;
    END IF;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION clear_explorer_pairs() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    TRUNCATE explorer_observed_pairs;
    RETURN NULL;
END;
$$;

DO $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('explorer-pairs-v1'));
    IF NOT EXISTS (SELECT 1 FROM dashboard_read_migrations WHERE version='explorer-pairs-v1') THEN
        LOCK TABLE observations IN SHARE ROW EXCLUSIVE MODE;
        INSERT INTO explorer_observed_pairs
            SELECT station_id,variable_id,count(*) FROM observations GROUP BY station_id,variable_id;
        CREATE TRIGGER observations_explorer_pairs
            AFTER INSERT OR UPDATE OR DELETE ON observations
            FOR EACH ROW EXECUTE FUNCTION maintain_explorer_pairs();
        CREATE TRIGGER observations_explorer_pairs_truncate
            AFTER TRUNCATE ON observations FOR EACH STATEMENT EXECUTE FUNCTION clear_explorer_pairs();
        INSERT INTO dashboard_read_migrations VALUES ('explorer-pairs-v1');
        ANALYZE explorer_observed_pairs;
    END IF;
END;
$$;
