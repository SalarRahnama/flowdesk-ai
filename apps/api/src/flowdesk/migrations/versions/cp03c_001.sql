ALTER TABLE flowdesk_identity_data.organizations ADD COLUMN knowledge_profile text NOT NULL
    DEFAULT 'offline-sha256-unit-v1' CHECK (knowledge_profile IN (
        'offline-sha256-unit-v1','e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3'));
ALTER TABLE flowdesk_knowledge.knowledge_documents ADD COLUMN conflict_key text
    CHECK (conflict_key IS NULL OR conflict_key ~ '^[a-z0-9][a-z0-9-]{0,62}$');
ALTER TABLE flowdesk_knowledge.knowledge_chunks ADD UNIQUE (org_id,version_id,id);
ALTER TABLE flowdesk_knowledge.durable_jobs DROP CONSTRAINT job_payload,
    DROP CONSTRAINT durable_jobs_org_id_version_id_key,
    ADD COLUMN target_profile text,
    ADD CONSTRAINT qualified_payload CHECK (
        (kind='knowledge_txt' AND payload_version=1 AND request_checksum IS NULL AND target_profile IS NULL)
        OR (kind='knowledge_ingest' AND payload_version=2 AND request_checksum IS NOT NULL
            AND request_checksum ~ '^[0-9a-f]{64}$' AND target_profile IS NULL)
        OR (kind='knowledge_reindex' AND payload_version=3 AND request_checksum IS NOT NULL
            AND request_checksum ~ '^[0-9a-f]{64}$' AND
            target_profile IS NOT DISTINCT FROM 'e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3')
    );
CREATE UNIQUE INDEX one_source_ingestion ON flowdesk_knowledge.durable_jobs(org_id,version_id)
    WHERE kind<>'knowledge_reindex';
CREATE UNIQUE INDEX one_profile_index ON flowdesk_knowledge.durable_jobs(org_id,version_id,target_profile)
    WHERE kind='knowledge_reindex';

CREATE TABLE flowdesk_knowledge.knowledge_embeddings (
    org_id uuid NOT NULL,
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    version_id uuid NOT NULL,
    chunk_id uuid NOT NULL,
    profile text NOT NULL CHECK (profile='e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3'),
    source_start integer NOT NULL CHECK (source_start>=0),
    source_end integer NOT NULL CHECK (source_end>source_start AND source_end<=1000000),
    tokens integer NOT NULL CHECK (tokens BETWEEN 1 AND 512),
    checksum text NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
    embedding extensions.vector(384) NOT NULL CHECK (extensions.vector_norm(embedding) BETWEEN 0.999 AND 1.001),
    PRIMARY KEY (org_id,id),
    UNIQUE (org_id,version_id,chunk_id,profile,source_start),
    FOREIGN KEY (org_id,version_id,chunk_id)
      REFERENCES flowdesk_knowledge.knowledge_chunks(org_id,version_id,id)
);
ALTER TABLE flowdesk_knowledge.knowledge_embeddings ENABLE ROW LEVEL SECURITY;
ALTER TABLE flowdesk_knowledge.knowledge_embeddings FORCE ROW LEVEL SECURITY;
CREATE POLICY embeddings_owner ON flowdesk_knowledge.knowledge_embeddings TO flowdesk_schema_owner USING (true);
CREATE POLICY embeddings_tenant ON flowdesk_knowledge.knowledge_embeddings TO flowdesk_knowledge_http,flowdesk_job_writer
    USING (org_id=flowdesk_api.bound_org());
GRANT SELECT,INSERT ON flowdesk_knowledge.knowledge_embeddings TO flowdesk_job_writer;
GRANT SELECT ON flowdesk_knowledge.knowledge_embeddings TO flowdesk_knowledge_http;

GRANT USAGE ON SCHEMA flowdesk_identity_data,extensions TO flowdesk_knowledge_http;
GRANT SELECT (org_id,id,status,support_enabled) ON flowdesk_identity_data.organization_memberships
    TO flowdesk_knowledge_http;
CREATE POLICY retrieval_members ON flowdesk_identity_data.organization_memberships FOR SELECT
    TO flowdesk_knowledge_http USING (org_id=flowdesk_api.bound_org());
GRANT SELECT (id,knowledge_profile), UPDATE (knowledge_profile) ON flowdesk_identity_data.organizations
    TO flowdesk_knowledge_http;
