ALTER TABLE flowdesk_knowledge.knowledge_documents
    ADD COLUMN withdrawn_at timestamptz,
    ADD COLUMN withdrawn_by uuid,
    ADD FOREIGN KEY (org_id,withdrawn_by) REFERENCES flowdesk_identity_data.organization_memberships(org_id,id),
    ADD CHECK ((withdrawn_at IS NULL) = (withdrawn_by IS NULL));

ALTER TABLE flowdesk_knowledge.knowledge_document_versions
    DROP CONSTRAINT knowledge_document_versions_mime_type_check,
    DROP CONSTRAINT knowledge_document_versions_source_bytes_check,
    DROP CONSTRAINT knowledge_document_versions_parser_revision_check,
    ADD COLUMN source_name text,
    ADD COLUMN uploaded_by uuid,
    ADD COLUMN chunk_revision text NOT NULL DEFAULT 'paragraph-512-v1',
    ADD COLUMN published_at timestamptz,
    ADD COLUMN published_by uuid,
    ADD COLUMN withdrawn_at timestamptz,
    ADD COLUMN withdrawn_by uuid,
    ADD FOREIGN KEY (org_id,uploaded_by) REFERENCES flowdesk_identity_data.organization_memberships(org_id,id),
    ADD FOREIGN KEY (org_id,published_by) REFERENCES flowdesk_identity_data.organization_memberships(org_id,id),
    ADD FOREIGN KEY (org_id,withdrawn_by) REFERENCES flowdesk_identity_data.organization_memberships(org_id,id),
    ADD CHECK (source_bytes BETWEEN 1 AND 10485760),
    ADD CHECK (source_name IS NULL OR char_length(source_name) BETWEEN 1 AND 160),
    ADD CHECK ((published_at IS NULL) = (published_by IS NULL)),
    ADD CHECK ((withdrawn_at IS NULL) = (withdrawn_by IS NULL)),
    ADD CONSTRAINT version_source_profile CHECK (
        (parser_revision='txt-lf-v1' AND mime_type='text/plain' AND source_bytes<=65536
         AND chunk_revision='paragraph-512-v1' AND uploaded_by IS NULL AND source_name IS NULL)
        OR
        (chunk_revision='structure-400-60-v1' AND uploaded_by IS NOT NULL AND source_name IS NOT NULL
         AND (mime_type,parser_revision) IN (('text/plain','txt-lf-v2'),
                ('text/markdown','markdown-struct-v1'),('application/pdf','pdf-pypdf-7.2.0-v1')))
    );

-- PostgreSQL gave the original table-level lifecycle check an implicit name.
DO $$ DECLARE old_name text; BEGIN
    SELECT conname INTO STRICT old_name FROM pg_constraint
    WHERE conrelid='flowdesk_knowledge.knowledge_document_versions'::regclass
      AND contype='c' AND array_length(conkey,1)=2
      AND pg_get_expr(conbin,conrelid) ~ 'publication_state';
    EXECUTE 'ALTER TABLE flowdesk_knowledge.knowledge_document_versions DROP CONSTRAINT ' || quote_ident(old_name);
END $$;
ALTER TABLE flowdesk_knowledge.knowledge_document_versions
    ADD CONSTRAINT version_publication_requires_staged CHECK (
        publication_state IN ('unpublished','withdrawn') OR processing_state='staged'
    );

ALTER TABLE flowdesk_knowledge.knowledge_chunks
    DROP CONSTRAINT knowledge_chunks_check,
    DROP CONSTRAINT knowledge_chunks_check1,
    DROP CONSTRAINT knowledge_chunks_parser_revision_check,
    ADD COLUMN source_page smallint,
    ADD COLUMN chunk_revision text NOT NULL DEFAULT 'paragraph-512-v1',
    ADD CHECK (source_end > source_start AND source_end <= 1000000),
    ADD CHECK (char_length(content)=source_end-source_start AND char_length(content)<=2400),
    ADD CHECK (extensions.vector_norm(embedding) BETWEEN 0.999 AND 1.001),
    ADD CONSTRAINT chunk_source_profile CHECK (
        (parser_revision='txt-lf-v1' AND chunk_revision='paragraph-512-v1' AND source_page IS NULL
         AND char_length(content)<=512 AND source_end<=65536)
        OR
        (chunk_revision='structure-400-60-v1' AND
            ((parser_revision IN ('txt-lf-v2','markdown-struct-v1') AND source_page IS NULL)
             OR (parser_revision='pdf-pypdf-7.2.0-v1' AND source_page IS NOT NULL
                 AND source_page BETWEEN 1 AND 100)))
    );

