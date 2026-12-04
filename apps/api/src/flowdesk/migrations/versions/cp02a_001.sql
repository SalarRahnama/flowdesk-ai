REVOKE ALL ON SCHEMA flowdesk_identity_data, flowdesk_api, flowdesk_meta FROM PUBLIC;
GRANT USAGE ON SCHEMA flowdesk_identity_data TO flowdesk_runtime, flowdesk_identity, flowdesk_membership_admin;
GRANT USAGE ON SCHEMA flowdesk_meta TO flowdesk_identity;
GRANT SELECT (version_num) ON flowdesk_meta.alembic_version TO flowdesk_identity;
GRANT USAGE ON SCHEMA flowdesk_api TO flowdesk_runtime;
GRANT USAGE, CREATE ON SCHEMA flowdesk_api TO flowdesk_identity, flowdesk_membership_admin;

GRANT SELECT (id, email, password_hash, status), UPDATE (password_hash, updated_at)
ON flowdesk_identity_data.users TO flowdesk_identity;
GRANT SELECT (id, status) ON flowdesk_identity_data.users TO flowdesk_membership_admin;
GRANT SELECT (id, slug, name, status, timezone) ON flowdesk_identity_data.organizations TO flowdesk_identity;
GRANT SELECT (id, status) ON flowdesk_identity_data.organizations TO flowdesk_membership_admin;
GRANT SELECT (id, user_id, token_digest, issued_at, last_activity_at, idle_expires_at, absolute_expires_at, revoked_at),
      INSERT (id, user_id, token_digest, issued_at, last_activity_at, idle_expires_at, absolute_expires_at),
      UPDATE (last_activity_at, idle_expires_at, revoked_at)
ON flowdesk_identity_data.sessions TO flowdesk_identity;
GRANT SELECT (org_id, id, user_id, role, grants, status, permission_revision)
ON flowdesk_identity_data.organization_memberships
TO flowdesk_identity, flowdesk_runtime, flowdesk_membership_admin;
GRANT INSERT (org_id, id, user_id, role, grants, status),
      UPDATE (role, grants, status, permission_revision, updated_at)
ON flowdesk_identity_data.organization_memberships TO flowdesk_membership_admin;

CREATE FUNCTION flowdesk_api.bound_org() RETURNS uuid
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
    SELECT CASE
        WHEN pg_catalog.current_setting('flowdesk.org_id', true)
             ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        THEN pg_catalog.current_setting('flowdesk.org_id', true)::uuid
    END
$$;

ALTER TABLE flowdesk_identity_data.organization_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE flowdesk_identity_data.organization_memberships FORCE ROW LEVEL SECURITY;
CREATE POLICY operator_maintenance ON flowdesk_identity_data.organization_memberships
    FOR ALL TO flowdesk_schema_owner USING (true) WITH CHECK (true);
CREATE POLICY identity_bootstrap_projection ON flowdesk_identity_data.organization_memberships
    FOR SELECT TO flowdesk_identity USING (status = 'active');
CREATE POLICY runtime_visibility ON flowdesk_identity_data.organization_memberships
    FOR SELECT TO flowdesk_runtime USING (org_id = flowdesk_api.bound_org());
CREATE POLICY admin_visibility ON flowdesk_identity_data.organization_memberships
    FOR SELECT TO flowdesk_membership_admin USING (org_id = flowdesk_api.bound_org());
CREATE POLICY admin_insert ON flowdesk_identity_data.organization_memberships
    FOR INSERT TO flowdesk_membership_admin WITH CHECK (org_id = flowdesk_api.bound_org());
CREATE POLICY admin_update ON flowdesk_identity_data.organization_memberships
    FOR UPDATE TO flowdesk_membership_admin USING (org_id = flowdesk_api.bound_org())
    WITH CHECK (org_id = flowdesk_api.bound_org());

CREATE FUNCTION flowdesk_api.protect_user_transition() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    tenant uuid;
BEGIN
    IF OLD.status = 'active' AND NEW.status = 'disabled' THEN
        FOR tenant IN
            SELECT m.org_id
            FROM flowdesk_identity_data.organization_memberships AS m
            JOIN flowdesk_identity_data.organizations AS o ON o.id = m.org_id
            WHERE m.user_id = OLD.id AND m.role = 'administrator' AND m.status = 'active'
              AND o.status = 'active'
            ORDER BY m.org_id
        LOOP
            PERFORM pg_advisory_xact_lock(hashtextextended(tenant::text, 2048));
            IF NOT EXISTS (
                SELECT 1 FROM flowdesk_identity_data.organization_memberships AS m
                JOIN flowdesk_identity_data.users AS u ON u.id = m.user_id
                WHERE m.org_id = tenant AND m.user_id <> OLD.id
                  AND m.role = 'administrator' AND m.status = 'active' AND u.status = 'active'
            ) THEN
                RAISE EXCEPTION 'organization requires an active administrator'
                    USING ERRCODE = 'check_violation';
            END IF;
        END LOOP;
    END IF;
    IF OLD.status IS DISTINCT FROM NEW.status OR OLD.password_hash IS DISTINCT FROM NEW.password_hash THEN
        UPDATE flowdesk_identity_data.sessions SET revoked_at = clock_timestamp()
        WHERE user_id = OLD.id AND revoked_at IS NULL;
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER protect_user_transition
    BEFORE UPDATE OF status, password_hash ON flowdesk_identity_data.users
    FOR EACH ROW EXECUTE FUNCTION flowdesk_api.protect_user_transition();

