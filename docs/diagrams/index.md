# Architecture diagrams

See also the [database ERD](database-erd.md) and [workflow diagrams](workflows.md).

## System context

```mermaid
flowchart LR
    Customer["Ecommerce customer"] -->|Support request and case proof| FlowDesk["FlowDesk AI"]
    Agent["Support agent"] -->|Investigate, draft and respond| FlowDesk
    Admin["Organization administrator"] -->|Configure and review| FlowDesk
    FlowDesk -. Explicitly enabled model requests .-> Model["Optional model provider"]
    FlowDesk -. Authorized dev integration .-> Commerce["Commerce and messaging providers"]
```

## Container architecture

```mermaid
flowchart LR
    Browser["Staff and intake browsers"] --> Edge["Same-origin ingress"]
    Edge --> Web["Next.js dashboard"]
    Edge --> API["FastAPI API"]
    Web -->|Typed HTTP when server rendering| API
    API --> DB[("PostgreSQL and pgvector")]
    API --> Queue[("Redis broker")]
    Worker["Python worker and LangGraph"] --> DB
    Worker <-->|Delivery and acknowledgement| Queue
    Worker --> Blob[("Private document storage")]
    API --> Blob
    Worker -.-> Adapters["Scoped model and provider adapters"]
```

## Module dependencies

Arrows point from caller to dependency. Infrastructure contains shared primitives. The composition root supplies implementations for the workflow and gateway ports.

```mermaid
flowchart TD
    Entrypoints["API and worker composition"] --> Identity
    Entrypoints --> Support
    Entrypoints --> Workflows["AI workflows"]
    Entrypoints --> Knowledge
    Entrypoints --> Actions["Actions and tool gateway"]
    Workflows --> Actions
    Workflows --> Models["Model ports"]
    Actions --> Identity
    Actions --> Support
    Actions --> Commerce
    Actions --> Knowledge
    Actions --> Integrations["Integration ports"]
    Support --> Identity
    Support --> Commerce
    Commerce --> Integrations
    Knowledge --> Models
    Entrypoints --> Observability
    Identity --> Data["Database primitives"]
    Support --> Data
    Commerce --> Data
    Knowledge --> Data
    Workflows --> Data
    Actions --> Data
    Data --> Core["Core configuration"]
    Entrypoints --> Core
```

## Trust boundaries

```mermaid
flowchart LR
    subgraph Public["Untrusted input"]
        Browser["Browser and customer content"]
        Uploads["Uploaded document content"]
        Hooks["Provider webhook"]
    end
    subgraph FlowDesk["FlowDesk authorization boundary"]
        API["API authentication and tenant resolution"]
        Graph["Workflow with bounded untrusted context"]
        Gateway["Policy and tool gateway"]
        Approved["Human approval and dispatch reservation"]
        Runtime["Tenant-scoped service and DB role"]
        Adapter["Scoped adapter and secret reference"]
    end
    subgraph Providers["External systems"]
        Model["Optional model"]
        Provider["Authorized business provider"]
    end
    Browser --> API
    Uploads --> API
    Hooks -->|Verify before trusting| API
    API --> Runtime
    API --> Graph
    Graph <-->|Minimized content and untrusted output| Model
    Graph -->|Candidate| Gateway
    Gateway -->|Authorized read| Runtime
    Gateway -->|Sensitive proposal| Approved
    Approved -->|Authorized effect only| Runtime
    Runtime --> Adapter
    Adapter --> Provider
```