ALTER TABLE flowdesk_knowledge.durable_jobs
    DROP CONSTRAINT durable_jobs_kind_check,
    DROP CONSTRAINT durable_jobs_payload_version_check,
    DROP CONSTRAINT durable_jobs_failure_code_check,
    ADD COLUMN request_checksum text,
    ADD CONSTRAINT job_payload CHECK (
        (kind='knowledge_txt' AND payload_version=1 AND request_checksum IS NULL)
        OR (kind='knowledge_ingest' AND payload_version=2 AND request_checksum IS NOT NULL
            AND request_checksum ~ '^[0-9a-f]{64}$')
    ),
    ADD CHECK (failure_code IN ('storage_unavailable','source_integrity','source_missing',
        'invalid_blob_key','invalid_utf8','invalid_text','empty_source','source_too_large',
        'incompatible_profile','invalid_chunk','invalid_contract','interrupted','deadline',
        'tenant_ineligible','document_withdrawn','pdf_malformed','pdf_unsupported','pdf_encrypted',
        'pdf_active_content','pdf_page_limit','parser_output_limit','parser_resource_limit',
        'parser_timeout','parser_unavailable')),
    ADD UNIQUE (org_id,version_id);
CREATE INDEX knowledge_jobs_org_state ON flowdesk_knowledge.durable_jobs(org_id,state,lease_until);

GRANT USAGE ON SCHEMA flowdesk_identity_data TO flowdesk_job_writer;
GRANT SELECT (id,status) ON flowdesk_identity_data.organizations TO flowdesk_job_writer;
CREATE POLICY documents_worker ON flowdesk_knowledge.knowledge_documents
    FOR SELECT TO flowdesk_job_writer USING (org_id=flowdesk_api.bound_org());
GRANT SELECT (id,org_id,state) ON flowdesk_knowledge.knowledge_documents TO flowdesk_job_writer;
GRANT SELECT (source_page,source_heading,chunk_revision) ON flowdesk_knowledge.knowledge_chunks
    TO flowdesk_job_writer;
GRANT CREATE ON SCHEMA flowdesk_knowledge TO flowdesk_job_writer;

GRANT USAGE,CREATE ON SCHEMA flowdesk_knowledge TO flowdesk_knowledge_http;
GRANT USAGE ON SCHEMA flowdesk_api,flowdesk_support TO flowdesk_knowledge_http;
GRANT EXECUTE ON FUNCTION flowdesk_api.bound_org() TO flowdesk_knowledge_http;
SET LOCAL ROLE flowdesk_identity;
GRANT EXECUTE ON FUNCTION flowdesk_api.staff_orgs(bytea,text),
    flowdesk_support.lock_actor(bytea,uuid,text) TO flowdesk_knowledge_http;
SET LOCAL ROLE flowdesk_schema_owner;

CREATE POLICY documents_staff ON flowdesk_knowledge.knowledge_documents TO flowdesk_knowledge_http
    USING (org_id=flowdesk_api.bound_org());
CREATE POLICY versions_staff ON flowdesk_knowledge.knowledge_document_versions TO flowdesk_knowledge_http
    USING (org_id=flowdesk_api.bound_org());
CREATE POLICY chunks_staff ON flowdesk_knowledge.knowledge_chunks FOR SELECT TO flowdesk_knowledge_http
    USING (org_id=flowdesk_api.bound_org());
CREATE POLICY jobs_staff ON flowdesk_knowledge.durable_jobs TO flowdesk_knowledge_http
    USING (org_id=flowdesk_api.bound_org());

GRANT SELECT, INSERT (org_id,id,uploader_id,title,policy_scope),
    UPDATE (state,updated_at,withdrawn_at,withdrawn_by)
    ON flowdesk_knowledge.knowledge_documents TO flowdesk_knowledge_http;
GRANT SELECT (org_id,id,document_id,version_number,mime_type,source_checksum,source_bytes,
        source_name,locale,effective_from,effective_until,parser_revision,chunk_revision,
        embedding_profile,created_at,processed_at,processing_state,publication_state,
        uploaded_by,published_at,published_by,withdrawn_at,withdrawn_by),
    INSERT (org_id,id,document_id,version_number,mime_type,source_checksum,blob_key,source_bytes,
        source_name,locale,effective_from,effective_until,parser_revision,chunk_revision,embedding_profile,uploaded_by),
    UPDATE (publication_state,published_at,published_by,withdrawn_at,withdrawn_by)
    ON flowdesk_knowledge.knowledge_document_versions TO flowdesk_knowledge_http;
GRANT SELECT (org_id,id,version_id,ordinal,source_start,source_end,source_heading,source_page,
        content,checksum,parser_revision,chunk_revision,embedding_profile,embedding)
    ON flowdesk_knowledge.knowledge_chunks TO flowdesk_knowledge_http;
