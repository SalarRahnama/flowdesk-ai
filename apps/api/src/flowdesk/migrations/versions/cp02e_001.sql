-- Stop a populated upgrade if historical data already violates creation history.
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
LOCK TABLE flowdesk_support.tickets, flowdesk_support.ticket_events IN SHARE ROW EXCLUSIVE MODE;
DO $$ BEGIN
    IF EXISTS (
        SELECT 1 FROM flowdesk_support.tickets AS t
        WHERE NOT EXISTS (
            SELECT 1 FROM flowdesk_support.ticket_events AS e
            WHERE (e.org_id,e.ticket_id) = (t.org_id,t.id)
              AND e.ticket_revision = 1 AND e.event_type = 'created'
        )
    ) THEN
        RAISE EXCEPTION 'ticket without creation history requires operator review'
            USING ERRCODE = 'check_violation';
    END IF;
END $$;

CREATE FUNCTION flowdesk_support.require_creation_event() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    -- This also runs after submit_intake has restored the caller's tenant binding.
    IF NOT EXISTS (
        SELECT 1 FROM flowdesk_support.ticket_events AS e
        WHERE (e.org_id,e.ticket_id) = (NEW.org_id,NEW.id)
          AND e.ticket_revision = 1 AND e.event_type = 'created'
    ) THEN
        RAISE EXCEPTION 'ticket requires a creation event'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ticket_creation_event_required';
    END IF;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION flowdesk_support.require_creation_event() FROM PUBLIC;
CREATE CONSTRAINT TRIGGER ticket_creation_history
    AFTER INSERT ON flowdesk_support.tickets DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION flowdesk_support.require_creation_event();

GRANT CREATE ON SCHEMA flowdesk_api TO flowdesk_identity, flowdesk_membership_admin;
SET LOCAL ROLE flowdesk_identity;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
-- Revoke as function owner. After OWNER TO, schema ownership alone cannot revoke EXECUTE.
REVOKE ALL ON FUNCTION
    flowdesk_api.schema_revision(), flowdesk_api.login_verifier(text),
    flowdesk_api.issue_session(uuid, text, text, uuid, bytea, bytea, integer, integer),
    flowdesk_api.resolve_staff(bytea), flowdesk_api.touch_session(bytea, integer),
    flowdesk_api.revoke_session(bytea), flowdesk_api.staff_orgs(bytea, text),
    flowdesk_support.lock_actor(bytea,uuid,text), flowdesk_support.eligible_assignee(uuid)
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION
    flowdesk_api.schema_revision(), flowdesk_api.login_verifier(text),
    flowdesk_api.issue_session(uuid, text, text, uuid, bytea, bytea, integer, integer),
    flowdesk_api.resolve_staff(bytea), flowdesk_api.touch_session(bytea, integer),
    flowdesk_api.revoke_session(bytea), flowdesk_api.staff_orgs(bytea, text),
    flowdesk_support.lock_actor(bytea,uuid,text), flowdesk_support.eligible_assignee(uuid)
TO flowdesk_runtime;
GRANT EXECUTE ON FUNCTION flowdesk_api.resolve_staff(bytea) TO flowdesk_membership_admin;
GRANT EXECUTE ON FUNCTION flowdesk_support.lock_actor(bytea,uuid,text) TO flowdesk_membership_admin;
CREATE OR REPLACE FUNCTION flowdesk_api.touch_session(p_digest bytea, p_idle integer) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE checked_at timestamptz;
BEGIN
    IF p_idle IS NULL OR p_idle NOT BETWEEN 1 AND 86400 THEN RETURN; END IF;
    PERFORM s.id FROM flowdesk_identity_data.sessions AS s
    WHERE s.token_digest = p_digest AND s.revoked_at IS NULL
      AND s.idle_expires_at > clock_timestamp() AND s.absolute_expires_at > clock_timestamp()
      AND s.last_activity_at <= clock_timestamp() - make_interval(secs => least(20, p_idle / 2))
    FOR UPDATE;
    IF NOT FOUND THEN RETURN; END IF;
    checked_at := clock_timestamp();
    UPDATE flowdesk_identity_data.sessions AS s
    SET last_activity_at = greatest(s.last_activity_at, checked_at),
        idle_expires_at = least(s.absolute_expires_at,
            greatest(s.last_activity_at, checked_at) + make_interval(secs => p_idle))
    WHERE s.token_digest = p_digest AND s.revoked_at IS NULL
      AND s.idle_expires_at > checked_at AND s.absolute_expires_at > checked_at
      AND s.last_activity_at <= checked_at - make_interval(secs => least(20, p_idle / 2));
END $$;
SET LOCAL ROLE flowdesk_schema_owner;
GRANT USAGE ON SCHEMA flowdesk_support TO flowdesk_membership_admin;

-- Preserve the existing mutation implementation behind the account/session/organization fence.
SET LOCAL ROLE flowdesk_membership_admin;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
ALTER FUNCTION flowdesk_api.manage_membership(bytea,uuid,uuid,text,text[],text,bigint)
    RENAME TO manage_membership_locked;
ALTER FUNCTION flowdesk_api.manage_membership_locked(bytea,uuid,uuid,text,text[],text,bigint)
    SECURITY INVOKER;
REVOKE ALL ON FUNCTION flowdesk_api.manage_membership_locked(bytea,uuid,uuid,text,text[],text,bigint)
    FROM PUBLIC, flowdesk_runtime;
CREATE FUNCTION flowdesk_api.manage_membership(
    p_digest bytea, p_id uuid, p_user uuid, p_role text, p_grants text[], p_status text, p_revision bigint
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid := flowdesk_api.bound_org();
BEGIN
    IF tenant IS NULL OR NOT EXISTS (
        SELECT 1 FROM flowdesk_support.lock_actor(p_digest,tenant,NULL) AS actor
        WHERE actor.role = 'administrator'
    ) THEN
        RETURN 'denied';
    END IF;
    RETURN flowdesk_api.manage_membership_locked(p_digest,p_id,p_user,p_role,p_grants,p_status,p_revision);
END $$;
REVOKE ALL ON FUNCTION flowdesk_api.manage_membership(bytea,uuid,uuid,text,text[],text,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION flowdesk_api.manage_membership(bytea,uuid,uuid,text,text[],text,bigint)
    TO flowdesk_runtime;
SET LOCAL ROLE flowdesk_schema_owner;
REVOKE CREATE ON SCHEMA flowdesk_api FROM flowdesk_identity, flowdesk_membership_admin;

GRANT CREATE ON SCHEMA flowdesk_support TO flowdesk_intake;
SET LOCAL ROLE flowdesk_intake;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
REVOKE ALL ON FUNCTION flowdesk_support.submit_intake(
    text,text,bytea,uuid,uuid,uuid,text,text,text,text,text
) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION flowdesk_support.submit_intake(
    text,text,bytea,uuid,uuid,uuid,text,text,text,text,text
) TO flowdesk_runtime;
CREATE FUNCTION flowdesk_support.enabled_intake_org(p_slug text) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT id FROM flowdesk_identity_data.organizations
    WHERE slug = p_slug AND status = 'active' AND intake_enabled
$$;
REVOKE ALL ON FUNCTION flowdesk_support.enabled_intake_org(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION flowdesk_support.enabled_intake_org(text) TO flowdesk_runtime;
SET LOCAL ROLE flowdesk_schema_owner;
REVOKE CREATE ON SCHEMA flowdesk_support FROM flowdesk_intake;
