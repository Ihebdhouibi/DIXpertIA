-- =============================================================================
-- Least-privilege database roles for DI Xpertia
-- =============================================================================
-- Re-runnable. Every statement is guarded or idempotent, so applying it twice
-- changes nothing.
--
-- Why: the application connected as `postgres`, which holds rolsuper,
-- rolcreaterole, rolcreatedb and rolbypassrls. Any application or dependency
-- flaw gave full control of the database server (AUDIT-DB-006). A superuser
-- also bypasses row-level security entirely, so #43 cannot work until this
-- lands.
--
-- Two roles, deliberately separated:
--   dixpertia_owner - owns the schema; used ONLY by tables.py and Alembic
--   dixpertia_app   - used by the running application; cannot alter the schema
--
-- Placeholders :app_password and :owner_password are substituted by
-- db/setup_roles.py. Do not commit real passwords here.
-- =============================================================================

-- ---------------------------------------------------------------------------
-- 1. Roles
-- ---------------------------------------------------------------------------
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dixpertia_owner') THEN
        CREATE ROLE dixpertia_owner LOGIN PASSWORD :'owner_password';
    ELSE
        ALTER ROLE dixpertia_owner WITH LOGIN PASSWORD :'owner_password';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dixpertia_app') THEN
        CREATE ROLE dixpertia_app LOGIN PASSWORD :'app_password';
    ELSE
        ALTER ROLE dixpertia_app WITH LOGIN PASSWORD :'app_password';
    END IF;
END
$$;

-- Explicit, not inherited from defaults: these are the attributes the audit
-- checks for.
ALTER ROLE dixpertia_owner NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
ALTER ROLE dixpertia_app   NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

-- A runaway query should not hold connections open indefinitely. Set on the
-- role so it applies to every session regardless of how the app connects.
ALTER ROLE dixpertia_app SET statement_timeout = '30s';
ALTER ROLE dixpertia_app SET idle_in_transaction_session_timeout = '60s';

-- ---------------------------------------------------------------------------
-- 2. Schema
-- ---------------------------------------------------------------------------
-- PUBLIC may create objects in `public` by default on PostgreSQL < 15, and
-- revoking is harmless on later versions.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

ALTER SCHEMA public OWNER TO dixpertia_owner;
GRANT USAGE ON SCHEMA public TO dixpertia_app;
GRANT CREATE ON SCHEMA public TO dixpertia_owner;

-- Hand existing objects to the owner role so it can run migrations on them.
DO $$
DECLARE
    obj record;
BEGIN
    FOR obj IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
        EXECUTE format('ALTER TABLE public.%I OWNER TO dixpertia_owner', obj.tablename);
    END LOOP;
    FOR obj IN SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' LOOP
        EXECUTE format('ALTER SEQUENCE public.%I OWNER TO dixpertia_owner', obj.sequencename);
    END LOOP;
END
$$;

-- ---------------------------------------------------------------------------
-- 3. Privileges for the application role
-- ---------------------------------------------------------------------------
-- Start from nothing, then grant only what the code actually performs.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM dixpertia_app;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM dixpertia_app;

GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO dixpertia_app;