GRANT SELECT (org_id,id,version_id,kind,operation_key,request_checksum,state,phase,
        attempts,max_attempts,generation,failure_code,terminal_receipt,due_at,created_at,updated_at),
    INSERT (org_id,id,version_id,kind,payload_version,operation_key,request_checksum,max_attempts,deadline_at)
    ON flowdesk_knowledge.durable_jobs TO flowdesk_knowledge_http;

SET LOCAL ROLE flowdesk_knowledge_http;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

CREATE FUNCTION flowdesk_knowledge.staff_actor(p_digest bytea,p_slug text,p_write boolean)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid := flowdesk_api.bound_org();
DECLARE actor uuid;
BEGIN
    IF tenant IS NULL THEN RETURN NULL; END IF;
    IF p_write THEN
        SELECT a.member_id INTO actor FROM flowdesk_support.lock_actor(p_digest,tenant,p_slug) a
        WHERE a.role='administrator';
    ELSE
        SELECT a.member_id INTO actor FROM flowdesk_api.staff_orgs(p_digest,p_slug) a
        WHERE a.org_id=tenant AND a.role='administrator';
    END IF;
    RETURN actor;
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.staff_actor(bytea,text,boolean) TO flowdesk_runtime;

CREATE FUNCTION flowdesk_knowledge.prepare_upload(
    p_digest bytea,p_slug text,p_document uuid,p_key uuid,p_hash text,p_meta jsonb,p_limits integer[]
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid := flowdesk_api.bound_org();
DECLARE actor uuid := flowdesk_knowledge.staff_actor(p_digest,p_slug,true);
DECLARE prior record;
DECLARE target record;
DECLARE count_versions integer;
DECLARE used_bytes bigint;
BEGIN
    IF actor IS NULL THEN RETURN jsonb_build_object('result','denied'); END IF;
    -- lock_actor owns the organization fence until commit. This shared lock protects source
    -- finalization against an operator maintenance transaction.
    PERFORM pg_advisory_xact_lock_shared(647492602);
    SELECT j.id,j.version_id,j.request_checksum,v.document_id INTO prior
    FROM flowdesk_knowledge.durable_jobs j JOIN flowdesk_knowledge.knowledge_document_versions v
      ON (v.org_id,v.id)=(j.org_id,j.version_id)
    WHERE j.org_id=tenant AND j.kind='knowledge_ingest' AND j.operation_key=p_key;
    IF FOUND THEN
        IF prior.request_checksum IS DISTINCT FROM p_hash THEN
            RETURN jsonb_build_object('result','conflict');
        END IF;
        RETURN jsonb_build_object('result','replay','job_id',prior.id,
            'version_id',prior.version_id,'document_id',prior.document_id);
    END IF;
    IF p_document IS NOT NULL THEN
        SELECT d.state,d.title,d.policy_scope INTO target FROM flowdesk_knowledge.knowledge_documents d
        WHERE (d.org_id,d.id)=(tenant,p_document);
        IF NOT FOUND THEN RETURN jsonb_build_object('result','missing'); END IF;
        IF target.state<>'active' OR (target.title,target.policy_scope) IS DISTINCT FROM
            (p_meta->>'title',p_meta->>'scope')
        THEN RETURN jsonb_build_object('result','conflict'); END IF;
    END IF;
    IF (p_limits[1] BETWEEN 1 AND 16 AND p_limits[2] BETWEEN 1 AND 512
        AND p_limits[3] BETWEEN 1 AND 536870912 AND p_limits[4] BETWEEN 1 AND 3
        AND p_limits[5] BETWEEN 15 AND 300) IS NOT TRUE
    THEN RAISE EXCEPTION 'invalid knowledge admission configuration'; END IF;
    SELECT count(*),coalesce(sum(v.source_bytes),0) INTO count_versions,used_bytes
    FROM flowdesk_knowledge.knowledge_document_versions v WHERE v.org_id=tenant;
    IF count_versions>=p_limits[2] OR used_bytes+(p_meta->>'source_bytes')::integer>p_limits[3]
        OR (SELECT count(*) FROM flowdesk_knowledge.durable_jobs j
            WHERE j.org_id=tenant AND j.state IN ('pending','leased'))>=p_limits[1]
    THEN RETURN jsonb_build_object('result','quota'); END IF;
    RETURN jsonb_build_object('result','new','actor',actor);
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.prepare_upload(bytea,text,uuid,uuid,text,jsonb,integer[])
    TO flowdesk_runtime;

CREATE FUNCTION flowdesk_knowledge.accept_upload(
    p_digest bytea,p_slug text,p_document uuid,p_key uuid,p_hash text,p_meta jsonb,
    p_limits integer[],p_blob text,p_checksum text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid := flowdesk_api.bound_org();
DECLARE check_result jsonb;
DECLARE actor uuid;
DECLARE document_id uuid := coalesce(p_document,gen_random_uuid());
DECLARE version_id uuid := gen_random_uuid();
DECLARE job_id uuid := gen_random_uuid();
DECLARE number integer := 1;
BEGIN
    check_result := flowdesk_knowledge.prepare_upload(p_digest,p_slug,p_document,p_key,p_hash,p_meta,p_limits);
    IF check_result->>'result'<>'new' THEN RETURN check_result; END IF;
    actor := (check_result->>'actor')::uuid;
    IF p_document IS NULL THEN
        INSERT INTO flowdesk_knowledge.knowledge_documents(org_id,id,uploader_id,title,policy_scope)
        VALUES (tenant,document_id,actor,p_meta->>'title',p_meta->>'scope');
    ELSE
        SELECT coalesce(max(v.version_number),0)+1 INTO number
        FROM flowdesk_knowledge.knowledge_document_versions v
        WHERE (v.org_id,v.document_id)=(tenant,p_document);
    END IF;
    INSERT INTO flowdesk_knowledge.knowledge_document_versions(
        org_id,id,document_id,version_number,mime_type,source_checksum,blob_key,source_bytes,
        source_name,locale,effective_from,effective_until,parser_revision,chunk_revision,
        embedding_profile,uploaded_by
    ) VALUES (
        tenant,version_id,document_id,number,p_meta->>'mime',p_checksum,p_blob,
        (p_meta->>'source_bytes')::integer,p_meta->>'filename',p_meta->>'locale',
        (p_meta->>'effective_from')::timestamptz,(p_meta->>'effective_until')::timestamptz,
        p_meta->>'parser','structure-400-60-v1','offline-sha256-unit-v1',actor
    );
    INSERT INTO flowdesk_knowledge.durable_jobs(
        org_id,id,version_id,kind,payload_version,operation_key,request_checksum,max_attempts,deadline_at
    ) VALUES (tenant,job_id,version_id,'knowledge_ingest',2,p_key,p_hash,p_limits[4],
        clock_timestamp()+make_interval(secs=>p_limits[5]));
    RETURN jsonb_build_object('result','accepted','document_id',document_id,'version_id',version_id,'job_id',job_id);
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.accept_upload(bytea,text,uuid,uuid,text,jsonb,integer[],text,text)
    TO flowdesk_runtime;

CREATE FUNCTION flowdesk_knowledge.read_inventory(
    p_digest bytea,p_slug text,p_view text,p_document uuid,p_id uuid,p_after uuid,p_limit integer
) RETURNS SETOF jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid := flowdesk_api.bound_org();
BEGIN
    IF flowdesk_knowledge.staff_actor(p_digest,p_slug,false) IS NULL
       OR (p_limit BETWEEN 1 AND 51) IS NOT TRUE THEN RETURN; END IF;
    IF p_view='documents' THEN
        RETURN QUERY SELECT to_jsonb(d)-'org_id' FROM flowdesk_knowledge.knowledge_documents d
        WHERE d.org_id=tenant AND (p_id IS NULL OR d.id=p_id)
            AND (p_after IS NULL OR d.id>p_after) ORDER BY d.id LIMIT p_limit;
    ELSIF p_view='versions' THEN
        RETURN QUERY SELECT to_jsonb(v) FROM (
            SELECT mv.id,mv.document_id,mv.version_number,mv.mime_type,mv.source_name,mv.source_bytes,
                mv.source_checksum,mv.locale,mv.effective_from,mv.effective_until,mv.processing_state,
                mv.publication_state,mv.parser_revision,mv.chunk_revision,mv.embedding_profile,
                mv.created_at,mv.processed_at,mv.published_at,mv.published_by,mv.withdrawn_at,mv.withdrawn_by
            FROM flowdesk_knowledge.knowledge_document_versions mv
            WHERE (mv.org_id,mv.document_id)=(tenant,p_document) AND (p_id IS NULL OR mv.id=p_id)
              AND (p_after IS NULL OR mv.id>p_after) ORDER BY mv.id LIMIT p_limit
        ) v;
    ELSIF p_view='chunks' THEN
        RETURN QUERY SELECT to_jsonb(c) FROM (
            SELECT mc.id,mc.ordinal,mc.source_start,mc.source_end,mc.source_heading,mc.source_page,
                mc.content,mc.checksum
            FROM flowdesk_knowledge.knowledge_chunks mc
            JOIN flowdesk_knowledge.knowledge_document_versions v ON (v.org_id,v.id)=(mc.org_id,mc.version_id)
            WHERE (v.org_id,v.document_id,v.id)=(tenant,p_document,p_id)
              AND v.processing_state='staged' AND (p_after IS NULL OR mc.id>p_after)
            ORDER BY mc.id LIMIT p_limit
        ) c;
    ELSIF p_view='job' THEN
        RETURN QUERY SELECT to_jsonb(j) FROM (
            SELECT dj.id,dj.version_id,v.document_id,dj.state,dj.phase,dj.attempts,dj.max_attempts,
                dj.failure_code,dj.created_at,dj.updated_at,
                CASE WHEN dj.state='pending' THEN dj.due_at END AS next_eligible_at,
                CASE WHEN dj.state='complete' THEN jsonb_build_object(
                    'chunk_count',dj.terminal_receipt->'chunk_count',
                    'output_digest',dj.terminal_receipt->'output_digest',
                    'normalized_checksum',dj.terminal_receipt->'normalized_checksum',
                    'normalized_chars',dj.terminal_receipt->'normalized_chars'
                ) END AS completion
            FROM flowdesk_knowledge.durable_jobs dj
            JOIN flowdesk_knowledge.knowledge_document_versions v ON (v.org_id,v.id)=(dj.org_id,dj.version_id)
            WHERE (dj.org_id,dj.id)=(tenant,p_id)
        ) j;
    END IF;
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.read_inventory(bytea,text,text,uuid,uuid,uuid,integer)
    TO flowdesk_runtime;

CREATE FUNCTION flowdesk_knowledge.change_publication(p_digest bytea,p_slug text,p_document uuid,p_version uuid)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid := flowdesk_api.bound_org();
DECLARE actor uuid := flowdesk_knowledge.staff_actor(p_digest,p_slug,true);
DECLARE status text;
DECLARE version record;
DECLARE receipt jsonb;
DECLARE chunk_count bigint;
DECLARE manifest text;
DECLARE now_at timestamptz;
BEGIN
    IF actor IS NULL THEN RETURN 'denied'; END IF;
    SELECT d.state INTO status FROM flowdesk_knowledge.knowledge_documents d
    WHERE (d.org_id,d.id)=(tenant,p_document) FOR UPDATE;
    IF NOT FOUND THEN RETURN 'missing'; END IF;
    now_at := clock_timestamp();
    IF p_version IS NULL THEN
        IF status='withdrawn' THEN RETURN 'ok'; END IF;
        UPDATE flowdesk_knowledge.knowledge_documents
          SET state='withdrawn',withdrawn_at=now_at,withdrawn_by=actor,updated_at=now_at
          WHERE (org_id,id)=(tenant,p_document);
        UPDATE flowdesk_knowledge.knowledge_document_versions
          SET publication_state='withdrawn',withdrawn_at=now_at,withdrawn_by=actor
          WHERE (org_id,document_id)=(tenant,p_document);
        RETURN 'ok';
    END IF;
    SELECT v.processing_state,v.publication_state,v.effective_from,v.effective_until,
        v.embedding_profile,v.source_checksum,v.parser_revision,v.chunk_revision
    INTO version FROM flowdesk_knowledge.knowledge_document_versions v
    WHERE (v.org_id,v.document_id,v.id)=(tenant,p_document,p_version);
    IF NOT FOUND THEN RETURN 'missing'; END IF;
    IF status<>'active' OR version.processing_state<>'staged'
       OR version.publication_state NOT IN ('unpublished','current')
       OR version.effective_from>now_at OR version.effective_until<=now_at
    THEN RETURN 'conflict'; END IF;
    SELECT j.terminal_receipt INTO receipt FROM flowdesk_knowledge.durable_jobs j
    WHERE (j.org_id,j.version_id)=(tenant,p_version) AND j.state='complete'
      AND j.terminal_receipt->>'job_id'=j.id::text AND j.terminal_receipt->>'version_id'=p_version::text
      AND j.terminal_receipt->>'generation'=j.generation::text AND j.terminal_receipt->>'state'='complete';
    IF receipt IS NULL OR receipt->>'profile' IS DISTINCT FROM version.embedding_profile
        OR receipt->>'source_checksum' IS DISTINCT FROM version.source_checksum THEN RETURN 'conflict'; END IF;
    IF version.parser_revision<>'txt-lf-v1' AND (
        receipt->>'chunk_revision' IS DISTINCT FROM version.chunk_revision
        OR (receipt->>'normalized_checksum' ~ '^[0-9a-f]{64}$') IS NOT TRUE
        OR ((receipt->>'normalized_chars')::integer BETWEEN 1 AND 1000000) IS NOT TRUE
    ) THEN RETURN 'conflict'; END IF;
    SELECT count(*),encode(sha256(convert_to(string_agg(
        concat_ws(':',c.ordinal,c.source_start,c.source_end,c.checksum,c.embedding::text) ||
        CASE WHEN version.parser_revision='txt-lf-v1' THEN '' ELSE
            ':' || jsonb_build_array(c.source_page,c.source_heading,c.chunk_revision)::text END,
        ',' ORDER BY c.ordinal),'UTF8')),'hex') INTO chunk_count,manifest
    FROM flowdesk_knowledge.knowledge_chunks c WHERE (c.org_id,c.version_id)=(tenant,p_version)
        AND (c.parser_revision,c.chunk_revision,c.embedding_profile)=
            (version.parser_revision,version.chunk_revision,version.embedding_profile);
    IF chunk_count=0 OR receipt->>'chunk_count' IS DISTINCT FROM chunk_count::text
       OR receipt->>'output_digest' IS DISTINCT FROM manifest
       OR chunk_count<>(SELECT count(*) FROM flowdesk_knowledge.knowledge_chunks c
           WHERE (c.org_id,c.version_id)=(tenant,p_version))
    THEN RETURN 'conflict'; END IF;
    IF version.publication_state='current' THEN RETURN 'ok'; END IF;
    UPDATE flowdesk_knowledge.knowledge_document_versions SET publication_state='superseded'
      WHERE (org_id,document_id)=(tenant,p_document) AND publication_state='current';
    UPDATE flowdesk_knowledge.knowledge_document_versions
      SET publication_state='current',published_at=now_at,published_by=actor
      WHERE (org_id,id)=(tenant,p_version);
    UPDATE flowdesk_knowledge.knowledge_documents SET updated_at=now_at WHERE (org_id,id)=(tenant,p_document);
    RETURN 'ok';
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.change_publication(bytea,text,uuid,uuid) TO flowdesk_runtime;

SET LOCAL ROLE flowdesk_schema_owner;
REVOKE CREATE ON SCHEMA flowdesk_knowledge FROM flowdesk_knowledge_http;

SET LOCAL ROLE flowdesk_job_writer;

CREATE FUNCTION flowdesk_knowledge.processing_denial(p_org uuid,p_version uuid)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM flowdesk_identity_data.organizations o
                   WHERE o.id=p_org AND o.status='active') THEN RETURN 'tenant_ineligible'; END IF;
    IF NOT EXISTS (
        SELECT FROM flowdesk_knowledge.knowledge_document_versions v
        JOIN flowdesk_knowledge.knowledge_documents d ON (d.org_id,d.id)=(v.org_id,v.document_id)
        WHERE (v.org_id,v.id)=(p_org,p_version) AND d.state='active'
            AND v.processing_state='pending' AND v.publication_state='unpublished'
    ) THEN RETURN 'document_withdrawn'; END IF;
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION flowdesk_knowledge.fail_job(p_id uuid,p_generation integer,p_code text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
              'storage_unavailable','source_integrity','source_missing','invalid_blob_key',
              'invalid_utf8','invalid_text','empty_source','source_too_large','incompatible_profile',
              'invalid_chunk','invalid_contract','tenant_ineligible','document_withdrawn',
              'pdf_malformed','pdf_unsupported','pdf_encrypted','pdf_active_content','pdf_page_limit',
              'parser_output_limit','parser_resource_limit','parser_timeout','parser_unavailable'
          ) THEN
        RETURN false;
    ELSIF p_code IN ('storage_unavailable','parser_unavailable') AND job.attempts<job.max_attempts THEN
        UPDATE flowdesk_knowledge.durable_jobs SET state='pending',phase='retry',lease_until=NULL,
            failure_code=p_code, due_at=now_at+make_interval(secs=>job.attempts*2),
            next_publish_at=now_at+make_interval(secs=>job.attempts*2),updated_at=now_at WHERE id=p_id;
        RETURN true;
    END IF;
    PERFORM set_config('flowdesk.org_id',job.org_id::text,true);
    UPDATE flowdesk_knowledge.knowledge_document_versions SET processing_state='failed',processed_at=now_at
        WHERE (org_id,id)=(job.org_id,job.version_id) AND processing_state='pending';
    IF NOT FOUND THEN RAISE EXCEPTION 'inconsistent failed knowledge version'; END IF;
    UPDATE flowdesk_knowledge.durable_jobs SET state='dead',phase='finished',lease_until=NULL,
        failure_code=why,updated_at=now_at,terminal_receipt=jsonb_build_object(
            'job_id',id,'version_id',version_id,'generation',generation,'state','dead','reason',why
        ) WHERE id=p_id;
    PERFORM set_config('flowdesk.org_id',coalesce(prior_org,''),true);
    RETURN true;
END $$;

CREATE OR REPLACE FUNCTION flowdesk_knowledge.claim_job(p_id uuid)
RETURNS TABLE (org_id uuid,version_id uuid,generation integer,attempt integer,lease_until timestamptz,
               blob_key text,source_checksum text,source_bytes integer,mime_type text,
               parser_revision text,embedding_profile text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job flowdesk_knowledge.durable_jobs;
DECLARE tenant uuid;
DECLARE now_at timestamptz;
DECLARE denial text;
DECLARE prior_org text := current_setting('flowdesk.org_id',true);
BEGIN
    SELECT j.org_id INTO tenant FROM flowdesk_knowledge.durable_jobs j WHERE j.id=p_id;
    IF tenant IS NULL OR NOT pg_try_advisory_xact_lock(hashtextextended(tenant::text,2048)) THEN RETURN; END IF;
    SELECT j.* INTO job FROM flowdesk_knowledge.durable_jobs j WHERE j.id=p_id FOR UPDATE;
    now_at := clock_timestamp();
    IF NOT FOUND OR job.state NOT IN ('pending','leased') OR job.due_at>now_at
        OR (job.state='leased' AND job.lease_until>now_at) THEN RETURN; END IF;
    IF job.deadline_at<=now_at OR job.attempts>=job.max_attempts THEN
        PERFORM flowdesk_knowledge.fail_job(p_id,NULL,NULL);
        RETURN;
    END IF;
    IF job.payload_version=2 AND EXISTS (
        SELECT FROM flowdesk_knowledge.durable_jobs j WHERE j.org_id=tenant
            AND j.payload_version=2 AND j.state='leased' AND j.lease_until>now_at
    ) THEN RETURN; END IF;
    UPDATE flowdesk_knowledge.durable_jobs j SET state='leased',phase='processing',
        attempts=j.attempts+1,generation=j.generation+1,
        lease_until=least(job.deadline_at,now_at+interval '12 seconds'),
        last_claimed_at=now_at,updated_at=now_at WHERE j.id=p_id RETURNING j.* INTO job;
    PERFORM set_config('flowdesk.org_id',tenant::text,true);
    denial := flowdesk_knowledge.processing_denial(tenant,job.version_id);
    IF denial IS NOT NULL THEN
        PERFORM flowdesk_knowledge.fail_job(p_id,job.generation,denial);
    ELSE
        RETURN QUERY SELECT job.org_id,job.version_id,job.generation,job.attempts,job.lease_until,
            v.blob_key,v.source_checksum,v.source_bytes,v.mime_type,v.parser_revision,v.embedding_profile
        FROM flowdesk_knowledge.knowledge_document_versions v WHERE (v.org_id,v.id)=(tenant,job.version_id);
    END IF;
    PERFORM set_config('flowdesk.org_id',coalesce(prior_org,''),true);
END $$;

CREATE FUNCTION flowdesk_knowledge.renew_job(p_id uuid,p_generation integer)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job flowdesk_knowledge.durable_jobs;
DECLARE now_at timestamptz;
DECLARE cutoff timestamptz;
BEGIN
    SELECT * INTO job FROM flowdesk_knowledge.durable_jobs WHERE id=p_id FOR UPDATE;
    now_at := clock_timestamp();
    cutoff := least(job.deadline_at,job.last_claimed_at+interval '80 seconds');
    IF NOT FOUND OR job.state<>'leased' OR job.payload_version<>2
       OR job.generation IS DISTINCT FROM p_generation OR least(job.lease_until,cutoff)<=now_at
    THEN RETURN false; END IF;
    UPDATE flowdesk_knowledge.durable_jobs
        SET lease_until=least(cutoff,now_at+interval '12 seconds'),updated_at=now_at WHERE id=p_id;
    RETURN true;
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.renew_job(uuid,integer) TO flowdesk_worker;

CREATE OR REPLACE FUNCTION flowdesk_knowledge.finish_job(p_id uuid,p_generation integer,p_chunks jsonb)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job flowdesk_knowledge.durable_jobs;
DECLARE version flowdesk_knowledge.knowledge_document_versions;
DECLARE tenant uuid;
DECLARE now_at timestamptz;
DECLARE denial text;
DECLARE count_chunks integer;
DECLARE output_digest text;
DECLARE manifest jsonb := '{}'::jsonb;
DECLARE batch jsonb;
DECLARE prior_org text := current_setting('flowdesk.org_id',true);
BEGIN
    SELECT j.org_id INTO tenant FROM flowdesk_knowledge.durable_jobs j WHERE j.id=p_id;
    IF tenant IS NULL THEN RETURN false; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(tenant::text,2048));
    SELECT * INTO job FROM flowdesk_knowledge.durable_jobs WHERE id=p_id FOR UPDATE;
    now_at := clock_timestamp();
    IF NOT FOUND OR job.state<>'leased' OR job.generation IS DISTINCT FROM p_generation
       OR job.lease_until<=now_at OR job.deadline_at<=now_at THEN RETURN false; END IF;
    PERFORM set_config('flowdesk.org_id',tenant::text,true);
    denial := flowdesk_knowledge.processing_denial(tenant,job.version_id);
    IF denial IS NOT NULL THEN
        PERFORM flowdesk_knowledge.fail_job(p_id,p_generation,denial);
        PERFORM set_config('flowdesk.org_id',coalesce(prior_org,''),true);
        RETURN false;
    END IF;
    SELECT * INTO STRICT version FROM flowdesk_knowledge.knowledge_document_versions
      WHERE (org_id,id)=(tenant,job.version_id) FOR UPDATE;
    IF job.payload_version=2 THEN
        batch := p_chunks->'chunks';
        IF p_chunks->>'source_checksum' IS DISTINCT FROM version.source_checksum
           OR (p_chunks->>'normalized_checksum' ~ '^[0-9a-f]{64}$') IS NOT TRUE
           OR ((p_chunks->>'normalized_chars')::integer BETWEEN 1 AND 1000000) IS NOT TRUE
        THEN RAISE EXCEPTION 'invalid normalized source manifest'; END IF;
        manifest := jsonb_build_object('normalized_checksum',p_chunks->'normalized_checksum',
            'normalized_chars',p_chunks->'normalized_chars','chunk_revision',version.chunk_revision);
    ELSE
        batch := p_chunks;
    END IF;
    IF batch IS NULL OR jsonb_typeof(batch)<>'array'
       OR jsonb_array_length(batch) NOT BETWEEN 1 AND 4096
       OR octet_length(batch::text)>24000000
    THEN RAISE EXCEPTION 'invalid chunk batch'; END IF;
    IF job.payload_version=2 AND EXISTS (
        SELECT FROM jsonb_array_elements(batch) AS chunk
        WHERE (chunk->>'source_end')::integer>(manifest->>'normalized_chars')::integer
    ) THEN RAISE EXCEPTION 'invalid source offset'; END IF;
    WITH saved AS (
        INSERT INTO flowdesk_knowledge.knowledge_chunks
            (org_id,version_id,ordinal,source_start,source_end,source_heading,source_page,
             content,checksum,parser_revision,chunk_revision,embedding_profile,embedding)
        SELECT tenant,job.version_id,(row.ordinality-1)::integer,
            (row.value->>'source_start')::integer,(row.value->>'source_end')::integer,
            row.value->>'source_heading',(row.value->>'source_page')::smallint,row.value->>'content',
            row.value->>'checksum',version.parser_revision,version.chunk_revision,version.embedding_profile,
            (row.value->>'embedding')::extensions.vector(16)
        FROM jsonb_array_elements(batch) WITH ORDINALITY AS row(value,ordinality)
        RETURNING ordinal,source_start,source_end,checksum,embedding,source_page,source_heading,chunk_revision
    )
    SELECT count(*)::integer,encode(sha256(convert_to(string_agg(
        concat_ws(':',ordinal,source_start,source_end,checksum,embedding::text) ||
        CASE WHEN job.payload_version=1 THEN '' ELSE
            ':' || jsonb_build_array(source_page,source_heading,chunk_revision)::text END,
        ',' ORDER BY ordinal),'UTF8')),'hex') INTO count_chunks,output_digest FROM saved;
    UPDATE flowdesk_knowledge.knowledge_document_versions SET processing_state='staged',processed_at=now_at
        WHERE (org_id,id)=(tenant,job.version_id);
    IF clock_timestamp() >= least(job.lease_until,job.deadline_at) THEN
        RAISE EXCEPTION 'knowledge lease expired during completion' USING ERRCODE='40001';
    END IF;
    UPDATE flowdesk_knowledge.durable_jobs SET state='complete',phase='finished',lease_until=NULL,
        failure_code=NULL,updated_at=clock_timestamp(),terminal_receipt=manifest || jsonb_build_object(
            'job_id',id,'version_id',version_id,'generation',generation,'state','complete',
            'profile',version.embedding_profile,'source_checksum',version.source_checksum,
            'chunk_count',count_chunks,'output_digest',output_digest
        ) WHERE id=p_id;
    PERFORM set_config('flowdesk.org_id',coalesce(prior_org,''),true);
    RETURN true;
END $$;

SET LOCAL ROLE flowdesk_schema_owner;
REVOKE CREATE ON SCHEMA flowdesk_knowledge FROM flowdesk_job_writer;
