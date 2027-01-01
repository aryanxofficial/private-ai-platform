#!/usr/bin/env bash
# Roles and databases with least privilege (architecture §5.1). Runs once, on first init.
# Passwords come from Compose secret files and are passed as psql variables, so they are
# quoted safely and never appear in this script or in the process list.
set -euo pipefail

secret() { tr -d '\r\n' < "/run/secrets/$1"; }

psql -v ON_ERROR_STOP=1 --username postgres --dbname postgres \
  -v migrator_pw="$(secret byon_migrator_db_password)" \
  -v app_pw="$(secret byon_app_db_password)" \
  -v biz_ro_pw="$(secret byon_biz_ro_db_password)" \
  -v service_pw="$(secret autosphere_service_db_password)" \
  -v purge_pw="$(secret byon_audit_purge_db_password)" <<'SQL'
-- Platform roles
CREATE ROLE byon_migrator LOGIN PASSWORD :'migrator_pw' CONNECTION LIMIT 5;  -- runs migrations (M1)
CREATE ROLE byon_app LOGIN PASSWORD :'app_pw' CONNECTION LIMIT 30;          -- runtime API
-- Deletes expired audit payloads, nothing else (grants in migration 0004, M5).
CREATE ROLE byon_audit_purge LOGIN PASSWORD :'purge_pw' CONNECTION LIMIT 2;

-- Read-only business role used by the platform's SQL tools
CREATE ROLE byon_biz_ro LOGIN PASSWORD :'biz_ro_pw' CONNECTION LIMIT 10;
ALTER ROLE byon_biz_ro SET default_transaction_read_only = on;
ALTER ROLE byon_biz_ro SET statement_timeout = '5s';
ALTER ROLE byon_biz_ro SET idle_in_transaction_session_timeout = '10s';

-- AutoSphere (simulated customer systems)
CREATE ROLE autosphere_owner NOLOGIN;                                        -- owns business objects
CREATE ROLE autosphere_service_app LOGIN PASSWORD :'service_pw' CONNECTION LIMIT 10;

CREATE DATABASE byon_platform OWNER byon_migrator;
CREATE DATABASE autosphere_biz OWNER autosphere_owner;
CREATE DATABASE autosphere_service OWNER autosphere_owner;

-- Nobody connects anywhere by default; each role gets exactly one database.
REVOKE ALL ON DATABASE postgres, byon_platform, autosphere_biz, autosphere_service FROM PUBLIC;
GRANT CONNECT ON DATABASE byon_platform TO byon_app, byon_audit_purge;
GRANT CONNECT ON DATABASE autosphere_biz TO byon_biz_ro;
GRANT CONNECT ON DATABASE autosphere_service TO autosphere_service_app;

\connect byon_platform
CREATE EXTENSION IF NOT EXISTS vector;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO byon_migrator;
GRANT USAGE ON SCHEMA public TO byon_app, byon_audit_purge;
-- Tables created by migrations are usable by the app role. The audit table revokes
-- UPDATE/DELETE again in its own migration (architecture §6.10).
ALTER DEFAULT PRIVILEGES FOR ROLE byon_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO byon_app;
ALTER DEFAULT PRIVILEGES FOR ROLE byon_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO byon_app;

\connect autosphere_biz
REVOKE ALL ON SCHEMA public FROM PUBLIC;

\connect autosphere_service
REVOKE ALL ON SCHEMA public FROM PUBLIC;
SQL
