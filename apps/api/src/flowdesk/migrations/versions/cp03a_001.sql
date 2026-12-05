CREATE SCHEMA flowdesk_knowledge;
REVOKE ALL ON SCHEMA flowdesk_knowledge FROM PUBLIC;

CREATE TABLE flowdesk_knowledge.knowledge_documents (
    org_id uuid NOT NULL REFERENCES flowdesk_identity_data.organizations(id),
    id uuid NOT NULL,
    uploader_id uuid NOT NULL,
    title text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 160),
    policy_scope text NOT NULL CHECK (policy_scope IN ('shipping','returns','general')),
    state text NOT NULL DEFAULT 'active' CHECK (state IN ('active','withdrawn')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (org_id,id),
    FOREIGN KEY (org_id,uploader_id) REFERENCES flowdesk_identity_data.organization_memberships(org_id,id)
);
CREATE INDEX knowledge_documents_scope ON flowdesk_knowledge.knowledge_documents(org_id,state,policy_scope);

CREATE TABLE flowdesk_knowledge.knowledge_document_versions (
    org_id uuid NOT NULL REFERENCES flowdesk_identity_data.organizations(id),
    id uuid NOT NULL,
    document_id uuid NOT NULL,
    version_number integer NOT NULL CHECK (version_number > 0),
    mime_type text NOT NULL CHECK (mime_type = 'text/plain'),
    source_checksum text NOT NULL CHECK (source_checksum ~ '^[0-9a-f]{64}$'),
    blob_key text NOT NULL UNIQUE CHECK (
        blob_key ~ '^[0-9a-f]{32}\.[0-9a-f]{32}$' AND split_part(blob_key,'.',1) = replace(org_id::text,'-','')
    ),
    source_bytes integer NOT NULL CHECK (source_bytes BETWEEN 1 AND 65536),
    locale text NOT NULL CHECK (locale ~ '^[a-z]{2}(-[A-Z]{2})?$'),
    effective_from timestamptz NOT NULL,
    effective_until timestamptz CHECK (effective_until > effective_from),
    processing_state text NOT NULL DEFAULT 'pending' CHECK (processing_state IN ('pending','staged','failed')),
    publication_state text NOT NULL DEFAULT 'unpublished'
        CHECK (publication_state IN ('unpublished','current','superseded','withdrawn')),
    parser_revision text NOT NULL CHECK (parser_revision = 'txt-lf-v1'),
    embedding_profile text NOT NULL CHECK (embedding_profile = 'offline-sha256-unit-v1'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    processed_at timestamptz,
    PRIMARY KEY (org_id,id),
    UNIQUE (org_id,document_id,version_number),
    FOREIGN KEY (org_id,document_id) REFERENCES flowdesk_knowledge.knowledge_documents(org_id,id),
    CHECK (publication_state = 'unpublished' OR processing_state = 'staged'),
    CHECK ((processing_state = 'pending') = (processed_at IS NULL))
);
CREATE UNIQUE INDEX one_knowledge_publication ON flowdesk_knowledge.knowledge_document_versions(org_id,document_id)
    WHERE publication_state = 'current';

CREATE TABLE flowdesk_knowledge.knowledge_chunks (
    org_id uuid NOT NULL REFERENCES flowdesk_identity_data.organizations(id),
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    version_id uuid NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal BETWEEN 0 AND 65535),
    source_start integer NOT NULL CHECK (source_start >= 0),
    source_end integer NOT NULL CHECK (source_end > source_start AND source_end <= 65536),
    source_heading text CHECK (char_length(source_heading) <= 160),
    content text NOT NULL CHECK (char_length(content) = source_end - source_start AND char_length(content) <= 512),
    checksum text NOT NULL CHECK (checksum = encode(sha256(convert_to(content,'UTF8')),'hex')),
    parser_revision text NOT NULL CHECK (parser_revision = 'txt-lf-v1'),
    embedding_profile text NOT NULL CHECK (embedding_profile = 'offline-sha256-unit-v1'),
    embedding extensions.vector(16) NOT NULL,
    PRIMARY KEY (org_id,id),
    UNIQUE (org_id,version_id,embedding_profile,ordinal),
    FOREIGN KEY (org_id,version_id) REFERENCES flowdesk_knowledge.knowledge_document_versions(org_id,id)
);

