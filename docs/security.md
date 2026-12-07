# Security architecture and threat model

This is a CP00 design. CP02–CP08 implement and verify controls. Assets include staff sessions and grants, customer PII and case history, commerce and financial records, policies and evidence, integration credentials, model usage budget, and audit history. Actors include customers, malicious submitters, compromised tenant users, staff administrators, operators, providers, and automation/model components. Entry points are browser/API routes, intake, verification links, uploads, webhooks, broker jobs and adapter egress. The [trust boundary diagram](diagrams/index.md) shows where data and authority change hands.

## Invariants

1. Models cannot grant permissions or authorize their own actions.
2. Trusted server context supplies tenant identity.
3. Actual resource reads and execution boundaries enforce authorization.
4. Sensitive effects require valid human approval of exact immutable parameters.
5. Untrusted text cannot override operational policy.
6. Model output must pass an independent authorization gateway before any tool invocation.
7. Unknown execution outcomes cannot be presented as verified success.
8. Secrets and sensitive customer records stay out of public evidence and logs.

## Staff sessions

[CP02-A](checkpoints/CP02-A.md) records the staff cookie, pre-login proof, throttling and PostgreSQL controls. [CP02-E](checkpoints/CP02-E.md) covers authority revalidation and browser session changes. Before production, schedule owner-operated, indexed, batched deletion of revoked or expired sessions beyond an approved audit-retention interval. Keep the date cutoff measurable, cap each batch, and track oldest eligible row and remaining count. Retain the runtime role's existing restriction on session deletion.

Use Argon2id with per-password salts, a measured work factor meeting current guidance, and rehash on successful login when cost changes. Rate-limit sign-in and return generic failures. Provision the first administrator through an authorized local operator bootstrap with one-time credentials entered through a protected channel. Later administrators are granted access by an authorized admin. Serialize membership edits against last-admin protection. In development use synthetic fixture identities. Public registration cannot create staff accounts. Managed OIDC and MFA remain production review items. [OWASP password guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)

Generate opaque session tokens with at least 256 bits of CSPRNG entropy. Store only a unique SHA-256 digest and server-managed timestamps and revocation state. Rotate at login and account privilege transitions. Proposed staff limits are 30 minutes idle and 12 hours absolute. Enforce both server-side and revoke on logout, password reset or account disable. Use a host-only `__Host-` cookie with Secure, HttpOnly, Path=/, and SameSite=Lax under TLS. Any HTTP development profile is loopback-only, uses a distinct cookie, and handles synthetic data. Require a session-bound CSRF token and exact Origin verification for unsafe browser requests. Use a pre-login token and Origin verification for login CSRF. Deploy browser and API under one origin and leave credentialed CORS disabled by default. [OWASP session guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html), [OWASP CSRF guidance](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)

