-- Two-dimensional release pointers: keep test/prod database isolation while
-- allowing multiple deployment regions (e.g. cn, sg) to point at immutable releases.
DROP INDEX IF EXISTS agent_single_environment;
ALTER TABLE agent_environments DROP CONSTRAINT IF EXISTS agent_environments_pkey;
ALTER TABLE agent_environments ADD COLUMN IF NOT EXISTS region text NOT NULL DEFAULT 'cn';
ALTER TABLE agent_environments ADD CONSTRAINT agent_environments_region_check CHECK(region ~ '^[a-z0-9-]+$');
ALTER TABLE agent_environments ADD CONSTRAINT agent_environments_pkey PRIMARY KEY (name, region);

CREATE OR REPLACE FUNCTION enforce_single_environment_name() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM agent_environments WHERE name <> NEW.name) THEN
    RAISE EXCEPTION 'Each Admin database owns only one environment name';
  END IF;
  RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS agent_environments_single_name ON agent_environments;
CREATE TRIGGER agent_environments_single_name
BEFORE INSERT OR UPDATE ON agent_environments
FOR EACH ROW EXECUTE FUNCTION enforce_single_environment_name();

-- Provision overseas pointers (us, sg) alongside the existing cn pointer (release_id starts NULL).
INSERT INTO agent_environments(name, region)
SELECT e.name, r.region
FROM agent_environments e
CROSS JOIN (VALUES ('us'), ('sg')) AS r(region)
WHERE e.region = 'cn'
ON CONFLICT (name, region) DO NOTHING;

ALTER TABLE agent_server_instances ADD COLUMN IF NOT EXISTS region text NOT NULL DEFAULT 'cn';
