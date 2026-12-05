SET LOCAL ROLE flowdesk_intake;
ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO PUBLIC;
DROP FUNCTION flowdesk_support.enabled_intake_org(text);
SET LOCAL ROLE flowdesk_schema_owner;
-- Historical migrations recreate functions before changing their owners.
-- Restore their original defaults for the disposable downgrade path.
ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO PUBLIC;
GRANT CREATE ON SCHEMA flowdesk_api TO flowdesk_identity, flowdesk_membership_admin;
SET LOCAL ROLE flowdesk_membership_admin;
ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO PUBLIC;
DROP FUNCTION flowdesk_api.manage_membership(bytea,uuid,uuid,text,text[],text,bigint);
ALTER FUNCTION flowdesk_api.manage_membership_locked(bytea,uuid,uuid,text,text[],text,bigint)
    RENAME TO manage_membership;
ALTER FUNCTION flowdesk_api.manage_membership(bytea,uuid,uuid,text,text[],text,bigint)
    SECURITY DEFINER;
GRANT EXECUTE ON FUNCTION flowdesk_api.manage_membership(bytea,uuid,uuid,text,text[],text,bigint)
    TO flowdesk_runtime;
SET LOCAL ROLE flowdesk_identity;
ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO PUBLIC;
REVOKE EXECUTE ON FUNCTION flowdesk_support.lock_actor(bytea,uuid,text) FROM flowdesk_membership_admin;

CREATE OR REPLACE FUNCTION flowdesk_api.touch_session(p_digest bytea, p_idle integer) RETURNS void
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

SET LOCAL ROLE flowdesk_schema_owner;
REVOKE CREATE ON SCHEMA flowdesk_api FROM flowdesk_identity, flowdesk_membership_admin;
REVOKE USAGE ON SCHEMA flowdesk_support FROM flowdesk_membership_admin;
DROP TRIGGER ticket_creation_history ON flowdesk_support.tickets;
DROP FUNCTION flowdesk_support.require_creation_event();