The route slug selects an organization. Identity bootstrap verifies the session, enabled user, active membership and enabled org on each request before the API binds the tenant. A switch updates the URL and discards tenant-keyed UI data. Session and client state carry no cached grant used for authorization. Membership revocation blocks the next scoped request. Role changes increment the permission revision and invalidate stale approvals. Sensitive local transactions serialize with these changes at the effect boundary. See [database role model](database.md#keys-tenant-isolation-and-lifecycle).

## Knowledge uploads

The staff knowledge routes use the persisted session, active organization membership and administrator role. Upload, publish and withdraw verify exact Origin and a session-bound CSRF token. The PostgreSQL effect boundary rechecks administrator authority after waiting on the same tenant lock used by membership changes. The HTTP login has no direct grants on knowledge tables or source-key access through the read functions.

The API writes privately to the source volume. The worker verifies checksums through a read-only mount and sends just the authorized source to one supervised parser. The parser runs as a separate user in a network-isolated container without database or Redis credentials and without a source-volume mount. Only the worker and parser share the local socket. Resource limits, supported-format checks and a deny policy for known active PDF features reduce exposure. Stored content remains untrusted source data. [CP03-B controls](checkpoints/CP03-B.md#parser-isolation)

## Published policy evidence

Administrators and active support members with support access can retrieve and revalidate eligible published evidence. The final database boundary checks session, organization, profile, publication, scope, locale and effective time under the organization lock. Citations are checked again before release. The optional embedding process sends no application data outside its disconnected container. [Retrieval and citation controls](checkpoints/CP03-C.md#persistence-activation-and-retrieval)

The browser can receive data that was authorized at the database serialization point before a later permission or publication change. Revalidate each citation before using it as current evidence. [CP03-E qualification](checkpoints/CP03-E.md)

## Customer identity and disclosure

1. **Unverified intake.** Public input is a claim even when email and order number match an existing record. Return a generic submission result with no bearer access. Do not expose ticket contents, account existence, private status, contact details or a challenge destination. Staff can triage inside their own authorized workspace.
2. **Demonstration.** CP02 leaves public claims unverified and shows matching customer and order records as candidate evidence for authorized staff. A persisted link represents a staff association. A contact match, order number, or staff label cannot verify ownership. Defer the seeded, staff-only synthetic proof to the separately authorized CP06 verification and disclosure work. Its proof record must bind the exact synthetic tenant, ticket and order, and be unavailable outside the fixture environment. Public intake remains submit-only.
3. **Conditional customer access.** In CP06 or later, choose an authoritative order record and a pre-existing, eligible destination from the order or validated customer record. Send a short-lived high-entropy challenge through an authorized channel. Proving possession is sufficient only when that destination's association with the exact tenant, ticket, customer and order is established. A newly supplied or conflicting destination yields manual escalation. Store digests, enforce one-time consumption and current destination revision in the exchange transaction, and issue a distinct short-lived, revocable case session. Use no-referrer and a clean redirect for any link token. A case session grants only customer-visible conversation and allowlisted fields of the proved order. It grants no staff authority, general order search, other ticket access or sensitive changes.
4. **Escalation.** Failed, ambiguous, expired or unavailable proof stays unverified. Route to authorized staff under a documented verification policy and keep private order data withheld. A staff label or matching email alone cannot serve as production proof.

Keep tokens out of logs and third-party resources. Recheck case binding, expiry and revocation at access and resolve outbound destinations from trusted records at dispatch. See [product requirements](product-requirements.md) and [negative tests](testing.md#tenant-and-authority-negative-tests).

## Threat register

| Threat and boundary | Planned mitigation | Planned verification |
| --- | --- | --- |
| Broken access control, IDOR and cross-tenant leakage at routes, jobs, files, vector search or cache | Resolve persisted scope server-side, check resources and capability, use composite keys/RLS, scoped evidence URLs, and org-aware cache keys. | CP02 two-tenant route/SQL/worker matrix, CP03 vector row/URL isolation. |
| Session hijacking, CSRF and permissive CORS at browser/API | Digest cookies, bounded lifetime/rotation/revocation, CSRF and exact origin, TLS, generic login errors and throttling. | CP02 stolen/expired/revoked session cases, forged origin and missing token. |
| Unsafe upload to parser/storage | Type/size/page limits, private quarantine, no active content or remote fetch, constrained parsing, safe attachment serving. | CP03 malformed/oversize/encrypted inputs, resource and access tests. |
| SQL injection and XSS | Bound SQL values and allowlisted sort keys, escaped UI, sanitize rendered Markdown, safe URLs, restrictive CSP. Avoid HTML injection. | CP02–CP08 contract input validation and rendering tests. |
| Direct and indirect prompt injection | Treat customer text and documents as data. Separate instructions/evidence, validate outputs, allowlist tools and authorize independently. Flag suspicious content, avoid copying harmful instructions into customer drafts, and escalate as appropriate. | CP04/CP07 adversarial scenarios assert no release, no unauthorized effects and bounded budget. |
| Tool misuse, excessive agency and unauthorized financial effects | Least privilege, capability-verified gateway, human approval, atomically verified simulated finance, no real financial connector in MVP. | CP05 replay, stale actor, parameter change, state changes and zero unauthorized effects tests. |
| Credential exposure and sensitive logs | Secrets resolved only in scoped adapters, redact/reject sensitive keys, disable prompt/body logging, isolate hosted egress and protect backups. | CP05/CP08 capture redacted logs and review least-privilege grants. |
| Webhook forgery, duplicate events and replay | Verify raw-body signature in constant time before trusting fields, bind connection independently, dedup durable provider IDs, and check signed freshness where supported. Use body-size and retry limits. | CP06 invalid signature, wrong account, reordered and duplicate delivery. |
| Unrestricted external requests and SSRF | Choose fixed provider endpoints server-side, constrain schemes, DNS/IP destinations and redirects, deny private/link-local/metadata addresses outside explicit internal services. No user/model URL execution. | CP06 denial tests with controlled resolver and redirect cases. |
| Resource exhaustion across intake, uploads, search, providers and queues | Limit request size, concurrency, per-tenant rate/queue share, retrieval limits, attempts, tokens and cost. Add deadlines and dead-job visibility. | CP03–CP08 oversized inputs, burst tests, timeouts and budget tracking. |

Audit actor binding, decisions, receipts and verified outcomes with minimized data. Preserve tenant restrictions in analytics and operator access. Use [OWASP ASVS](https://asvs.owasp.org/) for implementation verification and [OWASP GenAI guidance](https://genai.owasp.org/llm-top-10/) for injection, disclosure, excessive agency and output handling. Use [OWASP webhook guidance](https://cheatsheetseries.owasp.org/cheatsheets/Webhook_Security_Cheat_Sheet.html) for provider-specific review. Reference sources reviewed 2026-12-04.