CREATE TABLE flowdesk_knowledge.durable_jobs (
    org_id uuid NOT NULL REFERENCES flowdesk_identity_data.organizations(id),
    id uuid NOT NULL UNIQUE,
    kind text NOT NULL DEFAULT 'knowledge_txt' CHECK (kind = 'knowledge_txt'),
    payload_version integer NOT NULL DEFAULT 1 CHECK (payload_version = 1),
    version_id uuid NOT NULL,
    operation_key uuid NOT NULL,
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','leased','complete','dead')),
    phase text NOT NULL DEFAULT 'queued',
    attempts integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 3),
    due_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    next_publish_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    lease_until timestamptz,
    generation integer NOT NULL DEFAULT 0,
    last_claimed_at timestamptz,
    publication_attempts bigint NOT NULL DEFAULT 0 CHECK (publication_attempts >= 0),
    failure_code text CHECK (failure_code IN ('storage_unavailable','source_integrity',
        'invalid_blob_key','invalid_utf8','invalid_text','empty_source','source_too_large',
        'incompatible_profile','invalid_chunk','invalid_contract','interrupted','deadline')),
    terminal_receipt jsonb CHECK (jsonb_typeof(terminal_receipt) = 'object'
        AND octet_length(terminal_receipt::text) <= 1024),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    deadline_at timestamptz NOT NULL DEFAULT clock_timestamp() + interval '5 minutes',
    PRIMARY KEY (org_id,id),
    UNIQUE (org_id,kind,operation_key),
    UNIQUE (org_id,kind,version_id),
    FOREIGN KEY (org_id,version_id) REFERENCES flowdesk_knowledge.knowledge_document_versions(org_id,id),
    CHECK (attempts BETWEEN 0 AND max_attempts AND generation = attempts),
    CHECK (deadline_at > created_at),
    CHECK ((state = 'leased') = (lease_until IS NOT NULL)),
    CHECK ((state IN ('complete','dead')) = (terminal_receipt IS NOT NULL)),
    CHECK (state <> 'complete' OR failure_code IS NULL),
    CHECK (state <> 'dead' OR failure_code IS NOT NULL),
    CHECK ((state = 'pending' AND phase IN ('queued','retry')) OR
           (state = 'leased' AND phase = 'processing') OR
           (state IN ('complete','dead') AND phase = 'finished'))
);
CREATE INDEX durable_jobs_due ON flowdesk_knowledge.durable_jobs(next_publish_at,due_at,id) WHERE state = 'pending';
CREATE INDEX durable_jobs_leases ON flowdesk_knowledge.durable_jobs(lease_until,next_publish_at,id) WHERE state = 'leased';

ALTER TABLE flowdesk_knowledge.knowledge_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE flowdesk_knowledge.knowledge_documents FORCE ROW LEVEL SECURITY;
ALTER TABLE flowdesk_knowledge.knowledge_document_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE flowdesk_knowledge.knowledge_document_versions FORCE ROW LEVEL SECURITY;
ALTER TABLE flowdesk_knowledge.knowledge_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE flowdesk_knowledge.knowledge_chunks FORCE ROW LEVEL SECURITY;
ALTER TABLE flowdesk_knowledge.durable_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE flowdesk_knowledge.durable_jobs FORCE ROW LEVEL SECURITY;
CREATE POLICY documents_owner ON flowdesk_knowledge.knowledge_documents TO flowdesk_schema_owner USING (true);
CREATE POLICY versions_owner ON flowdesk_knowledge.knowledge_document_versions TO flowdesk_schema_owner USING (true);
CREATE POLICY chunks_owner ON flowdesk_knowledge.knowledge_chunks TO flowdesk_schema_owner USING (true);
CREATE POLICY jobs_owner ON flowdesk_knowledge.durable_jobs TO flowdesk_schema_owner USING (true);

