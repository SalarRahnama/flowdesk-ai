REVOKE ALL ON SCHEMA flowdesk_support FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA flowdesk_support FROM PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA flowdesk_support REVOKE ALL ON TABLES FROM PUBLIC;
GRANT USAGE ON SCHEMA flowdesk_support TO flowdesk_runtime;
GRANT USAGE, CREATE ON SCHEMA flowdesk_support TO flowdesk_identity;

GRANT SELECT ON flowdesk_support.customers, flowdesk_support.tickets,
    flowdesk_support.internal_notes, flowdesk_support.ticket_events,
    flowdesk_support.orders, flowdesk_support.order_items, flowdesk_support.fulfillments
TO flowdesk_runtime;
GRANT SELECT (org_id, id, ticket_id, author_id, direction, source, body, created_at)
ON flowdesk_support.ticket_messages TO flowdesk_runtime;
GRANT UPDATE (status, priority, assignee_id, revision, updated_at)
ON flowdesk_support.tickets TO flowdesk_runtime;
GRANT INSERT (org_id, id, ticket_id, actor_id, event_type, ticket_revision, change)
ON flowdesk_support.ticket_events TO flowdesk_runtime;

CREATE FUNCTION flowdesk_support.lock_actor(p_digest bytea, p_org uuid, p_slug text)
RETURNS TABLE (member_id uuid, role text, grants text[], permission_revision bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    staff_id uuid;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'support mutation requires read committed' USING ERRCODE = '0A000';
    END IF;
    SELECT user_id INTO staff_id FROM flowdesk_api.resolve_staff(p_digest);
    IF staff_id IS NULL THEN
        RETURN;
    END IF;
    -- The account precedes the session and organization. Identity changes can lock the same rows.
    PERFORM u.id FROM flowdesk_identity_data.users AS u
    WHERE u.id = staff_id AND u.status = 'active' FOR SHARE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    PERFORM s.id FROM flowdesk_identity_data.sessions AS s
    WHERE s.user_id = staff_id AND s.token_digest = p_digest AND s.revoked_at IS NULL
      AND s.idle_expires_at > clock_timestamp() AND s.absolute_expires_at > clock_timestamp()
    FOR SHARE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(p_org::text, 2048));
    -- Membership and organization status are re-read after the shared serialization lock.
    RETURN QUERY
        SELECT o.member_id, o.role, o.grants, o.permission_revision
        FROM flowdesk_api.staff_orgs(p_digest, p_slug) AS o
        WHERE o.org_id = p_org AND EXISTS (
            SELECT 1 FROM flowdesk_identity_data.sessions AS s
            WHERE s.user_id = staff_id AND s.token_digest = p_digest
              AND s.idle_expires_at > clock_timestamp() AND s.absolute_expires_at > clock_timestamp()
        );
END
$$;
ALTER FUNCTION flowdesk_support.lock_actor(bytea, uuid, text) OWNER TO flowdesk_identity;
REVOKE CREATE ON SCHEMA flowdesk_support FROM flowdesk_identity;
REVOKE ALL ON FUNCTION flowdesk_support.lock_actor(bytea, uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION flowdesk_support.lock_actor(bytea, uuid, text) TO flowdesk_runtime;

CREATE FUNCTION flowdesk_support.serialize_org_status() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF OLD.status IS DISTINCT FROM NEW.status THEN
        PERFORM pg_advisory_xact_lock(hashtextextended(OLD.id::text, 2048));
    END IF;
    RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION flowdesk_support.serialize_org_status() FROM PUBLIC;
CREATE TRIGGER support_org_status_lock BEFORE UPDATE OF status
ON flowdesk_identity_data.organizations FOR EACH ROW
EXECUTE FUNCTION flowdesk_support.serialize_org_status();

CREATE FUNCTION flowdesk_support.require_ticket_event() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    changes integer;
    kind text;
    expected jsonb;
BEGIN
    changes := (OLD.status IS DISTINCT FROM NEW.status)::int
             + (OLD.priority IS DISTINCT FROM NEW.priority)::int
             + (OLD.assignee_id IS DISTINCT FROM NEW.assignee_id)::int;
    IF changes = 0 AND NEW.revision = OLD.revision AND NEW.updated_at = OLD.updated_at THEN
        RETURN NEW;
    END IF;
    IF changes <> 1 OR NEW.revision <> OLD.revision + 1 OR NEW.updated_at < OLD.updated_at THEN
        RAISE EXCEPTION 'ticket history requires one change and one new revision'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ticket_event_required';
    END IF;
    IF OLD.status IS DISTINCT FROM NEW.status THEN
        kind := 'status_changed';
        expected := jsonb_build_object('from', OLD.status, 'to', NEW.status);
    ELSIF OLD.priority IS DISTINCT FROM NEW.priority THEN
        kind := 'priority_changed';
        expected := jsonb_build_object('from', OLD.priority, 'to', NEW.priority);
    ELSE
        kind := 'assignment_changed';
        expected := jsonb_build_object('from', OLD.assignee_id, 'to', NEW.assignee_id);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM flowdesk_support.ticket_events AS e
        WHERE e.org_id = NEW.org_id AND e.ticket_id = NEW.id
          AND e.ticket_revision = NEW.revision AND e.event_type = kind AND e.change = expected
    ) THEN
        RAISE EXCEPTION 'ticket revision requires a matching event'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ticket_event_required';
    END IF;
    RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION flowdesk_support.require_ticket_event() FROM PUBLIC;
CREATE CONSTRAINT TRIGGER ticket_transition_history
    AFTER UPDATE ON flowdesk_support.tickets DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION flowdesk_support.require_ticket_event();

CREATE FUNCTION flowdesk_support.check_event_revision() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF current_user = 'flowdesk_runtime' AND NOT EXISTS (
        SELECT 1 FROM flowdesk_support.tickets AS t
        WHERE t.org_id = NEW.org_id AND t.id = NEW.ticket_id AND t.revision = NEW.ticket_revision
    ) THEN
        RAISE EXCEPTION 'event must describe the current ticket revision'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'event_current_ticket_revision';
    END IF;
    RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION flowdesk_support.check_event_revision() FROM PUBLIC;
CREATE TRIGGER event_revision_at_insert AFTER INSERT ON flowdesk_support.ticket_events
    FOR EACH ROW EXECUTE FUNCTION flowdesk_support.check_event_revision();
