#!/bin/sh
# pSBI RAG — schema + role bootstrap (ARCHITECTURE.md §4, §11).
# Runs once on first postgres container start (docker-entrypoint-initdb.d).
# The app role can INSERT and SELECT audit rows but has NO UPDATE/DELETE on
# the audit schema: the audit log is append-only.
# The app password comes from POSTGRES_APP_PASSWORD (.env), not this file.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_pw="$POSTGRES_APP_PASSWORD" <<'SQL'
-- schemas
CREATE SCHEMA IF NOT EXISTS corpus;   -- guideline documents, versions, chunks
CREATE SCHEMA IF NOT EXISTS records;  -- de-identified patient records (PHI)
CREATE SCHEMA IF NOT EXISTS memory;   -- generation conversations, patient_context, checkpoints
CREATE SCHEMA IF NOT EXISTS eval;     -- study queries, responses, ratings, IRR
CREATE SCHEMA IF NOT EXISTS audit;    -- append-only audit_event
CREATE SCHEMA IF NOT EXISTS iam;      -- users, roles, registration, field policy

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- application role
SELECT format('CREATE ROLE psbi_app LOGIN PASSWORD %L', :'app_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'psbi_app')
\gexec

GRANT USAGE ON SCHEMA corpus, records, memory, eval, audit, iam TO psbi_app;

-- Full DML on the operational schemas.
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA
  corpus, records, memory, eval, iam TO psbi_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA corpus, records, memory, eval, iam
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO psbi_app;

-- Audit schema: append-only. INSERT + SELECT only, never UPDATE/DELETE.
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA audit TO psbi_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA audit
  GRANT SELECT, INSERT ON TABLES TO psbi_app;
REVOKE UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA audit FROM psbi_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA audit
  REVOKE UPDATE, DELETE, TRUNCATE ON TABLES FROM psbi_app;

-- Sequences.
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA
  corpus, records, memory, eval, audit, iam TO psbi_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA corpus, records, memory, eval, audit, iam
  GRANT USAGE, SELECT ON SEQUENCES TO psbi_app;

-- Row-level security on records.* and memory.patient_context is enabled by
-- the Alembic migrations.
SQL