-- DELETE is granted only where the application deletes rows:
--   app/routers/services.py:44   db.delete(service)
--   app/routers/invoicing.py     update_invoice replaces a DRAFT's lines (#125)
--   app/routers/demos.py         the admin deletes a demo video, or its stale
--                                preview (#232); site
--                                content, not an accounting record
--   app/routers/leave_admin.py   the admin removes a public holiday entered
--                                by mistake (#254); site data, not an
--                                accounting record
-- Nothing else deletes, so nothing else gets DELETE. In particular `users`,
-- `invoices`, `payslips` and `leave_requests` are append/update only - an
-- accounting record must not be removable by the application role.
-- `invoice_items` is the one accounting table with DELETE, and only because the
-- trigger invoice_lines_follow_their_invoice refuses it for any invoice that
-- is no longer a draft or is archived: the lines of an issued invoice remain
-- impossible to remove.
-- Guarded: on a fresh database this script runs BEFORE the tables exist
-- (database created -> roles -> migrations -> re-run for table grants). An
-- unguarded GRANT would abort the whole script with UndefinedTable.
DO $$
DECLARE
    tbl text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['services', 'invoice_items', 'demo_videos', 'demo_previews', 'public_holidays'] LOOP
        IF EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = tbl) THEN
            EXECUTE format('GRANT DELETE ON TABLE public.%I TO dixpertia_app', tbl);
        ELSE
            RAISE NOTICE 'Table public.% does not exist yet; re-run this script after migrations to grant DELETE.', tbl;
        END IF;
    END LOOP;
END
$$;

-- The audit trail is append-only (#63): the blanket grant above gave it UPDATE,
-- which re-running this script must not restore. Its trigger refuses UPDATE and
-- DELETE anyway; the privilege is withdrawn as well so the app role cannot even
-- attempt it. Guarded like the DELETE grants: the table arrives with migrations.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = 'audit_events') THEN
        REVOKE UPDATE, DELETE ON TABLE public.audit_events FROM dixpertia_app;
    END IF;
END
$$;

-- leave_entitlements is read-only for the application after #254 part 2a: the
-- ledger is the only write path, and the table is kept for #121's historical
-- figures until a later PR drops it. Revoked on every run so a migration
-- cannot accidentally re-grant it.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = 'leave_entitlements') THEN
        REVOKE INSERT, UPDATE ON TABLE public.leave_entitlements FROM dixpertia_app;
    END IF;
END
$$;

-- The sign-in and public-route counters (#175) are reached only through the
-- auth_throttle_*() functions: the blanket grant above gave the table, which
-- would let an application flaw read or wipe the counters. Withdrawn on every
-- run; row-level security already shows the app role no row.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = 'auth_attempts') THEN
        REVOKE ALL ON TABLE public.auth_attempts FROM dixpertia_app;
    END IF;
    -- The second factor (#44): secrets and recovery codes, through the
    -- auth_mfa_*() functions only, like the counters above.
    IF EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = 'user_mfa') THEN
        REVOKE ALL ON TABLE public.user_mfa, public.user_mfa_recovery FROM dixpertia_app;
    END IF;
END
$$;

-- users (#76): the application never reads the password hash, not even on its
-- own row - sign-in reads it through auth_account_by_email() - and only the
-- columns an admin edits are updatable; the password changes only through
-- auth_spend_account_token(). The blanket grant above gave the whole table, so
-- it is narrowed again here on every run.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = 'users') THEN
        REVOKE SELECT, UPDATE ON TABLE public.users FROM dixpertia_app;
        GRANT SELECT (id, email, "firstName", "lastName", role, department, "avatarUrl",
                      "isActive", "isVerified", "createdAt", token_version, locale)
            ON TABLE public.users TO dixpertia_app;
        GRANT UPDATE ("firstName", "lastName", role, department, "avatarUrl",
                      "isActive", "isVerified", token_version, locale)
            ON TABLE public.users TO dixpertia_app;
    END IF;
END
$$;

-- Integer primary keys draw from sequences; UPDATE is required by nextval().
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO dixpertia_app;

-- TRUNCATE and REFERENCES are never granted: TRUNCATE bypasses row triggers
-- and audit trails (#63), and is not something the application should do.

-- ---------------------------------------------------------------------------
-- 4. Future objects
-- ---------------------------------------------------------------------------
-- Tables created later by the owner (Alembic, #56) inherit the same grants,
-- so a new migration cannot silently leave the app role without access - or
-- with too much.
ALTER DEFAULT PRIVILEGES FOR ROLE dixpertia_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE ON TABLES TO dixpertia_app;
ALTER DEFAULT PRIVILEGES FOR ROLE dixpertia_owner IN SCHEMA public
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO dixpertia_app;