GRANT INSERT (conflict_key) ON flowdesk_knowledge.knowledge_documents TO flowdesk_knowledge_http;
GRANT SELECT (target_profile,payload_version) ON flowdesk_knowledge.durable_jobs TO flowdesk_knowledge_http;
GRANT INSERT (target_profile) ON flowdesk_knowledge.durable_jobs TO flowdesk_knowledge_http;
GRANT SELECT (id,version_id,org_id,content,parser_revision,embedding_profile)
    ON flowdesk_knowledge.knowledge_chunks TO flowdesk_job_writer;
GRANT CREATE ON SCHEMA flowdesk_knowledge TO flowdesk_schema_owner,flowdesk_knowledge_http,flowdesk_job_writer;

-- A separate manifest binds all historically persisted source and embedding identity.
-- Historical fingerprints and ingestion receipts remain byte-for-byte unchanged.
CREATE FUNCTION flowdesk_knowledge.source_manifest(p_org uuid,p_version uuid)
RETURNS text LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
    SELECT encode(sha256(convert_to(jsonb_build_array(
        v.id,v.source_checksum,v.parser_revision,v.chunk_revision,v.embedding_profile,
        j.terminal_receipt->'normalized_checksum',j.terminal_receipt->'output_digest',
        (SELECT jsonb_agg(jsonb_build_array(c.id,c.ordinal,c.source_start,c.source_end,c.source_page,
                    c.source_heading,c.parser_revision,c.chunk_revision,c.embedding_profile,c.checksum,
                    c.embedding::text) ORDER BY c.ordinal)
         FROM flowdesk_knowledge.knowledge_chunks c WHERE (c.org_id,c.version_id)=(v.org_id,v.id))
    )::text,'UTF8')),'hex')
    FROM flowdesk_knowledge.knowledge_document_versions v
    JOIN flowdesk_knowledge.durable_jobs j ON (j.org_id,j.version_id)=(v.org_id,v.id)
    WHERE p_org=flowdesk_api.bound_org() AND (v.org_id,v.id)=(p_org,p_version)
      AND v.processing_state='staged' AND j.kind IN ('knowledge_txt','knowledge_ingest')
      AND j.state='complete' AND j.terminal_receipt->>'profile'=v.embedding_profile
      AND j.terminal_receipt->>'source_checksum'=v.source_checksum
      AND j.terminal_receipt->>'version_id'=v.id::text
      AND j.terminal_receipt->>'generation'=j.generation::text
      AND j.terminal_receipt->>'job_id'=j.id::text
      AND j.terminal_receipt->>'output_digest'=(
        SELECT encode(sha256(convert_to(string_agg(
          concat_ws(':',c.ordinal,c.source_start,c.source_end,c.checksum,c.embedding::text) ||
          CASE WHEN j.payload_version=1 THEN '' ELSE
            ':' || jsonb_build_array(c.source_page,c.source_heading,c.chunk_revision)::text END,
          ',' ORDER BY c.ordinal),'UTF8')),'hex')
        FROM flowdesk_knowledge.knowledge_chunks c WHERE (c.org_id,c.version_id)=(v.org_id,v.id))
      AND EXISTS (SELECT FROM flowdesk_knowledge.knowledge_chunks c
                  WHERE (c.org_id,c.version_id)=(v.org_id,v.id))
