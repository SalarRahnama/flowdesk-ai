# Contributing to FlowDesk AI

Read [AGENTS.md](AGENTS.md), then identify the authorized scope and acceptance evidence in the [roadmap](docs/roadmap.md). Inspect the working tree and branch before starting. Keep one reviewable checkpoint or milestone per change. Record decisions and their alternatives in [ADRs](docs/decisions/index.md), and update linked contracts when their behavior changes.

Use synthetic fixtures and placeholder configuration. Write requirements and behavioral checks together, especially for tenant isolation, permission revocation, retries, and outcomes that remain unknown. Report which commands actually ran and preserve failure evidence without exposing customer data or secrets. See [testing](docs/testing.md) and the [Windows environment](docs/development-environment.md).

CP00 review consists of reading the documents, following their links, and checking the local diff. There is no application build or service startup step in this checkpoint. The proposed next checkpoint is documented in [CP01](docs/checkpoints/CP01-plan.md).
