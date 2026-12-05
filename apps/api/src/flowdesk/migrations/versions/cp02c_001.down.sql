DROP FUNCTION flowdesk_support.submit_intake(text,text,bytea,uuid,uuid,uuid,text,text,text,text,text);
DROP POLICY intake_ticket_insert ON flowdesk_support.tickets;
DROP POLICY intake_message_replay ON flowdesk_support.ticket_messages;
DROP POLICY intake_message_insert ON flowdesk_support.ticket_messages;
DROP POLICY intake_event_insert ON flowdesk_support.ticket_events;
REVOKE ALL ON flowdesk_support.tickets, flowdesk_support.ticket_messages,
    flowdesk_support.ticket_events FROM flowdesk_intake;
REVOKE SELECT (org_id, source, ingest_key, request_digest),
    INSERT (org_id, id, ticket_id, direction, source, body, ingest_key, request_digest,
            claimed_name, claimed_contact, claimed_order_number)
    ON flowdesk_support.ticket_messages FROM flowdesk_intake;
REVOKE INSERT (org_id, id, subject) ON flowdesk_support.tickets FROM flowdesk_intake;
REVOKE INSERT (org_id, id, ticket_id, event_type, ticket_revision, change)
    ON flowdesk_support.ticket_events FROM flowdesk_intake;
REVOKE SELECT (id, slug, status, intake_enabled)
    ON flowdesk_identity_data.organizations FROM flowdesk_intake;
REVOKE USAGE ON SCHEMA flowdesk_support, flowdesk_identity_data, flowdesk_api FROM flowdesk_intake;
REVOKE EXECUTE ON FUNCTION flowdesk_api.bound_org() FROM flowdesk_intake;
DROP FUNCTION flowdesk_support.eligible_assignee(uuid);
REVOKE EXECUTE ON FUNCTION flowdesk_api.bound_org() FROM flowdesk_identity;
DROP TRIGGER aa_support_account_eligibility ON flowdesk_identity_data.users;
DROP TRIGGER support_membership_permission_lock ON flowdesk_identity_data.organization_memberships;
DROP TRIGGER support_intake_setting_lock ON flowdesk_identity_data.organizations;
DROP FUNCTION flowdesk_support.lock_assignment_eligibility();
DROP FUNCTION flowdesk_support.lock_support_permission();
DROP FUNCTION flowdesk_support.lock_intake_setting();
CREATE OR REPLACE FUNCTION flowdesk_support.check_event_revision() RETURNS trigger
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
END $$;
REVOKE INSERT (org_id, id, subject, customer_id, priority)
    ON flowdesk_support.tickets FROM flowdesk_runtime;
REVOKE INSERT (org_id, id, ticket_id, author_id, direction, source, body)
    ON flowdesk_support.ticket_messages FROM flowdesk_runtime;
REVOKE INSERT (org_id, id, ticket_id, author_id, body)
    ON flowdesk_support.internal_notes FROM flowdesk_runtime;
ALTER TABLE flowdesk_support.ticket_messages DROP CONSTRAINT message_intake_claims;
ALTER TABLE flowdesk_support.ticket_messages
    DROP COLUMN claimed_name, DROP COLUMN claimed_contact, DROP COLUMN claimed_order_number;
ALTER TABLE flowdesk_identity_data.organizations DROP COLUMN intake_enabled;
ALTER TABLE flowdesk_identity_data.organization_memberships DROP COLUMN support_enabled;
