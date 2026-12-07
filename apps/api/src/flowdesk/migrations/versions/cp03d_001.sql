GRANT CREATE ON SCHEMA flowdesk_knowledge TO flowdesk_knowledge_http;
SET LOCAL ROLE flowdesk_knowledge_http;
CREATE FUNCTION flowdesk_knowledge.workspace_inventory(
    p_digest bytea,p_slug text,p_view text,p_document uuid,p_id uuid,p_after uuid,p_limit integer
) RETURNS SETOF jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE tenant uuid := flowdesk_api.bound_org();
BEGIN
    IF p_view='documents' THEN
        RETURN QUERY SELECT item || jsonb_build_object(
            'current_version',current_version.summary,'latest_version',latest_version.summary)
        FROM flowdesk_knowledge.read_inventory(p_digest,p_slug,p_view,p_document,p_id,p_after,p_limit) item
        LEFT JOIN LATERAL (
            SELECT jsonb_build_object('id',v.id,'version_number',v.version_number,'locale',v.locale,
                'processing_state',v.processing_state,'published_at',v.published_at) AS summary
            FROM flowdesk_knowledge.knowledge_document_versions v
            WHERE (v.org_id,v.document_id)=(tenant,(item->>'id')::uuid)
              AND v.publication_state='current'
            LIMIT 1
        ) current_version ON true
        LEFT JOIN LATERAL (
            SELECT jsonb_build_object('id',v.id,'version_number',v.version_number,'locale',v.locale,
                'processing_state',v.processing_state,'published_at',v.published_at) AS summary
            FROM flowdesk_knowledge.knowledge_document_versions v
            WHERE (v.org_id,v.document_id)=(tenant,(item->>'id')::uuid)
            ORDER BY v.version_number DESC LIMIT 1
        ) latest_version ON true
        ORDER BY (item->>'id')::uuid;
    ELSIF p_view='versions' THEN
        RETURN QUERY SELECT item || jsonb_build_object(
            'ingest_job_id',ingest.id,'index_job_id',semantic.id,
            'semantic_index_ready',CASE WHEN p_id IS NOT NULL THEN
                semantic.id IS NOT NULL AND flowdesk_knowledge.index_ready(tenant,(item->>'id')::uuid,
                    'e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3') END)
        FROM flowdesk_knowledge.read_inventory(p_digest,p_slug,p_view,p_document,p_id,p_after,p_limit) item
        LEFT JOIN flowdesk_knowledge.durable_jobs ingest ON
            (ingest.org_id,ingest.version_id)=(tenant,(item->>'id')::uuid) AND ingest.kind<>'knowledge_reindex'
        LEFT JOIN flowdesk_knowledge.durable_jobs semantic ON
            (semantic.org_id,semantic.version_id)=(tenant,(item->>'id')::uuid)
            AND semantic.target_profile='e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3'
        ORDER BY (item->>'id')::uuid;
    ELSE
        RETURN QUERY SELECT * FROM flowdesk_knowledge.read_inventory(
            p_digest,p_slug,p_view,p_document,p_id,p_after,p_limit);
    END IF;
END $$;
REVOKE ALL ON FUNCTION flowdesk_knowledge.workspace_inventory(bytea,text,text,uuid,uuid,uuid,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION flowdesk_knowledge.workspace_inventory(bytea,text,text,uuid,uuid,uuid,integer)
    TO flowdesk_runtime;
SET LOCAL ROLE flowdesk_schema_owner;
REVOKE CREATE ON SCHEMA flowdesk_knowledge FROM flowdesk_knowledge_http;
