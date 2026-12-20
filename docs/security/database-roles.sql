-- Least-privilege PostgreSQL roles for SB TELECOME.
-- Run once as a superuser, with the database created beforehand:
--   psql "$ADMIN_URL" -v app_password='...' -v migrator_password='...' -f docs/security/database-roles.sql
-- Then point DATABASE_URL at sb_app, and run migrations with sb_migrator.

-- Application role: data access only. It cannot change the schema.
CREATE ROLE sb_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
-- Migration role: changes the schema, used only during deployments.
CREATE ROLE sb_migrator LOGIN PASSWORD :'migrator_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO sb_app, sb_migrator;
GRANT CREATE ON SCHEMA public TO sb_migrator;

-- Tables created later by sb_migrator are usable by sb_app without further grants.
ALTER DEFAULT PRIVILEGES FOR ROLE sb_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO sb_app;
ALTER DEFAULT PRIVILEGES FOR ROLE sb_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO sb_app;

-- Existing objects (run after the first migration has created them).
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO sb_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO sb_app;

-- The audit trail is append-only for the application: it can be read and added to, never changed or removed.
REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM sb_app;