$$;
REVOKE ALL ON FUNCTION flowdesk_knowledge.source_manifest(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.source_manifest(uuid,uuid) TO flowdesk_job_writer,flowdesk_knowledge_http;

SET LOCAL ROLE flowdesk_knowledge_http;

CREATE FUNCTION flowdesk_knowledge.published_actor(p_digest bytea,p_slug text)
RETURNS boolean LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT EXISTS (SELECT FROM flowdesk_support.lock_actor(p_digest,flowdesk_api.bound_org(),p_slug) a
        JOIN flowdesk_identity_data.organization_memberships m
          ON (m.org_id,m.id)=(flowdesk_api.bound_org(),a.member_id)
        WHERE m.status='active' AND (a.role='administrator' OR (a.role='support' AND m.support_enabled)))
$$;

CREATE FUNCTION flowdesk_knowledge.active_profile(p_digest bytea,p_slug text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT flowdesk_knowledge.published_actor(p_digest,p_slug) THEN RETURN NULL; END IF;
    RETURN (SELECT knowledge_profile FROM flowdesk_identity_data.organizations WHERE id=flowdesk_api.bound_org());
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.active_profile(bytea,text) TO flowdesk_runtime;

CREATE FUNCTION flowdesk_knowledge.index_ready(p_org uuid,p_version uuid,p_profile text)
RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
    SELECT EXISTS (SELECT FROM flowdesk_knowledge.durable_jobs j
        WHERE (j.org_id,j.version_id,j.target_profile)=(p_org,p_version,p_profile)
          AND j.kind='knowledge_reindex' AND j.state='complete'
          AND j.terminal_receipt->>'job_id'=j.id::text
          AND j.terminal_receipt->>'version_id'=p_version::text
          AND j.terminal_receipt->>'generation'=j.generation::text
          AND j.terminal_receipt->>'profile'=p_profile
          AND j.terminal_receipt->>'source_manifest'=j.request_checksum
          AND j.request_checksum=flowdesk_knowledge.source_manifest(p_org,p_version)
          AND j.terminal_receipt->>'unit_count'=(SELECT count(*)::text
              FROM flowdesk_knowledge.knowledge_embeddings e
              WHERE (e.org_id,e.version_id,e.profile)=(p_org,p_version,p_profile)))
$$;

CREATE FUNCTION flowdesk_knowledge.request_reindex(p_digest bytea,p_slug text,p_version uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid := flowdesk_api.bound_org();
DECLARE profile text := 'e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3';
DECLARE previous record;
DECLARE source_hash text;
DECLARE job uuid;
BEGIN
    IF flowdesk_knowledge.staff_actor(p_digest,p_slug,true) IS NULL
    THEN RETURN jsonb_build_object('result','denied'); END IF;
    IF NOT EXISTS (SELECT FROM flowdesk_knowledge.knowledge_document_versions v
        JOIN flowdesk_knowledge.knowledge_documents d ON (d.org_id,d.id)=(v.org_id,v.document_id)
        WHERE (v.org_id,v.id)=(tenant,p_version) AND d.state='active'
          AND v.publication_state IN ('current','unpublished'))
    THEN RETURN jsonb_build_object('result','missing'); END IF;
    source_hash := flowdesk_knowledge.source_manifest(tenant,p_version);
    IF source_hash IS NULL THEN RETURN jsonb_build_object('result','conflict'); END IF;
    SELECT id,request_checksum INTO previous FROM flowdesk_knowledge.durable_jobs
        WHERE (org_id,version_id,target_profile)=(tenant,p_version,profile);
    IF FOUND THEN
        IF previous.request_checksum<>source_hash THEN RETURN jsonb_build_object('result','conflict'); END IF;
        RETURN jsonb_build_object('result','replay','job_id',previous.id);
    END IF;
    IF (SELECT count(*) FROM flowdesk_knowledge.durable_jobs
         WHERE org_id=tenant AND kind='knowledge_reindex' AND state IN ('pending','leased'))>=8
    THEN RETURN jsonb_build_object('result','quota'); END IF;
    job := gen_random_uuid();
    INSERT INTO flowdesk_knowledge.durable_jobs
        (org_id,id,version_id,kind,payload_version,operation_key,request_checksum,target_profile)
    VALUES (tenant,job,p_version,'knowledge_reindex',3,job,source_hash,profile);
    RETURN jsonb_build_object('result','accepted','job_id',job);
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.request_reindex(bytea,text,uuid) TO flowdesk_runtime;

CREATE FUNCTION flowdesk_knowledge.choose_profile(p_digest bytea,p_slug text,p_profile text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid := flowdesk_api.bound_org();
DECLARE at_time timestamptz;
BEGIN
    IF flowdesk_knowledge.staff_actor(p_digest,p_slug,true) IS NULL THEN RETURN 'denied'; END IF;
    at_time := clock_timestamp();
    IF p_profile='e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3' AND (
        NOT EXISTS (SELECT FROM flowdesk_knowledge.knowledge_document_versions v
            WHERE v.org_id=tenant AND v.publication_state='current'
                AND flowdesk_knowledge.index_ready(tenant,v.id,p_profile))
        OR EXISTS (
            SELECT FROM flowdesk_knowledge.knowledge_document_versions v
            JOIN flowdesk_knowledge.knowledge_documents d ON (d.org_id,d.id)=(v.org_id,v.document_id)
            WHERE v.org_id=tenant AND d.state='active' AND v.publication_state='current'
              AND v.effective_from<=at_time AND (v.effective_until IS NULL OR v.effective_until>at_time)
              AND NOT flowdesk_knowledge.index_ready(tenant,v.id,p_profile)
        )
    ) THEN RETURN 'conflict'; END IF;
    UPDATE flowdesk_identity_data.organizations SET knowledge_profile=p_profile WHERE id=tenant;
    RETURN 'ok';
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.choose_profile(bytea,text,text) TO flowdesk_runtime;

CREATE FUNCTION flowdesk_knowledge.eligible_evidence(
    p_org uuid,p_profile text,p_scope text,p_locale text,p_at timestamptz
) RETURNS TABLE (
    evidence_id uuid,document_id uuid,version_id uuid,title text,scope text,locale text,
    effective_from timestamptz,effective_until timestamptz,published_at timestamptz,
    source_page smallint,source_heading text,source_start integer,source_end integer,
    excerpt text,checksum text,conflict_key text,tokens integer,offline_vector extensions.vector,
    semantic_vector extensions.vector
) LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
    WITH current_sources AS MATERIALIZED (
        SELECT v.org_id,v.id,v.document_id,v.effective_from,v.effective_until,v.published_at,v.locale,
            v.parser_revision,v.chunk_revision,d.title,d.policy_scope,d.conflict_key
        FROM flowdesk_knowledge.knowledge_document_versions v
        JOIN flowdesk_knowledge.knowledge_documents d ON (d.org_id,d.id)=(v.org_id,v.document_id)
        WHERE p_org=flowdesk_api.bound_org() AND v.org_id=p_org AND d.state='active'
          AND v.processing_state='staged' AND v.publication_state='current'
          AND v.effective_from<=p_at AND (v.effective_until IS NULL OR p_at<v.effective_until)
          AND v.locale=p_locale AND d.policy_scope=p_scope
          AND (CASE WHEN p_profile='offline-sha256-unit-v1'
              THEN flowdesk_knowledge.source_manifest(p_org,v.id) IS NOT NULL
              ELSE flowdesk_knowledge.index_ready(p_org,v.id,p_profile) END)
    )
    SELECT c.id,v.document_id,v.id,v.title,v.policy_scope,v.locale,v.effective_from,
        v.effective_until,v.published_at,c.source_page,c.source_heading,c.source_start,c.source_end,
        c.content,c.checksum,v.conflict_key,least(2400,char_length(c.content)),c.embedding,NULL::extensions.vector
    FROM current_sources v JOIN flowdesk_knowledge.knowledge_chunks c
      ON (c.org_id,c.version_id)=(v.org_id,v.id)
    WHERE p_profile='offline-sha256-unit-v1' AND c.embedding_profile=p_profile
      AND (c.parser_revision,c.chunk_revision)=(v.parser_revision,v.chunk_revision)
    UNION ALL
    SELECT e.id,v.document_id,v.id,v.title,v.policy_scope,v.locale,v.effective_from,
        v.effective_until,v.published_at,c.source_page,c.source_heading,e.source_start,e.source_end,
        substr(c.content,e.source_start-c.source_start+1,e.source_end-e.source_start),
        e.checksum,v.conflict_key,e.tokens,NULL::extensions.vector,e.embedding
    FROM current_sources v JOIN flowdesk_knowledge.knowledge_embeddings e
      ON (e.org_id,e.version_id,e.profile)=(v.org_id,v.id,p_profile)
    JOIN flowdesk_knowledge.knowledge_chunks c ON (c.org_id,c.version_id,c.id)=(e.org_id,e.version_id,e.chunk_id)
    WHERE e.source_start>=c.source_start AND e.source_end<=c.source_end
      AND e.checksum=encode(sha256(convert_to(
        substr(c.content,e.source_start-c.source_start+1,e.source_end-e.source_start),'UTF8')),'hex')
$$;

CREATE FUNCTION flowdesk_knowledge.rank_evidence(
    p_digest bytea,p_slug text,p_profile text,p_scope text,p_locale text,p_vector text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid := flowdesk_api.bound_org();
DECLARE actual text := flowdesk_knowledge.active_profile(p_digest,p_slug);
DECLARE query_vector extensions.vector;
DECLARE found jsonb;
BEGIN
    IF actual IS NULL THEN RETURN jsonb_build_object('result','denied'); END IF;
    IF actual IS DISTINCT FROM p_profile THEN RETURN jsonb_build_object('result','profile_changed'); END IF;
    query_vector := p_vector::extensions.vector;
    IF extensions.vector_dims(query_vector)<>(CASE WHEN actual='offline-sha256-unit-v1' THEN 16 ELSE 384 END)
       OR extensions.vector_norm(query_vector) NOT BETWEEN 0.999 AND 1.001
    THEN RETURN jsonb_build_object('result','invalid_vector'); END IF;
    IF actual<>'offline-sha256-unit-v1' AND EXISTS (
        SELECT FROM flowdesk_knowledge.knowledge_document_versions v
        JOIN flowdesk_knowledge.knowledge_documents d ON (d.org_id,d.id)=(v.org_id,v.document_id)
        WHERE v.org_id=tenant AND d.state='active' AND v.publication_state='current'
          AND v.locale=p_locale AND d.policy_scope=p_scope AND v.effective_from<=statement_timestamp()
          AND (v.effective_until IS NULL OR v.effective_until>statement_timestamp())
          AND NOT flowdesk_knowledge.index_ready(tenant,v.id,actual)
    ) THEN RETURN jsonb_build_object('result','index_not_ready'); END IF;
    SELECT coalesce(jsonb_agg(item.payload || jsonb_build_object(
        'similarity', greatest(-1.0,least(1.0,1.0-item.distance)))
        ORDER BY item.distance,item.id),'[]'::jsonb) INTO found
    FROM (
        SELECT to_jsonb(e)-'offline_vector'-'semantic_vector' AS payload,e.evidence_id AS id,
            CASE WHEN actual='offline-sha256-unit-v1'
                THEN e.offline_vector OPERATOR(extensions.<=>) query_vector
                ELSE e.semantic_vector OPERATOR(extensions.<=>) query_vector END AS distance
        FROM flowdesk_knowledge.eligible_evidence(tenant,actual,p_scope,p_locale,clock_timestamp()) e
        ORDER BY distance,e.evidence_id LIMIT 64
    ) item;
    RETURN jsonb_build_object('result','ok','items',found);
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.rank_evidence(bytea,text,text,text,text,text) TO flowdesk_runtime;

CREATE FUNCTION flowdesk_knowledge.resolve_evidence(
    p_digest bytea,p_slug text,p_profile text,p_scope text,p_locale text,p_version uuid,p_id uuid,p_checksum text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE actual text := flowdesk_knowledge.active_profile(p_digest,p_slug);
BEGIN
    IF actual IS NULL THEN RETURN jsonb_build_object('result','denied'); END IF;
    IF actual IS DISTINCT FROM p_profile THEN RETURN jsonb_build_object('result','missing'); END IF;
    RETURN coalesce((
        SELECT jsonb_build_object('result','ok','item',to_jsonb(e)-'offline_vector'-'semantic_vector')
        FROM flowdesk_knowledge.eligible_evidence(flowdesk_api.bound_org(),actual,p_scope,p_locale,clock_timestamp()) e
        WHERE (e.version_id,e.evidence_id,e.checksum)=(p_version,p_id,p_checksum)
    ),jsonb_build_object('result','missing'));
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.resolve_evidence(bytea,text,text,text,text,uuid,uuid,text) TO flowdesk_runtime;

SET LOCAL ROLE flowdesk_schema_owner;

ALTER TABLE flowdesk_knowledge.durable_jobs DROP CONSTRAINT durable_jobs_failure_code_check,
    ADD CHECK (failure_code IN ('storage_unavailable','source_integrity','source_missing',
        'invalid_blob_key','invalid_utf8','invalid_text','empty_source','source_too_large',
        'incompatible_profile','invalid_chunk','invalid_contract','interrupted','deadline',
        'tenant_ineligible','document_withdrawn','pdf_malformed','pdf_unsupported','pdf_encrypted',
        'pdf_active_content','pdf_page_limit','parser_output_limit','parser_resource_limit',
        'parser_timeout','parser_unavailable','embedding_unavailable','embedding_input_limit'));

SET LOCAL ROLE flowdesk_job_writer;

CREATE FUNCTION flowdesk_knowledge.reindex_denial(p_org uuid,p_version uuid,p_manifest text)
RETURNS text LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM flowdesk_identity_data.organizations o
                   WHERE o.id=p_org AND o.status='active') THEN RETURN 'tenant_ineligible'; END IF;
    IF NOT EXISTS (SELECT FROM flowdesk_knowledge.knowledge_document_versions v
        JOIN flowdesk_knowledge.knowledge_documents d ON (d.org_id,d.id)=(v.org_id,v.document_id)
        WHERE (v.org_id,v.id)=(p_org,p_version) AND d.state='active'
            AND v.processing_state='staged' AND v.publication_state IN ('current','unpublished'))
    THEN RETURN 'document_withdrawn'; END IF;
    IF flowdesk_knowledge.source_manifest(p_org,p_version) IS DISTINCT FROM p_manifest
    THEN RETURN 'source_integrity'; END IF;
    RETURN NULL;
END $$;

CREATE FUNCTION flowdesk_knowledge.reindex_input(p_id uuid,p_generation integer)
RETURNS TABLE (chunk_id uuid,content text,source_start integer,source_end integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job flowdesk_knowledge.durable_jobs;
DECLARE prior_org text := current_setting('flowdesk.org_id',true);
BEGIN
    SELECT * INTO job FROM flowdesk_knowledge.durable_jobs WHERE id=p_id;
    IF NOT FOUND OR job.kind<>'knowledge_reindex' OR job.state<>'leased'
        OR job.generation IS DISTINCT FROM p_generation OR least(job.lease_until,job.deadline_at)<=clock_timestamp()
    THEN RETURN; END IF;
    PERFORM set_config('flowdesk.org_id',job.org_id::text,true);
    RETURN QUERY SELECT c.id,c.content,c.source_start,c.source_end
    FROM flowdesk_knowledge.knowledge_chunks c WHERE (c.org_id,c.version_id)=(job.org_id,job.version_id)
        ORDER BY c.ordinal LIMIT 129;
    PERFORM set_config('flowdesk.org_id',coalesce(prior_org,''),true);
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.reindex_input(uuid,integer) TO flowdesk_worker;

CREATE FUNCTION flowdesk_knowledge.finish_reindex(p_id uuid,p_generation integer,p_units jsonb)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job flowdesk_knowledge.durable_jobs;
DECLARE tenant uuid;
DECLARE denial text;
DECLARE saved integer;
DECLARE prior_org text := current_setting('flowdesk.org_id',true);
BEGIN
    SELECT j.org_id INTO tenant FROM flowdesk_knowledge.durable_jobs j WHERE j.id=p_id AND j.kind='knowledge_reindex';
    IF tenant IS NULL THEN RETURN false; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(tenant::text,2048));
    SELECT * INTO job FROM flowdesk_knowledge.durable_jobs WHERE id=p_id FOR UPDATE;
    IF job.state<>'leased' OR job.generation IS DISTINCT FROM p_generation
       OR least(job.lease_until,job.deadline_at)<=clock_timestamp() THEN RETURN false; END IF;
    PERFORM set_config('flowdesk.org_id',tenant::text,true);
    denial := flowdesk_knowledge.reindex_denial(tenant,job.version_id,job.request_checksum);
    IF denial IS NOT NULL THEN
        PERFORM flowdesk_knowledge.fail_job(p_id,p_generation,denial);
        PERFORM set_config('flowdesk.org_id',coalesce(prior_org,''),true);
        RETURN false;
    END IF;
    IF p_units IS NULL OR jsonb_typeof(p_units)<>'array'
       OR jsonb_array_length(p_units) NOT BETWEEN 1 AND 512 OR octet_length(p_units::text)>6000000
    THEN RAISE EXCEPTION 'invalid embedding batch'; END IF;
    INSERT INTO flowdesk_knowledge.knowledge_embeddings
        (org_id,version_id,chunk_id,profile,source_start,source_end,tokens,checksum,embedding)
    SELECT tenant,job.version_id,c.id,job.target_profile,u.source_start,u.source_end,u.tokens,
        encode(sha256(convert_to(substr(
            c.content,u.source_start-c.source_start+1,u.source_end-u.source_start),'UTF8')),'hex'),
        u.vector::extensions.vector(384)
    FROM jsonb_to_recordset(p_units) u(chunk_id uuid,source_start int,source_end int,tokens int,vector text)
    JOIN flowdesk_knowledge.knowledge_chunks c ON (c.org_id,c.version_id,c.id)=(tenant,job.version_id,u.chunk_id)
    WHERE u.source_start>=c.source_start AND u.source_end<=c.source_end;
    GET DIAGNOSTICS saved = ROW_COUNT;
    IF saved<>jsonb_array_length(p_units) OR EXISTS (
        SELECT FROM flowdesk_knowledge.knowledge_chunks c
        LEFT JOIN LATERAL (
            SELECT min(e.source_start) AS first,max(e.source_end) AS last,count(*) AS parts
            FROM flowdesk_knowledge.knowledge_embeddings e
            WHERE (e.org_id,e.version_id,e.chunk_id,e.profile)=(tenant,job.version_id,c.id,job.target_profile)
        ) span ON true
        WHERE (c.org_id,c.version_id)=(tenant,job.version_id)
          AND (span.parts NOT BETWEEN 1 AND 16 OR (span.first,span.last) IS DISTINCT FROM (c.source_start,c.source_end))
    ) OR EXISTS (
        SELECT FROM (SELECT e.source_start,
            lag(e.source_end) OVER (PARTITION BY e.chunk_id ORDER BY e.source_start) AS previous
            FROM flowdesk_knowledge.knowledge_embeddings e
            WHERE (e.org_id,e.version_id,e.profile)=(tenant,job.version_id,job.target_profile)) ordered
        WHERE ordered.previous IS NOT NULL AND ordered.previous<>ordered.source_start
    ) THEN RAISE EXCEPTION 'incomplete embedding source coverage'; END IF;
    IF least(job.lease_until,job.deadline_at)<=clock_timestamp()
    THEN RAISE EXCEPTION 'embedding lease expired during completion' USING ERRCODE='40001'; END IF;
    UPDATE flowdesk_knowledge.durable_jobs SET state='complete',phase='finished',lease_until=NULL,
        failure_code=NULL,updated_at=clock_timestamp(),terminal_receipt=jsonb_build_object(
            'job_id',id,'version_id',version_id,'generation',generation,'state','complete',
            'profile',target_profile,'source_manifest',request_checksum,'unit_count',saved
        ) WHERE id=p_id;
    PERFORM set_config('flowdesk.org_id',coalesce(prior_org,''),true);
    RETURN true;
END $$;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.finish_reindex(uuid,integer,jsonb) TO flowdesk_worker;

SET LOCAL ROLE flowdesk_schema_owner;

-- Forward replacements preserve the legacy ingest and publication wire contracts.
SET LOCAL ROLE flowdesk_knowledge_http;

CREATE OR REPLACE FUNCTION flowdesk_knowledge.prepare_upload(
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
        SELECT d.state,d.title,d.policy_scope,d.conflict_key INTO target FROM flowdesk_knowledge.knowledge_documents d
        WHERE (d.org_id,d.id)=(tenant,p_document);
        IF NOT FOUND THEN RETURN jsonb_build_object('result','missing'); END IF;
        IF target.state<>'active' OR (target.title,target.policy_scope) IS DISTINCT FROM
            (p_meta->>'title',p_meta->>'scope') OR (p_meta ? 'conflict_key' AND
            target.conflict_key IS DISTINCT FROM p_meta->>'conflict_key')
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

CREATE OR REPLACE FUNCTION flowdesk_knowledge.accept_upload(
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
        INSERT INTO flowdesk_knowledge.knowledge_documents(org_id,id,uploader_id,title,policy_scope,conflict_key)
        VALUES (tenant,document_id,actor,p_meta->>'title',p_meta->>'scope',p_meta->>'conflict_key');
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

CREATE OR REPLACE FUNCTION flowdesk_knowledge.change_publication(p_digest bytea,p_slug text,p_document uuid,p_version uuid)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid := flowdesk_api.bound_org();
DECLARE actor uuid := flowdesk_knowledge.staff_actor(p_digest,p_slug,true);
DECLARE status text;
DECLARE version record;
DECLARE receipt jsonb;
DECLARE chunk_count bigint;
DECLARE manifest text;
DECLARE now_at timestamptz;
DECLARE active_profile text;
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
    SELECT knowledge_profile INTO active_profile FROM flowdesk_identity_data.organizations WHERE id=tenant;
    IF active_profile<>'offline-sha256-unit-v1' AND
       NOT flowdesk_knowledge.index_ready(tenant,p_version,active_profile) THEN RETURN 'conflict'; END IF;
    SELECT j.terminal_receipt INTO receipt FROM flowdesk_knowledge.durable_jobs j
    WHERE (j.org_id,j.version_id)=(tenant,p_version) AND j.state='complete' AND j.kind<>'knowledge_reindex'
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

SET LOCAL ROLE flowdesk_job_writer;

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
              'parser_output_limit','parser_resource_limit','parser_timeout','parser_unavailable',
              'embedding_unavailable','embedding_input_limit'
          ) THEN
        RETURN false;
    ELSIF p_code IN ('storage_unavailable','parser_unavailable','embedding_unavailable') AND job.attempts<job.max_attempts THEN
        UPDATE flowdesk_knowledge.durable_jobs SET state='pending',phase='retry',lease_until=NULL,
            failure_code=p_code, due_at=now_at+make_interval(secs=>job.attempts*2),
            next_publish_at=now_at+make_interval(secs=>job.attempts*2),updated_at=now_at WHERE id=p_id;
        RETURN true;
    END IF;
    PERFORM set_config('flowdesk.org_id',job.org_id::text,true);
    IF job.kind<>'knowledge_reindex' THEN
        UPDATE flowdesk_knowledge.knowledge_document_versions SET processing_state='failed',processed_at=now_at
            WHERE (org_id,id)=(job.org_id,job.version_id) AND processing_state='pending';
        IF NOT FOUND THEN RAISE EXCEPTION 'inconsistent failed knowledge version'; END IF;
    END IF;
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
    IF job.payload_version IN (2,3) AND EXISTS (
        SELECT FROM flowdesk_knowledge.durable_jobs j WHERE j.org_id=tenant
            AND j.payload_version IN (2,3) AND j.state='leased' AND j.lease_until>now_at
    ) THEN RETURN; END IF;
    UPDATE flowdesk_knowledge.durable_jobs j SET state='leased',phase='processing',
        attempts=j.attempts+1,generation=j.generation+1,
        lease_until=least(job.deadline_at,now_at+interval '12 seconds'),
        last_claimed_at=now_at,updated_at=now_at WHERE j.id=p_id RETURNING j.* INTO job;
    PERFORM set_config('flowdesk.org_id',tenant::text,true);
    IF job.kind='knowledge_reindex' THEN
        denial := flowdesk_knowledge.reindex_denial(tenant,job.version_id,job.request_checksum);
    ELSE
        denial := flowdesk_knowledge.processing_denial(tenant,job.version_id);
    END IF;
    IF denial IS NOT NULL THEN
        PERFORM flowdesk_knowledge.fail_job(p_id,job.generation,denial);
    ELSE
        RETURN QUERY SELECT job.org_id,job.version_id,job.generation,job.attempts,job.lease_until,
            CASE WHEN job.kind='knowledge_reindex' THEN NULL ELSE v.blob_key END,
            v.source_checksum,v.source_bytes,v.mime_type,
            CASE WHEN job.kind='knowledge_reindex' THEN 'semantic-reindex-v1' ELSE v.parser_revision END,
            coalesce(job.target_profile,v.embedding_profile)
        FROM flowdesk_knowledge.knowledge_document_versions v WHERE (v.org_id,v.id)=(tenant,job.version_id);
    END IF;
    PERFORM set_config('flowdesk.org_id',coalesce(prior_org,''),true);
END $$;

CREATE OR REPLACE FUNCTION flowdesk_knowledge.renew_job(p_id uuid,p_generation integer)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job flowdesk_knowledge.durable_jobs;
DECLARE now_at timestamptz;
DECLARE cutoff timestamptz;
BEGIN
    SELECT * INTO job FROM flowdesk_knowledge.durable_jobs WHERE id=p_id FOR UPDATE;
    now_at := clock_timestamp();
    cutoff := least(job.deadline_at,job.last_claimed_at+interval '80 seconds');
    IF NOT FOUND OR job.state<>'leased' OR job.payload_version NOT IN (2,3)
       OR job.generation IS DISTINCT FROM p_generation OR least(job.lease_until,cutoff)<=now_at
    THEN RETURN false; END IF;
    UPDATE flowdesk_knowledge.durable_jobs
        SET lease_until=least(cutoff,now_at+interval '12 seconds'),updated_at=now_at WHERE id=p_id;
    RETURN true;
END $$;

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
    IF NOT FOUND OR job.kind='knowledge_reindex' OR job.state<>'leased' OR job.generation IS DISTINCT FROM p_generation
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
REVOKE CREATE ON SCHEMA flowdesk_knowledge FROM flowdesk_knowledge_http,flowdesk_job_writer;

GRANT CREATE ON SCHEMA flowdesk_knowledge TO flowdesk_knowledge_http;
SET LOCAL ROLE flowdesk_knowledge_http;
CREATE OR REPLACE FUNCTION flowdesk_knowledge.read_inventory(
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
                dj.failure_code,dj.created_at,dj.updated_at,dj.kind,dj.target_profile,
                CASE WHEN dj.state='pending' THEN dj.due_at END AS next_eligible_at,
                CASE WHEN dj.state='complete' AND dj.kind='knowledge_reindex' THEN jsonb_build_object(
                    'unit_count',dj.terminal_receipt->'unit_count',
                    'source_manifest',dj.terminal_receipt->'source_manifest'
                ) WHEN dj.state='complete' THEN jsonb_build_object(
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
SET LOCAL ROLE flowdesk_schema_owner;
REVOKE CREATE ON SCHEMA flowdesk_knowledge FROM flowdesk_knowledge_http;
