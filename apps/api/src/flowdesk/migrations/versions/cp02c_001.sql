ALTER TABLE flowdesk_identity_data.organizations ADD COLUMN intake_enabled boolean NOT NULL DEFAULT false;
ALTER TABLE flowdesk_identity_data.organization_memberships
    ADD COLUMN support_enabled boolean NOT NULL DEFAULT true;
ALTER TABLE flowdesk_support.ticket_messages
    ADD COLUMN claimed_name varchar(120),
    ADD COLUMN claimed_contact varchar(254),
    ADD COLUMN claimed_order_number varchar(48);
ALTER TABLE flowdesk_support.ticket_messages ADD CONSTRAINT message_intake_claims CHECK (
    (claimed_name IS NULL AND claimed_contact IS NULL AND claimed_order_number IS NULL)
    OR (source = 'intake' AND direction = 'inbound' AND claimed_contact IS NOT NULL)
);

GRANT SELECT (support_enabled) ON flowdesk_identity_data.organization_memberships TO flowdesk_runtime;
GRANT SELECT (claimed_name, claimed_contact, claimed_order_number)
    ON flowdesk_support.ticket_messages TO flowdesk_runtime;
GRANT INSERT (org_id, id, subject, customer_id, priority)
    ON flowdesk_support.tickets TO flowdesk_runtime;
GRANT INSERT (org_id, id, ticket_id, author_id, direction, source, body)
    ON flowdesk_support.ticket_messages TO flowdesk_runtime;
GRANT INSERT (org_id, id, ticket_id, author_id, body)
    ON flowdesk_support.internal_notes TO flowdesk_runtime;

-- PostgreSQL checks table access when it plans the expression, even if the actor check is false.
-- Keep the existing staff guard without granting the intake definer ticket visibility.
CREATE OR REPLACE FUNCTION flowdesk_support.check_event_revision() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF current_user <> 'flowdesk_runtime' THEN
        RETURN NEW;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM flowdesk_support.tickets AS t
        WHERE t.org_id = NEW.org_id AND t.id = NEW.ticket_id AND t.revision = NEW.ticket_revision
    ) THEN
        RAISE EXCEPTION 'event must describe the current ticket revision'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'event_current_ticket_revision';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION flowdesk_support.lock_intake_setting() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF OLD.intake_enabled IS DISTINCT FROM NEW.intake_enabled THEN
        PERFORM pg_advisory_xact_lock(hashtextextended(OLD.id::text, 2048));
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER support_intake_setting_lock BEFORE UPDATE OF intake_enabled
ON flowdesk_identity_data.organizations FOR EACH ROW
EXECUTE FUNCTION flowdesk_support.lock_intake_setting();

CREATE FUNCTION flowdesk_support.lock_support_permission() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF OLD.support_enabled IS DISTINCT FROM NEW.support_enabled THEN
        PERFORM pg_advisory_xact_lock(hashtextextended(OLD.org_id::text, 2048));
        NEW.permission_revision := OLD.permission_revision + 1;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER support_membership_permission_lock BEFORE UPDATE OF support_enabled
ON flowdesk_identity_data.organization_memberships FOR EACH ROW
EXECUTE FUNCTION flowdesk_support.lock_support_permission();

CREATE FUNCTION flowdesk_support.lock_assignment_eligibility() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid;
BEGIN
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        FOR tenant IN
            SELECT org_id FROM flowdesk_identity_data.organization_memberships
            WHERE user_id = OLD.id AND status = 'active' ORDER BY org_id
        LOOP
            PERFORM pg_advisory_xact_lock(hashtextextended(tenant::text, 2048));
        END LOOP;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER aa_support_account_eligibility BEFORE UPDATE OF status
ON flowdesk_identity_data.users FOR EACH ROW
EXECUTE FUNCTION flowdesk_support.lock_assignment_eligibility();