GRANT USAGE ON SCHEMA flowdesk_api, extensions TO flowdesk_job_writer;
GRANT EXECUTE ON FUNCTION flowdesk_api.bound_org() TO flowdesk_job_writer;
GRANT USAGE ON SCHEMA flowdesk_knowledge TO flowdesk_runtime,flowdesk_worker,flowdesk_scheduler;
GRANT USAGE,CREATE ON SCHEMA flowdesk_knowledge TO flowdesk_job_writer,flowdesk_job_dispatch;
-- The staff runtime has no knowledge surface until a later checkpoint.
CREATE POLICY documents_tenant ON flowdesk_knowledge.knowledge_documents TO flowdesk_runtime
    USING (org_id = flowdesk_api.bound_org());
CREATE POLICY versions_tenant ON flowdesk_knowledge.knowledge_document_versions TO flowdesk_runtime,flowdesk_job_writer
    USING (org_id = flowdesk_api.bound_org());
CREATE POLICY chunks_tenant ON flowdesk_knowledge.knowledge_chunks TO flowdesk_runtime,flowdesk_job_writer
    USING (org_id = flowdesk_api.bound_org());
CREATE POLICY jobs_tenant ON flowdesk_knowledge.durable_jobs TO flowdesk_runtime
    USING (org_id = flowdesk_api.bound_org());
CREATE POLICY jobs_worker ON flowdesk_knowledge.durable_jobs TO flowdesk_job_writer USING (true);
CREATE POLICY jobs_dispatch ON flowdesk_knowledge.durable_jobs TO flowdesk_job_dispatch USING (true);
GRANT SELECT, UPDATE (state,phase,attempts,generation,lease_until,last_claimed_at,
    due_at,next_publish_at,failure_code,terminal_receipt,updated_at)
    ON flowdesk_knowledge.durable_jobs TO flowdesk_job_writer;
GRANT SELECT (org_id,id,state,due_at,next_publish_at,lease_until,deadline_at,attempts,max_attempts),
    UPDATE (next_publish_at,publication_attempts,updated_at), SELECT (publication_attempts)
    ON flowdesk_knowledge.durable_jobs TO flowdesk_job_dispatch;
GRANT SELECT, UPDATE (processing_state,processed_at)
    ON flowdesk_knowledge.knowledge_document_versions TO flowdesk_job_writer;
GRANT INSERT,SELECT (ordinal,source_start,source_end,checksum,embedding)
    ON flowdesk_knowledge.knowledge_chunks TO flowdesk_job_writer;

SET LOCAL ROLE flowdesk_job_writer;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

