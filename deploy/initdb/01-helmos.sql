-- Runs once, as the Postgres superuser, when the database volume is first created.
-- The extension needs a superuser; the app itself connects as a plain role so that
-- FORCE ROW LEVEL SECURITY applies to it.
CREATE EXTENSION IF NOT EXISTS vector;
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'helmos') THEN
    CREATE ROLE helmos LOGIN PASSWORD 'helmos' NOSUPERUSER NOBYPASSRLS;
  END IF;
END $$;
ALTER DATABASE helmos OWNER TO helmos;
ALTER SCHEMA public OWNER TO helmos;
