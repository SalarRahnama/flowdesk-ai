# AI workflow diagrams

State and transition rules live in [workflows](../ai-workflows.md) and [reliability](../reliability.md). The action and approval routes are CP05 extensions. CP04 hands off requested state changes to staff after gathering evidence.

## Primary workflow

```mermaid
flowchart TD
    Intake["Persist ticket and incoming message"] --> Run["Load trusted context and durable objective"]
    Run --> Classify["Classify intent and derive evidence requirements"]
    Classify --> Read["Retrieve authorized order and applicable policies"]
    Read --> Enough{"Evidence complete and consistent?"}
    Enough -->|No, customer can clarify| Review["Persist clarification for agent review"]
    Review -->|Agent confirms sending| Ask["Pause for customer"]
    Ask -->|Verified new information| Run
    Enough -->|No, needs human| Escalate["Escalate with outstanding obligations"]
    Enough -->|Yes| Decide{"Sensitive operation needed?"}
    Decide -->|No| Draft["Persist evidence-grounded draft"]
    Decide -->|Yes| Proposal["Persist immutable action proposal"]
    Proposal --> Pause["Pause for human decision"]
    Pause -->|Approved| Recheck{"Revalidate exact approval and current state"}
    Pause -->|Rejected or expired| Escalate
    Recheck -->|Denied| Escalate
    Recheck -->|Allowed| Dispatch["Reserve and dispatch with stable operation ID"]
    Dispatch --> Verify{"Does independent evidence verify the effect?"}
    Verify -->|Verified effect| Check["Persist evidence and evaluate objective"]
    Verify -->|Definite failure| Escalate
    Verify -->|Unknown| Reconcile["Persist unknown and reconcile"]
    Reconcile -->|Evidence of effect| Check
    Reconcile -->|Unresolved| Escalate
    Draft --> Check
    Check -->|All required obligations verified| Complete["Complete run"]
    Check -->|Work remains| Escalate
```

## Delayed order with evidence

```mermaid
sequenceDiagram
    actor Customer
    participant API as FastAPI
    participant Worker as AI workflow
    participant Gate as Tool gateway
    participant DB as PostgreSQL
    actor Agent
    Customer->>API: Submit delayed shipment request
    API->>DB: Commit ticket and message
    Agent->>API: Request draft for verified case
    API->>DB: Commit objective and job
    Worker->>DB: Claim run and load scoped context
    Worker->>Gate: Propose order and policy lookup
    Gate->>DB: Authenticated tenant reads
    DB-->>Gate: Fulfillment state and policy version
    Gate-->>Worker: Evidence references
    Worker->>DB: Persist draft, citations and draft obligation result
    Agent->>API: Review response and evidence
    API-->>Agent: Draft ready for review
```

## Damaged product and simulated refund

```mermaid
sequenceDiagram
    actor Agent
    participant API as FastAPI
    participant Graph as Workflow
    participant DB as PostgreSQL
    participant Exec as Execution worker
    Graph->>DB: Persist immutable simulated refund proposal
    Graph->>Graph: Interrupt for approval
    Agent->>API: Approve exact amount, version and hash
    API->>DB: Persist decision and dispatch intent atomically
    Exec->>DB: Lock and revalidate membership, approval and order
    alt Fresh and authorized
        Exec->>DB: Commit one simulated ledger effect and audit
        Exec->>DB: Read committed effect by operation ID
        Exec->>DB: Persist verified outcome and resume event
        Graph->>DB: Update obligations using effect evidence
    else Expired, revoked or stale
        Exec->>DB: Record denial and route to agent
    end
```

## Prompt injection and denied authority

```mermaid
sequenceDiagram
    actor Customer
    participant Graph as Workflow
    participant Gateway as Tool gateway
    participant Audit as Scoped event history
    actor Agent
    Customer->>Graph: Untrusted customer text includes an instruction
    Note over Graph: Retrieved documents are equally untrusted
    Graph->>Gateway: Model produces an unauthorized candidate
    Gateway->>Gateway: Check version, actor, scope and capability
    Gateway->>Audit: Record minimized denial
    Gateway-->>Graph: Denied with no effect
    Graph-->>Agent: Surface case and safe escalation reason
```

## Lost-write reconciliation

```mermaid
flowchart TD
    Claim["Persist attempt and operation ID"] --> Provider["Provider may commit"]
    Provider --> Lost["Response lost or inconclusive"]
    Lost --> Unknown["Persist unknown and schedule reconciliation"]
    Unknown --> Read["Find provider evidence by stable reference"]
    Read --> Match{"Evidence matches target, amount and operation?"}
    Match -->|Yes| Success["Record verified success"]
    Match -->|No| Retry{"Conclusive absence with original sender quiesced, or safe same-key replay?"}
    Retry -->|Yes, after authorization and state checks| Claim
    Retry -->|No or budget expired| Operator["Keep unknown and escalate"]
```