CREATE FUNCTION flowdesk_knowledge.fail_job(p_id uuid,p_generation integer,p_code text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE job flowdesk_knowledge.durable_jobs;
DECLARE now_at timestamptz;
DECLARE why text := p_code;
DECLARE prior_org text := current_setting('flowdesk.org_id',true);
BEGIN
    SELECT * INTO job FROM flowdesk_knowledge.durable_jobs WHERE id=p_id FOR UPDATE;
    now_at := clock_timestamp();
    IF NOT FOUND OR job.state NOT IN ('pending','leased') THEN RETURN false; END IF;
    IF p_generation IS NULL THEN
        IF job.state='leased' AND job.lease_until>now_at THEN RETURN false; END IF;
        IF job.deadline_at>now_at AND job.attempts<job.max_attempts THEN RETURN false; END IF;
        why := CASE WHEN job.deadline_at<=now_at THEN 'deadline' ELSE 'interrupted' END;
    ELSIF job.state<>'leased' OR job.generation<>p_generation OR job.lease_until<=now_at
          OR job.deadline_at<=now_at OR p_code IS NULL OR p_code NOT IN (
              'storage_unavailable','source_integrity','invalid_blob_key','invalid_utf8','invalid_text',
              'empty_source','source_too_large','incompatible_profile','invalid_chunk','invalid_contract'
          ) THEN
        RETURN false;
    ELSIF p_code='storage_unavailable' AND job.attempts<job.max_attempts THEN
        UPDATE flowdesk_knowledge.durable_jobs SET state='pending',phase='retry',lease_until=NULL,
            failure_code=p_code, due_at=now_at+make_interval(secs=>job.attempts*2),
            next_publish_at=now_at+make_interval(secs=>job.attempts*2),updated_at=now_at WHERE id=p_id;
        RETURN true;
    END IF;
    PERFORM set_config('flowdesk.org_id',job.org_id::text,true);
    UPDATE flowdesk_knowledge.knowledge_document_versions
        SET processing_state='failed',processed_at=now_at
        WHERE (org_id,id)=(job.org_id,job.version_id) AND processing_state='pending';
    IF NOT FOUND THEN RAISE EXCEPTION 'inconsistent failed knowledge version'; END IF;
    UPDATE flowdesk_knowledge.durable_jobs SET state='dead',phase='finished',lease_until=NULL,
        failure_code=why,updated_at=now_at,terminal_receipt=jsonb_build_object(
            'job_id',id,'version_id',version_id,'generation',generation,'state','dead','reason',why
        ) WHERE id=p_id;
    PERFORM set_config('flowdesk.org_id',coalesce(prior_org,''),true);
    RETURN true;
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.fail_job(uuid,integer,text)
    TO flowdesk_worker,flowdesk_job_dispatch;

CREATE FUNCTION flowdesk_knowledge.claim_job(p_id uuid)
RETURNS TABLE (org_id uuid,version_id uuid,generation integer,attempt integer,lease_until timestamptz,
               blob_key text,source_checksum text,source_bytes integer,mime_type text,
               parser_revision text,embedding_profile text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job flowdesk_knowledge.durable_jobs;
DECLARE now_at timestamptz;
DECLARE prior_org text := current_setting('flowdesk.org_id',true);
BEGIN
    SELECT j.* INTO job FROM flowdesk_knowledge.durable_jobs j WHERE j.id=p_id FOR UPDATE;
    now_at := clock_timestamp();
    IF NOT FOUND OR job.kind<>'knowledge_txt' OR job.payload_version<>1
       OR job.state NOT IN ('pending','leased') OR job.due_at>now_at
       OR (job.state='leased' AND job.lease_until>now_at) THEN RETURN; END IF;
    IF job.deadline_at<=now_at OR job.attempts>=job.max_attempts THEN
        PERFORM flowdesk_knowledge.fail_job(p_id,NULL,NULL);
        RETURN;
    END IF;
    UPDATE flowdesk_knowledge.durable_jobs j SET state='leased',phase='processing',
        attempts=j.attempts+1,generation=j.generation+1,
        lease_until=least(job.deadline_at,now_at+interval '12 seconds'),
        last_claimed_at=now_at,updated_at=now_at
        WHERE j.id=p_id RETURNING j.* INTO job;
    PERFORM set_config('flowdesk.org_id',job.org_id::text,true);
    RETURN QUERY SELECT job.org_id,job.version_id,job.generation,job.attempts,job.lease_until,
        v.blob_key,v.source_checksum,v.source_bytes,v.mime_type,v.parser_revision,v.embedding_profile
        FROM flowdesk_knowledge.knowledge_document_versions v
        WHERE (v.org_id,v.id)=(job.org_id,job.version_id) AND v.processing_state='pending'
              AND v.publication_state='unpublished';
    IF NOT FOUND THEN RAISE EXCEPTION 'inconsistent claimed knowledge version'; END IF;
    PERFORM set_config('flowdesk.org_id',coalesce(prior_org,''),true);
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.claim_job(uuid) TO flowdesk_worker;

CREATE FUNCTION flowdesk_knowledge.finish_job(p_id uuid,p_generation integer,p_chunks jsonb)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE job flowdesk_knowledge.durable_jobs;
DECLARE version flowdesk_knowledge.knowledge_document_versions;
DECLARE now_at timestamptz;
DECLARE count_chunks integer;
DECLARE output_digest text;
DECLARE prior_org text := current_setting('flowdesk.org_id',true);
BEGIN
    SELECT * INTO job FROM flowdesk_knowledge.durable_jobs WHERE id=p_id FOR UPDATE;
    now_at := clock_timestamp();
    IF NOT FOUND OR job.state<>'leased' OR job.generation IS DISTINCT FROM p_generation
       OR job.lease_until<=now_at OR job.deadline_at<=now_at THEN RETURN false; END IF;
    IF p_chunks IS NULL OR jsonb_typeof(p_chunks)<>'array'
       OR jsonb_array_length(p_chunks) NOT BETWEEN 1 AND 4096
       OR octet_length(p_chunks::text)>3000000 THEN RAISE EXCEPTION 'invalid chunk batch'; END IF;
    PERFORM set_config('flowdesk.org_id',job.org_id::text,true);
    SELECT * INTO STRICT version FROM flowdesk_knowledge.knowledge_document_versions
      WHERE (org_id,id)=(job.org_id,job.version_id) AND processing_state='pending'
            AND publication_state='unpublished' FOR UPDATE;
    WITH saved AS (
        INSERT INTO flowdesk_knowledge.knowledge_chunks
            (org_id,version_id,ordinal,source_start,source_end,source_heading,content,checksum,parser_revision,embedding_profile,embedding)
        SELECT job.org_id,job.version_id,(row.ordinality-1)::integer,
            (row.value->>'source_start')::integer,(row.value->>'source_end')::integer,
            row.value->>'source_heading',row.value->>'content',
            row.value->>'checksum',version.parser_revision,version.embedding_profile,
            (row.value->>'embedding')::extensions.vector(16)
        FROM jsonb_array_elements(p_chunks) WITH ORDINALITY AS row(value,ordinality)
        RETURNING ordinal,source_start,source_end,checksum,embedding
    )
    SELECT count(*)::integer,encode(sha256(convert_to(string_agg(
        concat_ws(':',ordinal,source_start,source_end,checksum,embedding::text),',' ORDER BY ordinal
    ),'UTF8')),'hex') INTO count_chunks,output_digest FROM saved;
    UPDATE flowdesk_knowledge.knowledge_document_versions SET processing_state='staged',processed_at=now_at
        WHERE (org_id,id)=(job.org_id,job.version_id);
    IF clock_timestamp() >= least(job.lease_until,job.deadline_at) THEN
        RAISE EXCEPTION 'knowledge lease expired during completion' USING ERRCODE='40001';
    END IF;
    UPDATE flowdesk_knowledge.durable_jobs SET state='complete',phase='finished',lease_until=NULL,
        failure_code=NULL,updated_at=clock_timestamp(),terminal_receipt=jsonb_build_object(
            'job_id',id,'version_id',version_id,'generation',generation,'state','complete',
            'profile',version.embedding_profile,'source_checksum',version.source_checksum,
            'chunk_count',count_chunks,'output_digest',output_digest
        ) WHERE id=p_id;
    PERFORM set_config('flowdesk.org_id',coalesce(prior_org,''),true);
    RETURN true;
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.finish_job(uuid,integer,jsonb) TO flowdesk_worker;

SET LOCAL ROLE flowdesk_job_dispatch;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

CREATE FUNCTION flowdesk_knowledge.publish_due()
RETURNS SETOF uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job record;
DECLARE now_at timestamptz := clock_timestamp();
BEGIN
    FOR job IN
        SELECT j.id,j.deadline_at,j.attempts,j.max_attempts FROM flowdesk_knowledge.durable_jobs j
        WHERE (j.state='pending' AND j.due_at<=now_at AND j.next_publish_at<=now_at)
           OR (j.state='leased' AND j.lease_until<=now_at AND j.next_publish_at<=now_at)
        ORDER BY j.next_publish_at,j.id FOR UPDATE SKIP LOCKED LIMIT 16
    LOOP
        IF job.deadline_at<=now_at OR job.attempts>=job.max_attempts THEN
            PERFORM flowdesk_knowledge.fail_job(job.id,NULL,NULL);
        ELSE
            UPDATE flowdesk_knowledge.durable_jobs SET next_publish_at=now_at+interval '4 seconds',
                publication_attempts=publication_attempts+1,updated_at=now_at WHERE id=job.id;
            RETURN NEXT job.id;
        END IF;
    END LOOP;
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.publish_due() TO flowdesk_scheduler;
SET LOCAL ROLE flowdesk_schema_owner;
REVOKE CREATE ON SCHEMA flowdesk_knowledge FROM flowdesk_job_writer,flowdesk_job_dispatch;
