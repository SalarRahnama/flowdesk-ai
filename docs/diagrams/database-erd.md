# Logical database ERD

The [database catalog](../database.md) assigns columns, constraints, lifecycle and checkpoints. The tenant key appears in composite references. Embedding units reference their source version through the composite chunk key. The diagram shows the main ownership edges and concrete inter-entity references. Typed job and audit subject references span multiple domains and are documented in the catalog.

- **Implemented in CP02-A** · organizations, users, organization memberships, sessions.
- **Implemented in CP02-B** · customers, tickets, ticket messages, internal notes, ticket events, orders, order items, fulfillments. The diagram's ticket–customer link is optional. There is no persisted ticket–order association.
- **Implemented in CP03-A** · knowledge documents, private source versions, staged chunks and durable ingestion jobs.
- **Implemented in CP03-C** · profile-specific knowledge embedding units with a composite reference to their source chunk and version.
- **Proposed** · the other entities shown, including case access grants, financial records, workflow and external integrations.

```mermaid
erDiagram
    ORGANIZATIONS {
        uuid id PK
    }
    ORGANIZATION_MEMBERSHIPS {
        uuid org_id PK, FK
        uuid id PK
    }
    USERS {
        uuid id PK
    }
    SESSIONS {
        uuid id PK
    }
    CUSTOMERS {
        uuid org_id PK, FK
        uuid id PK
    }
    TICKETS {
        uuid org_id PK, FK
        uuid id PK
    }
    TICKET_MESSAGES {
        uuid org_id PK, FK
        uuid id PK
    }
    INTERNAL_NOTES {
        uuid org_id PK, FK
        uuid id PK
    }
    TICKET_EVENTS {
        uuid org_id PK, FK
        uuid id PK
    }
    CASE_ACCESS_GRANTS {
        uuid org_id PK, FK
        uuid id PK
    }
    ORDERS {
        uuid org_id PK, FK
        uuid id PK
    }
    ORDER_ITEMS {
        uuid org_id PK, FK
        uuid id PK
    }
    FULFILLMENTS {
        uuid org_id PK, FK
        uuid id PK
    }
    REFUNDS {
        uuid org_id PK, FK
        uuid id PK
    }
    RETURNS {
        uuid org_id PK, FK
        uuid id PK
    }
    KNOWLEDGE_DOCUMENTS {
        uuid org_id PK, FK
        uuid id PK
    }
    KNOWLEDGE_DOCUMENT_VERSIONS {
        uuid org_id PK, FK
        uuid id PK
    }
    KNOWLEDGE_CHUNKS {
        uuid org_id PK, FK
        uuid id PK
    }
    KNOWLEDGE_EMBEDDINGS {
        uuid org_id PK, FK
        uuid id PK
        uuid version_id FK
        uuid chunk_id FK
    }
    DURABLE_JOBS {
        uuid org_id PK, FK
        uuid id PK
    }
    AI_WORKFLOW_RUNS {
        uuid org_id PK, FK
        uuid id PK
    }
    AI_WORKFLOW_EVENTS {
        uuid org_id PK, FK
        uuid id PK
    }
    AI_TOOL_CALLS {
        uuid org_id PK, FK
        uuid id PK
    }
    AI_PROVIDER_USAGE {
        uuid org_id PK, FK
        uuid id PK
    }
    ACTION_PROPOSALS {
        uuid org_id PK, FK
        uuid id PK
    }
    APPROVAL_DECISIONS {
        uuid org_id PK, FK
        uuid id PK
    }
    ACTION_EXECUTIONS {
        uuid org_id PK, FK
        uuid id PK
    }
    EXECUTION_ATTEMPTS {
        uuid org_id PK, FK
        uuid id PK
    }
    IDEMPOTENCY_RECORDS {
        uuid org_id PK, FK
        uuid id PK
    }
    INTEGRATION_CONNECTIONS {
        uuid org_id PK, FK
        uuid id PK
    }
    WEBHOOK_EVENTS {
        uuid org_id PK, FK
        uuid id PK
    }
    AUDIT_EVENTS {
        uuid org_id PK, FK
        uuid id PK
    }
    ORGANIZATIONS ||--o{ ORGANIZATION_MEMBERSHIPS : grants
    USERS ||..o{ ORGANIZATION_MEMBERSHIPS : joins
    USERS ||..o{ SESSIONS : authenticates
    ORGANIZATIONS ||--o{ CUSTOMERS : owns
    CUSTOMERS |o..o{ TICKETS : raises
    ORGANIZATIONS ||--o{ TICKETS : owns
    TICKETS ||..o{ TICKET_MESSAGES : contains
    TICKETS ||..o{ INTERNAL_NOTES : contains
    TICKETS ||..o{ TICKET_EVENTS : tracks
    TICKETS ||..o{ CASE_ACCESS_GRANTS : limits
    CUSTOMERS ||..o{ CASE_ACCESS_GRANTS : binds
    ORDERS |o..o{ CASE_ACCESS_GRANTS : verifies
    ORGANIZATION_MEMBERSHIPS |o..o{ TICKETS : assigned_to
    ORGANIZATION_MEMBERSHIPS ||..o{ INTERNAL_NOTES : authors
    ORGANIZATION_MEMBERSHIPS |o..o{ TICKET_MESSAGES : authors
    ORGANIZATION_MEMBERSHIPS |o..o{ TICKET_EVENTS : performs
    CUSTOMERS ||..o{ ORDERS : places
    ORDERS ||..o{ ORDER_ITEMS : contains
    ORDERS ||..o{ FULFILLMENTS : ships
    ORDERS ||..o{ REFUNDS : credits
    ORDERS ||..o{ RETURNS : returns
    ORGANIZATIONS ||--o{ KNOWLEDGE_DOCUMENTS : owns
    ORGANIZATION_MEMBERSHIPS ||..o{ KNOWLEDGE_DOCUMENTS : uploads
    KNOWLEDGE_DOCUMENTS ||..o{ KNOWLEDGE_DOCUMENT_VERSIONS : versions
    KNOWLEDGE_DOCUMENT_VERSIONS ||..o{ KNOWLEDGE_CHUNKS : contains
    KNOWLEDGE_DOCUMENT_VERSIONS ||..o{ DURABLE_JOBS : processes
    KNOWLEDGE_CHUNKS ||..o{ KNOWLEDGE_EMBEDDINGS : subdivides
    TICKETS ||..o{ AI_WORKFLOW_RUNS : requests
    TICKET_MESSAGES ||..o{ AI_WORKFLOW_RUNS : triggers
    ORGANIZATION_MEMBERSHIPS |o..o{ AI_WORKFLOW_RUNS : initiates
    DURABLE_JOBS |o..o| AI_WORKFLOW_EVENTS : resumes
    AI_WORKFLOW_RUNS ||..o{ AI_WORKFLOW_EVENTS : emits
    AI_WORKFLOW_RUNS ||..o{ AI_TOOL_CALLS : requests
    AI_WORKFLOW_RUNS ||..o{ AI_PROVIDER_USAGE : meters
    AI_WORKFLOW_RUNS ||..o{ ACTION_PROPOSALS : proposes
    ACTION_PROPOSALS ||..o| APPROVAL_DECISIONS : receives
    ORGANIZATION_MEMBERSHIPS ||..o{ APPROVAL_DECISIONS : authorizes
    ACTION_PROPOSALS ||..o| ACTION_EXECUTIONS : dispatches
    APPROVAL_DECISIONS |o..o| ACTION_EXECUTIONS : authorizes
    DURABLE_JOBS ||..o| ACTION_EXECUTIONS : drives
    ACTION_EXECUTIONS ||..o{ EXECUTION_ATTEMPTS : records
    ACTION_EXECUTIONS |o..o{ IDEMPOTENCY_RECORDS : guards
    ACTION_EXECUTIONS ||..o| REFUNDS : posts
    ACTION_EXECUTIONS ||..o| RETURNS : creates
    ORGANIZATIONS ||--o{ INTEGRATION_CONNECTIONS : owns
    INTEGRATION_CONNECTIONS ||..o{ WEBHOOK_EVENTS : receives
    DURABLE_JOBS |o..o| WEBHOOK_EVENTS : processes
    ORGANIZATIONS ||--o{ AUDIT_EVENTS : owns
    ORGANIZATION_MEMBERSHIPS |o..o{ AUDIT_EVENTS : attributed_to
```