GRANT CREATE ON SCHEMA flowdesk_support TO flowdesk_identity;
GRANT EXECUTE ON FUNCTION flowdesk_api.bound_org() TO flowdesk_identity;
CREATE FUNCTION flowdesk_support.eligible_assignee(p_id uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT EXISTS (
        SELECT 1 FROM flowdesk_identity_data.organization_memberships AS m
        JOIN flowdesk_identity_data.users AS u ON u.id = m.user_id
        WHERE m.org_id = flowdesk_api.bound_org() AND m.id = p_id
          AND m.status = 'active' AND u.status = 'active'
    )
$$;
ALTER FUNCTION flowdesk_support.eligible_assignee(uuid) OWNER TO flowdesk_identity;
REVOKE CREATE ON SCHEMA flowdesk_support FROM flowdesk_identity;
GRANT EXECUTE ON FUNCTION flowdesk_support.eligible_assignee(uuid) TO flowdesk_runtime;

GRANT USAGE ON SCHEMA flowdesk_identity_data, flowdesk_api TO flowdesk_intake;
GRANT USAGE, CREATE ON SCHEMA flowdesk_support TO flowdesk_intake;
GRANT EXECUTE ON FUNCTION flowdesk_api.bound_org() TO flowdesk_intake;
GRANT SELECT (id, slug, status, intake_enabled)
    ON flowdesk_identity_data.organizations TO flowdesk_intake;
GRANT INSERT (org_id, id, subject)
    ON flowdesk_support.tickets TO flowdesk_intake;
GRANT SELECT (org_id, source, ingest_key, request_digest),
      INSERT (org_id, id, ticket_id, direction, source, body, ingest_key, request_digest,
              claimed_name, claimed_contact, claimed_order_number)
    ON flowdesk_support.ticket_messages TO flowdesk_intake;
GRANT INSERT (org_id, id, ticket_id, event_type, ticket_revision, change)
    ON flowdesk_support.ticket_events TO flowdesk_intake;

CREATE POLICY intake_ticket_insert ON flowdesk_support.tickets FOR INSERT TO flowdesk_intake
WITH CHECK (org_id = flowdesk_api.bound_org() AND customer_id IS NULL AND assignee_id IS NULL
            AND status = 'open' AND priority = 'normal' AND revision = 1);
CREATE POLICY intake_message_replay ON flowdesk_support.ticket_messages FOR SELECT TO flowdesk_intake
USING (org_id = flowdesk_api.bound_org() AND source = 'intake');
CREATE POLICY intake_message_insert ON flowdesk_support.ticket_messages FOR INSERT TO flowdesk_intake
WITH CHECK (org_id = flowdesk_api.bound_org() AND source = 'intake' AND direction = 'inbound'
            AND author_id IS NULL AND ingest_key IS NOT NULL AND request_digest IS NOT NULL
            AND claimed_contact IS NOT NULL);
CREATE POLICY intake_event_insert ON flowdesk_support.ticket_events FOR INSERT TO flowdesk_intake
WITH CHECK (org_id = flowdesk_api.bound_org() AND event_type = 'created' AND ticket_revision = 1
            AND actor_id IS NULL);

CREATE FUNCTION flowdesk_support.submit_intake(
    p_slug text, p_key text, p_digest bytea, p_ticket uuid, p_message uuid, p_event uuid,
    p_subject text, p_body text, p_name text, p_contact text, p_order text
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    org uuid;
    recorded bytea;
    old_binding text := current_setting('flowdesk.org_id', true);
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'intake requires read committed' USING ERRCODE = '0A000';
    END IF;
    SELECT id INTO org FROM flowdesk_identity_data.organizations
    WHERE slug = p_slug AND status = 'active' AND intake_enabled;
    IF org IS NULL THEN
        RETURN 'unavailable';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(org::text, 2048));
    IF NOT EXISTS (
        SELECT 1 FROM flowdesk_identity_data.organizations
        WHERE id = org AND slug = p_slug AND status = 'active' AND intake_enabled
    ) THEN
        RETURN 'unavailable';
    END IF;
    PERFORM set_config('flowdesk.org_id', org::text, true);
    SELECT request_digest INTO recorded FROM flowdesk_support.ticket_messages
    WHERE org_id = org AND source = 'intake' AND ingest_key = p_key;
    IF FOUND THEN
        PERFORM set_config('flowdesk.org_id', coalesce(old_binding, ''), true);
        RETURN CASE WHEN recorded = p_digest THEN 'accepted' ELSE 'conflict' END;
    END IF;
    INSERT INTO flowdesk_support.tickets (org_id, id, subject)
    VALUES (org, p_ticket, p_subject);
    INSERT INTO flowdesk_support.ticket_messages
        (org_id, id, ticket_id, direction, source, body, ingest_key, request_digest,
         claimed_name, claimed_contact, claimed_order_number)
    VALUES (org, p_message, p_ticket, 'inbound', 'intake', p_body, p_key, p_digest,
            p_name, p_contact, p_order);
    INSERT INTO flowdesk_support.ticket_events
        (org_id, id, ticket_id, event_type, ticket_revision, change)
    VALUES (org, p_event, p_ticket, 'created', 1, '{}'::jsonb);
    PERFORM set_config('flowdesk.org_id', coalesce(old_binding, ''), true);
    RETURN 'accepted';
END $$;
ALTER FUNCTION flowdesk_support.submit_intake(
    text, text, bytea, uuid, uuid, uuid, text, text, text, text, text
) OWNER TO flowdesk_intake;
REVOKE CREATE ON SCHEMA flowdesk_support FROM flowdesk_intake;
GRANT EXECUTE ON FUNCTION flowdesk_support.submit_intake(
    text, text, bytea, uuid, uuid, uuid, text, text, text, text, text
) TO flowdesk_runtime;

REVOKE ALL ON FUNCTION
    flowdesk_support.lock_intake_setting(), flowdesk_support.lock_support_permission(),
    flowdesk_support.lock_assignment_eligibility(), flowdesk_support.eligible_assignee(uuid),
    flowdesk_support.submit_intake(text,text,bytea,uuid,uuid,uuid,text,text,text,text,text)
FROM PUBLIC;