CREATE FUNCTION flowdesk_api.schema_revision() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT version_num::text FROM flowdesk_meta.alembic_version
$$;

CREATE FUNCTION flowdesk_api.login_verifier(p_email text)
RETURNS TABLE (user_id uuid, verifier text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT u.id, u.password_hash FROM flowdesk_identity_data.users AS u
    WHERE u.email = p_email AND u.status = 'active'
$$;

CREATE FUNCTION flowdesk_api.issue_session(
    p_user uuid, p_verifier text, p_rehash text, p_id uuid, p_digest bytea, p_previous bytea,
    p_idle integer, p_absolute integer
) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    now_at timestamptz := clock_timestamp();
BEGIN
    IF p_idle IS NULL OR p_absolute IS NULL OR p_idle NOT BETWEEN 1 AND p_absolute
            OR p_absolute NOT BETWEEN 1 AND 86400 THEN
        RETURN false;
    END IF;
    PERFORM u.id FROM flowdesk_identity_data.users AS u
    WHERE u.id = p_user AND u.status = 'active' AND u.password_hash = p_verifier
    FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    IF p_rehash IS NOT NULL THEN
        UPDATE flowdesk_identity_data.users SET password_hash = p_rehash, updated_at = now_at
        WHERE id = p_user;
    END IF;
    UPDATE flowdesk_identity_data.sessions SET revoked_at = clock_timestamp()
    WHERE token_digest = p_previous AND revoked_at IS NULL;
    INSERT INTO flowdesk_identity_data.sessions
        (id, user_id, token_digest, issued_at, last_activity_at, idle_expires_at, absolute_expires_at)
    VALUES (p_id, p_user, p_digest, now_at, now_at, now_at + make_interval(secs => p_idle),
            now_at + make_interval(secs => p_absolute));
    RETURN true;
END
$$;

CREATE FUNCTION flowdesk_api.resolve_staff(p_digest bytea)
RETURNS TABLE (user_id uuid, email text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT u.id, u.email::text
    FROM flowdesk_identity_data.sessions AS s
    JOIN flowdesk_identity_data.users AS u ON u.id = s.user_id
    WHERE s.token_digest = p_digest AND s.revoked_at IS NULL AND u.status = 'active'
      AND s.idle_expires_at > statement_timestamp() AND s.absolute_expires_at > statement_timestamp()
$$;

CREATE FUNCTION flowdesk_api.touch_session(p_digest bytea, p_idle integer) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    UPDATE flowdesk_identity_data.sessions AS s
    SET last_activity_at = greatest(s.last_activity_at, statement_timestamp()),
        idle_expires_at = least(s.absolute_expires_at,
            greatest(s.last_activity_at, statement_timestamp()) + make_interval(secs => p_idle))
    WHERE s.token_digest = p_digest AND s.revoked_at IS NULL
      AND s.idle_expires_at > statement_timestamp() AND s.absolute_expires_at > statement_timestamp()
      AND p_idle BETWEEN 1 AND 86400
      AND s.last_activity_at <= statement_timestamp() - make_interval(secs => least(20, p_idle / 2))
$$;

CREATE FUNCTION flowdesk_api.revoke_session(p_digest bytea) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    UPDATE flowdesk_identity_data.sessions SET revoked_at = clock_timestamp()
    WHERE token_digest = p_digest AND revoked_at IS NULL
$$;

CREATE FUNCTION flowdesk_api.staff_orgs(p_digest bytea, p_slug text)
RETURNS TABLE (org_id uuid, slug text, name text, timezone text, member_id uuid,
    role text, grants text[], permission_revision bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT o.id, o.slug::text, o.name::text, o.timezone::text,
        m.id, m.role::text, m.grants, m.permission_revision
    FROM flowdesk_api.resolve_staff(p_digest) AS actor
    JOIN flowdesk_identity_data.organization_memberships AS m ON m.user_id = actor.user_id
    JOIN flowdesk_identity_data.organizations AS o ON o.id = m.org_id
    WHERE m.status = 'active' AND o.status = 'active' AND (p_slug IS NULL OR o.slug = p_slug)
    ORDER BY o.slug
$$;

CREATE FUNCTION flowdesk_api.manage_membership(
    p_digest bytea, p_id uuid, p_user uuid, p_role text, p_grants text[], p_status text, p_revision bigint
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    tenant uuid := flowdesk_api.bound_org();
    actor_id uuid;
    target record;
BEGIN
    IF tenant IS NULL THEN
        RETURN 'denied';
    END IF;
    -- Serialize membership changes for this tenant, including actor revalidation and admin counts.
    PERFORM pg_advisory_xact_lock(hashtextextended(tenant::text, 2048));
    SELECT user_id INTO actor_id FROM flowdesk_api.resolve_staff(p_digest);
    IF NOT EXISTS (
        SELECT 1 FROM flowdesk_identity_data.organization_memberships AS m
        JOIN flowdesk_identity_data.users AS u ON u.id = m.user_id
        JOIN flowdesk_identity_data.organizations AS o ON o.id = m.org_id
        WHERE m.org_id = tenant AND m.user_id = actor_id
          AND m.role = 'administrator' AND m.status = 'active'
          AND u.status = 'active' AND o.status = 'active'
    ) THEN
        RETURN 'denied';
    END IF;

    IF p_user IS NOT NULL THEN
        IF p_user = actor_id THEN
            RETURN 'denied';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM flowdesk_identity_data.users WHERE id = p_user AND status = 'active'
        ) THEN
            RETURN 'missing';
        END IF;
        INSERT INTO flowdesk_identity_data.organization_memberships
            (org_id, id, user_id, role, grants, status)
        VALUES (tenant, p_id, p_user, p_role, p_grants, 'active')
        ON CONFLICT (org_id, user_id) DO NOTHING;
        IF NOT FOUND THEN
            RETURN 'conflict';
        END IF;
        RETURN 'ok';
    END IF;

    SELECT id, user_id, role, grants, status, permission_revision INTO target
    FROM flowdesk_identity_data.organization_memberships WHERE org_id = tenant AND id = p_id;
    IF NOT FOUND THEN
        RETURN 'missing';
    END IF;
    IF target.permission_revision IS DISTINCT FROM p_revision THEN
        RETURN 'stale';
    END IF;
    IF target.user_id = actor_id THEN
        RETURN 'denied';
    END IF;
    IF p_status = 'active' AND NOT EXISTS (
        SELECT 1 FROM flowdesk_identity_data.users WHERE id = target.user_id AND status = 'active'
    ) THEN
        RETURN 'denied';
    END IF;
    IF target.role = 'administrator' AND target.status = 'active'
        AND (p_role <> 'administrator' OR p_status <> 'active')
        AND NOT EXISTS (
            SELECT 1 FROM flowdesk_identity_data.organization_memberships AS m
            JOIN flowdesk_identity_data.users AS u ON u.id = m.user_id
            WHERE m.org_id = tenant AND m.id <> p_id AND m.role = 'administrator'
              AND m.status = 'active' AND u.status = 'active'
        ) THEN
        RETURN 'last_admin';
    END IF;

    UPDATE flowdesk_identity_data.organization_memberships
    SET role = p_role, grants = p_grants, status = p_status,
        permission_revision = permission_revision + 1, updated_at = statement_timestamp()
    WHERE org_id = tenant AND id = p_id
      AND (role, grants, status) IS DISTINCT FROM (p_role, p_grants, p_status);
    RETURN 'ok';
END
$$;

ALTER FUNCTION flowdesk_api.schema_revision() OWNER TO flowdesk_identity;
ALTER FUNCTION flowdesk_api.login_verifier(text) OWNER TO flowdesk_identity;
ALTER FUNCTION flowdesk_api.issue_session(uuid, text, text, uuid, bytea, bytea, integer, integer)
    OWNER TO flowdesk_identity;
ALTER FUNCTION flowdesk_api.resolve_staff(bytea) OWNER TO flowdesk_identity;
ALTER FUNCTION flowdesk_api.touch_session(bytea, integer) OWNER TO flowdesk_identity;
ALTER FUNCTION flowdesk_api.revoke_session(bytea) OWNER TO flowdesk_identity;
ALTER FUNCTION flowdesk_api.staff_orgs(bytea, text) OWNER TO flowdesk_identity;
ALTER FUNCTION flowdesk_api.manage_membership(bytea, uuid, uuid, text, text[], text, bigint)
    OWNER TO flowdesk_membership_admin;
REVOKE CREATE ON SCHEMA flowdesk_api FROM flowdesk_identity, flowdesk_membership_admin;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA flowdesk_api FROM PUBLIC;
GRANT EXECUTE ON FUNCTION flowdesk_api.bound_org() TO flowdesk_runtime, flowdesk_membership_admin;
GRANT EXECUTE ON FUNCTION flowdesk_api.resolve_staff(bytea) TO flowdesk_membership_admin;
GRANT EXECUTE ON FUNCTION
    flowdesk_api.schema_revision(), flowdesk_api.login_verifier(text),
    flowdesk_api.issue_session(uuid, text, text, uuid, bytea, bytea, integer, integer),
    flowdesk_api.resolve_staff(bytea), flowdesk_api.touch_session(bytea, integer),
    flowdesk_api.revoke_session(bytea), flowdesk_api.staff_orgs(bytea, text),
    flowdesk_api.manage_membership(bytea, uuid, uuid, text, text[], text, bigint)
TO flowdesk_runtime;
