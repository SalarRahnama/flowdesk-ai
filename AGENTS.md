# FlowDesk AI engineering instructions

- Before editing, verify the repository and worktree, then read the authorized checkpoint in [the roadmap](docs/roadmap.md) and its checkpoint document. Preserve existing behavior and unrelated work.
- Work only within the authorized checkpoint. Make small, reviewable changes and follow the boundaries in [architecture](docs/architecture.md) and [security](docs/security.md).
- Resolve tenant and actor from trusted server context. Enforce authorization where data is read or effects occur. Model outputs are untrusted and cannot grant permissions or approve actions.
- Use synthetic customer data. Keep credentials, session material, and sensitive payloads out of Git, logs, and public evidence.
- Verify effects against domain state. Guard against duplicate effects and keep ambiguous outcomes explicitly unresolved until reconciled.
- Run relevant checks. Preserve meaningful assertions and never bypass tests or fabricate evidence. Distinguish planned, implemented, tested, and verified work. Record commands, outcomes, and omissions.
- Obtain explicit authorization before pushing, merging, deploying, activating paid services, or using real external integrations.
- End each checkpoint with its acceptance and verification report. Stop at that checkpoint's boundary.
