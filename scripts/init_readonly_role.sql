-- Create read-only role for agent database_query tool.
-- Runs once on first PostgreSQL container init.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'aios_readonly') THEN
        CREATE ROLE aios_readonly LOGIN PASSWORD 'readonly_changeme';
    END IF;
END
$$;

GRANT CONNECT ON DATABASE aios TO aios_readonly;

-- Default privileges so future tables are also readable.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO aios_readonly;
